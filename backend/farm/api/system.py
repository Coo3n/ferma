"""Общее состояние фермы: статус, перезапуск adb."""
from __future__ import annotations

import shutil
import subprocess
import time
from datetime import datetime

from fastapi import APIRouter

from .. import adb, config
from ..deviations import deviations
from ..devices import net, pool, registry
from ..devices.runner import runner

router = APIRouter()


@router.get("/api/connection/status")
def connection_status():
    """Одна ограниченная проверка ADB; не меняет подключения или кэш registry."""
    try:
        devices = adb.scan_devices(timeout=5)
    except (adb.AdbError, OSError) as exc:
        cause = exc.__cause__ or exc
        if isinstance(cause, FileNotFoundError):
            code = "adb_not_found"
            message = "ADB не найден. Установите Android Platform-Tools на компьютере фермы."
        elif isinstance(cause, subprocess.TimeoutExpired):
            code = "adb_timeout"
            message = "ADB не ответил за 5 секунд. Повторите проверку."
        else:
            code = "adb_error"
            message = "Не удалось опросить ADB. Проверьте его установку и повторите проверку."
        return {"checked_at": time.time(), "scan_ok": False, "error_code": code,
                "message": message, "devices": []}
    return {"checked_at": time.time(), "scan_ok": True, "error_code": None, "message": "",
            "devices": [{"serial": d.serial, "state": d.state, "model": d.model} for d in devices]}


@router.get("/api/status")
def status():
    local = datetime.now().astimezone()
    offset = local.strftime("%z")
    timezone = f"{local.tzname()} · UTC{offset[:3]}:{offset[3:]}"
    devices = registry.all()
    targets = net.all()
    counts, episodes = runner.status_snapshot()
    return {
        "adb": registry.adb_version,
        "adb_path": adb.ADB,
        "devices_total": len(devices),
        "devices_online": sum(1 for d in devices if d.online),
        "network_total": len(targets),
        "network_online": sum(1 for t in targets if t.state == "connected"),
        "jobs": counts,
        "held_episodes": episodes,
        # Непрочитанные отклонения от сценариев едут вместе с остальным
        # состоянием: значок в навигации не стоит отдельного опроса каждые
        # три секунды.
        "deviations_unseen": deviations.unseen(),
        "scrcpy": bool(shutil.which("scrcpy")),
        "time": time.time(),
        "schedule_timezone": timezone,
    }


@router.post("/api/adb/restart")
def restart_adb():
    adb.kill_server()
    adb.start_server()
    pool.drop_all()
    # Перезапуск сервера рвёт все TCP-подключения разом: сетевые платы после
    # него надо поднимать заново, иначе ферма полчаса ждёт откатов сторожа.
    reconnected = net.tick({})
    registry.refresh_once()
    net.settle()
    message = "телефоны переподключены"
    if reconnected:
        message += f", по Wi-Fi: {len(reconnected)}"
    return {"ok": True, "message": message}
