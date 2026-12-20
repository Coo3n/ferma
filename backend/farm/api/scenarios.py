"""Сценарии: список, исходник, запуск."""
from __future__ import annotations

import json
import re
import sqlite3
import uuid
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException, Query, Request
from fastapi.responses import PlainTextResponse
from starlette.concurrency import run_in_threadpool

from .. import block_catalog, config, execution, guards, obstacle, scenarios, steps_text, story_share
from ..run_commands import CommandError, RunCommands, command_id, uncertain
from ..run_recommend import recommend
from ..devices.runner import runner, QueueCapacityError
from ..recorder import save as saver
from .detours import scan_obstacles

router = APIRouter()

# Метка запуска приходит из браузера только у пробного запуска: остальные
# телефоны добавляются в тот же запуск, что и пробный, — одна строка в
# «Запусках», а не две. Формат — как у runner.submit (uuid hex).
_BATCH_RE = re.compile(r"[0-9a-f]{6,32}")


def _batch_of(payload: dict) -> str | None:
    batch = payload.get("batch")
    if batch in (None, ""):
        return None
    if not isinstance(batch, str) or not _BATCH_RE.fullmatch(batch):
        raise HTTPException(400, "неверная метка запуска")
    return batch


def _structure(key: str) -> tuple[int | None, int | None]:
    """Число шагов и развилок в рецепте — только у сценариев из конструктора."""
    рецепт = saver.load_recipe(key)
    if not рецепт:
        return None, None
    шаги = рецепт.get("steps") or []
    ветки = sum(1 for шаг in шаги if шаг.get("kind") == "branch")
    # Заголовок повтора — рамка вокруг шагов, а не шаг: в счёт не идёт.
    # Все строки списка, включая заголовки блоков: так нумерует конструктор
    # и так считает прогресс запуска (step_total) — числа должны совпадать.
    return len(шаги), ветки


def _package_of(params: dict) -> str:
    """Пакет из параметра `package`, если сценарий его объявляет.

    Параметр хранится либо как голое значение, либо как словарь со `default`
    — тем же способом, что разбирает paramField() на фронте.
    """
    raw = (params or {}).get("package")
    if isinstance(raw, dict):
        return str(raw.get("default") or "")
    return str(raw or "")


def _uncovered(package: str, scan_cache: dict) -> int | None:
    """Непокрытые преграды по пакету приложения — не по сценарию: пакет мог
    получить преграду через любой из бьющих в него сценариев.

    `scan_cache` живёт ровно один вызов list_scenarios(): несколько сценариев
    часто делят один package, и без кэша каждый заново обходит весь
    ARTIFACTS_DIR — на список, который фронт опрашивает раз в 15с, это лишний
    проход по диску на каждый повтор пакета."""
    if not package:
        return None
    if package not in scan_cache:
        scan_cache[package] = scan_obstacles(package)
    rules = [{"when": {"any": g.when}, "anchor": g.anchor} for g in guards.load(package)]
    return len(obstacle.uncovered(scan_cache[package], rules))


@router.get("/api/scenarios")
def list_scenarios(reload: bool = Query(False)):
    out = []
    scan_cache: dict = {}
    for s in scenarios.discover(force=reload):
        item = s.to_dict()
        # Правка открывается только по рецепту: .py обратно в шаги не
        # разбирается. У сценариев, записанных до появления рецептов, кнопки
        # правки не будет — врать про неё хуже, чем не показывать.
        item["editable"] = bool(s.recorded and saver.has_recipe(s.key))
        item["steps"], item["branches"] = (
            _structure(s.key) if item["editable"] else (None, None))
        if item["editable"]:
            рецепт = saver.load_recipe(s.key) or {}
            item["steps_text"] = steps_text.describe(рецепт.get("steps") or [])
        stats = runner.scenario_stats(s.key)
        item["passed"], item["failed"] = stats["passed"], stats["failed"]
        item["uncovered"] = _uncovered(_package_of(s.params), scan_cache)
        out.append(item)
    return out


@router.get("/api/scenarios/blocks")
def scenario_blocks():
    # Only retained evidence with explicit version/intervention/partial fields.
    # Old disk reports lack some of these fields and cannot certify this badge.
    with runner._lock:
        jobs = [job.to_dict(with_log=True) for job in runner.jobs.values() if job.status == 'passed']
    return {'blocks': block_catalog.catalog(jobs)}


def _share_result(operation, value):
    try:
        return operation(value)
    except story_share.ShareError as exc:
        raise HTTPException(400, str(exc)) from None
    except saver.Conflict:
        raise HTTPException(409, "Не удалось создать копию. Повторите импорт.") from None
    except (saver.SaveError, OSError):
        raise HTTPException(500, "Не удалось прочитать или сохранить сюжет. Проверьте папку сценариев.") from None


async def _share_body(request: Request):
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise HTTPException(415, "Нужен JSON-файл сюжета.")
    body = bytearray()
    async for chunk in request.stream():
        if len(body) + len(chunk) > story_share.MAX_BYTES:
            raise HTTPException(413, "Размер файла сюжета не должен превышать 256 КБ.")
        body.extend(chunk)

    def unique_fields(pairs):
        obj = dict(pairs)
        if len(obj) != len(pairs):
            raise ValueError
        return obj

    try:
        return json.loads(body.decode("utf-8-sig"), object_pairs_hook=unique_fields)
    except (ValueError, RecursionError):
        raise HTTPException(400, "Не удалось прочитать JSON-файл сюжета.") from None


@router.get("/api/scenarios/{key}/share")
def share_story(key: str):
    return _share_result(story_share.export, key)


@router.post("/api/scenarios/share/preview")
async def preview_story(request: Request):
    return _share_result(story_share.preview, await _share_body(request))


@router.post("/api/scenarios/share/import")
async def import_story(request: Request):
    return await run_in_threadpool(_share_result, story_share.import_copy, await _share_body(request))


@router.get("/api/scenarios/{key}/source", response_class=PlainTextResponse)
def scenario_source(key: str):
    scenario = scenarios.get(key)
    if scenario is None:
        raise HTTPException(404, "сценарий не найден")
    return Path(scenario.path).read_text("utf-8")


def _command_store():
    return RunCommands(config.DATA_DIR / 'run-commands.sqlite3')


def _command_unavailable(cid):
    return HTTPException(503, {'code': 'run_command_unavailable', 'command_id': cid,
        'message': 'Не удалось сохранить или прочитать команду. Восстановите её с прежним command_id.'})


@router.get("/api/run/commands/{cid}")
def run_command_status(cid: str):
    try:
        command_id(cid)
        return _command_store().get(cid)
    except CommandError as exc:
        raise HTTPException(exc.status, exc.detail) from None
    except (OSError, sqlite3.Error):
        raise _command_unavailable(cid) from None


@router.post("/api/run")
def run_scenario(payload: dict = Body(...)):
    if 'command_id' not in payload:
        return _submit_run(payload)
    cid = payload.get('command_id')
    try:
        command_id(cid)
        batch = _batch_of(payload) or uuid.uuid4().hex[:10]
        # Workers and concurrent HTTP requests cannot interleave acceptance.
        # The unique SQLite claim also protects against another server process.
        with runner._lock:
            store = _command_store()
            prior = store.claim(payload, batch)
            if prior is not None:
                return prior
            before = set(runner.jobs)
            try:
                result = _submit_run({**payload, 'batch': batch})
            except HTTPException as exc:
                if set(runner.jobs) != before:
                    raise uncertain(cid, batch, 503) from None
                store.reject(cid, exc.status_code, capacity=isinstance(exc.detail, dict)
                             and exc.detail.get('code') == QueueCapacityError.code)
                raise
            except Exception:
                # A partial enqueue or lost response from submission cannot be
                # rolled back safely. Keep the durable unknown claim forever.
                raise uncertain(cid, batch, 503) from None
            store.accept(cid, result)
            return {**result, 'command_id': cid}
    except CommandError as exc:
        raise HTTPException(exc.status, exc.detail) from None
    except (OSError, sqlite3.Error):
        raise _command_unavailable(cid) from None


def _submit_run(payload: dict):
    if 'draft_recipe' in payload:
        return _submit_draft(payload)
    key = payload.get("scenario")
    serials = payload.get("serials") or []
    if not key:
        raise HTTPException(400, "не указан сценарий")
    if not serials:
        raise HTTPException(400, "не выбрано ни одного устройства")
    if not isinstance(serials, list) or not all(isinstance(s, str) and s.strip() for s in serials):
        raise HTTPException(400, "нужен список телефонов")
    batch = _batch_of(payload)
    frozen = None
    if "expected_revision" in payload:
        expected = payload["expected_revision"]
        if not isinstance(expected, str) or not re.fullmatch(r"[0-9a-f]{64}", expected):
            raise HTTPException(400, "неверная проверенная версия сценария")
        sc = scenarios.get(key)
        if sc is None:
            raise HTTPException(409, "Проверенный сценарий больше недоступен. Повторите проверку.")
        try:
            # freeze copies code and assets under the existing saver lock.
            # Compare the copy, then enqueue that same object (including trial fanout).
            frozen = execution.freeze(sc)
        except (ValueError, OSError):
            raise HTTPException(409, "Сценарий изменился или недоступен. Повторите проверку.") from None
        if getattr(frozen, "execution_revision", "") != expected:
            raise HTTPException(409, "Сценарий изменился после проверки. Проверьте новую версию перед запуском.")
    if (payload.get("trial") or payload.get("trial_serial")) and len(set(serials)) > 1:
        return _run_trial(key, serials, payload, batch, frozen)
    try:
        jobs = runner.submit(key, serials, payload.get("params"),
                             payload.get("repeat", 1),
                             start_step=int(payload.get("start_step") or 0),
                             stop_step=(int(payload["stop_step"])
                                        if payload.get("stop_step") is not None else None),
                             speed=float(payload.get("speed") or 1.0),
                             batch=batch,
                             step_shots=bool(payload.get("step_shots")),
                             **({"_scenario": frozen} if frozen is not None else {}))
    except QueueCapacityError as e:
        raise HTTPException(429, e.detail()) from None
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "jobs": [j.to_dict() for j in jobs],
            "batch": jobs[0].batch if jobs else ""}


def _submit_draft(payload: dict):
    """Same receipt/admission boundary as saved runs; only the scenario source differs."""
    from ..recorder import trial
    serials = payload.get('serials')
    if (not payload.get('command_id') or not isinstance(serials, list) or len(serials) != 1
            or not isinstance(serials[0], str) or not serials[0].strip()
            or any(key in payload for key in ('scenario', 'expected_revision', 'trial', 'trial_serial', 'params'))
            or ('repeat' in payload and (type(payload['repeat']) is not int or payload['repeat'] != 1))):
        raise HTTPException(400, 'Проверка черновика — один запуск на одном телефоне с command_id.')
    frozen = None
    try:
        frozen = trial.freeze_draft(payload['draft_recipe'], payload.get('source_scenario'))
        jobs = runner.submit(frozen.key, serials, start_step=int(payload.get('start_step') or 0),
            stop_step=int(payload['stop_step']) if payload.get('stop_step') is not None else None,
            speed=float(payload.get('speed') or 1.0), batch=_batch_of(payload),
            step_shots=bool(payload.get('step_shots')), _scenario=frozen)
        return {'ok': True, 'jobs': [job.to_dict() for job in jobs], 'batch': jobs[0].batch}
    except QueueCapacityError as exc:
        raise HTTPException(429, exc.detail()) from None
    except (ValueError, TypeError, SyntaxError) as exc:
        raise HTTPException(400, str(exc)) from None
    finally:
        # A lost response can follow publication. Such jobs must retain their
        # assets; only an unowned snapshot can be released on this path.
        if frozen is not None:
            with runner._lock:
                if not any(job._scenario is frozen for job in runner.jobs.values()):
                    trial.release(frozen)


def _run_trial(key: str, serials: list, payload: dict, batch: str | None, frozen=None) -> dict:
    """Сначала один телефон, остальные сервер запустит сам, если проба пройдёт.

    Проверка шагов (start_step/stop_step/speed) — дело конструктора и с
    пробой не смешивается: там всегда один телефон.
    """
    if payload.get("start_step") or payload.get("stop_step") is not None:
        raise HTTPException(400, "проверка на одном — только для обычного запуска")
    trial_serial = payload.get("trial_serial")
    if trial_serial is not None and not isinstance(trial_serial, str):
        raise HTTPException(400, "неверный пробный телефон")
    try:
        jobs, trial = runner.submit_trial(key, serials, payload.get("params"),
                                          payload.get("repeat", 1),
                                          trial_serial=trial_serial, batch=batch,
                                          **({"_scenario": frozen} if frozen is not None else {}))
    except QueueCapacityError as e:
        raise HTTPException(429, e.detail()) from None
    except (ValueError, TypeError) as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "jobs": [runner.job_dict(j) for j in jobs], "batch": trial.batch,
            "trial": trial.to_dict(jobs[0])}


@router.post("/api/run/trial/{batch}/release")
def trial_release(batch: str):
    """«Всё равно запустить на остальных» после непрошедшей пробы."""
    trial = runner.trial_release(batch)
    if trial is None:
        raise HTTPException(409, "остальные уже запущены или проба ещё идёт")
    return {"ok": True, "trial": trial.to_dict(runner.get(trial.job_id))}


@router.post("/api/run/trial/{batch}/cancel")
def trial_cancel(batch: str):
    """Остальных не запускать. Идущая проба доигрывает — её отменяют как задачу."""
    trial = runner.trial_drop(batch)
    if trial is None:
        raise HTTPException(409, "решение по остальным уже принято")
    return {"ok": True, "trial": trial.to_dict(runner.get(trial.job_id))}


@router.post("/api/run/preflight")
def run_preflight(scenario: str = Body(...), serials: list[str] = Body(...)):
    """Кто из телефонов готов к запуску — показывается в окне запуска до нажатия."""
    sc = scenarios.get(scenario)
    if sc is None:
        raise HTTPException(404, "сценарий не найден")
    try:
        # Reuse the submission source plan and static dependency traversal.
        # No assets hashing, snapshot writes or execution of child modules here.
        with saver._lock:
            _, sources = execution._bundle_plan(sc)
            platforms, _ = block_catalog._accounts(sc.key, sources)
    except (OSError, ValueError, SyntaxError, RecursionError) as e:
        raise HTTPException(400, "Не удалось проверить сценарий и его блоки: " + str(e)) from None
    return scenarios.preflight(sc, serials, platforms=platforms)


@router.post("/api/run/recommend")
def run_recommend(scenario: str = Body(...), serials: list[str] = Body(...), count: int = Body(...)):
    """Suggest a manual recipient set; never queues jobs or changes bindings."""
    if not isinstance(scenario, str) or not scenario or not isinstance(serials, list) or not serials \
            or len(serials) > 200 or any(not isinstance(s, str) or not s.strip() for s in serials) \
            or not isinstance(count, int) or isinstance(count, bool) or count < 1 or count > 200:
        raise HTTPException(400, "Укажите от 1 до 200 телефонов и нужное количество.")
    from . import queue_forecast as queue_api
    check = run_preflight(scenario, serials)
    return recommend(serials, check, queue_api.queue_forecast(), count)


@router.delete("/api/scenarios/{key}")
def delete_scenario(key: str):
    """Удалять можно только записанное конструктором — чужой код не трогаем."""
    scenario = scenarios.get(key)
    if scenario is None:
        raise HTTPException(404, "сценарий не найден")
    if not scenario.recorded:
        raise HTTPException(403, "удалять можно только сценарии из конструктора")
    saver.delete(key, Path(scenario.path))   # .py и ассеты под одним замком
    scenarios.discover(force=True)
    return {"ok": True}
