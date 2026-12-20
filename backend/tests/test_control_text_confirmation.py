"""Simulate the public uiautomator2 methods. Never contact an Android device."""
import pytest

from farm.control import fallback, humanize
from farm.control import input as inp
from farm.context import DeviceContext


class Phone:
    focused = True
    content = "previous " * 12
    password = False
    class_name = "android.widget.EditText"
    resource = "demo:id/query"
    package = "demo"
    matches = 1

    def __init__(self):
        self.sent = []
        self.shells = []

    def __call__(self, **selector):
        if "focused" not in selector:
            expected = {"className": self.class_name, "packageName": self.package}
            if self.resource:
                expected["resourceId"] = self.resource
            assert selector == expected
        return self

    def info_list(self):
        return [self.info] * self.matches

    def wait(self, timeout):
        return self.focused

    @property
    def info(self):
        return dict(text="••••" if self.password else self.content,
                    password=self.password, focused=self.focused, enabled=True,
                    packageName=self.package, className=self.class_name,
                    resourceName=self.resource)

    def set_text(self, text, timeout):
        self.sent.append(("replace", text))
        self.content = text
        return True

    def clear_text(self):
        self.sent.append(("clear",))
        self.content = ""

    def send_keys(self, text, clear):
        self.sent.append(("append", text))
        self.content += text


@pytest.fixture
def phone(monkeypatch):
    phone = Phone()
    monkeypatch.setattr(fallback.u2pool, "get", lambda serial: phone)
    monkeypatch.setattr(fallback.u2pool, "drop", lambda serial: None)
    monkeypatch.setattr(inp.adb, "shell", lambda serial, cmd: phone.shells.append(cmd))
    monkeypatch.setattr(inp.time, "sleep", lambda delay: None)
    return phone


@pytest.mark.parametrize("send", [inp.text, humanize.send_text])
def test_replace_long_query_in_focused_field(phone, send):
    send("A", "Северное сияние", clear=True)
    assert phone.content == "Северное сияние"
    assert phone.sent == [("replace", "Северное сияние")]
    assert not phone.shells


@pytest.mark.parametrize("clear", [False, True])
def test_missing_focus_never_sends_or_clears(phone, clear):
    phone.focused = False
    with pytest.raises(ValueError, match="поле"):
        inp.text("A", "secret", clear=clear)
    assert not phone.sent and not phone.shells


@pytest.mark.parametrize("clear", [False, True])
def test_silent_noop_not_accepted(phone, clear):
    phone.send_keys = lambda *a, **kw: None
    phone.set_text = lambda *a, **kw: True
    with pytest.raises(ValueError, match="текст") as err:
        inp.text("A", "secret", clear=clear)
    assert "secret" not in str(err.value)
    assert not phone.shells


@pytest.mark.parametrize("send", [inp.text, humanize.send_text])
def test_lost_reply_never_replays_paste_or_prefix(phone, send, caplog):
    def interrupted(text, clear):
        phone.sent.append(text)
        raise TimeoutError("secret")
    phone.send_keys = interrupted
    with caplog.at_level("DEBUG"), pytest.raises(ValueError) as err:
        send("A", "secret")
    assert len(phone.sent) == 1 and not phone.shells
    assert "secret" not in str(err.value) + caplog.text


@pytest.mark.parametrize(("text", "clear"), [("Ёж", False), ("Ёж", True), ("100%s", False)])
def test_unsupported_adb_fallback_preserves_old_query(phone, monkeypatch, text, clear):
    monkeypatch.setattr(fallback.u2pool, "get", lambda serial: None)
    with pytest.raises(ValueError, match="uiautomator2"):
        inp.text("A", text, clear=clear)
    assert not phone.shells


@pytest.mark.parametrize("result", [False, TimeoutError()])
def test_rejected_or_uncertain_enter_stops_without_duplicate(phone, result):
    def press(key):
        phone.sent.append(key)
        if isinstance(result, Exception):
            raise result
        return result
    phone.press = press
    with pytest.raises(ValueError, match="Enter"):
        inp.key("A", "enter")
    assert phone.sent == ["enter"] and not phone.shells


@pytest.mark.parametrize("kind", ["password", "custom"])
def test_unreadable_input_keeps_the_ime_path(phone, kind):
    phone.password = kind == "password"
    if kind == "custom":
        phone.class_name = "android.webkit.WebView"
    inp.text("A", "secret", clear=True)
    assert phone.sent == [("clear",), ("append", "secret")] and not phone.shells


def test_ascii_adb_fallback_when_u2_unavailable(phone, monkeypatch):
    monkeypatch.setattr(fallback.u2pool, "get", lambda serial: None)
    inp.text("A", "new text", clear=True)
    inp.key("A", "enter")
    assert phone.shells[0][-1] == "KEYCODE_MOVE_END"
    assert "KEYCODE_DEL" in phone.shells[1]
    assert phone.shells[2:] == [["input", "text", "new%stext"], ["input", "keyevent", "KEYCODE_ENTER"]]


def test_phone_reports_duplicate_text_before_enter(phone):
    phone.content = ""
    phone.send_keys = lambda text, clear: setattr(phone, "content", text * 2)
    with pytest.raises(ValueError, match="текст"):
        inp.text("A", "термос")
    assert phone.content == "термостермос" and not phone.shells


def test_successful_typing_followed_by_enter_once(phone):
    phone.content = ""
    phone.press = lambda key: phone.sent.append(key) or True
    inp.text("A", "термос")
    inp.key("A", "enter")
    assert phone.sent == [("append", "термос"), "enter"] and not phone.shells


@pytest.mark.parametrize("resource", ["demo:id/query", None])
def test_humanized_scenario_sends_one_query_even_if_search_loses_focus(phone, resource):
    phone.content = ""
    phone.resource = resource
    def input_and_redraw(text, clear):
        assert phone.focused
        phone.sent.append(text)
        phone.content = text
        phone.focused = False
    phone.send_keys = input_and_redraw
    ctx = DeviceContext("A")
    ctx._settle = ctx._pre_action = lambda: None
    ctx.humanize()
    ctx.type("Nike")
    assert phone.sent == ["Nike"] and not phone.shells


@pytest.mark.parametrize(("actual", "matches", "package"), [
    ("N", 1, "demo"), ("Nike Air", 1, "demo"), ("Nike", 0, "demo"),
    ("Nike", 2, "demo"), ("Nike", 1, None),
])
def test_unconfirmed_search_after_redraw_cannot_pass(phone, actual, matches, package):
    phone.content = ""
    phone.package = package
    phone.matches = matches
    def redraw(text, clear):
        phone.sent.append(text)
        phone.content = actual
        phone.focused = False
    phone.send_keys = redraw
    with pytest.raises(ValueError):
        humanize.send_text("A", "Nike")
    assert phone.sent == ["Nike"] and not phone.shells


def test_stale_node_while_brand_results_refresh_only_retries_read(phone):
    phone.content = ""
    phone.resource = None
    snapshots = iter([RuntimeError("stale"), [], [{"text": "Nike", "focused": False}]])
    def read():
        value = next(snapshots)
        if isinstance(value, Exception):
            raise value
        return value
    phone.info_list = read
    humanize.send_text("A", "Nike")
    assert phone.sent == [("append", "Nike")] and not phone.shells
    assert next(snapshots, None) is None
