"""Журнал задач и артефакты.

Порядок объявления маршрутов значим: `/cancel_all` и `/clear` должны стоять
до `/{job_id}`-шаблонов того же метода, иначе попадут в них как идентификатор.
"""
from __future__ import annotations

import heapq
import json
import os
import re
import stat
from pathlib import Path
from typing import Optional

from fastapi import APIRouter, Body, HTTPException, Request
from fastapi.responses import FileResponse, Response

from .. import config
from ..devices.runner import runner

router = APIRouter(prefix="/api/jobs")


@router.get("")
def list_jobs(limit: int = 60, serial: Optional[str] = None, batch: Optional[str] = None,
              include_held: bool = False):
    return runner.list_jobs(limit=limit, serial=serial, batch=batch, include_held=include_held)


@router.post("/cancel_all")
def cancel_all(serial: Optional[str] = None, everything: bool = False):
    """everything=1 — аварийная остановка всей фермы: кроме запусков ещё
    выключаются смены и выбрасывается очередь массовых действий."""
    out = {"ok": True, "cancelled": runner.cancel_all(serial)}
    if everything and serial is None:
        from ..schedule import scheduler
        from .bulk import drain_queues
        try:
            out["shifts_paused"] = scheduler.pause_all()
        finally:
            # A disk failure must not prevent the rest of an emergency stop.
            out["actions_dropped"] = drain_queues()
    return out


@router.post("/clear")
def clear_finished(serial: Optional[str] = None):
    """Убрать завершённые задачи из журнала. Артефакты на диске остаются."""
    return {"ok": True, "removed": runner.clear_finished(serial)}


_CSV_STATUS = {
    "queued": "в очереди", "running": "идёт", "held": "ждёт решения",
    "cancelling": "отменяется", "passed": "прошёл", "failed": "упал",
    "cancelled": "отменён",
}


def jobs_csv(jobs: list[dict]) -> str:
    """CSV журнала запусков для Excel.

    Разделитель «;» и десятичная запятая — так русский Excel сам разложит
    колонки и поймёт длительность как число. BOM в начале — иначе Excel
    читает файл как cp1251 и кириллица превращается в кракозябры.
    """
    import csv
    import io
    import time as _time

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(["время начала", "сценарий", "телефон", "статус", "длительность (с)", "ошибка"])
    for j in jobs:
        ts = j.get("started_at") or j.get("created_at")
        started = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(ts)) if ts else ""
        dur = f"{j.get('duration') or 0:.1f}".replace(".", ",") if j.get("started_at") else ""
        err = " ".join(str(j.get("error") or "").split())
        w.writerow([started, j.get("scenario_name") or j.get("scenario_key") or "",
                    j.get("device_name") or j.get("serial") or "",
                    _CSV_STATUS.get(j.get("status"), j.get("status") or ""), dur, err])
    return "\ufeff" + buf.getvalue()


_STEP_STATUS = {"ok": "ок", "retried": "с повтором", "blind": "вслепую",
                "skipped": "пропущен", "failed": "упал"}


def steps_csv(jobs: list[dict], base_url: str = "") -> str:
    """CSV «запуск × шаг»: по строке на каждый шаг, чтобы в Excel было видно,
    на каком шаге что случилось. У упавшего шага — ссылка на снимок экрана
    (сами фото лежат на ферме и чистятся через ARTIFACT_KEEP_DAYS)."""
    import csv
    import io
    import time as _time

    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";", lineterminator="\r\n")
    w.writerow(["время начала", "сценарий", "телефон", "статус запуска", "шаг №", "шаг",
                "статус шага", "секунд", "проходов", "ошибка", "снимок"])
    for j in jobs:
        ts = j.get("started_at") or j.get("created_at")
        started = _time.strftime("%Y-%m-%d %H:%M:%S", _time.localtime(ts)) if ts else ""
        head = [started, j.get("scenario_name") or j.get("scenario_key") or "",
                j.get("device_name") or j.get("serial") or "",
                _CSV_STATUS.get(j.get("status"), j.get("status") or "")]
        try:
            steps = json.loads((Path(config.ARTIFACTS_DIR) / str(j["id"]) / "report.json")
                               .read_text("utf-8")).get("steps", [])
        except (OSError, ValueError, KeyError):
            steps = []
        if not steps:
            w.writerow(head + ["", "", "", "", "", " ".join(str(j.get("error") or "").split()), ""])
            continue
        for st in steps:
            shot = ""
            if st.get("shot"):
                url = f"{base_url}/api/jobs/{j['id']}/artifacts/{st['shot']}"
                shot = f'=HYPERLINK("{url}";"снимок")'
            err = " ".join(str(j.get("error") or "").split()) if st.get("status") == "failed" else ""
            w.writerow(head + [st.get("i", 0) + 1, st.get("label", ""),
                               _STEP_STATUS.get(st.get("status"), st.get("status", "")),
                               f"{st.get('secs') or 0:.1f}".replace(".", ","),
                               st.get("n", 1), err, shot])
    return "\ufeff" + buf.getvalue()


@router.get("/steps.csv")
def export_steps_csv(request: Request):
    import datetime
    name = f"farm-steps-{datetime.date.today():%Y-%m-%d}.csv"
    base = str(request.base_url).rstrip("/")
    return Response(steps_csv(runner.list_jobs(limit=10 ** 9), base).encode("utf-8"),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


# Объявлен до /{job_id}: иначе «export.csv» уйдёт в get_job как id задачи.
@router.get("/export.csv")
def export_csv():
    import datetime
    name = f"farm-jobs-{datetime.date.today():%Y-%m-%d}.csv"
    return Response(jobs_csv(runner.list_jobs(limit=10 ** 9)).encode("utf-8"),
                    media_type="text/csv; charset=utf-8",
                    headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/metrics/steps")
def step_metrics(ids: str):
    """Read only the recorded results for one page of selected, finished runs."""
    wanted = list(dict.fromkeys(ids.split(",")))
    if len(wanted) > 100 or any(not item or len(item) > 128 for item in wanted):
        raise HTTPException(422, "Передайте от 1 до 100 идентификаторов запусков")
    fields = ("i", "uid", "label", "status", "secs", "degraded")
    records = []
    for job_id in wanted:
        job = runner.get(job_id)
        if job is None or job.status not in ("passed", "failed"):
            continue
        steps = [{key: entry[key] for key in fields if key in entry}
                 for entry in list(job.timeline) if "open" not in entry]
        records.append({"id": job_id, "timeline": steps})
    return {"jobs": records}


_REPORT_LIMIT = 64
_REPORT_BYTES = 256 * 1024


def _report_candidates(root: Path):
    with os.scandir(root) as entries:
        for entry in entries:
            if not JOB_ID_RE.fullmatch(entry.name):
                continue
            try:
                if not entry.is_dir(follow_symlinks=False):
                    continue
                directory = root / entry.name
                info = (directory / "report.json").lstat()
                if (stat.S_ISREG(info.st_mode) and info.st_nlink == 1
                        and 0 < info.st_size <= _REPORT_BYTES):
                    yield info.st_mtime_ns, directory
            except OSError:
                continue


@router.get("/reports")
def saved_reports():
    """Краткий индекс с диска. Не возвращаем шаги, ошибки, серийники и снимки."""
    from ..failure_replay import _json
    root = Path(config.ARTIFACTS_DIR)
    if root.is_symlink() or not root.is_dir():
        return []
    try:
        candidates = heapq.nlargest(_REPORT_LIMIT, _report_candidates(root.resolve()))
    except OSError:
        raise HTTPException(503, "Не удалось прочитать папку отчётов") from None
    reports = []
    for _, directory in candidates:
        try:
            report = _json(directory, "report.json", limit=_REPORT_BYTES)
            scenario = report.get("scenario")
            finished = report.get("finished_at")
            status = report.get("status")
            steps = report.get("steps")
            if (report.get("job") != directory.name
                    or not isinstance(scenario, str) or not scenario.strip()
                    or type(finished) not in (int, float) or not 0 < finished < 4102444800
                    or status not in ("passed", "failed", "cancelled")
                    or not isinstance(steps, list) or not all(isinstance(s, dict) for s in steps)):
                continue
            scenario = scenario.strip()[:200]
            scenario.encode("utf-8")  # Surrogates in corrupted JSON break response serialization.
            summary = {"id": directory.name, "scenario": scenario, "status": status,
                       "finished_at": finished, "step_count": len(steps)}
            key = report.get("scenario_key")
            if isinstance(key, str) and 0 < len(key) <= 240 and report.get("origin") != "recorder_draft":
                key.encode("utf-8")
                summary["scenario_key"] = key
            if status == "failed":
                failed = next((step.get("i") for step in steps if step.get("status") == "failed"), None)
                if type(failed) is int and 0 <= failed < 1_000_000:
                    summary["failed_index"] = failed
            reports.append(summary)
        except (OSError, ValueError, RuntimeError, OverflowError):
            continue
    return sorted(reports, key=lambda report: report["finished_at"], reverse=True)


@router.get("/{job_id}")
def get_job(job_id: str):
    job = runner.get(job_id)
    if job is None:
        raise HTTPException(404, "задача не найдена")
    return runner.job_dict(job, with_log=True)


@router.post("/{job_id}/cancel")
def cancel_job(job_id: str):
    return {"ok": runner.cancel(job_id)}


@router.post("/{job_id}/decide")
def decide_job(job_id: str, payload: dict = Body(...)):
    """Ответ человека остановленной задаче: повторить шаг, пропустить, уронить.

    409, а не 404, когда задача уже не ждёт: ответ опоздал — за это время
    истёк HOLD_TIMEOUT или кто-то ответил раньше. Разница важна, потому что
    молчаливое «ок» означало бы, что решение применилось, а оно нет.

    `held_at` из задачи связывает ответ с конкретным ожиданием: старое
    решение не должно примениться к следующей остановке той же задачи.
    К «повторить» можно приложить `target` — исправленную цель click_target.
    """
    try:
        ok = runner.decide(job_id, payload.get("decision"),
                          payload.get("target"), expected_held_at=payload.get("held_at"))
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not ok:
        raise HTTPException(409, "задача больше не ждёт решения")
    return {"ok": True}


@router.delete("/{job_id}")
def delete_job(job_id: str):
    if not runner.delete(job_id):
        raise HTTPException(409, "задача выполняется или не найдена — сначала отмените её")
    return {"ok": True}


def load_report(job_id: str, job: dict | None = None) -> dict:
    """report.json задачи; нет файла (шагов не было) — короткий отчёт из
    записи журнала, чтобы страница открывалась и у упавшей до первого шага."""
    try:
        return json.loads((Path(config.ARTIFACTS_DIR) / job_id / "report.json").read_text("utf-8"))
    except (OSError, ValueError):
        j = job or {}
        return {"job": job_id, "scenario": j.get("scenario_name") or j.get("scenario_key"),
                "execution_revision": j.get("execution_revision", ""),
                "execution_bundle_revision": j.get("execution_bundle_revision", ""),
                "operator_actions": j.get("operator_actions", []),
                "review_flags": j.get("review_flags", []),
                "device": j.get("device_name") or j.get("serial"), "status": j.get("status"),
                "error": j.get("error"), "error_info": j.get("error_info"), "steps": []}


def load_shots(job_id: str, report: dict) -> dict[str, bytes]:
    shots = {}
    base = Path(config.ARTIFACTS_DIR) / job_id
    if base.is_symlink():
        return shots
    for st in report.get("steps") or []:
        for key in ("shot", "expected"):
            name = st.get(key)
            # Имя из файла отчёта, но путь собираем сами: только базовое имя.
            if isinstance(name, str) and name and name == Path(name).name:
                try:
                    path = base / name
                    info = path.lstat()
                    if stat.S_ISREG(info.st_mode) and info.st_nlink == 1:
                        shots[name] = path.read_bytes()
                except (OSError, ValueError):
                    pass
    return shots


@router.get("/{job_id}/report.html")
def job_report(job_id: str, download: int = 0):
    """Самодостаточная страница отчёта; download=1 — как файл для пересылки."""
    from .. import report as report_html
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(400, "недопустимый идентификатор задачи")
    job = runner.get(job_id)
    jd = runner.job_dict(job) if job else None
    path = Path(config.ARTIFACTS_DIR) / job_id / "report.json"
    if path.parent.is_symlink() or path.is_symlink() or (jd is None and not path.is_file()):
        raise HTTPException(404, "отчёта нет: задача не найдена")
    rep = load_report(job_id, jd)
    if jd is None and (not isinstance(rep, dict) or rep.get("job") != job_id):
        raise HTTPException(404, "отчёт не соответствует запуску")
    headers = {"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="report-{job_id}.html"'
    return Response(report_html.render_html(rep, load_shots(job_id, rep)),
                    media_type="text/html; charset=utf-8", headers=headers)


@router.get("/{job_id}/artifacts/{name}")
def artifact(job_id: str, name: str):
    if (not JOB_ID_RE.fullmatch(job_id) or not name or name in ('.', '..')
            or any(c in name for c in ('/', '\\', '\x00'))):
        raise HTTPException(400, "недопустимый путь артефакта")
    root = Path(config.ARTIFACTS_DIR).resolve()
    directory = root / job_id
    path = directory / name
    if (directory.is_symlink() or directory.resolve().parent != root
            or path.is_symlink() or path.resolve().parent != directory or not path.is_file()):
        raise HTTPException(404, "артефакт не найден")
    # Внутри — текст с экрана телефона (UI-дерево, logcat). Открытый в
    # новой вкладке, он не должен исполняться как страница фермы.
    return FileResponse(path, headers={"Content-Security-Policy": "sandbox",
                                       "X-Content-Type-Options": "nosniff"})


# Слепков у задачи может быть несколько: один от падения и по одному на каждый
# незнакомый экран, обойдённый вслепую. Имя приходит из интерфейса, поэтому
# закрыто регуляркой, а не только проверкой пути.
OBSTACLE_RE = re.compile(r"^obstacle(_(escaped|lost)_\d{2})?\.json$")

# Идентификатор задачи — uuid4().hex[:12] (см. devices/runner.py). Проверяем
# формат, потому что job_id подставляется в путь к артефактам. Раньше от
# обхода каталога защищал сам поиск задачи в журнале: неизвестный id просто
# не находился. Журнал задачу забывает, а слепок на диске остаётся, поэтому
# поиск перестал быть обязательным — и защиту пути нужно держать явно.
JOB_ID_RE = re.compile(r"^[0-9a-f]{6,32}$")


@router.get('/{job_id}/failure-analysis')
def failure_analysis(job_id: str):
    from .. import failure_replay
    try:
        failure_replay.validate_id(job_id)
        job = runner.get(job_id)
        if job is None:
            raise HTTPException(404, 'Запуск и принятый снимок сценария недоступны.')
        return failure_replay.analyze(job, config.ARTIFACTS_DIR)
    except failure_replay.ReplayError as e:
        raise HTTPException(e.status, str(e)) from None


@router.post('/{job_id}/local-ai-analysis')
def local_ai_failure_analysis(job_id: str):
    """Explicit text-only review by Ollama on this computer; no device actions."""
    from ..localmodel.ollama import V1_URL
    from ..vlm import analyze as model_analyze, review, safety, settings
    if not JOB_ID_RE.fullmatch(job_id):
        raise HTTPException(400, 'Недопустимый идентификатор запуска.')
    cfg = settings.get()
    if not (cfg.enabled and cfg.url == V1_URL and cfg.model and not cfg.key):
        raise HTTPException(409, 'Для разбора подключите локальную Ollama.')
    job = runner.get(job_id)
    if job is None or job.status != 'failed':
        raise HTTPException(409, 'Разбор доступен для завершившегося сбоя из журнала.')
    if (getattr(job, 'failure_kind', '') in {'account_screen_check', 'operation_uncertain', 'operation_unavailable'}
            or any(t.get('private_screen') for t in job.timeline)):
        raise HTTPException(409, 'Этот запуск содержит защищённые данные; ИИ-разбор отключён.')
    scenario = getattr(job, '_scenario', None)
    recipe = getattr(scenario, 'execution_recipe', None)
    if not isinstance(recipe, dict) or not isinstance(recipe.get('steps'), list):
        raise HTTPException(409, 'Принятая версия сценария недоступна.')
    path = Path(config.ARTIFACTS_DIR) / job_id / 'report.json'
    if path.is_symlink() or path.parent.is_symlink():
        raise HTTPException(409, 'Сохранённый отчёт недоступен.')
    try:
        report = json.loads(path.read_text('utf-8'))
    except (OSError, ValueError):
        raise HTTPException(409, 'Сохранённый отчёт недоступен.') from None
    if (report.get('job') != job_id
            or report.get('execution_revision') != getattr(scenario, 'execution_revision', '')
            or report.get('execution_bundle_revision') != getattr(scenario, 'execution_bundle_revision', '')
            or recipe.get('code_sha256') != getattr(scenario, 'sha256', None)):
        raise HTTPException(409, 'Версия отчёта и сценария не совпадает.')
    steps = recipe['steps']
    if safety.secret_goal(json.dumps(steps, ensure_ascii=False),
                          json.dumps(report.get('steps', []), ensure_ascii=False), job.error):
        raise HTTPException(409, 'В запуске могут быть данные входа; ИИ-разбор отключён.')
    try:
        result = model_analyze.run(steps, report, {}, job.error,
                                   timeline=[dict(t) for t in job.timeline], status=job.status, cfg=cfg)
    except review.ModelReplyError as exc:
        raise HTTPException(502, str(exc)) from None
    result['suggestions'] = [{**item, 'fix': None} for item in result['suggestions']]
    return result


@router.get('/{job_id}/failure-comparison')
def failure_comparison(job_id: str):
    from itertools import islice
    from .. import failure_comparison as comparison, failure_replay
    try:
        failure_replay.validate_id(job_id)
        job = runner.get(job_id)
        if job is None:
            raise HTTPException(404, 'Запуск и принятый снимок сценария недоступны.')
        # Take references only: no log serialization or disk reads under runner lock.
        with runner._lock:
            recent = [runner.jobs[jid] for jid in islice(reversed(runner.order), 501)
                      if jid in runner.jobs]
        return comparison.compare(job, recent[:500], config.ARTIFACTS_DIR,
                                  truncated=len(recent) > 500)
    except failure_replay.ReplayError as exc:
        raise HTTPException(exc.status, str(exc)) from None


@router.get("/{job_id}/obstacle")
def job_obstacle(job_id: str, name: str = "obstacle.json"):
    """Слепок преграды: чем её опознать и что было на экране.

    Отдельным запросом, а не в теле задачи: нужен только в момент обучения,
    а задач в журнале сотни.

    Задача в журнале не обязательна. Список непокрытых преград строится по
    файлам в artifacts/, а журнал держит только последние задачи — старая
    преграда оставалась видимой, но «научить» по ней падало с «задача не
    найдена», хотя слепок лежал на диске. Из задачи берутся лишь serial и
    error, и без них обучение работает: чем опознать экран, написано в
    самом слепке.
    """
    if not JOB_ID_RE.match(job_id):
        raise HTTPException(400, "недопустимый идентификатор задачи")
    if not OBSTACLE_RE.match(name):
        raise HTTPException(400, f"недопустимое имя слепка «{name}»")
    path = Path(config.ARTIFACTS_DIR) / job_id / name
    if not path.is_file():
        raise HTTPException(404, "слепок преграды не снимался")
    try:
        слепок = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as e:
        raise HTTPException(500, f"слепок не читается: {e}")
    job = runner.get(job_id)
    слепок["serial"] = job.serial if job else None
    слепок["error"] = job.error if job else None
    return слепок


batches_router = APIRouter(prefix="/api/batches")


@batches_router.get("/{batch}/report.html")
def batch_report(batch: str, download: int = 0):
    """Сводка пачки: телефон × результат, у каждого ссылка на его отчёт."""
    from .. import report as report_html
    if not re.match(r"^[0-9a-zA-Z_-]{1,40}$", batch):
        raise HTTPException(400, "недопустимая метка запуска")
    jobs = runner.list_jobs(limit=10 ** 9, batch=batch)
    if not jobs:
        raise HTTPException(404, "в этой пачке нет задач")
    rows = []
    for j in reversed(jobs):
        steps = load_report(j["id"], j).get("steps") or []
        rows.append({"id": j["id"], "device": j.get("device_name") or j.get("serial"),
                     "scenario": j.get("scenario_name") or j.get("scenario_key"),
                     "status": j.get("status"), "error": j.get("error"),
                     "fallback": report_html.fallback_count(steps)})
    headers = {"Content-Security-Policy": "sandbox", "X-Content-Type-Options": "nosniff"}
    if download:
        headers["Content-Disposition"] = f'attachment; filename="report-batch-{batch}.html"'
    return Response(report_html.render_batch_html(
        rows, lambda i: f"/api/jobs/{i}/report.html"),
        media_type="text/html; charset=utf-8", headers=headers)


@router.post("/resume-batch")
def resume_batch(payload: dict = Body(...)):
    """Accept one durable command for several already previewed continuations."""
    from ..resume import service, ResumeError
    try:
        return service.accept_batch(runner, payload)
    except (ResumeError, ValueError) as exc:
        from ..devices.runner import QueueCapacityError
        from fastapi.responses import JSONResponse
        try:
            consumed = service.store.command_receipt(payload.get('command_id')) is not None
        except Exception:
            consumed = None
        return JSONResponse({'detail': exc.detail() if isinstance(exc, QueueCapacityError) else str(exc),
                             'command_consumed': consumed},
                            status_code=429 if isinstance(exc, QueueCapacityError) else 409)


@router.post("/{job_id}/resume-preview")
def resume_preview(job_id: str):
    from ..resume import service
    return service.preview(job_id)


@router.post("/{job_id}/resume")
def resume_job(job_id: str, payload: dict = Body(...)):
    from ..resume import service, ResumeError
    try:
        return service.accept(runner, job_id, payload)
    except (ResumeError, ValueError) as exc:
        from ..devices.runner import QueueCapacityError
        from fastapi.responses import JSONResponse
        try:
            consumed = service.store.command_receipt(payload.get('command_id')) is not None
        except Exception:
            consumed = None
        return JSONResponse({'detail': exc.detail() if isinstance(exc, QueueCapacityError) else str(exc),
                             'command_consumed': consumed},
                            status_code=429 if isinstance(exc, QueueCapacityError) else 409)
