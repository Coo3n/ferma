"""ИИ-мастер сюжетов: /api/ai (справочник — docs/public-api.md).

Ключ модели в ответы и логи не попадает. Ответы модели разбираются строго.
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse

from .. import ai_blocks, ai_draft_commands, ai_trial_commands, config, expected_outcome, versions
from ..devices import registry
from ..devices.runner import runner, QueueCapacityError
from ..recorder import save as saver, steps as schema
from ..vlm import analyze, client, plan as vlm_plan, probe, review, settings
from ..vlm import usage, video_steps as video

router = APIRouter(prefix="/api/ai", tags=["ai"])
_cache: dict = {}      # request_id → ответ (идемпотентность)


def _remember(kind: str, rid, make):
    if not rid:
        return make()
    k = (kind, str(rid))
    if k not in _cache:
        if len(_cache) > 200:
            _cache.clear()
        _cache[k] = make()
    return _cache[k]


def _steps(raw) -> list:
    try:
        return schema.normalize_steps(raw)
    except schema.StepError as e:
        raise HTTPException(400, str(e))


def _cfg(url, model=None):
    """Настройки с подставленными url/model. Сохранённый ключ идёт только на сохранённый адрес."""
    saved = settings.get()
    url = (url or "").strip()
    if not url or url == saved.url:
        return replace(saved, model=model or saved.model), True
    return replace(saved, url=url, key="", model=model or ""), False


def _model_error(e: Exception) -> HTTPException:
    return HTTPException(502, str(e))


@router.get("/video-local")
def video_local_available():
    from ..vision import video_labels
    return {"available": video_labels.available()}


@router.post("/video-local")
def video_local(payload: dict = Body(...)):
    import subprocess
    from ..vision import video_labels
    if payload.get("consent") is not True:
        raise HTTPException(400, "Подтвердите обработку кадров на сервере фермы.")
    try:
        return video_labels.propose(payload.get("frames"))
    except BlockingIOError:
        raise HTTPException(429, "Идёт распознавание другого видео. Повторите через минуту.") from None
    except ValueError:
        raise HTTPException(422, "Не удалось получить безопасный набор шагов. Проверьте запись и касания.") from None
    except (OSError, RuntimeError, subprocess.SubprocessError):
        raise HTTPException(503, "Apple Vision недоступен. Проверьте установку Swift или выберите другую модель.") from None


@router.post("/video-steps")
def video_steps(payload: dict = Body(...)):
    """Разобрать выбранные кадры для предпросмотра, без запуска и сохранения."""
    if payload.get("consent") is not True:
        raise HTTPException(400, "Подтвердите отправку выбранных кадров в ИИ.")
    cfg = settings.get()
    if not cfg.enabled or not cfg.url or not cfg.model or cfg.vision == "no":
        raise HTTPException(409, "Включите ИИ и выберите модель с поддержкой изображений.")
    if (payload.get("url"), payload.get("model")) != (cfg.url, cfg.model):
        raise HTTPException(409, "Настройки ИИ изменились. Проверьте получателя кадров заново.")
    try:
        images, times, touches = video.decode_frames(payload.get("frames"))
    except ValueError:
        raise HTTPException(400, "Проверьте порядок и размер кадров. Можно отправить до 12 JPEG, всего до 2 МБ.") from None
    ok, reason = usage.reserve("", cfg.max_per_job, cfg.max_per_day)
    if not ok:
        raise HTTPException(429, reason or "Суточный лимит ИИ исчерпан.")
    try:
        raw = video.request_model(cfg, images, times, touches)
        return video.decode_reply(raw, len(images))
    except client.VlmError:
        usage.refund("")
        raise HTTPException(502, "Не удалось получить ответ ИИ. Проверьте подключение и поддержку нескольких кадров.") from None
    except (ValueError, RecursionError):
        usage.refund("")
        raise HTTPException(502, "Не удалось безопасно разобрать шаги. Попробуйте более короткую запись.") from None


@router.post("/run-advice")
def run_advice(payload: dict = Body(...)):
    """Совет перед запуском. Модель получает только счётчики, без данных телефонов."""
    if payload.get("consent") is not True:
        raise HTTPException(400, "Подтвердите отправку сводки в ИИ.")
    cfg = settings.get()
    if not cfg.url or not cfg.model or (payload.get("url"), payload.get("model")) != (cfg.url, cfg.model):
        raise HTTPException(409, "Настройки ИИ изменились. Проверьте подключение ещё раз.")

    facts = payload.get("facts")
    limits = {"ready": 200, "busy": 200, "login": 200, "skipped": 200, "repeat": 200,
              "steps": 100000, "branches": 100000, "passed": 10**9, "failed": 10**9}
    if not isinstance(facts, dict) or set(facts) != set(limits) | {"trial"} or type(facts["trial"]) is not bool:
        raise HTTPException(400, "Нет сводки запуска. Проверьте телефоны заново.")
    for key, limit in limits.items():
        value = facts[key]
        if key in ("steps", "branches") and value is None:
            continue
        if type(value) is not int or not 0 <= value <= limit:
            raise HTTPException(400, "Неверные данные сводки. Проверьте телефоны заново.")
    runnable = facts["ready"] + facts["busy"] + facts["login"]
    if (not 1 <= runnable + facts["skipped"] <= 200 or not facts["repeat"]
            or (facts["trial"] and runnable < 2)
            or (facts["branches"] or 0) > (facts["steps"] or 0)):
        raise HTTPException(400, "Проверьте количество телефонов, шагов и повторов.")

    prompt = (
        "Ты помощник оператора тестовой фермы Android. Дай один конкретный совет перед запуском. "
        "Используй только числовую сводку. ready — свободны, busy — в очереди, login — нужен вход, "
        "но запуск разрешён, skipped — будут пропущены. repeat — повторы на каждом. "
        "trial — сначала один телефон, потом при чистом успехе остальные автоматически. "
        "steps и branches — количество шагов и развилок, null — неизвестно. passed и failed — "
        "история сценария, не прогноз. Не выдумывай причин, не обещай успех и не советуй обходить проверки. "
        "Верни только JSON на русском без разметки и ссылок, до 240 символов в каждом поле. "
        '{"risk":"Главное наблюдение по цифрам","check":"Одно действие оператора перед запуском"}'
    )
    try:
        raw = client.chat([{"role": "system", "content": prompt},
                           {"role": "user", "content": json.dumps(facts)}], cfg=cfg)
    except client.VlmError:
        raise HTTPException(502, "Не удалось получить совет. Проверьте подключение к ИИ.") from None
    try:
        if not isinstance(raw, str) or len(raw) > 4000:
            raise ValueError
        advice = json.loads(raw)
        if not isinstance(advice, dict) or set(advice) != {"risk", "check"}:
            raise ValueError
        for line in advice.values():
            if (not isinstance(line, str) or not 1 <= len(line.strip()) <= 240
                    or re.search(r"https?://|[<>]", line, re.I)):
                raise ValueError
            line.encode("utf-8")
    except (ValueError, RecursionError):
        raise HTTPException(502, "Не удалось разобрать совет ИИ. Попробуйте ещё раз.") from None
    return {key: value.strip() for key, value in advice.items()}


@router.post("/story-text")
def story_text(payload: dict = Body(...)):
    """Одно предложение для предпросмотра, без запуска сценария и чтения экрана."""
    formats = {
        "video": "Подпись к короткому ролику. Зацепи первой строкой, оставь место сюжету видео.",
        "album": "Подпись к карусели фото. Свяжи кадры одной мыслью, не выдумывай их содержимое.",
        "post": "Пост в канал. Начни с сути, разбей длинный текст на короткие абзацы.",
    }
    actions = {
        "board": "Раскадровка",
        "draft": "Напиши готовый текст по теме или плану. Не включай указания для съёмки.",
        "improve": "Сделай текст яснее и живее, сохрани авторский голос.",
        "shorten": "Сократи текст примерно вдвое. Убери повторы, сохрани основную мысль.",
    }
    kind, mode = payload.get("kind"), payload.get("mode")
    if not isinstance(kind, str) or kind not in formats or not isinstance(mode, str) or mode not in actions:
        raise HTTPException(400, "Выберите формат и задачу для ИИ.")
    text = payload.get("text")
    if not isinstance(text, str) or not text.strip() or len(text) > 4000:
        raise HTTPException(400, "Введите от 1 до 4000 символов.")
    if review.safety.secret_goal(text):
        raise HTTPException(400, "Уберите пароли, коды и платёжные данные перед отправкой.")
    cfg = settings.get()
    # The form shows the destination before sending. Never silently reroute a stale form.
    if not cfg.url or not cfg.model or (payload.get("url"), payload.get("model")) != (cfg.url, cfg.model):
        raise HTTPException(409, "Настройки ИИ изменились. Проверьте подключение ещё раз.")
    prompt = (
        f"{formats[kind]} {actions[mode]} Сохрани язык, факты, имена, ссылки и числа. "
        "Не добавляй выдуманные детали, хештеги или призывы без просьбы автора. "
        "Верни только один текст до 4000 символов без пояснений и разметки."
    )
    if mode == "board":
        format_name = {"video": "видеоролика", "album": "фотокарусели", "post": "поста в канале"}[kind]
        prompt = (
            f"Составь сюжет для {format_name} на языке автора по его теме. "
            "От 3 до 8 частей с интригой, развитием и финалом. Для каждой дай конкретную "
            "композицию кадра или смысл абзаца, готовую реплику или текст и длительность в секундах. "
            "Не выдумывай личных фактов об авторе. Верни только JSON-массив до 4000 символов. "
            'Формат каждого элемента {"shot":"...","line":"...","seconds":4}.'
        )
    try:
        result = client.chat([{"role": "system", "content": prompt},
                              {"role": "user", "content": text.strip()}], cfg=cfg)
    except client.VlmError:
        raise HTTPException(502, "ИИ не ответил. Проверьте подключение и повторите.") from None
    result = result.strip() if isinstance(result, str) else ""
    if not result or len(result) > 4000 or result == text.strip():
        raise HTTPException(502, "ИИ не предложил новый текст. Уточните запрос и повторите.")
    if mode == "shorten" and len(result) >= len(text.strip()):
        raise HTTPException(502, "Вариант ИИ не стал короче. Попробуйте ещё раз.")
    if mode == "board":
        import json
        try:
            rows = json.loads(result)
            if (not isinstance(rows, list) or not 3 <= len(rows) <= 8 or any(
                not isinstance(r, dict) or type(r.get("seconds")) is not int or not 1 <= r["seconds"] <= 90
                or any(not isinstance(r.get(k), str) or not r[k].strip() or len(r[k]) > 700
                       for k in ("shot", "line")) for r in rows
            )):
                raise ValueError
        except (ValueError, RecursionError):
            raise HTTPException(502, "Не удалось разобрать раскадровку. Повторите запрос.") from None
        return {"rows": [{key: r[key] for key in ("shot", "line", "seconds")} for r in rows]}
    return {"text": result}


@router.post("/models")
def models(payload: dict = Body(...)):
    url = str(payload.get("url") or "").strip()
    key = payload.get("key")
    cfg, same = _cfg(url)
    if isinstance(key, str) and key.strip() and not key.startswith("•"):
        cfg = replace(cfg, key=key.strip())
    try:
        return {"models": client.list_models(cfg)}
    except client.VlmError as e:
        return {"models": [], "error": str(e)}


@router.post("/probe")
def probe_route(payload: dict = Body(default={})):
    with settings._lock:
        cfg, _ = _cfg(payload.get("url"), (payload.get("model") or "").strip() or None)
    res = probe.run(cfg)
    # The network probe may outlive a settings change, including a key rotation.
    # Compare and save together so its result cannot mark another connection.
    with settings._lock:
        current = settings.get()
        same_connection = all(getattr(current, name) == getattr(cfg, name)
                              for name in ("url", "model", "key"))
        if (cfg.url and same_connection and "vision" not in settings.locked()
                and res.get("vision") in ("yes", "no", "unknown")):
            settings.save({"vision": res["vision"]})
    return res


def _block_jobs():
    with runner._lock:
        return [job.to_dict(with_log=True) for job in runner.jobs.values() if job.status == 'passed']


@router.get("/blocks")
def composition_blocks():
    return {"blocks": ai_blocks.catalog(_block_jobs()), "limit": ai_blocks.MAX_BLOCKS}


def _draft_once(payload, cfg):
    task = str(payload.get("task") or "").strip()
    if not task:
        raise HTTPException(400, "опишите задачу словами")
    answers = [str(a) for a in payload.get("clarify_answers") or []]
    if review.safety.secret_goal(task, *answers):
        raise HTTPException(400, "в описании пароль или платёжные данные — такое нейросети не отправляем")
    if not cfg.url:
        raise HTTPException(400, "сначала укажите адрес нейросети в настройках")
    if payload.get("use_blocks") is True:
        try:
            out = ai_blocks.draft(task, answers, payload.get("blocks"), _block_jobs(), cfg=cfg)
        except ai_blocks.BlockError as error:
            status = 409 if error.code in {"stale_bundle", "missing_block", "changed_params", "unverified_block"} else 400
            raise HTTPException(status, error.detail())
        except review.ModelReplyError as error:
            raise _model_error(error)
        if out["status"] == "steps":
            out["version"] = versions.version_of(out["steps"])
        return out
    serial = payload.get("serial")
    if serial and cfg.vision == "yes" and cfg.enabled:
        full = "\n".join([task, *answers])
        try:
            steps = vlm_plan.plan(serial, full, cfg=cfg)
        except vlm_plan.PlanError as e:
            raise HTTPException(400, str(e))
        else:
            steps = _steps(steps)
            return {"status": "steps", "steps": steps, "notes": [], "needs_screen": False,
                    "version": versions.version_of(steps)}
    try:
        out = review.draft_text(task, answers, cfg=cfg)
    except review.ModelReplyError as e:
        raise _model_error(e)
    if out["status"] == "steps":
        out["version"] = versions.version_of(out["steps"])
        if serial and cfg.vision != "yes":
            out["notes"].append("Модель не подтверждена как видящая картинки — черновик составлен только по тексту.")
    return out


def _draft_connection(cfg):
    # Only a one-way context digest is stored, never credentials or endpoint text.
    return hashlib.sha256(json.dumps([cfg.url, getattr(cfg, 'model', ''), getattr(cfg, 'key', '')]).encode()).hexdigest()


@router.get("/drafts/{command_id}")
def draft_status(command_id: str):
    try:
        rec = ai_draft_commands.get(command_id, _draft_connection(settings.get()))
    except ValueError as error:
        raise HTTPException(400, str(error))
    except (OSError, ai_draft_commands.sqlite3.Error):
        raise HTTPException(503, "Не удалось прочитать результат черновика. Повторите получение результата.")
    if rec is None:
        raise HTTPException(404, "Запрос черновика не найден. Новая генерация не запущена.")
    return rec


@router.post("/draft")
def draft(payload: dict = Body(...)):
    cfg = settings.get()  # immutable provider snapshot for the first dispatch
    command_id = payload.get("command_id", payload.get("request_id"))
    if command_id is None:
        return _draft_once(payload, cfg)
    semantic = {k: payload.get(k) for k in ("task", "clarify_answers", "serial", "use_blocks", "blocks", "context_id")}
    try:
        rec, owner = ai_draft_commands.claim(command_id, semantic, _draft_connection(cfg))
    except ValueError as error:
        raise HTTPException(409, str(error))
    except (OSError, ai_draft_commands.sqlite3.Error):
        raise HTTPException(503, "Не удалось зарегистрировать черновик. Генерация не начата.")
    if not owner:
        if rec['state'] == 'completed':
            return {**rec['result'], 'connection_current': ai_draft_commands.get(command_id, _draft_connection(cfg))['connection_current']}
        return JSONResponse(rec, status_code=202)
    try:
        result = _draft_once(payload, cfg)
        result = {**result, 'command_id': command_id, 'connection_current': _draft_connection(cfg) == _draft_connection(settings.get())}
        try:
            ai_draft_commands.complete(command_id, result)
        except (OSError, ai_draft_commands.sqlite3.Error, ValueError):
            raise HTTPException(503, "Не удалось сохранить результат черновика. Повторно модель не запускаем; получите результат или начните новую генерацию.")
        return result
    except Exception:
        try:
            ai_draft_commands.uncertain(command_id)
        except (OSError, ai_draft_commands.sqlite3.Error):
            pass  # durable claim still prevents a second dispatch
        raise


@router.post("/review")
def review_route(payload: dict = Body(...)):
    steps = _steps(payload.get("steps"))
    if not steps:
        raise HTTPException(400, "в сюжете нет шагов")
    rid = payload.get("request_id")

    def make():
        try:
            findings, dropped = review.review(steps)
        except review.ModelReplyError as e:
            raise _model_error(e)
        return {"request_id": rid, "version": versions.version_of(steps),
                "findings": findings, "dropped": dropped}
    return _remember("review", rid, make)


# ---------------------------------------------------------------- версии
@router.post("/versions")
def post_version(payload: dict = Body(...)):
    steps = _steps(payload.get("steps"))
    try:
        ver, created = versions.snapshot(str(payload.get("scenario_key") or ""), steps, payload.get("label") or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"version": ver, "created": created}


@router.get("/versions/{key}")
def get_versions(key: str):
    try:
        return versions.list_versions(key)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/versions/{key}/{version}")
def get_version(key: str, version: str):
    try:
        steps = versions.get_steps(key, version)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if steps is None:
        raise HTTPException(404, "такой версии нет")
    return {"steps": steps}


# ---------------------------------------------------------------- запуски
def _saved_steps(key: str) -> list:
    data = saver.load_recipe(key)
    if data is None:
        raise HTTPException(404, "сюжет не найден или не создан конструктором")
    return _steps(data.get("steps"))


def _final_trial_frame(job, rec: dict) -> dict | None:
    """Return only a retained frame captured before this trial released its phone."""
    if (not job or getattr(job, 'id', None) != rec['job_id']
            or getattr(job, 'serial', None) != rec['serial']
            or getattr(job, 'scenario_key', None) != rec.get('scenario_key')
            or job.status != 'passed' or not getattr(job, 'finished_at', None)
            or not getattr(job, '_execution_returned', False)
            or not getattr(job, 'capture_final_shot_before_release', False)
            or not getattr(job, 'timeline', None)):
        return None
    last = next((step for step in job.timeline if step.get('i') == getattr(job, 'step_index', None)), None)
    if last is None:
        return None
    name = last.get('shot')
    if (last.get('private_screen') or last.get('open') or last.get('status') not in ('ok', 'passed')
            or not isinstance(name, str) or not re.fullmatch(r'step_\d{2,3}\.jpg', name)):
        return None
    directory = Path(config.ARTIFACTS_DIR).resolve() / rec['job_id']
    path = directory / name
    if directory.is_symlink() or path.is_symlink() or not path.is_file() or path.resolve().parent != directory:
        return None
    return {'artifact': name, 'step_index': last['i']}


def _run_view(rec: dict, current: str | None = None, detail: bool = False) -> dict:
    job = runner.get(rec["job_id"])
    if current is None:
        try:
            current = versions.version_of(_saved_steps(rec["scenario_key"]))
        except HTTPException:
            current = None
    actions = [dict(a) for a in getattr(job, "operator_actions", [])]
    flags = list(getattr(job, "review_flags", []))
    start_step = getattr(job, "start_step", 0) if job else None
    stop_step = getattr(job, "stop_step", None)
    # This describes the requested range, not proof of reaching a business goal:
    # PASSED also covers an explicit early Finished and assisted execution.
    partial = bool(start_step or stop_step is not None) if job else None
    review_required = bool(not job or partial or actions or flags or any(
        t.get("degraded") or t.get("status") in ("skipped", "blind")
        for t in getattr(job, "timeline", [])))
    d = {"run_id": rec["run_id"], "job_id": rec["job_id"], "scenario_key": rec.get("scenario_key"), "version": rec["version"],
         "serial": rec["serial"], "started_at": rec["started_at"],
         "status": job.status if job else "unknown",
         "execution_revision": getattr(getattr(job, "_scenario", None), "execution_revision", ""),
         "execution_bundle_revision": getattr(getattr(job, "_scenario", None), "execution_bundle_revision", ""),
         "step_index": job.step_index if job else -1, "step_total": job.step_total if job else 0,
         "operator_actions": actions, "review_flags": flags,
         "start_step": start_step, "stop_step": stop_step, "partial_run": partial,
         "review_required": review_required,
         "is_current": rec["version"] == current}
    if rec.get('command_id'):
        d.update(command_id=rec['command_id'], command_state=rec['state'])
    if rec.get('state') == 'rejected_capacity':
        d.update(status='rejected', submission_state='not_enqueued', review_required=False)
    if detail:
        dev = registry.get(rec["serial"])
        d["timeline"] = list(job.timeline) if job else []
        d["final_frame"] = _final_trial_frame(job, rec)
        d["expected_outcome"] = expected_outcome.for_job(job) if job and hasattr(job, "_expected_outcome") else {
            "state": "unknown", "scope": "screen"}
        d["trial_finalizing"] = bool(job and job.status == "passed"
            and (job.finished_at is None or any("open" in step for step in job.timeline)))
        d["error"] = str(QueueCapacityError()) if rec.get('state') == 'rejected_capacity' else job.error if job else ('Исход команды неизвестен. Проверьте телефон и журнал запусков; автоматического повтора не будет.'
            if rec.get('state') == 'unknown' else "задача больше не в журнале фермы")
        d["phone_state"] = "online" if dev is not None and dev.online else "offline"
    return d


def _recover_trial(rec):
    if rec['state'] == 'accepted':
        return rec
    # Registration in runner.jobs precedes enqueue and is NOT proof of acceptance.
    # Only a successful submit return can repair a failed accepted-receipt write.
    accepted = ai_trial_commands.accepted_in_process(rec)
    if accepted:
        try:
            return ai_trial_commands.accept(rec, accepted['job_id'])
        except (OSError, ai_trial_commands.sqlite3.Error):
            return accepted
    return rec


def _trial_reply(rec):
    if rec['state'] == 'rejected_capacity':
        raise HTTPException(429, QueueCapacityError().detail())
    return {k: rec[k] for k in ('command_id', 'run_id', 'job_id', 'state')}


@router.post("/run")
def run_route(payload: dict = Body(...)):
    key, version = str(payload.get("scenario_key") or ""), str(payload.get("version") or "")
    serial = str(payload.get("serial") or "")
    if not (key and version and serial):
        raise HTTPException(400, "нужны scenario_key, version и serial")
    command_id = payload.get('command_id')
    bound = dict(scenario_key=key, version=version, serial=serial, confirm_risky=payload.get('confirm_risky') is True)
    if command_id is not None:
        if (not isinstance(command_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,100}', command_id)
                or len(key) > 64 or len(version) > 64 or len(serial) > 256):
            raise HTTPException(400, 'Недопустимая команда AI-проверки.')
        try:
            previous = ai_trial_commands.lookup(command_id, bound)
        except ValueError as error:
            raise HTTPException(409, str(error))
        if previous:
            return _trial_reply(_recover_trial(previous))
    steps = _saved_steps(key)
    if versions.version_of(steps) != version:
        raise HTTPException(409, "сюжет изменён")
    risky = review.risky_steps(steps)
    if risky and not bound['confirm_risky']:
        return JSONResponse({"detail": "в сюжете есть рискованные шаги — нужно подтверждение", "risky": risky},
                            status_code=409)
    versions.snapshot(key, steps, "запуск")
    if command_id is not None:
        try:
            rec, created = ai_trial_commands.claim(command_id, bound)
        except ValueError as error:
            raise HTTPException(409, str(error))
        if not created:
            return _trial_reply(_recover_trial(rec))
        try:
            jobs = runner.submit(key, [serial], step_shots=True, expected_version=version,
                                 capture_final_shot_before_release=True,
                                 batch='ai-' + rec['run_id'])
        except QueueCapacityError:
            try:
                rec = ai_trial_commands.reject_capacity(rec)
            except (OSError, ai_trial_commands.sqlite3.Error):
                # The durable claim is still unknown; never authorize a new ID.
                return _trial_reply(_recover_trial(rec))
            return _trial_reply(rec)
        except Exception:
            # There is no transactional enqueue acknowledgement; even exceptions
            # may occur after enqueue. Never delete the claim or blindly resubmit.
            return _trial_reply(_recover_trial(rec))
        rec = ai_trial_commands.remember_accepted(rec, jobs[0].id)
        try:
            rec = ai_trial_commands.accept(rec, jobs[0].id)
        except (OSError, ai_trial_commands.sqlite3.Error):
            pass  # Positive in-process receipt remains available for recovery.
        return _trial_reply(rec)
    try:
        jobs = runner.submit(key, [serial], step_shots=True, expected_version=version,
                             capture_final_shot_before_release=True)
    except QueueCapacityError as e:
        raise HTTPException(429, e.detail()) from None
    except ValueError as e:
        raise HTTPException(400, str(e))
    rec = versions.add_run(key, version, serial, jobs[0].id)
    return {"run_id": rec["run_id"], "job_id": rec["job_id"]}


@router.get("/runs")
def runs(scenario_key: str = ""):
    rows = [r for r in versions.all_runs() + [_recover_trial(r) for r in ai_trial_commands.all_runs()]
            if not scenario_key or r["scenario_key"] == scenario_key]
    rows.sort(key=lambda r: r['started_at'])
    cur: dict = {}
    out = []
    for r in reversed(rows):
        k = r["scenario_key"]
        if k not in cur:
            try:
                cur[k] = versions.version_of(_saved_steps(k))
            except HTTPException:
                cur[k] = None
        out.append(_run_view(r, cur[k]))
    return out


def _rec(run_id: str) -> dict:
    rec = ai_trial_commands.get_run(run_id)
    rec = _recover_trial(rec) if rec else versions.get_run(run_id)
    if rec is None:
        raise HTTPException(404, "запуск не найден")
    return rec


@router.get("/runs/{run_id}")
def run_detail(run_id: str):
    return _run_view(_rec(run_id), detail=True)


@router.post("/runs/{run_id}/stop")
def run_stop(run_id: str):
    rec = _rec(run_id)
    if not rec.get('job_id'):
        raise HTTPException(409, 'Исход команды неизвестен: найдите задачу в журнале фермы перед остановкой.')
    return {"ok": runner.cancel(rec["job_id"]), "run_id": run_id}


@router.post("/analyze")
def analyze_route(payload: dict = Body(...)):
    rec = _rec(str(payload.get("run_id") or ""))
    rid = payload.get("request_id")
    steps = versions.get_steps(rec["scenario_key"], rec["version"])
    if steps is None:
        raise HTTPException(404, "снимок версии этого запуска не найден")
    job = runner.get(rec["job_id"])
    if job is None:
        raise HTTPException(404, "запуск больше не в журнале фермы")

    def make():
        from .jobs import load_report, load_shots
        rep = load_report(job.id, runner.job_dict(job))
        shots = load_shots(job.id, rep)
        try:
            res = analyze.run(steps, rep, shots, job.error, timeline=[dict(t) for t in job.timeline],
                              status=str(job.status))
        except review.ModelReplyError as e:
            raise _model_error(e)
        return {"request_id": rid, "version": rec["version"], **res}
    return _remember("analyze", rid, make)


# ---------------------------------------------------------------- железо
def _ram_gb():
    try:
        if sys.platform == "win32":
            class MS(ctypes.Structure):
                _fields_ = [("l", ctypes.c_ulong), ("m", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("a", ctypes.c_ulonglong), ("b", ctypes.c_ulonglong), ("c", ctypes.c_ulonglong),
                            ("d", ctypes.c_ulonglong), ("e", ctypes.c_ulonglong), ("f", ctypes.c_ulonglong)]
            ms = MS()
            ms.l = ctypes.sizeof(MS)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(ms)):
                return round(ms.total / 2**30, 1)
        elif os.path.exists("/proc/meminfo"):
            with open("/proc/meminfo") as f:
                return round(int(f.readline().split()[1]) / 2**20, 1)
        else:
            return round(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30, 1)
    except Exception:  # noqa: BLE001
        pass
    return None


def _gpus() -> list:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return []
    try:
        txt = subprocess.run([exe, "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout
    except Exception:  # noqa: BLE001
        return []
    out = []
    for line in txt.splitlines():
        name, _, mem = line.partition(",")
        if name.strip():
            g = {"name": name.strip()}
            if mem.strip().isdigit():
                g["vram_gb"] = round(int(mem) / 1024, 1)
            out.append(g)
    return out


# GET /api/ai/hardware живёт в api/ai_local.py (localmodel.hardware) — дубль убран.


# ==================== провайдеры нейросетей (api/ai-providers) ====================
@router.get("/providers")
def providers_route():
    from ..vlm import providers
    return {"providers": providers.presets()}
# ==================== конец блока провайдеров ====================
