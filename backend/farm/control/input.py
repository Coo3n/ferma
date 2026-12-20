"""Ввод: касания, жесты, текст, аппаратные клавиши."""
from __future__ import annotations

import base64
import re
import shlex
import time
import xml.etree.ElementTree as ET

from .. import adb
from ..devices import pool as u2pool
from ..text_methods import AccountValue, check_method
from .fallback import InputRejected, via_u2
from .geometry import to_pixels
from .path import validate_swipe

KEYCODES = {
    "back": "KEYCODE_BACK",
    "home": "KEYCODE_HOME",
    "recents": "KEYCODE_APP_SWITCH",
    "power": "KEYCODE_POWER",
    "enter": "KEYCODE_ENTER",
    "delete": "KEYCODE_DEL",
    "tab": "KEYCODE_TAB",
    "up": "KEYCODE_DPAD_UP",
    "down": "KEYCODE_DPAD_DOWN",
    "left": "KEYCODE_DPAD_LEFT",
    "right": "KEYCODE_DPAD_RIGHT",
    "volume_up": "KEYCODE_VOLUME_UP",
    "volume_down": "KEYCODE_VOLUME_DOWN",
    "menu": "KEYCODE_MENU",
    "search": "KEYCODE_SEARCH",
    "camera": "KEYCODE_CAMERA",
    "wake": "KEYCODE_WAKEUP",
    "sleep": "KEYCODE_SLEEP",
}

_CLEAR_PRESSES = 60


def tap(serial: str, x: float, y: float) -> None:
    ax, ay = to_pixels(serial, x, y)
    if via_u2(serial, lambda d: d.click(ax, ay)):
        return
    adb.shell(serial, ["input", "tap", str(ax), str(ay)])


def double_tap(serial: str, x: float, y: float) -> None:
    """Двойной тап. u2 делает его одним жестом с родным интервалом; запасной
    путь — два тапа через adb с паузой 80 мс (короче порога двойного нажатия
    Android, длиннее — приложение прочло бы два одиночных)."""
    ax, ay = to_pixels(serial, x, y)
    if via_u2(serial, lambda d: d.double_click(ax, ay)):
        return
    adb.shell(serial, ["input", "tap", str(ax), str(ay)])
    time.sleep(0.08)
    adb.shell(serial, ["input", "tap", str(ax), str(ay)])


def long_tap(serial: str, x: float, y: float, duration: float = 0.8) -> None:
    ax, ay = to_pixels(serial, x, y)
    if via_u2(serial, lambda d: d.long_click(ax, ay, duration)):
        return
    adb.shell(serial, ["input", "swipe", str(ax), str(ay), str(ax), str(ay),
                       str(int(duration * 1000))])


def swipe(serial: str, x1: float, y1: float, x2: float, y2: float,
          duration: float = 0.25, path=None) -> None:
    if path is not None:
        points = validate_swipe(x1, y1, x2, y2, duration, path)
        pixels = [to_pixels(serial, x, y) for x, y in points]
        # u2 задаёт длительность каждого отрезка, а не всего пути. Шаг Android — 5 мс.
        interval = max(0.005, duration / (len(points) - 1))
        if not _send_once(serial, lambda d: d.swipe_points(pixels, duration=interval),
                          "Телефон не подтвердил свайп. Проверьте экран перед повтором."):
            raise InputRejected("Для свайпа по траектории нужен uiautomator2.")
        return
    ax1, ay1 = to_pixels(serial, x1, y1)
    ax2, ay2 = to_pixels(serial, x2, y2)
    if via_u2(serial, lambda d: d.swipe(ax1, ay1, ax2, ay2, duration)):
        return
    adb.shell(serial, ["input", "swipe", str(ax1), str(ay1), str(ax2), str(ay2),
                       str(int(duration * 1000))])


def _send_once(serial, send, message):
    """Запасной путь разрешён только если клиента u2 не было до отправки."""
    def attempt(device):
        try:
            if send(device) is False:
                raise InputRejected(message)
        except InputRejected:
            raise
        except Exception:
            # В ошибке RPC бывает исходная строка. Даже debug-лог её не получает.
            u2pool.drop(serial)
            raise InputRejected(message) from None

    return via_u2(serial, attempt)


def _clipboard_allowed(device, info):
    """Некоторые версии u2 отдают признак пароля только в XML."""
    if "password" in info:
        return info["password"] is False
    root = ET.fromstring(device.dump_hierarchy())
    fields = [node for node in root.iter("node") if node.get("focused") == "true"]
    if len(fields) != 1 or fields[0].get("password") != "false":
        return False
    return all(not info.get(key) or fields[0].get(attr) == info[key]
               for key, attr in (("className", "class"), ("packageName", "package"),
                                 ("resourceName", "resource-id")))


def _focused_edit(device, method):
    """Привязываемся к обычному EditText. У нестандартных полей оставляем IME."""
    if not callable(device):
        if method != "auto":
            raise InputRejected("Не удалось определить поле ввода на телефоне.")
        return None, None
    field = device(focused=True)
    if not field.wait(timeout=0.25):
        raise InputRejected("Нажмите на поле ввода на экране телефона.")
    before = field.info
    if method == "clipboard" and not _clipboard_allowed(device, before):
        raise InputRejected("Буфер недоступен для пароля или непроверенного поля ввода.")
    if before.get("enabled") is False or before.get("editable") is False:
        raise InputRejected("Выберите доступное поле ввода на телефоне.")
    if (before.get("className") != "android.widget.EditText" or before.get("password")
            or "text" not in before):
        return None, None
    selector = {}
    for key, prop in (("className", "className"), ("packageName", "packageName"),
                      ("resourceId", "resourceName")):
        if before.get(prop):
            selector[key] = before[prop]
    return selector, before.get("text") or ""


def _read_edit(device, selector, target):
    """Поиск может снять фокус при обновлении выдачи. Ищем без фильтра по тексту."""
    if not selector.get("packageName"):
        return target.info if target.wait(timeout=0) else None
    fields = device(**selector)
    if hasattr(fields, "info_list"):
        matches = fields.info_list()
    else:
        matches = [fields.info] if fields.count == 1 else []
    if len(matches) > 1:
        focused = [field for field in matches if field.get("focused")]
        if len(focused) == 1:
            return focused[0]
        raise InputRejected("На экране несколько похожих полей. Проверьте ввод текста.")
    return matches[0] if matches else None


_KEYBOARD_PACKAGE = "com.github.uiautomator"
_KEYBOARD_ID = _KEYBOARD_PACKAGE + "/.AdbKeyboard"


def _keyboard_input(device, value, clear, target, *, automatic=False):
    # Встроенный send_keys может установить IME, использовать буфер или
    # повторить ввод после таймаута. Явный режим этого не допускает.
    installed = getattr(device, "is_input_ime_installed", None)
    if not installed or not installed():
        if automatic:
            raise InputRejected("Для дописывания нужна AdbKeyboard. Выберите «Заменить» или «Буфер Android».")
        raise InputRejected("Клавиатура AdbKeyboard не установлена. Выберите «Прямой ввод».")
    previous = device.current_ime()
    if not previous or previous == "null":
        raise InputRejected("Не удалось определить текущую клавиатуру телефона.")
    shell = device.adb_device.shell2

    def broadcast(action, *args):
        # Ограничиваем получателя. Обёртка u2.shell пишет команду в debug-лог.
        result = shell(["am", "broadcast", "-a", action, "-p", _KEYBOARD_PACKAGE, *args], timeout=10)
        if result.returncode or not re.search(r"\bresult=-1\b", result.output):
            raise InputRejected("Клавиатура не подтвердила ввод. Проверьте поле на телефоне.")

    switch = previous != _KEYBOARD_ID
    try:
        if switch:
            shell(["ime", "set", _KEYBOARD_ID], timeout=5)
            if device.current_ime() != _KEYBOARD_ID:
                raise InputRejected("Не удалось выбрать AdbKeyboard. Проверьте настройки клавиатуры.")
        if target is not None and not target.wait(timeout=0):
            raise InputRejected("Фокус изменился. Выберите поле ввода на телефоне.")
        if clear:
            broadcast("ADB_KEYBOARD_CLEAR_TEXT")
        if value:
            broadcast("ADB_KEYBOARD_INPUT_TEXT", "--es", "text", base64.b64encode(value.encode()).decode())
    finally:
        if switch and device.current_ime() == _KEYBOARD_ID:
            shell(["ime", "set", previous], timeout=5)


def _clipboard_input(device, value, clear, target):
    paste = getattr(device.jsonrpc, "pasteClipboard", None)
    if not callable(paste):
        raise InputRejected("Недоступна вставка из буфера Android.")
    def commit(matches, insert):
        field = target if target is not None else device(focused=True)
        if not field.wait(timeout=0) or not _clipboard_allowed(device, field.info):
            raise InputRejected("Фокус изменился. Проверьте поле на телефоне.")
        if value and not matches():
            raise InputRejected("Не удалось записать текст в буфер Android.")
        if clear and field.set_text("", timeout=0) is False:
            raise InputRejected("Телефон отклонил очистку поля.")
        if value:
            if clear and (not field.wait(timeout=0) or not _clipboard_allowed(device, field.info)
                          or not matches()):
                raise InputRejected("Поле или буфер Android изменились. Проверьте телефон.")
            if insert() is False:
                raise InputRejected("Телефон отклонил вставку из буфера Android.")

    if value:
        device.clipboard = value
        readback = device.clipboard
        if readback is None:
            # Android может не давать u2 читать буфер. Переключаем только
            # канал записи до первого paste, саму вставку не повторяем.
            from .clipboard import verified_clipboard
            with verified_clipboard(device, value) as matches:
                commit(matches, lambda: device.press(279))  # KEYCODE_PASTE
            return
        if readback != value:
            raise InputRejected("Не удалось записать текст в буфер Android.")
    commit(lambda: device.clipboard == value, paste)


def _send_text_via_u2(device, value: str, clear: bool, typing=None, method="auto") -> None:
    selector, previous = _focused_edit(device, method)
    target = device(focused=True, **selector) if selector else None
    if method == "keyboard":
        _keyboard_input(device, value, clear, target)
    elif method == "clipboard":
        _clipboard_input(device, value, clear, target)
    elif clear and target is not None:
        # Один запрос к исходному полю вместо раздельных очистки и вставки.
        if target.set_text(value, timeout=0) is False:
            raise InputRejected("Телефон отклонил замену текста. Проверьте поле ввода.")
    elif callable(getattr(device, "is_input_ime_installed", None)):
        # u2.send_keys при отсутствии IME может сам скопировать строку в
        # буфер Android. Разрешаем такое только в явном режиме clipboard.
        if target is not None and not previous:
            if target.set_text(value, timeout=0) is False:
                raise InputRejected("Телефон отклонил ввод текста. Проверьте поле ввода.")
        else:
            _keyboard_input(device, value, clear, target, automatic=True)
    else:
        if clear and device.clear_text() is False:
            raise InputRejected("Не удалось очистить поле на телефоне.")
        # Поиск перестраивает экран уже после первой буквы. Даже в режиме
        # humanize передаём весь запрос в EditText одним вызовом.
        if typing and target is None:
            typing(device)
        elif value and device.send_keys(value, clear=False) is False:
            raise InputRejected("Телефон отклонил ввод текста. Проверьте поле ввода.")
    if target is None:
        return
    # Обновление accessibility может отстать от IME. Повторяем только чтение.
    for delay in (0, 0.08, 0.16, 0.32, 0.48):
        if delay:
            time.sleep(delay)
        # Между wait и info фокус может исчезнуть. Читаем одним снимком.
        try:
            info = _read_edit(device, selector, target)
        except InputRejected:
            raise
        except Exception:
            # При перестроении Android может вернуть устаревший узел.
            continue
        if not info or info.get("password") or "text" not in info:
            continue
        actual = info.get("text") or ""
        if clear and actual == value:
            return
        # Поле с подсказкой или выделенным запросом могло заменить старую строку.
        if not clear and actual != previous and actual in (value, previous + value):
            return
        if not clear and info.get("focused") and len(actual) == len(previous) + len(value) and value in actual:
            return
    raise InputRejected("Не удалось подтвердить текст. Проверьте поле на телефоне.")


def text(serial: str, value: str, clear: bool = False, *, method="auto", _typing=None) -> None:
    """Ввод текста. Юникод и кириллицу умеет только u2, `adb input text` — нет."""
    check_method(method, account=isinstance(value, AccountValue))
    if not isinstance(value, str):
        raise ValueError("Для ввода нужна строка.")
    if not value and not clear:
        return
    if _send_once(serial, lambda d: _send_text_via_u2(d, value, clear, _typing, method),
                  "Не удалось подтвердить ввод текста. Проверьте поле на телефоне."):
        return
    if method != "auto":
        raise InputRejected("Для выбранного способа ввода нужен uiautomator2. Проверьте подключение.")
    if not value.isascii() or (value and not value.isprintable()) or "%s" in value:
        raise InputRejected("Для ввода этого текста нужен uiautomator2. "
                            "Проверьте подключение телефона.")
    if clear:
        adb.shell(serial, ["input", "keyevent", "KEYCODE_MOVE_END"])
        adb.shell(serial, "input keyevent " + " ".join(["KEYCODE_DEL"] * _CLEAR_PRESSES))
    if value:
        _input_text(serial, value.replace(" ", "%s"))


def _input_text(serial: str, value: str) -> None:
    """`input text` через shell телефона: строка одним аргументом в кавычках.

    adb склеивает аргументы через пробел и отдаёт их sh на телефоне, так что
    & ; $ ` в пароле из accounts.json иначе стали бы командами. Текст ошибки
    adb содержит всю команду — значение из него вырезается, чтобы пароль не
    уехал в журнал задачи.
    """
    quoted = shlex.quote(value)
    try:
        adb.shell(serial, ["input", "text", quoted])
    except adb.AdbError as e:
        msg = str(e)
        for secret in {quoted, value}:
            if secret:
                msg = msg.replace(secret, "***")
        raise adb.AdbError(msg) from None


# Имя клавиши уходит в sh телефона (`input keyevent …`): «KEYCODE_HOME; reboot»
# раньше проходило проверку префикса и исполнялось целиком.
_KEYCODE_RE = re.compile(r"KEYCODE_[A-Z0-9_]{1,40}")


def _keycode(name: str) -> str:
    name = str(name or "")
    code = KEYCODES.get(name.lower())
    if code:
        return code
    if _KEYCODE_RE.fullmatch(name.upper()):
        return name.upper()
    raise ValueError(f"неизвестная клавиша: {name}")


# Имена, которые u2.press понимает сам. Неизвестное имя агент молча
# игнорирует (возвращает false без ошибки) — так «Недавние» ничего не делали.
_U2_PRESS = {
    "back": "back", "home": "home", "recents": "recent", "enter": "enter",
    "delete": "delete", "up": "up", "down": "down", "left": "left",
    "right": "right", "menu": "menu", "search": "search", "camera": "camera",
    "power": "power", "volume_up": "volume_up", "volume_down": "volume_down",
}


def _u2_key_name(name: str) -> str | None:
    return _U2_PRESS.get(str(name or "").lower())


def key(serial: str, name: str) -> None:
    code = _keycode(name)
    short = _u2_key_name(name)
    if short == "enter":
        if _send_once(serial, lambda d: d.press(short),
                      "Телефон не подтвердил Enter. Проверьте результат на экране."):
            return
    elif short and via_u2(serial, lambda d: d.press(short)):
        return
    adb.shell(serial, ["input", "keyevent", code])


def wake(serial: str) -> None:
    adb.shell(serial, ["input", "keyevent", "KEYCODE_WAKEUP"])


def unlock(serial: str, pin: str | None = None) -> None:
    """Разбудить и смахнуть шторку блокировки. С PIN — ввести его."""
    wake(serial)
    time.sleep(0.4)
    swipe(serial, 0.5, 0.8, 0.5, 0.2, 0.2)
    if not pin:
        return
    time.sleep(0.6)
    _input_text(serial, str(pin))
    adb.shell(serial, ["input", "keyevent", "KEYCODE_ENTER"])
