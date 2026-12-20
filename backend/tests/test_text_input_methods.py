"""Explicit Android input methods. No device, service or adb process."""
import base64
from types import SimpleNamespace

import pytest

from farm.api import screen
from farm.context import DeviceContext
from farm.control import input as inp
from farm.devices import pool
from farm.recorder import codegen, steps, validate


class Phone:
    value = "old query"
    password = False
    installed = True
    ime = "old/.Keyboard"
    buffer = ""
    focused = True

    def __init__(self):
        self.events = []
        self.adb_device = self
        self.jsonrpc = self

    def __call__(self, **selector):
        return self

    def wait(self, timeout):
        return self.focused

    @property
    def info(self):
        result = dict(text=self.value, className="android.widget.EditText",
                      packageName="demo", enabled=True, focused=self.focused)
        if self.password is not None:
            result["password"] = self.password
        return result

    def info_list(self):
        return [self.info]

    def set_text(self, text, timeout):
        self.events.append(("set", text))
        self.value = text
        return True

    def send_keys(self, text, clear):
        pytest.fail("explicit input must never use automatic transport")

    def is_input_ime_installed(self):
        return self.installed

    def current_ime(self):
        return self.ime

    def shell2(self, args, timeout):
        if args[:2] == ["ime", "set"]:
            self.ime = args[2]
            self.events.append(("ime", self.ime))
        else:
            assert args[:3] == ["am", "broadcast", "-a"]
            assert args[4:6] == ["-p", "com.github.uiautomator"]
            if args[3] == "ADB_KEYBOARD_CLEAR_TEXT":
                self.events.append(("clear",))
                self.value = ""
            else:
                assert args[3] == "ADB_KEYBOARD_INPUT_TEXT"
                text = base64.b64decode(args[-1]).decode()
                self.events.append(("type", text))
                self.value += text
        return SimpleNamespace(returncode=0, output="Broadcast completed: result=-1")

    @property
    def clipboard(self):
        return self.buffer

    @clipboard.setter
    def clipboard(self, value):
        self.events.append(("clipboard", value))
        self.buffer = value

    def pasteClipboard(self):
        self.events.append(("paste",))
        self.value += self.buffer
        return True


@pytest.fixture
def phone(monkeypatch):
    phone = Phone()
    monkeypatch.setattr(pool, "get", lambda s: phone)
    monkeypatch.setattr(pool, "drop", lambda s: None)
    monkeypatch.setattr(inp.adb, "shell", lambda *a, **k: pytest.fail("unexpected adb fallback"))
    monkeypatch.setattr(DeviceContext, "_settle", lambda self: None)
    monkeypatch.setattr(DeviceContext, "_pre_action", lambda self: None)
    return phone


@pytest.mark.parametrize("method", ["clipboard", "keyboard"])
@pytest.mark.parametrize("live", [True, False])
def test_record_and_run_identical_method(phone, method, live):
    args = {"method": method, "clear": True, "value": "Термос №2"}
    if live:
        screen._text("A", dict(type="text", **args))
    else:
        meta = {"name": "Search", "human": True, "watch_popups": False}
        raw = {"kind": "type", "args": args}
        assert validate.validate({"meta": meta, "steps": [raw]})["ok"]
        step = steps.normalize_step(raw)
        assert step["args"] == args
        namespace = {}
        exec(codegen.render(meta, {}, [step]), namespace)
        namespace["run"](DeviceContext("A"))
    assert phone.value == args["value"]
    if method == "clipboard":
        assert phone.events == [("clipboard", phone.value), ("set", ""), ("paste",)]
    else:
        assert phone.events == [("ime", inp._KEYBOARD_ID), ("clear",),
                                ("type", phone.value), ("ime", "old/.Keyboard")]


@pytest.mark.parametrize("method", [None, "", [], "key", "auto "])
def test_unknown_mode_is_never_auto(phone, method):
    args = {"value": "x", "method": method}
    payload = {"meta": {"name": "test"}, "steps": [{"kind": "type", "args": args}]}
    assert validate.validate(payload)["errors"][0]["step"] == 0
    with pytest.raises(ValueError):
        screen._text("A", args)
    with pytest.raises(ValueError):
        DeviceContext("A").type("x", method=method)
    with pytest.raises(ValueError):
        inp.text("A", "x", method=method)
    assert not phone.events


@pytest.mark.parametrize("field", ["password", "login", "phone"])
def test_account_values_blocked_before_clipboard_write(phone, field):
    args = {"account": "vk", "field": field, "value": "x", "method": "clipboard"}
    with pytest.raises(steps.StepError):
        steps.normalize_step({"kind": "type", "args": args})
    with pytest.raises(ValueError):
        screen._text("A", args)
    ctx = DeviceContext("A")
    ctx._bound_account = lambda platform: {field: "secret"}
    with pytest.raises(ValueError):
        ctx.type(ctx.account("vk")[field], method="clipboard")
    assert not phone.events


@pytest.mark.parametrize("method", ["keyboard", "clipboard"])
def test_no_u2_no_fallback(phone, method, monkeypatch):
    monkeypatch.setattr(pool, "get", lambda s: None)
    with pytest.raises(ValueError, match="uiautomator2"):
        inp.text("A", "hello", True, method=method)
    assert not phone.events


def test_no_ime_preserves_previous_text(phone):
    phone.installed = False
    with pytest.raises(ValueError, match="AdbKeyboard"):
        inp.text("A", "new", True, method="keyboard")
    assert not phone.events and phone.value == "old query"


@pytest.mark.parametrize("password", [True, None])
def test_password_or_unknown_never_touches_clipboard(phone, password):
    phone.password = password
    phone.dump_hierarchy = lambda: '<hierarchy><node focused="true" password="true"/></hierarchy>'
    with pytest.raises(ValueError, match="пароля"):
        inp.text("A", "sensitive", True, method="clipboard")
    assert not phone.events and phone.value == "old query"


def test_failed_clipboard_readback_before_clear(phone, monkeypatch):
    prop = Phone.clipboard.getter(lambda self: "different")
    monkeypatch.setattr(Phone, "clipboard", prop)
    with pytest.raises(ValueError, match="буфер"):
        inp.text("A", "new", True, method="clipboard")
    assert phone.events == [("clipboard", "new")] and phone.value == "old query"


def test_timeout_never_repeats_paste(phone):
    def uncertain():
        phone.events.append(("paste",))
        raise TimeoutError("secret")
    phone.pasteClipboard = uncertain
    with pytest.raises(ValueError) as err:
        inp.text("A", "secret", method="clipboard")
    assert "secret" not in str(err.value)
    assert phone.events == [("clipboard", "secret"), ("paste",)]


def test_keyboard_rejection_does_not_repeat_and_restores_ime(phone):
    original = phone.shell2
    def reject(args, timeout):
        response = original(args, timeout)
        if args[0] == "am":
            response.output = "Broadcast completed: result=0"
        return response
    phone.shell2 = reject
    with pytest.raises(ValueError, match="Клавиатура"):
        inp.text("A", "hello", method="keyboard")
    assert phone.events == [("ime", inp._KEYBOARD_ID), ("type", "hello"), ("ime", "old/.Keyboard")]


def test_unreadable_u2_clipboard_requires_matching_scrcpy_before_paste(phone, monkeypatch):
    from contextlib import contextmanager
    from farm.control import clipboard
    monkeypatch.setattr(Phone, 'clipboard', Phone.clipboard.getter(lambda _: None))
    allow = False
    @contextmanager
    def verified(d, value):
        assert d is phone and value == " синий"
        yield lambda: allow
    monkeypatch.setattr(clipboard, "verified_clipboard", verified)
    def press(code):
        phone.events.append(("press", code))
        phone.value += phone.buffer
    phone.press = press
    phone.value = "рюкзак"
    with pytest.raises(ValueError):
        inp.text("A", " синий", True, method="clipboard")
    assert phone.value == "рюкзак"
    allow = True
    inp.text("A", " синий", method="clipboard")
    assert phone.value == "рюкзак синий"
    assert phone.events == [("clipboard", " синий")]*2 + [("press", 279)]


def test_scrcpy_clipboard_ack_and_exact_readback():
    from farm.control.clipboard import _store
    import struct
    class Wire:
        def __init__(self):
            self.sent = []
            self.data = struct.pack(">BQBI", 1, 1, 0, 2) + "я".encode()
        def sendall(self, data):
            self.sent.append(data)
        def recv(self, size):
            byte,self.data=self.data[:1],self.data[1:]
            return byte
    s = Wire()
    assert _store(s, "я")()
    assert s.sent == [struct.pack(">BQBI", 9, 1, 0, 2) + "я".encode(), bytes([8, 0])]
    s = Wire()
    assert not _store(s, "а")()


@pytest.mark.parametrize("human", [False, True])
def test_direct_input_never_touches_android_clipboard(phone, human):
    phone.ime = inp._KEYBOARD_ID
    phone.value = ""
    ctx = DeviceContext("A")
    if human:
        ctx.humanize()
    ctx.type("сумка")
    ctx.type(" синяя")
    assert phone.value == "сумка синяя"
    assert phone.events == [("set", "сумка"), ("type", " синяя")]


def test_no_implicit_paste_when_keyboard_is_missing(phone):
    phone.installed = False
    with pytest.raises(ValueError, match="AdbKeyboard"):
        inp.text("A", "строка")
    assert phone.events == []
    inp.text("A", "строка", clear=True)
    assert phone.events == [("set", "строка")]
