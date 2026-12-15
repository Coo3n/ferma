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
