"""Очередь задач и исполнители.

На каждое устройство — своя FIFO-очередь и свой поток. Устройства работают
параллельно, внутри одного устройства сценарии идут по очереди (иначе они
дерутся за экран). Это даёт корректный параллелизм до 20+ устройств без
дополнительной настройки.
"""
from __future__ import annotations

import ast
import copy
import hashlib
import json
import shutil
import logging
import math
import queue
import re
import threading
import time
import traceback
import uuid
from collections import Counter, deque
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from xml.etree import ElementTree as ET

from .. import accounts, config, control, deviations as dv, obstacle, scenarios, stepflow, execution, versions
from .. import compatibility_environment, expected_outcome
from ..explain import explain
from ..context import (BudgetReached, Cancelled, Finished, DeviceContext, HOLD_DECISIONS, HOLD_DROP, HOLD_GO, HOLD_SKIP,
                       HOLD_RETRY, HOLD_HANDLED, HOLD_WORDS, StepFailed, normalize_target)
from ..recorder import codegen as recorder_codegen, save as recorder_save, steps as recorder_steps
from .registry import registry

log = logging.getLogger("farm.runner")

QUEUED, RUNNING, PASSED, FAILED, CANCELLED = "queued", "running", "passed", "failed", "cancelled"
# Задача стоит на промахнувшемся шаге и ждёт решения человека, НЕ отпуская
# устройство: смысл остановки в том, что экран на телефоне ещё тот самый.
# Поэтому HELD — это разновидность RUNNING, а не завершённое состояние: задачу
# в нём можно отменить, но нельзя удалить из журнала.
HELD = "held"
# Отмена работающей задачи кооперативная: поток прерывается на ближайшей
# проверке отмены, а не в момент нажатия. Без отдельного статуса задача до
# этого мгновения выглядит как обычная работающая — и человек жмёт «отменить»
# второй раз, думая, что не сработало. CANCELLING и есть это «уже отменяю».
CANCELLING = "cancelling"
# Accepted package rows parked before any device work remain live reservations.
# Unlike HELD they do not own a device or occupy its worker lane.
PARKED = "parked"
ACTIVE = (QUEUED, RUNNING, HELD, CANCELLING, PARKED)
DONE = (PASSED, FAILED, CANCELLED)

MAX_REPEAT = 200


class QueueCapacityError(ValueError):
    """Definitive rejection: no job from this submission was published."""
    code = 'queue_capacity_exceeded'

    def __init__(self):
        super().__init__('Очередь заполнена. Задачи этого запроса не добавлены. Дождитесь завершения задач и повторите запуск.')

    def detail(self):
        return {'code': self.code, 'submission_state': 'not_enqueued', 'message': str(self)}


def normalize_repeat(value) -> int:
    """A bounded integer, checked before creating even the trial job."""
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"повторов: целое число от 1 до {MAX_REPEAT}")
    try:
        repeat = int(value)
    except ValueError:
        raise ValueError(f"повторов: целое число от 1 до {MAX_REPEAT}") from None
    if not 1 <= repeat <= MAX_REPEAT:
        raise ValueError(f"повторов: от 1 до {MAX_REPEAT}")
    return repeat


@dataclass
class Job:
    id: str
    scenario_key: str
    scenario_name: str
    serial: str
    device_name: str
    params: dict
    status: str = QUEUED
    created_at: float = field(default_factory=time.time)
    started_at: float | None = None
    finished_at: float | None = None
    error: str = ""
    failure_kind: str = ""
    lines: list = field(default_factory=list)
    artifacts: list = field(default_factory=list)
    # Остановка на человеке: чем задача встала, когда, и что человек ответил.
    held_reason: str = ""
    held_kind: str = ""     # "blind" — вопрос про шаг вслепую, "lost" — экран не тот
    held_obstacle: str = ""  # слепок экрана для «показать, как быть» (lost)
    held_at: float | None = None
    # Подсказка нейросети «что на экране и что мешает» (farm/vlm/advise.py);
    # приходит в фоне, пока выключено или лимит — пусто.
    held_hint: str = ""
    decision: str = ""
    # Исправленная цель к решению «повторить»; click_target забирает её раз.
    target_patch: dict | None = None
    operator_actions: list = field(default_factory=list)
    # Evidence must survive absent/stale line maps and later successful retries.
    review_flags: list[str] = field(default_factory=list)
    # Отладка: с какого шага начать (с нуля) и во сколько раз замедлить.
    # Один id на одно нажатие «Запустить»: «Запуски» показывают ход именно
    # этого запуска («12 из 40 готово»), а не всей истории.
    batch: str = ""
    start_step: int = 0
    stop_step: int | None = None  # не включая; start+1 — прогон одного шага
    speed: float = 1.0
    # Снимок экрана после каждого шага (по желанию: +~0.3 с на шаг). Мелкий
    # JPEG ~15 КБ в папке запуска — чистится вместе с ней (sweep_artifacts).
    step_shots: bool = False
    # AI trial only: the final frame belongs to this job while its device lease
    # is still held. Never retry this capture after releasing the lease.
    capture_final_shot_before_release: bool = False
    # Ход по шагам записанного сценария: текущий, всего и хронология
    # [{i, label, status, secs}] — из неё же собирается отчёт.
    step_index: int = -1
    step_total: int = 0
    step_label: str = ""
    timeline: list = field(default_factory=list)
    operations: list = field(default_factory=list)
    # Секунды по причинам (settle | wait_target | sleep | resolve); тот же dict,
    # что у ctx, поэтому растёт вживую. «other» считается при выдаче.
    time_by_reason: dict = field(default_factory=dict)
    compatibility_environment: dict | None = field(default=None, repr=False)
    account_bindings: list[dict] | None = field(default=None, repr=False)
    account_platforms: list[str] | None = field(default=None, repr=False)
    task_package_id: str = ""
    task_row_id: str = ""
    task_attempt: int = 0
    _package_execution_revision: str = field(default="", repr=False)
    _package_bundle_revision: str = field(default="", repr=False)
    _package_service: object | None = field(default=None, repr=False)
    _scenario: object | None = field(default=None, repr=False)
    _cancel: threading.Event = field(default_factory=threading.Event, repr=False)
    _device_wake: threading.Event | None = field(default=None, init=False, repr=False)
    _decided: threading.Event = field(default_factory=threading.Event, repr=False)
    _state_lock: threading.RLock = field(default_factory=threading.RLock, repr=False)

    _resume_source: str = field(default="", repr=False)
    _resume_attempt: str = field(default="", repr=False)
    _resume_boundary: int = field(default=0, repr=False)
    _resume_result: str = field(default="", repr=False)
    _resume_service: object | None = field(default=None, repr=False)

    _expected_outcome: dict | None = field(default=None, init=False, repr=False)
    _expected_wait_returned: bool = field(default=False, init=False, repr=False)
    _execution_returned: bool = field(default=False, init=False, repr=False)
    _verified_situation_uid: str = field(default="", init=False, repr=False)
    origin: str = ""
    _retry_generation: int = field(default=0, init=False, repr=False)
    _retry_scopes: dict = field(default_factory=dict, init=False, repr=False)
    _retry_progress: dict | None = field(default=None, init=False, repr=False)

    def __post_init__(self):
        if getattr(self._scenario, "execution_origin", "") == "recorder_draft":
            self.origin = "recorder_draft"
        # Only the accepted immutable execution snapshot can define an expectation.
        if getattr(self._scenario, "execution_recipe", None) is not None:
            self._expected_outcome = expected_outcome.capture(
                self._scenario, verified_line_map(self._scenario))

    @property
    def duration(self) -> float:
        if self.started_at is None:
            return 0.0
        return (self.finished_at or time.time()) - self.started_at

    def add_line(self, text: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        self.lines.append(f"{stamp}  {text}")
        if len(self.lines) > 2000:
            del self.lines[:500]

    def time_report(self) -> dict:
        """Время по причинам; остаток от длительности — «other»."""
        out = {k: round(self.time_by_reason.get(k, 0.0), 2)
               for k in ("settle", "wait_target", "sleep", "resolve")}
        out["other"] = round(max(0.0, self.duration - sum(out.values())), 2)
        return out

    def to_dict(self, with_log: bool = False) -> dict:
        d = {
            "id": self.id,
            "origin": self.origin,
            "retry_progress": _retry_public(self),
            "resume": ({"enabled": True, "source_job_id": self._resume_source,
                        "attempt_id": self._resume_attempt, "result": self._resume_result,
                        "scope": "screen", "outcome": {
                            "state": "confirmed" if self._resume_result == "confirmed" and self.status == PASSED and self.finished_at is not None else "not_confirmed",
                            "scope": "screen", "coverage": "suffix" if self._resume_attempt else "full"}}
                       if self._resume_source else {"enabled": False}),
            "task_package_id": self.task_package_id,
            "task_row_id": self.task_row_id,
            "task_attempt": self.task_attempt,
            "scenario_key": self.scenario_key,
            "scenario_name": self.scenario_name,
            "execution_revision": getattr(self._scenario, "execution_revision", self._package_execution_revision),
            "execution_bundle_revision": getattr(self._scenario, "execution_bundle_revision", self._package_bundle_revision),
            "serial": self.serial,
            "account_bindings": copy.deepcopy(self.account_bindings),
            "device_name": self.device_name,
            "params": self.params,
            "status": self.status,
            "created_at": self.created_at,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "duration": round(self.duration, 1),
            "error": self.error,
            "artifacts": [Path(a).name for a in self.artifacts],
            # PASSED — не то же самое, что «нашлось чисто»: резолвер мог
            # доехать запасным слоем (шаблон/координаты) с пониженным запасом
            # прочности. Без этого поля узнать об этом можно было только
            # сверив id задачи со списком «Отклонения» вручную.
            "degraded": "fallback" in self.review_flags or dv.deviations.job_has_kind(self.id, dv.LAYER),
            "review_flags": list(self.review_flags),
            "log_size": len(self.lines),
            "held_reason": self.held_reason,
            "held_kind": self.held_kind,
            "held_obstacle": self.held_obstacle,
            "held_at": self.held_at,
            "held_hint": self.held_hint,
            "decision": self.decision,
            "operator_actions": [dict(a) for a in self.operator_actions],
            "batch": self.batch,
            "start_step": self.start_step,
            "stop_step": self.stop_step,
            "speed": self.speed,
            "step_shots": self.step_shots,
            "step_index": self.step_index,
            "step_total": self.step_total,
            "step_label": self.step_label,
            # Можно ли починить остановку кликом по скрину. Читает рецепт с
            # диска, поэтому только у задач, которые сейчас ждут.
            "repairable": self.origin != "recorder_draft" and self.status == HELD and self.held_kind not in ("blind", "lost")
                          and hold_repairable(self.scenario_key, self.step_index, self._scenario),
        }
        d["expected_outcome"] = expected_outcome.for_job(self)
        if self.origin == "recorder_draft":
            d["scenario_available"] = False
        d["time_by_reason"] = self.time_report()
        if self.error:
            d["error_info"] = explain(self.error, kind=self.failure_kind)
        if with_log:
            d["compatibility_environment"] = compatibility_environment.for_job(self)
            d["timeline"] = [dict(t) for t in self.timeline]
            d["operations"] = [dict(op) for op in self.operations]
            d["log"] = self.lines
        return d


def hold_repairable(scenario_key: str, step_index: int, scenario=None) -> bool:
    """Чинится ли остановленный шаг кликом по скрину (repair.js, режим hold).

    Зеркало repairPlan(..., 'hold'): шаг — click с селектором, и рендерится он
    в ctx.click_target (есть texts/crop/point, см. codegen._call). Иначе патч
    цели на лету задача не примет, и окно починки откроется только затем,
    чтобы сказать «нельзя». Проверка тут, а не в браузере: без неё кнопка
    «Указать на скрине» висела и там, где ей нечего предложить.
    """
    if not scenario_key or step_index < 0:
        return False
    recipe = (_recipe_for(scenario) if scenario is not None
              else recorder_save.load_recipe(scenario_key) or {})
    steps = recipe.get("steps") or []
    if step_index >= len(steps):
        return False
    step = steps[step_index]
    if not isinstance(step, dict) or step.get("kind") != "click" or not step.get("selector"):
        return False
    return bool(step.get("texts") or step.get("crop") or step.get("point")
                or step.get("point_rel"))


STEP_SHOT_WIDTH = 270
STEP_SHOT_QUALITY = 55


def _step_shot(job: Job, entry: dict) -> None:
    """Снимок экрана после шага — чтобы в отчёте было видно, что вышло.
    В повторе по кругу файл один на шаг: остаётся последний проход."""
    # Generic screenshots may connect/recover uiautomator. Guarded execution
    # uses only its explicit durable observations, including on failure.
    if job._resume_service is not None or job._resume_source:
        return
    if not job.step_shots or entry.get("status") == "failed" or entry.get("private_screen"):
        return
    # Не снимать середину свайпа, уходящую клавиатуру или предыдущую карточку.
    # Даём экрану время на переход только при сборе снимка.
    recipe = getattr(getattr(job, "_scenario", None), "execution_recipe", None)
    steps = recipe.get("steps") if isinstance(recipe, dict) else None
    i = entry["i"]
    if (isinstance(steps, list) and 0 <= i < len(steps) and isinstance(steps[i], dict)
            and entry.get("status") != "skipped"):
        step = steps[i]
        delay = 0.30 if step.get("kind") == "swipe" else 0
        if step.get("kind") == "key" and isinstance(step.get("args"), dict):
            key = step["args"].get("name")
            if key == "enter":
                delay = 0.60
            elif key == "back":
                delay = 0.35
        if delay and job._cancel.wait(delay):
            return
    name = f"step_{entry['i'] + 1:02d}.jpg"
    try:
        data = control.screenshot(job.serial, max_width=STEP_SHOT_WIDTH, quality=STEP_SHOT_QUALITY)
        (Path(config.ARTIFACTS_DIR) / job.id / name).write_bytes(data)
        entry["shot"] = name
    except Exception as e:  # noqa: BLE001 — снимок не должен ронять запуск
        job.add_line(f"снимок шага {entry['i'] + 1} не снят: {e}")


def _capture_ai_final_shot(job: Job, art_dir: Path) -> None:
    """Best-effort last frame while this AI trial still owns the device.

    A missing/secret UI hierarchy means no frame. Neither observation starts
    or recovers the UI server; the raw screencap has its own ADB timeout.
    """
    if (job.status != PASSED or not job._execution_returned or not job.step_shots
            or not job.timeline or job._resume_service is not None or job._resume_source):
        return
    last = job.timeline[-1]
    if "open" not in last:
        return
    # Keep evidence collection time out of the scenario step duration. The
    # report renderer can still run later, after the lease is released.
    last["secs"] = round(last.get("secs", 0) + time.time() - last.pop("open"), 2)
    name = f"step_{last['i'] + 1:02d}.jpg"
    path = art_dir / name
    # A loop may have left an older pass at this index. It must not be shown
    # as the final frame if the current observation fails or is private.
    last.pop("shot", None)
    try:
        path.unlink(missing_ok=True)
        if last.get("private_screen"):
            return
        from .. import resume_observation
        from ..vlm import safety
        root = ET.fromstring(resume_observation.read_hierarchy(job.serial))
        nodes = list(root.iter("node"))
        if not nodes or any(n.get("password", "").lower() == "true" for n in nodes):
            return
        # Inspect all visible labels too: a password/code screen need not have
        # its input focused. If detection or UI reading fails, skip the shot.
        visible = " ".join(str(n.get(k) or "") for n in nodes
                           for k in ("text", "content-desc", "hint", "resource-id"))
        if safety.secret_goal(visible):
            return
        resume_observation.capture_failure(job.serial, path)
        last["shot"] = name
    except Exception as e:  # noqa: BLE001 — evidence must not change run status
        job.add_line(f"финальный снимок недоступен ({type(e).__name__})")


def _retry_observer(job: Job):
    """Bind synchronous context scopes to this exact job and step visit."""
    def observe(event: str, token: object, state: dict) -> None:
        with job._state_lock:
            if event == "end":
                job._retry_scopes.pop(token, None)
                if job._retry_progress and job._retry_progress["token"] is token:
                    job._retry_progress = None
                return
            if event == "start":
                job._retry_scopes[token] = (job._retry_generation, job.step_index)
            owner = job._retry_scopes.get(token)
            if owner != (job._retry_generation, job.step_index):
                return
            if job.status != RUNNING or job._cancel.is_set():
                return
            attempt, total, phase = state.get("attempt"), state.get("max_attempts"), state.get("phase")
            if (type(attempt) is not int or type(total) is not int or not 1 <= attempt <= total
                    or phase not in ("running", "waiting")):
                return
            progress = {"token": token, "generation": owner[0], "step_index": owner[1],
                        "attempt": attempt, "max_attempts": total, "phase": phase}
            if phase == "waiting":
                deadline = state.get("wait_deadline")
                if not isinstance(deadline, (float, int)) or not math.isfinite(deadline):
                    return
                progress["wait_deadline"] = deadline
            job._retry_progress = progress
    return observe


def _retry_public(job: Job) -> dict | None:
    with job._state_lock:
        state = job._retry_progress
        if (job.status != RUNNING or job._cancel.is_set() or not state
                or state["generation"] != job._retry_generation or state["step_index"] != job.step_index):
            return None
        out = {key: state[key] for key in ("step_index", "attempt", "max_attempts", "phase")}
        if state["phase"] == "waiting":
            out["wait_remaining_seconds"] = round(max(0.0, state["wait_deadline"] - time.monotonic()), 3)
        return out


def _note_situation(job: Job, event: dict) -> None:
    """A rule verifies its own postcondition before the original step finishes."""
    job.situation_events.append(event)
    if not job.timeline:
        return
    ctx = job._situation_context
    entry = job.timeline[-1]
    uid = entry.get("uid")
    if (not uid or "open" not in entry or entry.get("private_screen")
            or event.get("scenario") != job.scenario_key or event.get("step_uid") != uid
            or getattr(ctx, "_situation_leaf", None) is not job._scenario
            or getattr(ctx, "_stack", ()) or getattr(ctx, "_situation_step_index", None) != entry["i"]):
        return
    # Another rule may run in this same step. An unverified attempt is not evidence.
    job._verified_situation_uid = uid if event.get("outcome") == "verified" else ""


def _close_situation(job: Job, entry: dict, *, completed: bool) -> None:
    uid, job._verified_situation_uid = job._verified_situation_uid, ""
    if not completed or entry.get("private_screen") or entry.get("status") not in ("ok", "retried"):
        entry.pop("situation_verified", None)
    elif uid and uid == entry.get("uid"):
        entry["situation_verified"] = True


def _open_step(job: Job, index: int, labels: list) -> None:
    """Шаг `index` начался: закрыть предыдущий как выполненный, открыть новый."""
    with job._state_lock:
        job._retry_generation += 1
        job._retry_progress = None
    now = time.time()
    if job.timeline and job.timeline[-1].get("t0") and "open" in job.timeline[-1]:
        last = job.timeline[-1]
        last["secs"] = round(last.get("secs", 0) + now - last.pop("open"), 2)
        _close_situation(job, last, completed=True)
        _step_shot(job, last)
        now = time.time()   # время снимка — не в счёт следующего шага
    job.step_index = index
    job.step_label = labels[index] if 0 <= index < len(labels) else ""
    # Повтор по кругу проходит одни и те же шаги сотни раз: запись шага одна,
    # с числом проходов и суммарным временем, — иначе журнал и отчёт росли бы
    # на каждом круге. Текущий шаг всегда последний в списке (см. _mark_step).
    for k, entry in enumerate(job.timeline):
        if entry["i"] == index:
            job.timeline.append(job.timeline.pop(k))
            entry["n"] = entry.get("n", 1) + 1
            entry["open"] = now
            return
    entry = {"i": index, "label": job.step_label, "status": "ok", "t0": now, "open": now}
    # Берём идентификатор только из версии, принятой на выполнение.
    # Загруженный заново рецепт мог измениться между запуском и сбоем.
    recipe = getattr(job._scenario, "execution_recipe", None)
    steps = recipe.get("steps") if isinstance(recipe, dict) else None
    if isinstance(steps, list) and 0 <= index < len(steps) and isinstance(steps[index], dict):
        uid = steps[index].get("uid")
        if isinstance(uid, str) and re.fullmatch(r"[A-Za-z0-9_-]{1,96}", uid):
            entry["uid"] = uid
    job.timeline.append(entry)
    job.add_line(f"▶ шаг {index + 1}/{job.step_total}: {job.step_label}")


def _note_account_check(job: Job, record: dict) -> None:
    if job.timeline:
        entry = job.timeline[-1]
        entry["private_screen"] = True
        entry.pop("situation_verified", None)
        entry.setdefault("account_checks", []).append(dict(record))


def _mark_step(job: Job, status: str) -> None:
    """Пометить текущий шаг: retried/blind/skipped/failed (сильнейший статус остаётся)."""
    if status in ("skipped", "blind") and status not in job.review_flags:
        job.review_flags.append(status)
    if not job.timeline:
        return
    rank = {"ok": 0, "retried": 1, "blind": 2, "skipped": 3, "failed": 4}
    cur = job.timeline[-1]
    if rank.get(status, 0) >= rank.get(cur["status"], 0):
        cur["status"] = status
        if status in ("blind", "skipped", "failed"):
            cur.pop("situation_verified", None)


def _note_layer(job: Job, hit) -> None:
    """Запомнить, каким слоем найдена цель текущего шага.

    В повторе по кругу шаг один на все проходы: побеждает худший слой —
    один «запасной» проход среди сотни чистых нельзя затирать чистым.
    """
    exact = hit.layer == "selector"
    if not exact and "fallback" not in job.review_flags:
        job.review_flags.append("fallback")
    if not job.timeline:
        return
    cur = job.timeline[-1]
    if cur.get("degraded") and exact:
        return
    cur["layer"] = hit.layer
    cur["degraded"] = not exact
    # Never serialize raw selector values. A declared backup is still an exact match.
    cur["detail"] = "" if exact else hit.detail
    if exact:
        rank = getattr(hit, "selector_rank", None)
        if type(rank) is int and rank > 0:
            cur["selector_rank"] = max(cur.get("selector_rank", 0), rank)
    else:
        cur.pop("selector_rank", None)


def _app_version(job: Job) -> dict | None:
    """Версия целевого приложения для шапки отчёта: пакет берётся из
    параметров запуска; устройство недоступно или пакета нет — просто None."""
    # A single explicit recorded app has bounded before/after observations.
    # Reuse those facts instead of making another ADB call or guessing params.
    environment = compatibility_environment.for_job(job)
    apps = (environment or {}).get("apps", [])
    if len(apps) == 1:
        app = apps[0]
        before, after = app.get("before") or {}, app.get("after") or {}
        version = (before.get("version_name"), before.get("version_code"))
        if (all(version) and version == (after.get("version_name"), after.get("version_code"))
                and str(version[1]).isdigit()):
            return {"package": app["package"], "name": version[0], "code": int(version[1])}
    pkg = (job.params or {}).get("package")
    if not pkg or not isinstance(pkg, str):
        return None
    try:
        from ..control import facts
        v = facts.app_version(job.serial, pkg)
    except Exception:  # noqa: BLE001 — отчёт важнее версии
        return None
    return dict(v, package=pkg) if v else None


def _finish_timeline(job: Job, art_dir: Path) -> None:
    """Закрыть последний шаг и положить отчёт `report.json` рядом с артефактами."""
    last = job.timeline[-1] if job.timeline else {}
    if "open" in last:
        last["secs"] = round(last.get("secs", 0) + time.time() - last.pop("open"), 2)
        _close_situation(job, last, completed=job.status == PASSED and job._execution_returned)
        if job.status == PASSED and not job.capture_final_shot_before_release:
            _step_shot(job, last)
    job.timeline.sort(key=lambda t: t["i"])   # после повторов — снова по порядку шагов
    try:
        report = {"job": job.id, "scenario": job.scenario_name, "origin": job.origin,
                  "scenario_key": job.scenario_key if job.origin != "recorder_draft" else "",
                  "execution_revision": getattr(job._scenario, "execution_revision", ""),
                  "execution_bundle_revision": getattr(job._scenario, "execution_bundle_revision", ""),
                  "execution_dependencies": getattr(job._scenario, "execution_dependencies", {}),
                  "operator_actions": [dict(a) for a in job.operator_actions],
                  "review_flags": list(job.review_flags),
                  "operations": [dict(op) for op in job.operations],
                  "device": job.device_name, "status": job.status,
                  "error": job.error,
                  "expected_outcome": expected_outcome.for_job(job),
                  "resume": job.to_dict()["resume"],
                  "time_by_reason": job.time_report(),
                  "error_info": explain(job.error, kind=job.failure_kind) if job.error else None,
                  "serial": job.serial, "finished_at": job.finished_at,
                  "app_version": _app_version(job),
                  "steps": [{"layer": None, "detail": "", "degraded": False,
                             **{k: v for k, v in t.items() if k != "t0"}}
                            for t in job.timeline]}
        (art_dir / "report.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=1), "utf-8")
    except OSError as e:
        job.add_line(f"отчёт не записался: {e}")
    from .. import block_verification
    block_verification.record_completed(job)
    from .. import device_run_evidence
    device_run_evidence.record_completed(job)


def step_index_from_frames(frames, scenario_path, line_map: dict) -> int:
    """Индекс шага рецепта по кадрам стека; -1, если определить нельзя.

    Берётся самый внутренний кадр из файла сценария: кадры фермы глубже него
    (внутри ctx.click_target и т. п.) не важны — упавший шаг это строка
    сценария. Модуль грузится по `sc.path`, поэтому co_filename совпадает с
    ним; сравниваем разрешённые пути. Исключение не нужно — годится и
    `traceback.extract_stack()` (остановка HOLD идёт без исключения).
    """
    if not line_map:
        return -1
    цель = Path(scenario_path).resolve()
    for f in reversed(list(frames)):
        if Path(f.filename).resolve() == цель:
            return line_map.get(f.lineno, -1)
    return -1


def step_index_from_exc(exc: BaseException, scenario_path, line_map: dict) -> int:
    return step_index_from_frames(traceback.extract_tb(exc.__traceback__),
                                  scenario_path, line_map)


def _recipe_for(sc) -> dict:
    frozen = getattr(sc, "execution_recipe", None)
    return frozen if frozen is not None else (recorder_save.load_recipe(getattr(sc, "key", "")) or {})


def verified_line_map(sc) -> dict:
    """Карта «строка .py → шаг» — только если она описывает код, который РЕАЛЬНО шёл.

    Сверяем `sc` (модуль, что исполнялся), а не свежий `scenarios.get` и не файл
    на диске в момент падения: правка руками, «выброшенный» сценарий, рецепт-сирота
    и сохранение конструктора посреди прогона иначе дали бы чужой шаг, а ремонт
    по нему испортил бы рабочий шаг. Условия: сценарий из конструктора, у рецепта
    есть `code_sha256` и он равен sha256 загруженных байт. Иначе {} (индекс -1).
    У старых рецептов ключа нет: ремонт им недоступен, пока конструктор не
    пересохранит их; снимок экрана при этом остаётся.
    """
    if sc is None or not getattr(sc, "recorded", False):
        return {}
    рецепт = _recipe_for(sc)
    ожидаемый = рецепт.get("code_sha256")
    if not ожидаемый:
        return _rebuilt_line_map(sc, рецепт)
    if ожидаемый != getattr(sc, "sha256", ""):
        return {}
    if getattr(sc, "execution_recipe", None) is None:
        return recorder_save.load_line_map(sc.key)
    try:
        return {int(k): int(v) for k, v in (рецепт.get("line_map") or {}).items()}
    except (AttributeError, TypeError, ValueError):
        return {}


def _rebuilt_line_map(sc, рецепт: dict) -> dict:
    """Карта для рецептов без code_sha256 (записаны до его появления).

    Доверие то же, что у хэша: рецепт заново прогоняется через кодоген, и карта
    отдаётся, только если получился ровно тот файл, что загружен (сравнение
    байт с sc.sha256). Правка руками или чужая версия рецепта дают {}.
    """
    try:
        m = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", Path(sc.path).read_text("utf-8")[:200])
        if not m or not рецепт.get("steps"):
            return {}
        day = date(int(m[3]), int(m[2]), int(m[1]))
        items = recorder_steps.normalize_steps(рецепт["steps"])
        meta = рецепт.get("meta") or {}
        params = рецепт.get("params") or {}
        code, line_map = recorder_codegen.render_mapped(meta, params, items, day)
        if hashlib.sha256(code.encode("utf-8")).hexdigest() != getattr(sc, "sha256", ""):
            return {}
        return line_map
    except Exception:  # noqa: BLE001 — карта нужна только для показа хода
        return {}


def _record_failure(job: Job, art_dir: Path, step_index: int = -1,
                    miss: str = "") -> None:
    """Позвать человека к упавшей задаче.

    Журнал задач сам о себе не сообщает: на двадцати устройствах падение
    теряется среди сотни строк. Отклонение — одно на причину, со счётчиком по
    устройствам и с кнопкой обучения, если слепок преграды снялся.
    """
    слепок = art_dir / "obstacle.json"
    кадр = art_dir / "99_failure.jpg"
    try:
        dv.deviations.record(
            kind=dv.FAIL,
            title=job.error or "задача упала без сообщения",
            detail=f"Сценарий «{job.scenario_name}» остановился на "
                   f"{job.device_name}. Артефакты падения — в журнале задачи.",
            device_name=job.device_name,
            job_id=job.id,
            scenario_key=job.scenario_key,
            scenario_name=job.scenario_name,
            obstacle_file="obstacle.json" if слепок.is_file() else "",
            shot="99_failure.jpg" if кадр.is_file() else "",
            step_index=step_index,
            miss=miss,
            signature=job.error,
        )
    except Exception as e:  # noqa: BLE001 — запись не должна портить итог задачи
        job.add_line(f"отклонение о падении не записалось: {e}")


def _hold(job: Job, что: str, miss: str = "", sc=None, kind: str = "",
          obstacle: str = "") -> str:
    """Остановить задачу на промахнувшемся шаге и дождаться человека.

    Зовётся из шага сценария, то есть внутри `_execute`, — поэтому устройство
    остаётся занятым само, без отдельного захвата: `registry.release` стоит в
    `finally`, до которого мы ещё не дошли. Это и есть весь смысл остановки:
    экран на телефоне ещё тот, на котором споткнулись.

    Возвращает решение человека. DROP — «веди себя как раньше», и его же
    возвращают все отказы: занятый потолок, истёкшее ожидание, отмена.
    """
    # Вопрос про шаг вслепую: отказ его задать (потолок, таймаут) — это «иду
    # как раньше», а не падение: задачу роняет только сам человек.
    # «lost» — сторож долгого цикла: не шаг, а экран; прежняя метка шага ему не указ.
    слепой = kind != "lost" and bool(job.timeline and job.timeline[-1].get("status") == "blind")
    # Никто не ответил (потолок, таймаут): сторож идёт дальше, как листал раньше.
    отказ = HOLD_GO if слепой else HOLD_SKIP if kind == "lost" else HOLD_DROP
    занято = runner.held()
    if занято >= config.HOLD_MAX:
        job.add_line(f"ждут человека уже {занято} устройств — "
                     f"не останавливаюсь, {'иду дальше вслепую' if слепой else 'иду дальше как есть' if отказ == HOLD_SKIP else 'падаю'}")
        return отказ
    # «lost» — сторож долгого цикла: не шаг промахнулся, а экран не тот.
    job.held_kind = "blind" if слепой else kind
    job.held_obstacle = obstacle

    # Статус HELD — последним: увидев его, API-поток может сразу звать decide,
    # и к этому моменту сброс уже сделан, иначе он затёр бы ответ.
    job.decision = ""
    job.target_patch = None
    job._decided.clear()
    job.held_reason = что
    job._situation_hold_miss = miss
    job.held_hint = ""
    job.held_at = time.time()
    # Строка ожидания — до флипа: decide пишет «человек решил» сразу после HELD,
    # и запись после флипа могла оказаться в журнале позже неё.
    job.add_line(f"жду решения человека: {что}")
    job.status = HELD
    # Отмена, пришедшая между check_cancel шага и сбросом события выше,
    # уже поставила _decided — а сброс его стёр: задача проспала бы отмену
    # все HOLD_TIMEOUT в статусе HELD. cancel ставит _cancel раньше
    # _decided, поэтому этой проверки после сброса достаточно.
    if job._cancel.is_set():
        job._decided.set()
    else:
        _record_hold(job, что, miss, sc, obstacle)
        if not слепой:
            try:   # подсказка в фоне; её сбой HELD не касается
                from ..vlm import advise as _vlm_advise
                _vlm_advise.start(job, что)
            except Exception as e:  # noqa: BLE001
                job.add_line(f"подсказка нейросети не запустилась: {e}")

    job._decided.wait(timeout=config.HOLD_TIMEOUT)
    # Cancellation may wake the job while a shown gesture is still in flight.
    # Keep the phone reserved until that exact ordered action/capture completes.
    teaching_idle = getattr(job, "_situation_idle", None)
    if teaching_idle is not None:
        teaching_idle.wait()
    # Чтение решения и возврат статуса — под замком decide: иначе ответ,
    # пришедший между таймаутом и флипом, получил бы ok=True от UI, а задача
    # всё равно упала бы, оставив висеть _decided и патч. После этого блока
    # статус уже не HELD, и опоздавший decide честно получит False.
    with runner._lock:
        приехали = job._decided.is_set()
        job._situation_lease = ""
        решение = job.decision or отказ
        if not приехали:
            job.add_line(f"никто не пришёл за {config.HOLD_TIMEOUT:.0f} с — "
                         f"{'иду дальше вслепую' if слепой else 'иду дальше как есть' if отказ == HOLD_SKIP else 'падаю'}")
        # Разбудить остановленную задачу могла и отмена — тогда статус ей уже
        # поставила `cancel`, и возврат в RUNNING его бы затёр.
        job.status = CANCELLING if job._cancel.is_set() else RUNNING
        job._decided.clear()
        # Патч живёт дальше только вместе с настоящим ответом человека: его
        # заберёт click_target через _take_patch. Таймаут/отмена — ответа нет.
        if not job.decision:
            job.target_patch = None
        job.held_reason = ""
        job.held_kind = ""
        job.held_obstacle = ""
        job.held_hint = ""
        job.held_at = None
    # И ответ, и молчаливый таймаут одинаково снимают HELD — оба пути ведут
    # сюда, поэтому строка «ждёт» в «Отклонениях» гасится тут же, а не только
    # при decide(): иначе задача, брошенная без ответа, продолжала бы висеть
    # в списке с текстом «упадёт через 10 мин» уже после того, как упала.
    dv.deviations.resolve_hold(job.id)
    return решение


def _take_patch(job: Job) -> dict | None:
    """Отдать исправленную цель и забыть её: один ответ — один патч."""
    патч, job.target_patch = job.target_patch, None
    return патч


def _record_hold(job: Job, что: str, miss: str = "", sc=None, obstacle: str = "") -> None:
    """Отклонение «ждёт решения».

    Подпись включает задачу намеренно: остальные виды отклонений сливаются в
    одну строку на причину, а здесь наоборот — решение нужно каждой задаче
    своё, и слить две стоящие задачи в одну строку значило бы потерять одну
    из них вместе с устройством.
    """
    art_dir = Path(config.ARTIFACTS_DIR) / job.id
    n = 1
    while (art_dir / f"hold_{n}.jpg").exists():  # задачу могут держать не раз
        n += 1
    имя = f"hold_{n}.jpg"
    try:
        control.save_screenshot(job.serial, art_dir / имя)
    except Exception as e:  # noqa: BLE001 — фото не должно ломать остановку
        job.add_line(f"фото остановки не снялось: {e}")
    shot = имя if (art_dir / имя).is_file() else ""
    # job.artifacts обычно собирается один раз, в конце прогона (см. ниже
    # по файлу) — а решение retry/skip/drop принимают, пока задача ещё
    # HELD, и без этой строки снимок остановки был бы недоступен фронту
    # ровно тогда, когда он нужнее всего.
    if shot and shot not in job.artifacts:
        job.artifacts.append(shot)
    step_index = -1
    try:
        # sc — тот самый модуль, что исполняется (его передал _execute); без него
        # целостность не проверить, и индекс остаётся -1.
        if sc is not None:
            step_index = step_index_from_frames(
                traceback.extract_stack(), sc.path, verified_line_map(sc))
    except Exception as e:  # noqa: BLE001
        job.add_line(f"индекс шага не определён: {e}")
    try:
        dv.deviations.record(
            kind=dv.HOLD,
            title=f"запуск ждёт решения: {что}",
            detail=(f"«{job.scenario_name}» на {job.device_name} сбился с пути и ждёт. "
                    f"Покажите, как быть на этом экране, — ферма запомнит и продолжит. "
                    if obstacle else
                    f"«{job.scenario_name}» остановлен на {job.device_name}, экран держится. "
                    f"Поправьте экран и повторите шаг — или пропустите его. ")
                   + f"Без ответа запуск завершится через {config.HOLD_TIMEOUT / 60:.0f} мин.",
            device_name=job.device_name,
            job_id=job.id,
            scenario_key=job.scenario_key,
            scenario_name=job.scenario_name,
            shot=shot,
            step_index=step_index,
            miss=miss,
            obstacle_file=obstacle,
            signature=f"hold|{job.id}|{job.held_at}",
            held_at=job.held_at,
        )
    except Exception as e:  # noqa: BLE001 — запись не должна ломать остановку
        job.add_line(f"отклонение об остановке не записалось: {e}")


def _collect_failure_artifacts(job: Job, art_dir: Path) -> None:
    """При падении сохраняем всё, что поможет разобраться."""
    for label, fn in (
            ("скриншот", lambda: control.save_screenshot(job.serial, art_dir / "99_failure.jpg")),
            ("UI-дерево", lambda: (art_dir / "failure_hierarchy.xml").write_text(
                control.dump_hierarchy(job.serial), "utf-8")),
            ("logcat", lambda: (art_dir / "failure_logcat.txt").write_text(
                control.logcat_tail(job.serial, 500), "utf-8")),
            # Рамки в дампе — в пикселях устройства, а скриншот уменьшен:
            # без размера экрана разбор дампа по сохранённому кадру невозможен.
            ("размер экрана", lambda: (art_dir / "failure_size.json").write_text(
                json.dumps(dict(zip(("width", "height"), control.size(job.serial)))),
                "utf-8")),
            # Слепок преграды снимается здесь, а не когда человек откроет
            # журнал: к тому моменту устройство заберёт следующая задача.
            ("слепок преграды", lambda: (art_dir / "obstacle.json").write_text(
                json.dumps(obstacle.capture(
                    control.dump_hierarchy(job.serial),
                    *control.size(job.serial),
                    package=control.current_app(job.serial)),
                    ensure_ascii=False, indent=1), "utf-8")),
    ):
        try:
            fn()
            job.add_line(f"сохранён {label} падения")
        except Exception as e:  # noqa: BLE001
            job.add_line(f"не удалось снять {label}: {e}")


_last_sweep = 0.0


def sweep_artifacts(now: float | None = None) -> int:
    """Удалить папки артефактов старше ARTIFACT_KEEP_DAYS: снимки падений
    не должны копиться на диске фермы. Не чаще раза в час; возвращает число
    удалённых папок."""
    global _last_sweep
    now = now or time.time()
    if now - _last_sweep < 3600:
        return 0
    _last_sweep = now
    limit = now - config.ARTIFACT_KEEP_DAYS * 86400
    removed = 0
    for d in Path(config.ARTIFACTS_DIR).glob("*"):
        try:
            if d.is_dir() and d.stat().st_mtime < limit and d.name not in runner.jobs:
                shutil.rmtree(d)
                removed += 1
        except OSError:
            continue
    return removed


def _mark_failed_step(job: Job, ctx, art_dir: Path | None = None, sc=None) -> None:
    """Снимок падения и точка последнего нажатия — к упавшему шагу отчёта.

    Фото одно на запуск (его и так снимает `_collect_failure_artifacts`):
    снимки каждого шага забили бы диск, а нужен тот, где сломалось.
    """
    if not job.timeline:
        return
    last = job.timeline[-1]
    last["status"] = "failed"
    last.pop("situation_verified", None)
    last["shot"] = "99_failure.jpg"
    # Слепок цели из записи («что ожидали увидеть») — рядом с кадром падения.
    action = None
    try:
        if sc is not None and getattr(sc, "recorded", False):
            steps = _recipe_for(sc).get("steps", [])
            step = steps[last["i"]] if 0 <= last["i"] < len(steps) else {}
            action = step.get("kind")
            crop = step.get("crop")
            if crop and art_dir is not None:
                if not isinstance(crop, str) or not recorder_save.ASSET_RE.fullmatch(crop):
                    raise ValueError("недопустимое имя снимка цели")
                assets = Path(sc.path).with_name(Path(sc.path).stem + "_assets")
                data = (assets / crop).read_bytes()
                (art_dir / "99_expected.png").write_bytes(data)
                last["expected"] = "99_expected.png"
    except Exception as e:  # noqa: BLE001 — отчёт важнее слепка
        job.add_line(f"слепок шага не сохранён: {e}")
    # A nested call or a situation handler may tap while a non-tap root step is open.
    tap = getattr(ctx, "last_tap", None)
    if tap and not last.get("private_screen") and action in {"tap", "double_tap", "long_tap", "click"}:
        last["tap"] = [round(min(1, max(0, tap[0])), 4), round(min(1, max(0, tap[1])), 4)]


def _step_labels(sc) -> list:
    """Подписи шагов из рецепта; пусто у написанных руками сценариев."""
    if not getattr(sc, "recorded", False):
        return []
    рецепт = _recipe_for(sc)
    return [recorder_steps.label_of(st) for st in рецепт.get("steps", [])
            if isinstance(st, dict)]


def _account_platforms(sc) -> list[str] | None:
    """Known account requirements from frozen root and static ctx.run closure.

    Dynamic/legacy requirements stay conservative. This is an initial status
    filter, not app-session proof; ctx.account also checks every actual read.
    """
    paths = getattr(getattr(sc, 'execution_scenarios', None), 'paths', None)
    if not isinstance(paths, dict):
        return None
    pending, seen, platforms = [sc.key], set(), set()
    while pending:
        key = pending.pop()
        if key in seen:
            continue
        if key not in paths:
            return None
        seen.add(key)
        try:
            raw = Path(paths[key]).read_bytes()
            tree = ast.parse(raw)
            blocks, dynamic = execution._blocks(raw)
        except (OSError, SyntaxError, ValueError):
            return None
        if dynamic:
            return None
        pending.extend(blocks - seen)
        calls = {id(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)}
        context_names = {n.args.args[0].arg for n in tree.body
                         if isinstance(n, ast.FunctionDef) and n.name == 'run' and n.args.args}
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                imported.update(a.asname or a.name.split('.')[0] for a in node.names)
                modules = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or '']
                if getattr(node, 'level', 0) or any(m.split('.')[0] in paths for m in modules):
                    return None  # Local helpers can hide account/run dependencies.
            if isinstance(node, ast.Attribute) and node.attr in ('account', 'check_account_screen') and id(node) not in calls:
                return None  # Aliased account method.
            if not isinstance(node, ast.Call):
                continue
            if isinstance(node.func, ast.Name) and node.func.id in {'getattr', 'eval', 'exec'}:
                return None
            if isinstance(node.func, ast.Attribute) and node.func.attr in ('account', 'check_account_screen'):
                arg = node.args[0] if node.args else next((k.value for k in node.keywords if k.arg == 'platform'), None)
                if not isinstance(arg, ast.Constant) or arg.value not in accounts.PLATFORMS:
                    return None
                platforms.add(arg.value)
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                receiver = node.func.value if isinstance(node.func, ast.Attribute) else node.func
                if (isinstance(receiver, ast.Name) and receiver.id in imported
                        and any(isinstance(a, ast.Name) and a.id in context_names for a in node.args)):
                    return None
    return sorted(platforms)


def clean_trial(job: Job) -> bool:
    """The same conservative evidence gate for ordinary trials and CSV packages."""
    return job.status == PASSED and not job.operator_actions and not job.review_flags and not any(
        t.get("degraded") or t.get("status") in ("skipped", "blind") for t in job.timeline)


def _package_done(job: Job) -> None:
    # Also covers pre-start failures/cancellation, before package snapshot release.
    from .. import device_run_evidence
    device_run_evidence.record_completed(job)
    if job._package_service is not None:
        try:
            job._package_service.job_done(job)
        except Exception:
            # Keep the durable nonterminal attempt: restart reports unknown and
            # no retry/start gate can infer success from this in-memory job.
            log.exception("task package terminal write failed for %s", job.id)


def _execute(job: Job) -> None:
    def close_unstarted_resume(reason: str) -> None:
        # A queued batch claim is recoverable after restart. Once this worker
        # decides the job is terminal, it must not remain eligible for delivery.
        if job._resume_attempt and job._resume_service is not None:
            job._resume_service.store.fail_claimed(job._resume_attempt, reason)

    def reject_start_block() -> bool:
        dev = registry.get(job.serial)
        reason = getattr(dev, 'start_block_reason', '')
        code = getattr(dev, 'start_block_code', '')
        if not reason and getattr(dev, 'rest', ''):
            reason, code = f"телефон отдыхает: {dev.rest}", 'device-rest-before-start'
        with job._state_lock:
            if job._cancel.is_set():
                close_unstarted_resume('cancelled-before-device-acquire')
                job.status = CANCELLED
                job.finished_at = time.time()
                return True
            if not reason:
                return False
            close_unstarted_resume(code or 'device-blocked-before-start')
            job.status = FAILED
            job.error = reason
            job.add_line(job.error)
            job.finished_at = time.time()
            return True

    if reject_start_block():
        return
    # ждём освобождения устройства (например, оно отвалилось и переподключается)
    deadline = time.monotonic() + 120
    while not registry.acquire(job.serial, job.id):
        if job._cancel.is_set():
            close_unstarted_resume('cancelled-before-device-acquire')
            job.status = CANCELLED
            job.finished_at = time.time()
            return
        if reject_start_block():
            return
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            close_unstarted_resume('device-unavailable-before-start')
            job.status = FAILED
            job.error = "устройство недоступно 2 минуты"
            job.add_line(job.error)
            job.finished_at = time.time()
            return
        # A release only shortens the retry delay. Admission, cancellation
        # and lease ownership are still checked on every attempt.
        delay = min(1.0, remaining)
        wait = getattr(registry, 'wait_for_release', None)
        if wait is None:
            time.sleep(delay)
        else:
            job._device_wake = threading.Event()
            try:
                wait(job.serial, job._device_wake, job._cancel, delay)
            finally:
                job._device_wake = None

    # Отмена могла прийти ровно в тот круг, где устройство освободилось:
    # заняли — значит надо отпустить, а не начинать отменённый сценарий.
    if job._cancel.is_set():
        close_unstarted_resume('cancelled-before-start')
        job.status = CANCELLED
        job.finished_at = time.time()
        job.add_line("отменено до старта")
        registry.release(job.serial, job.id)
        return

    # The observation may change just after acquisition; no scenario has run yet.
    try:
        blocked = reject_start_block()
    except BaseException:
        registry.release(job.serial, job.id)
        raise
    if blocked:
        registry.release(job.serial, job.id)
        return

    job.status = RUNNING
    job.started_at = time.time()
    art_dir = Path(config.ARTIFACTS_DIR) / job.id
    sc = None
    ctx = None
    guarded_resume = job._resume_service is not None or bool(job._resume_source)
    # Всё, что может бросить (mkdir, scenarios.get при OSError), — внутри try:
    # устройство уже занято, и без finally оно осталось бы занятым навсегда,
    # а задача — вечно RUNNING.
    try:
        art_dir.mkdir(parents=True, exist_ok=True)
        job.add_line(f"старт «{job.scenario_name}» на {job.device_name}")
        sc = job._scenario or scenarios.get(job.scenario_key)
        if sc is None or sc.module is None:
            raise StepFailed("сценарий пропал или не загружается")

        if guarded_resume or (_recipe_for(sc).get("meta") or {}).get("resume"):
            guarded_resume = True
            if job._resume_service is None:
                raise StepFailed("Режим продолжения требует отдельного подготовленного запуска; пакеты и старые задачи не поддерживаются.")
            labels = _step_labels(sc)
            job.step_total = len(labels)
            if job.step_shots:
                job.add_line("Снимки шагов отключены в режиме продолжения: используются независимые контрольные наблюдения без восстановления сервисов.")
            job._resume_service.execute(job, lambda i: _open_step(job, i, labels))
            job._execution_returned = True
            with job._state_lock:
                if job._cancel.is_set():
                    raise Cancelled("отменено")
                job.status = PASSED
                job.add_line("Контрольные экраны подтверждены; бизнес-результат этим не проверяется.")
            return

        ctx = DeviceContext(
            serial=job.serial,
            params=job.params,
            logger=job.add_line,
            cancel_check=job._cancel.is_set,
            artifacts_dir=art_dir,
            device_name=job.device_name,
            scenario_assets=Path(sc.path).with_name(f"{Path(sc.path).stem}_assets"),
            job_id=job.id,
            scenario_key=job.scenario_key,
            scenario_name=job.scenario_name,
            hold=lambda что, miss="", kind="", obstacle="": _hold(job, что, miss, sc, kind, obstacle),
            take_target_patch=lambda: _take_patch(job),
            account_bindings=job.account_bindings,
            account_platforms=job.account_platforms,
        )
        ctx.wait_for = expected_outcome.observe_wait(job, ctx.wait_for)
        guards_enabled = getattr(sc, "execution_guards_enabled", None)
        if type(guards_enabled) is bool:
            ctx._guards_enabled_override = guards_enabled
        ctx.operation_note = job.operations.append
        ctx._execution_scenarios = getattr(sc, "execution_scenarios", None)
        ctx._situation_leaf = sc
        ctx._situation_owner = job.scenario_key
        job._situation_context = ctx
        job.situation_events = []
        ctx.situation_note = lambda event: _note_situation(job, event)
        ctx.check_cancel()  # Validate accepted accounts before any device operation.
        compatibility_environment.capture_run_environment(job)
        ctx._compatibility_package = lambda package: compatibility_environment.capture_run_environment(job, package)
        control.clear_logcat(job.serial)
        job.time_by_reason = ctx.time_by_reason
        ctx.speed = job.speed
        module = sc.module
        line_map = verified_line_map(sc)
        labels = _step_labels(sc)
        # Без карты строк шаги не отслеживаются — «шаг 1/12» висел бы весь прогон.
        job.step_total = len(labels) if line_map else 0
        if job.stop_step is not None:
            module = stepflow.module_from_step(sc, line_map, job.start_step, job.stop_step)
            job.add_line(f"проверка шагов {job.start_step + 1}–{job.stop_step}: "
                         f"остальные пропущены")
        elif job.start_step:
            module = stepflow.module_from_step(sc, line_map, job.start_step)
            job.add_line(f"запуск с шага {job.start_step + 1}: предыдущие пропущены, "
                         f"экран должен быть в нужном состоянии")
        ctx.step_mark = lambda st: _mark_step(job, st)
        ctx.retry_note = _retry_observer(job)
        ctx.layer_note = lambda hit: _note_layer(job, hit)
        ctx.account_check_note = lambda record: _note_account_check(job, record)
        try:
            if job._package_service is not None:
                job._package_service.before_scenario(job)
            if line_map:
                def open_traced_step(index):
                    _open_step(job, index, labels)
                    ctx._flow_trace = (sc, job.timeline[-1]) if job.timeline else None
                    # last_tap is report metadata. A miss before dispatch has no coordinates.
                    ctx.last_tap = None
                    ctx._situation_enter(sc, index)
                with stepflow.StepTracer(module.run.__code__, line_map, open_traced_step):
                    module.run(ctx)
            else:
                module.run(ctx)
            job._execution_returned = True
        except Finished as e:
            # An exhausted budget is a successful stop, not a full execution.
            # A final nested call may already cover every outer timeline index.
            if isinstance(e, BudgetReached) and 'budget_exhausted' not in job.review_flags:
                job.review_flags.append('budget_exhausted')
            job.add_line(f"сценарий закончен досрочно: {e}")
        finally:
            ctx._stop_popup_watcher()
        # Финальный adb-вызов мог вернуться уже после принятой отмены.
        # Проверка и публикация успеха атомарны относительно Runner.cancel.
        with job._state_lock:
            if job._cancel.is_set():
                raise Cancelled("отменено")
            job.status = PASSED
            job.add_line(f"готово за {job.duration:.1f} с")

    except Cancelled as e:
        close_unstarted_resume('cancelled-before-resume-execution')
        job.status = CANCELLED
        job.error = str(e)
        job.add_line("отменено")
    except (Exception, SystemExit) as e:  # noqa: BLE001 — sys.exit in a script must not kill its worker
        close_unstarted_resume('failed-before-resume-execution')
        job.status = FAILED
        job.failure_kind = ("resume_guarded" if guarded_resume else
                            getattr(e, "failure_kind", "") if isinstance(e, StepFailed) else "")
        job.error = f"{type(e).__name__}: {e}"
        job.add_line("ОШИБКА " + job.error)
        _mark_step(job, "failed")
        if not isinstance(e, StepFailed):
            job.add_line(traceback.format_exc(limit=6))
        # Сначала артефакты, потом отклонение: оно ссылается на слепок
        # преграды, и до его записи ссылаться было бы не на что.
        if guarded_resume:
            job.add_line("Общие helpers артефактов отключены: подключения и восстановления UI-сервисов запрещены. Сохранены уже полученные контрольные наблюдения.")
            try:
                from ..resume_observation import capture_failure
                capture_failure(job.serial, art_dir / "99_failure.jpg")
                if job.timeline:
                    job.timeline[-1]["shot"] = "99_failure.jpg"
                job.add_line("Сохранён снимок падения: одиночный read-only screencap, без восстановления сервисов.")
            except Exception as capture_error:
                job.add_line(f"Нового снимка экрана нет: {capture_error}")
        elif not getattr(e, "private_screen", False):
            _collect_failure_artifacts(job, art_dir)
            _mark_failed_step(job, ctx, art_dir, sc)
        try:
            idx = (step_index_from_exc(e, sc.path, verified_line_map(sc))
                   if sc is not None else -1)
        except Exception as err:  # noqa: BLE001 — индекс шага не должен ломать запись
            job.add_line(f"индекс шага не определён: {err}")
            idx = -1
        _record_failure(job, art_dir, idx, getattr(e, "miss", "") or "")
    finally:
        with job._state_lock:
            job._retry_progress = None
            job._retry_scopes.clear()
        compatibility_environment.seal_run_environment(job)
        if job.capture_final_shot_before_release:
            _capture_ai_final_shot(job, art_dir)
        job.finished_at = time.time()
        registry.release(job.serial, job.id)
        _finish_timeline(job, art_dir)
        job.artifacts = sorted(str(p) for p in art_dir.glob("*") if p.is_file())


# Пробный запуск: сначала один телефон, остальные — только если он прошёл.
# План живёт на сервере, а не в окне браузера: раньше F5 во время проверки
# терял его, и остальные телефоны молча так и не запускались.
TRIAL_RUNNING = "running"   # проба идёт (или ждёт человека — видно по задаче)
TRIAL_STARTED = "started"   # проба прошла — остальные поставлены сами
TRIAL_FAILED = "failed"     # проба не прошла — остальные ждут решения
TRIAL_FORCED = "forced"     # не прошла, но человек запустил остальных
TRIAL_DROPPED = "dropped"   # человек решил остальных не запускать
TRIAL_WAITING = (TRIAL_RUNNING, TRIAL_FAILED)


@dataclass
class Trial:
    batch: str
    job_id: str
    serial: str
    device_name: str
    rest: list
    scenario_key: str
    params: dict
    repeat: int = 1
    state: str = TRIAL_RUNNING
    started: int = 0    # сколько телефонов получили задачи после пробы
    skipped: int = 0    # сколько пропущено: к моменту запуска не в сети
    error: str = ""
    review_required: bool = False
    _scenario: object | None = field(default=None, repr=False)
    _account_bindings: dict | None = field(default=None, repr=False)
    _launch_pending: bool = field(default=True, repr=False)
    _cancelled_serials: set[str] = field(default_factory=set, repr=False)

    def to_dict(self, job: Job | None) -> dict:
        return {
            "state": self.state,
            "job": self.job_id,
            "serial": self.serial,
            "device_name": self.device_name,
            "job_status": job.status if job else "",
            "review_required": self.review_required,
            "rest": len(self.rest),
            "started": self.started,
            "skipped": self.skipped,
            "error": self.error,
        }


class Runner:
    WORKER_IDLE = 300   # с простоя, после которых поток устройства закрывается

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        # Без maxlen: история обрезается в _prune и только по завершённым —
        # иначе запуск 40 × 200 вытеснял из журнала ещё не начатые задачи,
        # и воркер молча их пропускал.
        self.order: deque[str] = deque()
        self._queues: dict[str, queue.Queue] = {}
        self._workers: dict[str, threading.Thread] = {}
        self._lock = threading.RLock()
        self.trials: dict[str, Trial] = {}

    def submit(self, scenario_key: str, serials: list[str], params: dict | None = None,
               repeat: int = 1, start_step: int = 0, speed: float = 1.0,
               stop_step: int | None = None, batch: str | None = None,
               step_shots: bool = False, *, _scenario=None,
               expected_version: str | None = None, _account_bindings=None,
               capture_final_shot_before_release: bool = False) -> list[Job]:
        prepared = self._prepare_submission(
            scenario_key, serials, params, repeat, start_step, speed, stop_step,
            batch, step_shots, _scenario=_scenario, expected_version=expected_version,
            _account_bindings=_account_bindings,
            capture_final_shot_before_release=capture_final_shot_before_release)
        self.submit_rows(prepared, lambda: None)
        return prepared

    def _prepare_submission(self, scenario_key: str, serials: list[str], params: dict | None = None,
                            repeat: int = 1, start_step: int = 0, speed: float = 1.0,
                            stop_step: int | None = None, batch: str | None = None,
                            step_shots: bool = False, *, _scenario=None,
                            expected_version: str | None = None, _account_bindings=None,
                            capture_final_shot_before_release: bool = False) -> list[Job]:
        """Prepare the entire request before publishing its first job."""
        repeat = normalize_repeat(repeat)
        serials = list(dict.fromkeys(serials))
        sc = _scenario or scenarios.get(scenario_key)
        if sc is None:
            raise ValueError(f"сценарий «{scenario_key}» не найден")
        if sc.error:
            raise ValueError(f"сценарий «{scenario_key}» не загружается: {sc.error.splitlines()[-1]}")
        resolved = scenarios.resolve_params(sc, params)
        start_step = int(start_step or 0)
        speed = float(speed or 1.0)
        if start_step < 0:
            raise ValueError("start_step не может быть отрицательным")
        if not 0.1 <= speed <= 1.0:
            raise ValueError("speed: от 0.1 до 1 (меньше — медленнее)")
        if stop_step is not None:
            stop_step = int(stop_step)
            if stop_step <= start_step:
                raise ValueError("stop_step должен быть больше start_step")
        if start_step or stop_step is not None:
            # Ошибку недоступности отдаём сразу в ответ на запуск, а не на
            # каждом устройстве по очереди.
            stepflow.module_from_step(sc, verified_line_map(sc), start_step, stop_step)

        batch = batch or uuid.uuid4().hex[:10]
        # Все устройства — до первой задачи: иначе неизвестный третий телефон
        # давал 400, а первые два уже работали, и повтор запуска их удваивал.
        devices = []
        for serial in serials:
            dev = registry.get(serial)
            if dev is None:
                raise ValueError(f"устройство {serial} не подключено")
            devices.append((serial, dev))
        sc = execution.freeze(sc)
        if expected_version is not None and versions.version_of(_recipe_for(sc).get("steps", [])) != expected_version:
            raise ValueError("сценарий изменён: повторите проверку версии")
        resume_mode = bool((_recipe_for(sc).get("meta") or {}).get("resume"))
        if resume_mode and repeat != 1:
            raise ValueError("Продолжение экрана пока доступно только для одного повтора на телефон.")
        bindings = (accounts.snapshot_bindings(serials) if _account_bindings is None
                    else _account_bindings)
        account_platforms = _account_platforms(sc)
        if any(serial not in bindings for serial in serials):
            raise ValueError('нет принятого снимка привязки аккаунтов: создайте новый запуск')
        created: list[Job] = []
        for serial, dev in devices:
            for _ in range(repeat):
                job = Job(
                    id=uuid.uuid4().hex[:12],
                    scenario_key=sc.key,
                    scenario_name=sc.name,
                    serial=serial,
                    device_name=dev.name,
                    params=dict(resolved),
                    start_step=start_step,
                    stop_step=stop_step,
                    batch=batch,
                    speed=speed,
                    step_shots=bool(step_shots),
                    capture_final_shot_before_release=bool(capture_final_shot_before_release),
                    _scenario=sc,
                    account_bindings=copy.deepcopy(bindings[serial]),
                    account_platforms=account_platforms,
                )
                from ..resume import service as resume_service
                resume_service.prepare(job)
                created.append(job)
                log.info("задача %s: %s → %s", job.id, sc.name, dev.name)
        return created

    def _check_admission(self, requested: Counter) -> None:
        """Caller holds _lock through claim/publication; no reserved state to leak."""
        # Reject the entire batch before any queue or durable claim is created.
        # The worker and lease still enforce changes after admission.
        for serial in requested:
            if reason := getattr(registry.get(serial), "lab_block_reason", ""):
                raise ValueError(f"{serial}: {reason}")
        used = Counter(job.serial for job in self.jobs.values() if job.status in ACTIVE)
        for trial in self.trials.values():
            if not trial._launch_pending or trial.state == TRIAL_DROPPED:
                continue
            used[trial.serial] += max(0, trial.repeat - 1)
            for serial in trial.rest:
                if serial not in trial._cancelled_serials:
                    used[serial] += trial.repeat
        if (sum(used.values()) + sum(requested.values()) > config.QUEUE_ACTIVE_TOTAL
                or any(used[serial] + count > config.QUEUE_ACTIVE_PER_DEVICE
                       for serial, count in requested.items())):
            raise QueueCapacityError()

    def _compact_queues(self) -> None:
        """Cancelled IDs must not accumulate while a running job holds its lane."""
        for q in self._queues.values():
            if not isinstance(q, queue.Queue):
                continue
            with q.mutex:
                kept = [jid for jid in q.queue
                        if (job := self.jobs.get(jid)) is not None and job.status == QUEUED]
                removed = len(q.queue) - len(kept)
                if removed:
                    q.queue.clear()
                    q.queue.extend(kept)
                    q.unfinished_tasks -= removed
                    if not q.unfinished_tasks:
                        q.all_tasks_done.notify_all()
                    q.not_full.notify_all()

    def submit_rows(self, prepared: list[Job], before_enqueue) -> None:
        """Register a fully validated, durably claimed package without serial dedupe.

        No validation or submit() loop is permitted after the first enqueue.
        The package service holds this same lock across durable claim/register.
        """
        with self._lock:
            ids = {job.id for job in prepared}
            if len(ids) != len(prepared) or ids.intersection(self.jobs):
                raise ValueError('Задачи этой передачи уже зарегистрированы.')
            self._check_admission(Counter(job.serial for job in prepared))
            self._compact_queues()
            queues = {job.serial: self._queue_for(job.serial) for job in prepared}
            before_enqueue()  # All worker creation succeeded; durable claim precedes jobs.
            try:
                for job in prepared:
                    self.jobs[job.id] = job
                    self.order.append(job.id)
                for job in prepared:
                    queues[job.serial].put(job.id)
                self._prune()
            except Exception:
                # Workers need this same lock before reading a queued ID. A
                # transport failure cannot leave a partially executable batch.
                # Durable claim failure remains uncertain, never a 429 refusal.
                for jid in ids:
                    self.jobs.pop(jid, None)
                self.order = deque(jid for jid in self.order if jid not in ids)
                raise

    @staticmethod
    def _parked_owner(job: Job):
        return (job.id, job.serial, job.task_package_id, job.task_row_id,
                job.task_attempt, job.batch,
                getattr(job._scenario, 'execution_bundle_revision', job._package_bundle_revision))

    def restore_parked(self, prepared: list[Job]) -> None:
        """Restore accepted reservations only; never import code or create workers."""
        with self._lock:
            if len({job.id for job in prepared}) != len(prepared):
                raise ValueError('Повторяющиеся задания в сохранённой очереди.')
            for job in prepared:
                old = self.jobs.get(job.id)
                if (job.status != PARKED or not job.task_package_id or not job.task_row_id
                        or old is not None and (old.status != PARKED or self._parked_owner(old) != self._parked_owner(job))):
                    raise ValueError('Не удалось подтвердить сохранённое задание на паузе.')
            # Restoring accepted work may exceed new caps; admission counts all of it.
            for job in prepared:
                if job.id not in self.jobs:
                    self.jobs[job.id] = job
                    self.order.append(job.id)

    def continue_parked(self, prepared: list[Job], before_enqueue, on_delivery_error) -> bool:
        """Publish the same reserved IDs after an atomic durable Continue claim.

        The service handles receipt replay before entering here. A False claim
        also means no publication. Workers cannot observe partial publication.
        """
        with self._lock:
            if not prepared or len({job.id for job in prepared}) != len(prepared):
                raise ValueError('Нет однозначного остатка для продолжения.')
            for job in prepared:
                old = self.jobs.get(job.id)
                if (old is None or old.status != PARKED or old._cancel.is_set()
                        or self._parked_owner(old) != self._parked_owner(job)):
                    raise ValueError('Остаток изменён или отменён. Обновите результаты.')
            queues = {job.serial: self._queue_for(job.serial) for job in prepared}
            if before_enqueue() is False:
                return False
            original = {job.id: self.jobs[job.id] for job in prepared}
            try:
                for job in prepared:
                    job.status = QUEUED
                    self.jobs[job.id] = job
                for job in prepared:
                    queues[job.serial].put(job.id)
            except BaseException:
                for job in original.values():
                    job.status = PARKED
                    self.jobs[job.id] = job
                on_delivery_error()
                raise
            return True

    def submit_resume_rows(self, prepared: list[Job], on_delivery_error, *, _recovering=False) -> None:
        """All-or-terminal handoff for already claimed resume attempts."""
        with self._lock:
            # Existing IDs are already delivered, even if they have since ended.
            # Startup only passes durable never-started claims, never unknown work.
            prepared = [job for job in prepared if job.id not in self.jobs]
            if not prepared:
                return
            registered = set()
            try:
                if not _recovering:
                    self._check_admission(Counter(job.serial for job in prepared))
                self._compact_queues()
                queues = {job.serial: self._queue_for(job.serial) for job in prepared}
                for job in prepared:
                    self.jobs[job.id] = job
                    self.order.append(job.id)
                    registered.add(job.id)
                self._prune()
                for job in prepared:
                    queues[job.serial].put(job.id)
            except Exception:
                try:
                    on_delivery_error()
                finally:
                    for jid in registered:
                        self.jobs.pop(jid, None)
                    self.order = deque(jid for jid in self.order if jid not in registered)
                raise

    # ---------------------------------------------------------------- проба
    def submit_trial(self, scenario_key: str, serials: list[str], params: dict | None = None,
                     repeat: int = 1, trial_serial: str | None = None,
                     batch: str | None = None, *, _scenario=None) -> tuple[list[Job], Trial]:
        """Пробный запуск: одна задача на `trial_serial`, остальные — после неё.

        Все телефоны проверяются сразу (как в submit): неизвестный телефон
        должен дать ошибку в ответ на нажатие, а не через минуту пробы.
        """
        repeat = normalize_repeat(repeat)
        serials = list(dict.fromkeys(serials))
        if len(serials) < 2:
            raise ValueError("для проверки на одном нужно хотя бы два телефона")
        if repeat != 1:
            candidate = _scenario or scenarios.get(scenario_key)
            if candidate is not None and (_recipe_for(candidate).get('meta') or {}).get('resume'):
                raise ValueError("Продолжение экрана пока доступно только для одного повтора на телефон.")
        first = trial_serial if trial_serial in serials else serials[0]
        for serial in serials:
            if registry.get(serial) is None:
                raise ValueError(f"устройство {serial} не подключено")
        with self._lock:
            self._check_admission(Counter({serial: repeat for serial in serials}))
            bindings = accounts.snapshot_bindings(serials)
            jobs = self.submit(scenario_key, [first], params, 1, batch=batch,
                               _account_bindings=bindings, _scenario=_scenario)
            job = jobs[0]
            trial = Trial(batch=job.batch, job_id=job.id, serial=first, device_name=job.device_name,
                          rest=[s for s in serials if s != first], scenario_key=scenario_key,
                          params=copy.deepcopy(job.params), repeat=repeat, _scenario=job._scenario,
                          _account_bindings=bindings)
            self.trials[job.batch] = trial
            # Задача могла кончиться раньше, чем план лёг в словарь.
            done = job.status in DONE
        if done:
            self._trial_settle(job)
        return jobs, trial

    def trial(self, batch: str) -> Trial | None:
        return self.trials.get(batch)

    def _trial_settle(self, job: Job) -> None:
        """Проба закончилась: прошла — запустить остальных, нет — ждать решения."""
        with self._lock:
            trial = self.trials.get(job.batch)
            if trial is None or trial.job_id != job.id or trial.state != TRIAL_RUNNING:
                return
            if job.status != PASSED:
                trial.state = TRIAL_FAILED
                log.info("проба %s не прошла (%s): остальные %d ждут", trial.batch,
                         job.status, len(trial.rest))
                return
            assisted = bool(job.operator_actions)
            if not clean_trial(job):
                trial.state = TRIAL_FAILED
                trial.review_required = True
                trial.error = ("Потребовалась помощь оператора. Проверьте сценарий заново без вмешательств."
                               if assisted else "Есть пропуски или запасные способы поиска. Проверьте результат перед запуском остальных.")
                return
            trial.state = TRIAL_STARTED
        self._trial_launch(trial)

    def _trial_launch(self, trial: Trial) -> None:
        """Остальные — в тот же batch: в «Запусках» это один запуск.
        Пробному телефону досылаются недостающие повторы."""
        # Остановка либо аннулирует план до постановки, либо увидит ВСЕ
        # поставленные задачи. Между проверкой и submit замок не отпускаем.
        with self._lock:
            if (self.trials.get(trial.batch) is not trial or not trial._launch_pending
                    or trial.state == TRIAL_DROPPED):
                return
            trial._launch_pending = False
            online = [s for s in trial.rest if s not in trial._cancelled_serials
                      and (d := registry.get(s)) is not None and d.online]
            trial.skipped = len(trial.rest) - len(online)
            try:
                prepared = []
                if online:
                    prepared.extend(self._prepare_submission(
                        trial.scenario_key, online, trial.params, trial.repeat,
                        batch=trial.batch, _scenario=trial._scenario,
                        _account_bindings=trial._account_bindings))
                if trial.repeat > 1:
                    prepared.extend(self._prepare_submission(
                        trial.scenario_key, [trial.serial], trial.params,
                        trial.repeat - 1, batch=trial.batch, _scenario=trial._scenario,
                        _account_bindings=trial._account_bindings))
                self.submit_rows(prepared, lambda: None)
                trial.started = len(online)
            except (ValueError, TypeError) as e:
                # Часть задач могла встать; повторная постановка их удвоит.
                trial.error = str(e)
                log.warning("проба %s: остальные не запущены: %s", trial.batch, e)

    def trial_release(self, batch: str) -> Trial | None:
        """«Всё равно запустить на остальных» — после непрошедшей пробы."""
        with self._lock:
            trial = self.trials.get(batch)
            if trial is None or trial.state != TRIAL_FAILED:
                return None
            trial.state = TRIAL_FORCED
        self._trial_launch(trial)
        return trial

    def trial_drop(self, batch: str) -> Trial | None:
        """Остальных не запускать. Сама проба, если идёт, доигрывает."""
        with self._lock:
            trial = self.trials.get(batch)
            if trial is None or trial.state not in TRIAL_WAITING:
                return None
            trial.state = TRIAL_DROPPED
            return trial

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None:
                return False
            with job._state_lock:
                # Unknown has no live worker to acknowledge cancellation.
                # Preserve the uncertain outcome instead of reserving forever.
                if job.status in DONE or job.status == 'unknown' or job._cancel.is_set():
                    return False
                if job.status in (QUEUED, PARKED) and job._package_service is not None:
                    cancel_unstarted = getattr(job._package_service, 'cancel_unstarted', None)
                    if cancel_unstarted is not None:
                        # The accepted reservation stays live if persistence fails.
                        cancel_unstarted(job)
                if job._resume_attempt and job._resume_service is not None:
                    # Durable before acknowledging cancellation. If a worker
                    # already began, the one-shot running state is untouched.
                    job._resume_service.store.fail_claimed(job._resume_attempt, 'operator-cancelled')
                job._cancel.set()
                wake = job._device_wake
                if wake is not None:
                    wake.set()
                # Будим и остановленную на решении человека задачу.
                job._decided.set()
                queued = job.status in (QUEUED, PARKED)
                if queued:
                    job.status = CANCELLED
                    job.finished_at = time.time()
                    job.add_line("отменено до старта")
                else:
                    job.status = CANCELLING
                    job.held_reason = ""
                    job.held_at = None
                    job.add_line("отмена принята — прерываю на ближайшем шаге")
            if queued:
                _package_done(job)
                self._trial_settle(job)
            return True

    def decide(self, job_id: str, decision: str,
               target: dict | None = None, *, expected_held_at=...) -> bool:
        """Ответ человека остановленной задаче. False — задача не ждёт ответа.

        `target` — исправленная цель click_target, только вместе с «повторить».
        Проверяется до любого касания задачи: плохой запрос её не будит.
        """
        if decision not in HOLD_DECISIONS:
            raise ValueError(f"неизвестное решение «{decision}»")
        патч = normalize_target(target)
        if патч and decision != HOLD_RETRY:
            raise ValueError("цель можно прислать только с решением «повторить»")
        job = self.jobs.get(job_id)
        if job is None:
            return False
        with self._lock:  # двойной клик: второй ответ не должен затирать первый
            if getattr(job, "_situation_lease", ""):
                return False  # Only the owning teaching receipt can resume this episode.
            if job.status != HELD or job._decided.is_set():
                return False
            # A delayed answer belongs to the waiting episode the UI displayed.
            # Internal callers may omit the check; the HTTP API always supplies it.
            if expected_held_at is not ... and (isinstance(expected_held_at, bool)
                                                or expected_held_at != job.held_at):
                return False
            if decision == HOLD_GO and job.held_kind != "blind":
                raise ValueError("«продолжить как есть» — только для шага вслепую")
            job.decision = decision
            job.target_patch = патч or None
            job.operator_actions.append({"step_index": job.step_index, "decision": decision,
                                         "target_changed": bool(патч), "at": time.time()})
            job.add_line(f"человек решил: {HOLD_WORDS[decision]}")
            job._decided.set()
        return True

    def teaching_continue(self, job_id, expected_held_at, *, handled_branch=False, teaching_token=None):
        with self._lock:
            job = self.jobs.get(job_id)
            if (job is None or not teaching_token or getattr(job, "_situation_lease", "") != teaching_token
                    or job.status != HELD or job.held_at != expected_held_at or job._decided.is_set()
                    or job._cancel.is_set() or not job._situation_idle.is_set()):
                return False
            if handled_branch and job.held_kind != "branch_unknown":
                return False
            decision = HOLD_HANDLED if handled_branch else HOLD_RETRY
            job._situation_lease = ""
            job.decision = decision
            job.operator_actions.append({"step_index": job.step_index, "decision": decision,
                                         "target_changed": False, "at": time.time()})
            job.add_line("показанное решение проверено — продолжаю без повторного показа")
            job._decided.set()
            return True

    def held(self) -> int:
        """Сколько устройств сейчас держат экран в ожидании человека."""
        return sum(1 for job in list(self.jobs.values()) if job.status == HELD)

    def stop_for_power(self, serial: str, reason: str) -> int:
        """Аварийно снять активные запуски телефона; причину видно в журнале запуска."""
        n = 0
        for job in list(self.jobs.values()):
            if job.serial == serial and job.status in ACTIVE:
                job.error = f"остановлено: {reason}"
                job.add_line(job.error)
                if self.cancel(job.id):
                    n += 1
        return n

    def cancel_all(self, serial: str | None = None) -> int:
        with self._lock:
            for trial in self.trials.values():
                if not trial._launch_pending:
                    continue
                if serial is None or serial == trial.serial:
                    trial.state = TRIAL_DROPPED
                elif serial in trial.rest:
                    trial._cancelled_serials.add(serial)
            n = 0
            for job in list(self.jobs.values()):
                if job.status in ACTIVE and (serial is None or job.serial == serial):
                    if self.cancel(job.id):
                        n += 1
            return n

    def delete(self, job_id: str) -> bool:
        """Убрать завершённую задачу из журнала. Работающую сначала отменяют."""
        with self._lock:
            job = self.jobs.get(job_id)
            if job is None or job.status in ACTIVE:
                return False
            self.jobs.pop(job_id, None)
            try:
                self.order.remove(job_id)
            except ValueError:
                pass
            return True

    def clear_finished(self, serial: str | None = None) -> int:
        """Очистить журнал от всех завершённых задач."""
        with self._lock:
            n = 0
            for jid, job in list(self.jobs.items()):
                if job.status in ACTIVE:
                    continue
                if serial and job.serial != serial:
                    continue
                self.jobs.pop(jid, None)
                try:
                    self.order.remove(jid)
                except ValueError:
                    pass
                n += 1
            self._prune_trials()
            return n

    def list_jobs(self, limit: int = 60, serial: str | None = None,
                  batch: str | None = None, *, include_held: bool = False) -> list[dict]:
        with self._lock:
            ids = list(self.order)[::-1]
        out = []
        for jid in ids:
            job = self.jobs.get(jid)
            if job is None or (serial and job.serial != serial) or (batch and job.batch != batch):
                continue
            # Keep older stops accessible even after a burst of newer jobs.
            if include_held and len(out) >= max(1, limit) and job.status != HELD:
                continue
            out.append(self.job_dict(job))
            if len(out) >= limit and not include_held:
                break
        return out

    def scenario_stats(self, key: str, limit: int = 50) -> dict:
        """Итог последних прогонов сценария: сколько прошло, сколько упало.

        Считает только завершённые попытки (passed/failed) — очередь и
        текущий прогон исходу ещё не подведены, добавлять их в знаменатель
        нечестно.
        """
        with self._lock:
            ids = list(self.order)[::-1]
        passed = failed = 0
        seen = 0
        for jid in ids:
            job = self.jobs.get(jid)
            if job is None or job.scenario_key != key or job.status not in (PASSED, FAILED):
                continue
            if job.status == PASSED:
                passed += 1
            else:
                failed += 1
            seen += 1
            if seen >= limit:
                break
        return {"passed": passed, "failed": failed}

    def get(self, job_id: str) -> Job | None:
        return self.jobs.get(job_id)

    def job_dict(self, job: Job, with_log: bool = False) -> dict:
        """Словарь задачи и, если её запуск начинался с пробы, — ход пробы."""
        d = job.to_dict(with_log=with_log)
        trial = self.trials.get(job.batch) if job.batch else None
        if trial is not None:
            d["trial"] = trial.to_dict(self.jobs.get(trial.job_id))
        return d

    def status_snapshot(self) -> tuple[dict, list[tuple[str, float | None]]]:
        # Counts and episode identities must refer to the same observations.
        counts = {QUEUED: 0, RUNNING: 0, HELD: 0, CANCELLING: 0,
                  PASSED: 0, FAILED: 0, CANCELLED: 0}
        episodes = []
        with self._lock:
            for job in self.jobs.values():
                state = job.status
                counts[state] = counts.get(state, 0) + 1
                if state == HELD:
                    episodes.append((job.id, job.held_at))
        return counts, episodes

    def stats(self) -> dict:
        return self.status_snapshot()[0]

    def _prune(self) -> None:
        """Держать в журнале не больше JOB_HISTORY задач, выбрасывая старейшие
        завершённые. Живые (очередь, работа, HELD) не трогаем никогда."""
        sweep_artifacts()
        лишних = len(self.order) - config.JOB_HISTORY
        if лишних <= 0:
            return
        pending_roots = {trial.job_id for trial in self.trials.values()
                         if trial._launch_pending and trial.state != TRIAL_DROPPED}
        keep: deque[str] = deque()
        for jid in self.order:
            job = self.jobs.get(jid)
            if лишних > 0 and jid not in pending_roots and (job is None or job.status not in ACTIVE):
                self.jobs.pop(jid, None)
                лишних -= 1
                continue
            keep.append(jid)
        self.order = keep
        self._prune_trials()

    def _prune_trials(self) -> None:
        """План пробы нужен, пока в журнале есть задачи его запуска."""
        живые = {job.batch for job in self.jobs.values()}
        for batch in [b for b in self.trials if b not in живые]:
            self.trials.pop(batch, None)

    # ------------------------------------------------------------------ воркеры
    def _queue_for(self, serial: str) -> queue.Queue:
        with self._lock:
            q = self._queues.get(serial)
            if q is None:
                q = queue.Queue()
                self._queues[serial] = q
            t = self._workers.get(serial)
            if t is None or not t.is_alive():
                t = threading.Thread(target=self._worker, args=(serial, q), name=f"worker-{serial}", daemon=True)
                self._workers[serial] = t
                t.start()
            return q

    def _worker(self, serial: str, q: queue.Queue) -> None:
        while True:
            try:
                job_id = q.get(timeout=self.WORKER_IDLE)
            except queue.Empty:
                # Простаивал — поток закрывается. Решение под замком submit:
                # иначе задача, положенная в момент выхода, ждала бы вечно.
                with self._lock:
                    if q.empty():
                        if self._workers.get(serial) is threading.current_thread():
                            self._workers.pop(serial, None)
                        return
                continue
            # A resume batch can be rolled back while queue insertion fails.
            # Its worker must not leave the delivery lock before that decision.
            with self._lock:
                job = self.jobs.get(job_id)
                if job is None or job.status != QUEUED:
                    continue
            notify_terminal = True
            try:
                if job._package_service is not None:
                    with self._lock:
                        if job.status != QUEUED:
                            notify_terminal = False
                            continue
                        decision = job._package_service.before_job(job)
                        if decision in ('parked', 'closed'):
                            if decision == 'parked':
                                job.status = PARKED
                            notify_terminal = False
                            continue
                        job.status = RUNNING
                _execute(job)
            except Exception:
                if job._package_service is None:
                    raise
                job.status = FAILED
                job.error = "Не удалось завершить учёт строки; проверьте сохранённый исход пакета."
                job.finished_at = time.time()
                log.exception("task package execution barrier failed for %s", job.id)
            finally:
                if notify_terminal:
                    _package_done(job)
            self._trial_settle(job)


runner = Runner()
