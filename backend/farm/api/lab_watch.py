import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from ..lab_watch import WatchSettings, watch

router = APIRouter(prefix="/api/lab-watch")


class Update(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    settings: WatchSettings
    revision: int = Field(ge=0)


@router.get("")
def get_watch():
    return watch.snapshot()


@router.get("/summary")
def watch_summary():
    """Only recent alerts, without the device reports or another ADB read."""
    state = watch.snapshot()
    minutes = state["settings"]["minutes"]
    latest = state["history"][0] if minutes and state["history"] else None
    age = time.time() - latest["at"] if latest else -1
    lifetime = minutes * 60 + 90
    if not 0 <= age < lifetime:
        return {"valid_for": 0, "devices": {}}
    devices = {}
    for serial, event in latest["devices"].items():
        if not isinstance(event, dict):
            continue
        if not (event.get("issues") or event.get("confirmed") or
                event.get("status") in ("offline", "error", "reconnected")):
            continue
        row = {k: event.get(k) for k in ("issues", "confirmed", "status", "oom_delta")}
        report = event.get("report")
        if isinstance(report, dict):
            row["report"] = {k: report.get(k) for k in ("adb_shell_root", "su_present")}
        devices[serial] = row
    return {"valid_for": int(lifetime - age), "devices": devices}


@router.post("")
def update_watch(body: Update):
    try:
        return watch.configure(body.settings, body.revision)
    except OSError:
        raise HTTPException(503, "Не удалось записать настройки. Проверьте доступ к диску.") from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/{serial}/root-status")
def root_status(serial: str):
    """Last scheduled observations only. Never infer application privileges."""
    device = watch.devices.get(serial)
    if not device or not device.lab_only or device.lab_state_error:
        raise HTTPException(404, "Телефон не найден в лаборатории.")
    snapshot = watch.snapshot()
    history = []
    for sample in snapshot["history"]:
        row = sample["devices"].get(serial)
        if not isinstance(row, dict):
            continue
        report = row.get("report")
        report = report if isinstance(report, dict) else {}
        values = {k: report.get(k) if type(report.get(k)) is bool else None
                  for k in ("adb_shell_root", "su_present", "bootloader_locked")}
        history.append(dict(at=row.get("at", sample["at"]), status=row.get("status"),
                            issues=row.get("issues", []), confirmed=row.get("confirmed", []),
                            adb_after_reboot=row.get("adb_after_reboot"), **values))
    latest = history[0] if history else {}
    minutes = snapshot["settings"]["minutes"]
    age = time.time() - latest["at"] if type(latest.get("at")) is int else -1
    if not device.online:
        status = "offline"
    elif snapshot["error"]:
        status = "error"
    elif not history:
        status = "pending"
    elif not minutes or not 0 <= age < minutes * 60 + 90:
        status = "stale"
    elif latest["status"] not in ("measured", "partial"):
        status = latest["status"] or "unknown"
    elif latest["adb_shell_root"] is None:
        status = "unknown"
    else:
        status = "adb_root" if latest["adb_shell_root"] else "adb_unprivileged"
    return {"serial": serial, "status": status, "application_root": "unknown", "history": history}
