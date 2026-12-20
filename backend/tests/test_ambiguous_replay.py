"""Ambiguity must not trigger recovery gestures, scrolling or weaker fallbacks."""
from types import SimpleNamespace

import pytest

from farm import config, resolve
from farm.context import AmbiguousTarget, DeviceContext, HOLD_RETRY


ID = {"resourceId": "app:id/go"}
BUTTON = '<node resource-id="app:id/go" text="Go" clickable="true" bounds="[10,40][80,60]"/>'
OTHER = BUTTON.replace("[10,40][80,60]", "[10,80][80,100]")
ROOT = '<hierarchy><node resource-id="box" bounds="[0,0][100,200]">{}</node></hierarchy>'
BOUNDS = {"left": 10, "right": 80, "top": 40, "bottom": 60}


class Phone(DeviceContext):
    size = (100, 200)
    count = 2
    xml = ROOT.format(BUTTON + OTHER)

    def __init__(self):
        super().__init__("fake")
        self.sent = []
        self.reads = 0

    def _settle(self, *args):
        pass

    def _rescue(self):
        pytest.fail("Ambiguity is not a missing element")

    def scroll_down(self, *args):
        pytest.fail("Unexpected scroll")

    def dump_hierarchy(self):
        return self.xml

    def tap(self, x, y):
        self.sent.append((x, y))

    def find(self, timeout=0, **selector):
        def read():
            self.reads += 1
            return [{"bounds": BOUNDS}] * self.count
        return SimpleNamespace(selector=selector, info={"bounds": BOUNDS}, info_list=read,
                               click=lambda: self.sent.append("clicked"))


@pytest.fixture
def phone(monkeypatch):
    monkeypatch.setattr(config, "TAPCHECK", False)
    monkeypatch.setattr(config, "HOLD", True)
    monkeypatch.setattr(resolve.ocr_mod, "backend", lambda: pytest.fail("unexpected OCR"))
    return Phone()


def test_duplicate_blocks_scroll_fallback_and_automatic_retries(phone):
    def run():
        phone.click_target(sel=[ID, {"text": "Go"}], text=["Go"], img="go.png",
                           at=(0.2, 0.3), scroll_until=("down", 3), timeout=0)
    with pytest.raises(AmbiguousTarget) as error:
        phone.attempt(run, optional=True, retries=2, delay=0)
    assert error.value.miss and error.value.failure_kind == "ambiguous_target"
    assert phone.reads == 1 and not phone.sent


def test_manual_retry_rechecks_and_sends_only_one_tap(phone):
    def decide(message):
        assert "несколько" in message
        phone.count = 1
        phone.xml = ROOT.format(BUTTON)
        return HOLD_RETRY
    phone._hold = decide
    phone.click_target(sel=[ID], timeout=0)
    assert phone.reads == 2 and phone.sent == [(0.45, 0.25)]


@pytest.mark.parametrize("method", ["click", "click_any", "click_if_exists"])
def test_direct_selectors_and_guard_actions_cannot_choose_first(phone, method):
    with pytest.raises(AmbiguousTarget):
        if method == "click_any":
            phone.click_any(ID, {"text": "Go"}, timeout=0)
        else:
            getattr(phone, method)(**ID, timeout=0)
    assert phone.reads == 1 and not phone.sent


def test_explicit_instance_preserved(phone):
    phone.click_target(sel=[dict(ID, instance=0)], timeout=0)
    assert phone.reads == 0 and phone.sent == [(0.45, 0.25)]


def test_duplicate_scoped_targets_and_anchors_block_relative_point(phone):
    with pytest.raises(AmbiguousTarget):
        phone.click_target(sel=[ID], within={"resourceId": "box"}, at_rel=(0.4, 0.1), timeout=0)
    with pytest.raises(AmbiguousTarget):
        phone.click(near=ID, text="Go", timeout=0)
    assert not phone.sent


def test_missing_id_does_not_select_first_of_two_identical_labels(phone):
    phone.find = lambda *a, **k: None
    with pytest.raises(AmbiguousTarget):
        phone.click_target(sel=[ID], text=["Go"], at=(0.1, 0.2), timeout=0)
    assert not phone.sent


def test_fully_covered_target_never_uses_unsafe_center(phone, monkeypatch):
    monkeypatch.setattr(config, "TAPCOVER", True)
    phone.count = 1
    phone.xml = ROOT.format(BUTTON + '<node clickable="true" bounds="[0,0][100,200]"/>')
    with pytest.raises(AmbiguousTarget):
        phone.click_target(sel=[ID], timeout=0)
    assert not phone.sent


def test_watcher_reads_same_source_and_ignores_duplicate_buttons(phone, monkeypatch):
    Watcher = pytest.importorskip("uiautomator2.watcher").Watcher
    monkeypatch.setattr(Watcher, "start", lambda self: None)
    monkeypatch.setattr(type(phone), "d", object())
    phone.watch_popups("OK")
    callback = phone._popup_watcher._watchers[0]["callback"]
    button = SimpleNamespace(click=lambda: phone.sent.append("clicked"))
    selector = SimpleNamespace(all=lambda source: [button] * source)
    callback(selector, source=2)
    assert not phone.sent
    callback(selector, source=1)
    assert phone.sent == ["clicked"]
    phone._stop_popup_watcher()


@pytest.mark.parametrize("route", ["u2", "direct", "guard", "scoped", "text", "recovered"])
def test_modal_blocks_single_background_button_even_if_unique(phone, route, monkeypatch):
    from farm.ui import tree
    monkeypatch.setattr(config, "TAPCOVER", False)
    phone.count = 1
    phone.xml = ROOT.format(BUTTON + '<node class="android.app.AlertDialog" bounds="[0,70][100,200]">'
                           '<node text="Close" clickable="true" bounds="[10,80][80,100]"/></node>')
    with pytest.raises(AmbiguousTarget, match="окном"):
        if route == "u2":
            phone.click_target(sel=[ID], at=(0.3, 0.3), timeout=0)
        elif route == "direct":
            phone.click(**ID, timeout=0)
        elif route == "guard":
            phone.click_if_exists(**ID, timeout=0)
        elif route == "scoped":
            phone.click_target(sel=[ID], within={"resourceId": "box"}, timeout=0)
        elif route == "text":
            phone.click_target(text=["Go"], timeout=0)
        else:
            resolve._recovered_hit(phone, tree.parse(phone.xml, *phone.size), "stamp", [ID], [])
    assert not phone.sent


def test_modal_does_not_block_own_unique_target(phone):
    phone.count = 1
    phone.xml = ROOT.format('<node class="android.app.AlertDialog" bounds="[0,0][100,200]">'
                            + BUTTON + '</node>')
    phone.click_target(sel=[ID], timeout=0)
    assert phone.sent == [(0.45, 0.25)]


def test_default_watcher_only_handles_system_permission_buttons(phone, monkeypatch):
    Watcher = pytest.importorskip("uiautomator2.watcher").Watcher
    monkeypatch.setattr(Watcher, "start", lambda self: None)
    monkeypatch.setattr(type(phone), "d", object())
    phone.watch_popups()
    rules = {r["xpaths"][0]: r["callback"] for r in phone._popup_watcher._watchers}
    assert not set(rules).intersection({"OK", "ОК", "Принять", "Хорошо"})
    package = "com.android.permissioncontroller"
    attrs = {"package": "shop", "resource-id": f"{package}:id/permission_allow_button"}
    button = SimpleNamespace(click=lambda: phone.sent.append("clicked"), attrib=attrs)
    selector = SimpleNamespace(all=lambda source: [button])
    rules["Разрешить"](selector)
    attrs.update({"package": package, "resource-id": "android:id/button1"})
    rules["Разрешить"](selector)
    assert not phone.sent
    attrs["resource-id"] = f"{package}:id/permission_allow_button"
    rules["Разрешить"](selector)
    assert phone.sent == ["clicked"]
    phone._stop_popup_watcher()
