"""Устройства: карточки, настройки, диагностика, инспектор."""
from __future__ import annotations

import base64
import os
import shutil
import subprocess
import time
from typing import Literal

from fastapi import APIRouter, Body, HTTPException, Query
from fastapi.responses import PlainTextResponse

from .. import adb, config, control, streaming
from .. import ui as uitree
from ..control import preparation, recording_check, run_inspection
from ..devices.registry import DeviceUnavailable
from ..devices import net, power, registry
from .screen import lab_mutation

router = APIRouter(prefix="/api/devices")
tags_router = APIRouter(prefix="/api/tags")

SCRCPY_MAX_SIZE = "900"
_scrcpy_procs: dict[str, subprocess.Popen] = {}


def _require_device(serial: str):
    device = registry.get(serial)
    if device is None:
        raise HTTPException(404, "устройство не найдено")
    return device


@router.get("")
def list_devices():
    return [d.to_dict() for d in registry.all()]


@router.get("/{serial}")
def get_device(serial: str):
    device = _require_device(serial)
    data = device.to_dict()
    if device.online:
        try:
            data["current_app"] = control.current_app(serial)
        except Exception as e:  # noqa: BLE001
            data["current_app"] = f"—  ({e})"
    return data


@router.post("/{serial}/label")
def set_label(serial: str, label: str = Body(..., embed=True)):
    registry.set_label(serial, label.strip())
    return {"ok": True}


@router.post("/{serial}/group")
def set_group(serial: str, group: str = Body("", embed=True)):
    registry.set_group(serial, group)
    return {"ok": True}


@router.post("/{serial}/tags")
def set_tags(serial: str, tags: list[str] = Body(..., embed=True)):
    return {"ok": True, "tags": registry.set_tags(serial, tags)}


@tags_router.get("")
def all_tags():
    return registry.all_tags()


@router.post("/{serial}/enabled")
def set_enabled(serial: str, enabled: bool = Body(..., embed=True)):
    registry.set_enabled(serial, enabled)
    return {"ok": True}


@router.post("/{serial}/lab")
def set_lab(serial: str, enabled: bool = Body(..., embed=True, strict=True)):
    try:
        registry.set_lab_only(serial, enabled)
    except KeyError:
        raise HTTPException(404, "Телефон не найден.") from None
    except DeviceUnavailable as e:
        raise HTTPException(409, str(e)) from None
    except OSError:
        raise HTTPException(503, "Не удалось сохранить список лаборатории. Режим не изменён.") from None
    return {"lab_only": enabled}


# Static allowlist only. Filter on Android before data leaves the phone.
_LAB_TOOLS = frozenset({
    "codes.swistak.batterymonitor",
    "org.mlm.batstats",
    "com.dijia1124.plusplusbattery",
    "com.kgurgul.cpuinfo",
    "com.island.recorder",
    "ru.tech.imageresizershrinker",
    "org.fossify.gallery",
    "org.fossify.voicerecorder",
    "org.fossify.filemanager",
    "me.zhanghai.android.files",
    "com.looker.droidify",
    "com.machiav3lli.fdroid",
})
# Only the fixed IDs above enter the shell pattern. A completion marker
# distinguishes an empty match from an interrupted or failed pm request.
_LAB_QUERY = (
    '(pm list packages && echo DONE) | while IFS= read -r line; do case "$line" in '
    + "|".join("package:" + name for name in sorted(_LAB_TOOLS))
    + '|DONE) echo "$line";; package:*) ;; *) echo ERROR;; esac; done'
)


@router.get("/{serial}/lab-tools")
def lab_tools(serial: str):
    try:
        with registry.idle_action(serial):
            device = _require_device(serial)
            if device.lab_state_error or not device.lab_only or device.operation_block_reason:
                raise DeviceUnavailable("Выберите доступный лабораторный телефон.")
            connection = device._connection_token
            lines = adb.shell(serial, _LAB_QUERY, timeout=5).splitlines()
            if not lines or lines.pop() != "DONE" or any(not line.startswith("package:") for line in lines):
                raise HTTPException(503, "Телефон не подтвердил список инструментов.")
            packages = {line.removeprefix("package:") for line in lines} & _LAB_TOOLS
            if not device.online or connection != device._connection_token or registry.get(serial) is not device:
                raise DeviceUnavailable("Телефон переподключён. Обновите список.")
            return {"packages": sorted(packages)}
    except DeviceUnavailable as e:
        raise HTTPException(409, str(e)) from None
    except (adb.AdbError, OSError):
        raise HTTPException(503, "Не удалось проверить инструменты.") from None


@router.post("/{serial}/recover")
def recover(serial: str):
    # Offline recovery must remain possible without taking an online-only lease.
    control.forget_size(serial)
    streaming.drop(serial)
    return {"ok": True, "message": registry.recover(serial)}


def _preparation(serial, profile, action, token=None, *, inspect_run=False):
    try:
        with registry.idle_action(serial):
            device = _require_device(serial)
            connection = device._connection_token

            def ensure_connected():
                if registry.get(serial) is not device or not device.online or device._connection_token != connection:
                    raise DeviceUnavailable("Телефон переподключён. Проверьте его ещё раз.")
                if device.operation_block_reason:
                    raise DeviceUnavailable(device.operation_block_reason)

            ensure_connected()
            if action == 'recording-check':
                try:
                    result = recording_check.read(serial)
                except (adb.AdbError, ValueError, OSError):
                    raise HTTPException(503, 'Нет ответа от телефона. Проверьте подключение и повторите.') from None
                ensure_connected()
                return result
            if action == 'preview':
                result = preparation.preview(serial, profile, connection)
                if inspect_run and profile == 'run':
                    ensure_connected()
                    result['inspection'] = run_inspection.read(serial)
                ensure_connected()
                return result
            if action == 'restore':
                result = preparation.restore(serial, profile, connection, token, ensure_connected)
                ensure_connected()
                return result
            if action == 'legacy':
                token = preparation.preview(serial, profile, connection)['token']
            result = preparation.apply(serial, profile, connection, token, ensure_connected)
            ensure_connected()
            return result
    except (DeviceUnavailable, preparation.Conflict) as exc:
        raise HTTPException(409, str(exc)) from None


@router.get("/{serial}/recording-check")
def check_recording(serial: str):
    return _preparation(serial, None, 'recording-check')


@router.get("/{serial}/preparation")
def preview_preparation(serial: str, profile: Literal["shoot", "run", "record"], inspect_run: bool = False):
    return _preparation(serial, profile, 'preview', inspect_run=inspect_run)


@router.post("/{serial}/preparation")
def change_preparation(serial: str, profile: Literal["shoot", "run", "record"] = Body(...),
                       action: Literal["apply", "restore"] = Body(...),
                       token: str = Body(..., min_length=1, max_length=128)):
    return _preparation(serial, profile, action, token)


@router.post("/{serial}/prepare")
def prepare(serial: str):
    """Older clients treat all 200 responses as success."""
    result = _preparation(serial, 'run', 'legacy')
    if any(row['status'] not in ('same', 'applied') for row in result['rows']):
        raise HTTPException(409, "Не все настройки подтверждены. Проверьте телефон ещё раз.")
    scopes = {name: scope for scope, name, _ in control.FARM_SETTINGS}
    applied = [f"{scopes[r['key']]}.{r['key']}={r['after']}" for r in result['rows'] if r['status'] == 'applied']
    return {"ok": True, "already": not applied, "applied": applied}


@router.post("/{serial}/tcpip")
def switch_to_tcpip(serial: str, port: int = Body(config.NETWORK_PORT, embed=True)):
    with lab_mutation(serial):
        return _tcpip(serial, port)


def _tcpip(serial, port):
    """Перевести устройство с провода на TCP и поставить адрес под сторожа.

    После этого USB можно отсоединить: подключение держит сторож.
    """
    device = _require_device(serial)
    # До `adb tcpip`: иначе команда уходила на телефон, а адрес с таким
    # портом потом отвергал net.add — 500 после того, как adbd уже дёрнули.
    if not 0 < port <= 65535:
        raise HTTPException(400, "порт: от 1 до 65535")
    if adb.is_network_serial(serial):
        raise HTTPException(400, "устройство уже подключено по сети")
    if not device.online:
        raise HTTPException(400, "устройство не в сети — переключать нечего")

    ip = adb.device_ip(serial)
    if not ip:
        raise HTTPException(400, "не удалось определить IP устройства — проверьте, что оно в той же сети")
    try:
        adb.tcpip(serial, port)
    except adb.AdbError as e:
        raise HTTPException(500, f"tcpip не сработал: {e}")

    time.sleep(1.5)  # adbd на устройстве перезапускается
    address = f"{ip}:{port}"
    target = net.add(address, label=device.label or device.model)
    ok, message = net.connect_now(address)
    registry.refresh_once()
    net.settle()
    return {
        "ok": ok,
        "address": address,
        "message": f"{address}: {message}" if ok else f"{address}: не подключиться — {message}",
        "target": target.to_dict(),
    }


@router.post("/{serial}/power/ack")
def power_ack(serial: str):
    """«Вижу»: человек заметил низкий заряд — таймер аварийной остановки снят."""
    _require_device(serial)
    return {"ok": True, "power": power.guard.ack(serial)}


@router.get("/{serial}/packages")
def packages(serial: str, all: bool = Query(False), own: bool = Query(False)):
    """Приложения со значком (свои + системные). own — только поставленные
    человеком: пульт делит список на «Свои» и «Системные»."""
    if own:
        return adb.list_packages(serial, third_party_only=True)
    return adb.list_packages(serial, third_party_only=False) if all else adb.visible_packages(serial)


_APP_LABELS: dict[tuple[str, str], str] = {}
APP_LABEL_WORKERS = 6
APP_LABEL_BUDGET = 6.0


def _app_label(serial: str, package: str) -> str:
    """Название приложения, как его видит человек на телефоне ('' — не узнали)."""
    key = (serial, package)
    if key in _APP_LABELS:
        return _APP_LABELS[key]
    from ..control.fallback import from_u2
    label = from_u2(
        serial, lambda d: (d.app_info(package) or {}).get("label") or "") or ""
    label = str(label).strip()
    if label:
        _APP_LABELS[key] = label
    return label


@router.get("/{serial}/apps")
def apps(serial: str, all: bool = Query(False)):
    """Приложения с настоящими названиями. Не успевшие за бюджет — label ''.

    Клиент подставит своё имя по пакету; повторный запрос добирает остальное
    из кэша.
    """
    from concurrent.futures import ThreadPoolExecutor, wait

    pkgs = adb.list_packages(serial, third_party_only=False) if all else adb.visible_packages(serial)
    pool = ThreadPoolExecutor(max_workers=APP_LABEL_WORKERS)
    try:
        futures = {pkg: pool.submit(_app_label, serial, pkg) for pkg in pkgs}
        wait(futures.values(), timeout=APP_LABEL_BUDGET)
        out = []
        for pkg, fut in futures.items():
            label = fut.result() if fut.done() and not fut.exception() else ""
            out.append({"package": pkg, "label": label})
        return out
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


@router.get("/{serial}/recents")
def recents(serial: str):
    try:
        return control.recent_packages(serial)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, str(e))


@router.get("/{serial}/hierarchy", response_class=PlainTextResponse)
def hierarchy(serial: str):
    try:
        return control.dump_hierarchy(serial)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, str(e))


@router.get("/{serial}/inspect")
def inspect_screen(serial: str):
    """Снимок экрана и разобранная иерархия одним ответом.

    Атомарность обязательна: раздельные запросы разъезжаются во времени, и
    рамки лягут мимо элементов.
    """
    try:
        xml = control.dump_hierarchy(serial)
        shot = control.screenshot(serial, max_width=config.ARTIFACT_MAX_WIDTH, quality=85)
        width, height = control.size(serial)
        nodes = uitree.parse(xml, width, height)
    except uitree.InspectError as e:
        raise HTTPException(500, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"не удалось снять экран: {e}")
    return {
        "width": width,
        "height": height,
        "screenshot": "data:image/jpeg;base64," + base64.b64encode(shot).decode("ascii"),
        "nodes": uitree.to_payload(nodes),
    }


@router.get("/{serial}/logcat", response_class=PlainTextResponse)
def logcat(serial: str, lines: int = 300):
    return control.logcat_tail(serial, lines)


def scrcpy_active(serial):
    old = _scrcpy_procs.get(serial)
    return old is not None and old.poll() is None


@router.post("/{serial}/scrcpy")
def open_scrcpy(serial: str):
    with lab_mutation(serial):
        return _open_scrcpy(serial)


def _open_scrcpy(serial):
    executable = shutil.which("scrcpy")
    if not executable:
        raise HTTPException(400, "scrcpy не установлен: brew install scrcpy")
    device = registry.get(serial)
    title = device.name if device else serial
    old = _scrcpy_procs.get(serial)
    if old and old.poll() is None:
        return {"ok": True, "message": f"окно {title} уже открыто"}
    # Свой adb фермы: у scrcpy он может быть другой версии, и тогда он
    # убивает общий adb-сервер — у всех телефонов рвётся соединение.
    env = {**os.environ, "ADB": adb.ADB}
    _scrcpy_procs[serial] = subprocess.Popen(
        [executable, "-s", serial, "--window-title", title, "--always-on-top",
         "--stay-awake", "--no-audio", "--max-size", SCRCPY_MAX_SIZE],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )
    return {"ok": True, "message": f"scrcpy запущен для {title}"}
