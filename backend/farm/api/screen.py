"""Трансляция экрана и ручное управление устройством.

Координаты во всех действиях нормализованные (0..1), чтобы интерфейс не знал
про разрешение конкретного телефона.
"""
from __future__ import annotations

import logging
import re
import secrets
import subprocess
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import quote

from concurrent.futures import ThreadPoolExecutor

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import FileResponse, Response, StreamingResponse

from .. import adb, config, contacts, control, streaming
from ..control import display
from ..control.path import validate_swipe
from ..devices import registry
from ..devices.registry import DeviceUnavailable
from ..root_lab.safety import fenced
from ..text_methods import check_method

router = APIRouter(prefix="/api/devices")
log = logging.getLogger("farm.screen")

SHELL_TIMEOUT = 30


class ActionRejected(ValueError):
    """The request was rejected with no device changes, so retry is safe."""


def _require_online(serial: str):
    device = registry.get(serial)
    if device is None or not device.online:
        raise HTTPException(409, "устройство не в сети")
    return device


@router.get("/{serial}/stream")
def stream(serial: str, live: bool = False, viewer: str = "", retry: bool = False):
    if len(viewer) > 48 or (viewer and not viewer.isalnum()) or (retry and not viewer):
        raise HTTPException(422, "Некорректный идентификатор просмотра")
    _require_online(serial)
    return StreamingResponse(
        streaming.mjpeg(serial, live, viewer, retry),
        media_type=f"multipart/x-mixed-replace; boundary={streaming.BOUNDARY}",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/{serial}/frame")
def frame(serial: str):
    _require_online(serial)
    try:
        return StreamingResponse(iter([streaming.snapshot(serial)]), media_type="image/jpeg")
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, str(e))


@router.get("/{serial}/thumb")
def thumb(serial: str):
    """Превью для плитки фермы. Отдаётся из кэша, трансляцию не поднимает."""
    _require_online(serial)
    try:
        return StreamingResponse(iter([streaming.thumbnail(serial)]),
                                 media_type="image/jpeg",
                                 # URL кадра уникален (?t=), так что кэш не
                                 # подсунет старое — зато после перезагрузки
                                 # страницы последний кадр берётся из кэша.
                                 headers={"Cache-Control": "private, max-age=300"})
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, str(e))


def _tap(serial, p):
    control.tap(serial, float(p["x"]), float(p["y"]))


def _long_tap(serial, p):
    control.long_tap(serial, float(p["x"]), float(p["y"]), float(p.get("duration", 0.8)))


def _swipe(serial, p):
    if "path" in p:
        duration = p.get("duration", 0.25)
        points = validate_swipe(p["x1"], p["y1"], p["x2"], p["y2"], duration, p["path"])
        control.swipe(serial, *points[0], *points[-1], duration, path=points[1:-1])
        return
    control.swipe(serial,
                  float(p["x1"]), float(p["y1"]),
                  float(p["x2"]), float(p["y2"]),
                  float(p.get("duration", 0.25)))


def _text(serial, p):
    method = check_method(p.get("method", "auto"), account=p.get("account") or p.get("field"),
                          password=p.get("password"))
    options = {} if method == "auto" else {"method": method}
    control.text(serial, p.get("value", ""), clear=bool(p.get("clear")), **options)


def _key(serial, p):
    # count — удержанная клавиша (Backspace): одним запросом, а не десятью
    for _ in range(max(1, min(int(p.get("count", 1)), 50))):
        control.key(serial, p["name"])


def _launch(serial, p):
    control.launch_app(serial, p["package"], p.get("activity"), bool(p.get("stop_first")))


def _stop(serial, p):
    control.stop_app(serial, p["package"])


def _close_recent(serial, p):
    control.close_recent(serial, p["package"])


def _url(serial, p):
    control.open_url(serial, p["url"])


def _unlock(serial, p):
    control.unlock(serial, p.get("pin"))


def _shell(serial, p):
    return {"ok": True, "output": adb.shell(serial, p["cmd"], timeout=SHELL_TIMEOUT)}


def _screen_off(serial, p):
    # 223 = KEYCODE_SLEEP: гасит экран, если он включён (повторно не включает).
    adb.shell(serial, "input keyevent 223", timeout=SHELL_TIMEOUT)


def _rotate(serial, p):
    """Книжная ↔ альбомная. Автоповорот выключаем: иначе датчик вернёт как было."""
    cur = adb.shell(serial, "settings get system user_rotation", timeout=SHELL_TIMEOUT).strip()
    nxt = "0" if cur in ("1", "3") else "1"
    adb.shell(serial, "settings put system accelerometer_rotation 0", timeout=SHELL_TIMEOUT)
    adb.shell(serial, f"settings put system user_rotation {nxt}", timeout=SHELL_TIMEOUT)
    control.forget_size(serial)   # размер экрана поменялся: тапы по старому кэшу попадали бы мимо
    return {"ok": True, "landscape": nxt == "1"}


def _forget_display(serial):
    """Размер экрана сменился: кэш в реестре (плитка, карточка) обновится при ближайшем опросе."""
    control.forget_size(serial)   # кэш размера устарел: тапы по нему попадали бы мимо
    d = registry.get(serial)
    if d is not None:
        d.width = d.height = 0


def _resolution_set(serial, p):
    """Размер (и плотность) экрана одинаковые на всех телефонах — чтобы
    записанные клики попадали в те же места. Сначала проверка чисел, потом
    телефон: кривой запрос не должен оставить экран наполовину переставленным."""
    try:
        commands = [display.size_command(p.get("width"), p.get("height"))]
        if p.get("density") not in (None, ""):
            commands.append(display.density_command(p.get("density")))
    except (ValueError, TypeError) as error:
        raise ActionRejected(str(error)) from error
    for cmd in commands:
        adb.shell(serial, cmd, timeout=SHELL_TIMEOUT)
    _forget_display(serial)
    return {"ok": True}


def _resolution_reset(serial, p):
    for cmd in display.RESET_COMMANDS:
        adb.shell(serial, cmd, timeout=SHELL_TIMEOUT)
    _forget_display(serial)
    return {"ok": True}


def _contacts_add(serial, p):
    """Контакты на телефон: список из файла (одинаковый у всех) или случайные
    по шаблону (у каждого телефона свои — одинаковые «друзья» у сорока
    аккаунтов выглядят подозрительно)."""
    try:
        if p.get("items"):
            items = p["items"]
            if not isinstance(items, list) or len(items) > contacts.MAX_ITEMS:
                raise ValueError(f"в списке не больше {contacts.MAX_ITEMS} контактов")
        elif p.get("generate"):
            g = p["generate"]
            numbers = contacts.generate(g.get("prefix"), g.get("length"), g.get("count"))
            items = [{"name": n, "number": n} for n in numbers]
        else:
            raise ValueError("нет ни списка контактов, ни шаблона номеров")
        scripts = contacts.insert_scripts(items)
    except (ValueError, TypeError) as error:
        raise ActionRejected(str(error)) from error
    for script in scripts:
        contacts.check_output(adb.shell(serial, script, timeout=120))
    return {"ok": True, "added": len(items)}


def _contacts_clear(serial, p):
    contacts.check_output(adb.shell(serial, contacts.CLEAR_SCRIPT, timeout=60))
    return {"ok": True}

ACTIONS = {
    "contacts_add": _contacts_add,
    "contacts_clear": _contacts_clear,
    "resolution_set": _resolution_set,
    "resolution_reset": _resolution_reset,
    "tap": _tap,
    "long_tap": _long_tap,
    "swipe": _swipe,
    "text": _text,
    "key": _key,
    "launch": _launch,
    "stop": _stop,
    "close_recent": _close_recent,
    "url": _url,
    "unlock": _unlock,
    "shell": _shell,
    "screen_off": _screen_off,
    "rotate": _rotate,
}


# Касания одного телефона идут строго по очереди (тап после свайпа не должен
# обгонять его), но каждый — в своей полосе: медленный жест не держит HTTP-ответ.
_lanes: dict[str, ThreadPoolExecutor] = {}
_lanes_lock = threading.Lock()
BACKGROUND_TYPES = {"swipe", "long_tap"}
BACKGROUND_MIN_SECONDS = 0.3   # короткий свайп быстрее, чем ждать очередь


def _lane(serial: str) -> ThreadPoolExecutor:
    with _lanes_lock:
        lane = _lanes.get(serial)
        if lane is None:
            lane = _lanes[serial] = ThreadPoolExecutor(1, thread_name_prefix=f"act-{serial}")
        return lane


@contextmanager
def lab_mutation(serial):
    """Keep normal controls usable during ordinary scenarios; isolate lab writes."""
    device = registry.get(serial)
    if fenced(serial):
        raise HTTPException(409, "Root Lab: активен карантин.")
    if not getattr(device, "lab_only", False):
        yield
        return
    try:
        with registry.idle_action(serial):
            yield
    except DeviceUnavailable as exc:
        raise HTTPException(409, str(exc)) from None


def _without_teaching_lease(handler, serial, payload):
    from ..situation_teaching import has_active_session
    if has_active_session(serial):
        raise ActionRejected("На этом телефоне начат показ. Используйте открытый сеанс обучения.")
    with lab_mutation(serial):
        return handler(serial, payload)


def _run_background(handler, serial, payload):
    try:
        handler(serial, payload)
    except Exception as e:  # noqa: BLE001
        log.warning("жест %s на %s не выполнился: %s", payload.get("type"), serial, e)


# HyperOS/MIUI без тумблера «USB-отладка (настройки безопасности)» режет
# нажатия adb; сырой стек пользователю ничего не говорит.
INPUT_BLOCKED_TEXT = ("Телефон не принимает нажатия. Включите в настройках для разработчиков "
                      "«USB-отладка (настройки безопасности)» и разрешите отладку заново")


@router.post("/{serial}/action")
def action(serial: str, response: Response, payload: dict = Body(...)):
    t0 = time.perf_counter()
    from ..situation_teaching import has_active_session
    if has_active_session(serial):
        raise HTTPException(409, "На этом телефоне идёт показ. Выполняйте действия в открытом сеансе обучения.")
    _require_online(serial)
    if fenced(serial):
        raise HTTPException(409, "Root Lab: активен карантин.")
    handler = ACTIONS.get(payload.get("type"))
    if handler is None:
        raise HTTPException(400, f"неизвестное действие: {payload.get('type')}")
    try:
        # Долгий жест подтверждаем сразу: человек уже видит результат на
        # экране, а ждать конца 0,8-секундного нажатия незачем.
        # При записи снимок следующего экрана нужен только после завершения
        # жеста. Ошибку ввода возвращаем записывающему клиенту.
        if (payload.get("type") in BACKGROUND_TYPES
                and "path" not in payload
                and payload.get("wait_for_completion") is not True
                and float(payload.get("duration", 0.25)) >= BACKGROUND_MIN_SECONDS):
            _lane(serial).submit(_run_background, lambda serial, p: _without_teaching_lease(handler, serial, p), serial, payload)
            streaming.note_action(serial)
            response.headers["Server-Timing"] = f"act;dur={(time.perf_counter() - t0) * 1000:.1f}"
            return {"ok": True, "queued": True}
        result = _lane(serial).submit(_without_teaching_lease, handler, serial, payload).result()
    except HTTPException:
        raise
    except KeyError as e:
        raise HTTPException(400, f"не хватает поля {e}")
    except (ValueError, TypeError) as e:
        # «x: "abc"», неизвестная клавиша — ошибка запроса, а не сервера.
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        if "inject_events" in str(e).lower():
            raise HTTPException(403, INPUT_BLOCKED_TEXT)
        raise HTTPException(500, str(e))
    streaming.note_action(serial)
    if _wakes_or_sleeps(payload):
        streaming.screen_refresh(serial, force=True)
    response.headers["Server-Timing"] = f"act;dur={(time.perf_counter() - t0) * 1000:.1f}"
    return result or {"ok": True}


SCREEN_KEYS = {"power", "wake", "sleep", "keycode_power", "keycode_wakeup", "keycode_sleep"}


def _wakes_or_sleeps(payload: dict) -> bool:
    """Действие, после которого экран мог загореться, погаснуть или открыться."""
    kind = payload.get("type")
    return kind in ("unlock", "screen_off") or (
        kind == "key" and str(payload.get("name", "")).lower() in SCREEN_KEYS)


@router.get("/{serial}/screenshot")
def screenshot(serial: str):
    """Скриншот в полном размере (PNG) — скачать файлом, а не кадр трансляции."""
    device = _require_online(serial)
    try:
        png = adb.exec_out(serial, ["screencap", "-p"], timeout=SHELL_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"скриншот не снялся: {e}")
    имя = f"{_safe(device.name)}_{time.strftime('%Y%m%d_%H%M%S')}.png"
    # Заголовки — только latin-1: русское имя телефона кладём по RFC 5987,
    # а для старых браузеров — латинский запасной вариант.
    return Response(png, media_type="image/png", headers={"Content-Disposition":
                    f"attachment; filename=\"screenshot.png\"; filename*=UTF-8''{quote(имя)}"})


# ------------------------------------------------------------- видео экрана
# screenrecord пишет на сам телефон и сам останавливается через 3 минуты
# (ограничение Android). Остановка — SIGINT: тогда mp4 дописывается целым.
RECORD_LIMIT = 180
RECORD_ON_PHONE = "/sdcard/farm_screen.mp4"
RECORDINGS = config.ARTIFACTS_DIR / "recordings"
_records: dict[str, dict] = {}
_records_lock = threading.Lock()


def recording_active(serial):
    with _records_lock:
        return serial in _records


def _safe(name: str) -> str:
    return re.sub(r"[^\w.-]+", "_", name or "phone")[:40]


@router.get("/{serial}/record")
def record_state(serial: str):
    with _records_lock:
        rec = _records.get(serial)
        if rec and rec["proc"].poll() is not None and not rec.get("stopping"):
            rec["ended"] = True   # упёрлось в 3 минуты — осталось забрать файл
        return {"recording": bool(rec), "since": rec["since"] if rec else None,
                "ended": bool(rec and rec.get("ended")), "limit": RECORD_LIMIT}


@router.post("/{serial}/record")
def record_start(serial: str):
    _require_online(serial)
    with lab_mutation(serial), _records_lock:
        if serial in _records:
            raise HTTPException(409, "запись уже идёт")
        try:
            proc = subprocess.Popen(
                [adb.ADB, "-s", serial, "shell", "screenrecord",
                 "--time-limit", str(RECORD_LIMIT), RECORD_ON_PHONE],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except FileNotFoundError:
            raise HTTPException(500, "adb не найден")
        _records[serial] = {"proc": proc, "since": time.time()}
    return {"ok": True, "limit": RECORD_LIMIT}


@router.post("/{serial}/record/stop")
def record_stop(serial: str):
    with lab_mutation(serial):
        return _record_stop(serial)


def _record_stop(serial):
    with _records_lock:
        rec = _records.get(serial)
        if rec is None:
            raise HTTPException(409, "запись не идёт")
        if rec.get("stopping"):
            raise HTTPException(409, "запись уже сохраняется")
        rec["stopping"] = True
    try:
        if rec["proc"].poll() is None:
            adb.shell(serial, "pkill -INT screenrecord", timeout=SHELL_TIMEOUT)
            try:
                rec["proc"].wait(timeout=8)
            except subprocess.TimeoutExpired:
                rec["proc"].kill()
        time.sleep(0.5)   # телефону нужно мгновение, чтобы дописать mp4
        device = registry.get(serial)
        RECORDINGS.mkdir(parents=True, exist_ok=True)
        имя = f"{_safe(device.name if device else serial)}_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(6)}.mp4"
        adb.raw(["pull", RECORD_ON_PHONE, str(RECORDINGS / имя)], serial=serial, timeout=120)
        adb.shell(serial, f"rm -f {RECORD_ON_PHONE}", timeout=SHELL_TIMEOUT)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(500, f"видео не сохранилось: {e}")
    finally:
        with _records_lock:
            _records.pop(serial, None)
    return {"ok": True, "file": имя, "url": f"/api/recordings/{имя}"}


recordings_router = APIRouter(prefix="/api/recordings")


@recordings_router.get("/{name}")
def recording(name: str):
    path = (RECORDINGS / name).resolve()
    if RECORDINGS.resolve() not in path.parents or not path.is_file():
        raise HTTPException(404, "видео не найдено")
    return FileResponse(path, media_type="video/mp4", filename=name)
