"""Only synthetic screen reads and intercepted input. No device or network."""
from types import SimpleNamespace

import pytest

from farm import config, control, resolve
from farm.context import Cancelled, DeviceContext, StepFailed, TapUncertain

EMPTY = "<hierarchy/>"
BUTTON = '<node text="Открыть" resource-id="open" bounds="[100,700][300,780]"/>'
SCREEN = f'<hierarchy><node resource-id="box" bounds="[0,0][1000,2000]">{BUTTON}</node></hierarchy>'


class Phone(DeviceContext):
    def __init__(self):
        self.lines, self.reads, self.sent = [], [], []
        super().__init__("fake", logger=self.lines.append)
        self.frames = []

    @property
    def size(self):
        return 1000, 2000

    def dump_hierarchy(self):
        self.reads.append(1)
        frame = self.frames.pop(0)
        if isinstance(frame, Exception):
            raise frame
        return frame

    def shell(self, cmd):
        self.sent.append(cmd)

    def find(self, **kw):
        return None

    def tap(self, *args):
        pytest.fail("must not fall back to ordinary input")


@pytest.fixture
def phone(monkeypatch):
    monkeypatch.setattr(control, "to_pixels", lambda s, x, y: (round(1000*x), round(2000*y)))
    monkeypatch.setattr(resolve, "_vlm_key", lambda *args: "")
    monkeypatch.setattr(resolve, "_learned_hit", lambda *args: None)
    monkeypatch.setattr(resolve.ocr_mod, "backend", lambda: None)
    monkeypatch.setattr(config, "TAPCHECK", False)
    return Phone()


def search(phone, **kw):
    return resolve.resolve(phone, text=["Открыть"], timeout=0, blind=False, **kw)


@pytest.mark.parametrize("first", [EMPTY, "<broken", OSError("temporary")])
def test_one_fresh_observation_before_visual_fallback(phone, first, monkeypatch):
    phone.frames = [first, SCREEN, SCREEN]
    monkeypatch.setattr(resolve.ocr_mod, "backend", lambda: pytest.fail("unexpected OCR"))
    hit = search(phone)
    assert hit.layer == "tree-text" and hit.observation
    assert len(phone.reads) == 2 and not phone.sent
    phone._tap_checked(hit)
    assert phone.sent == [["input", "tap", "200", "740"]]
    assert len(phone.reads) == 3


@pytest.mark.parametrize("xml,count", [(SCREEN, 1), (SCREEN.replace("Открыть", "Другое"), 1), (EMPTY, 2)])
def test_no_extra_read_on_healthy_tree_and_cap_on_failure(phone, xml, count):
    phone.frames = [xml, xml]
    hit = search(phone)
    assert bool(hit) == (xml == SCREEN)
    assert len(phone.reads) == count
    assert not hit or not hit.observation


@pytest.mark.parametrize("button", [
    BUTTON * 2, BUTTON.replace("Открыть", "Открыть ещё"),
    BUTTON.replace("<node ", '<node enabled="false" '),
    BUTTON.replace("<node ", '<node password="true" '),
    BUTTON.replace("[100,700][300,780]", "[1100,700][1200,780]"),
])
def test_no_approximate_or_ambiguous_substitution(phone, button):
    phone.frames = [EMPTY, SCREEN.replace(BUTTON, button)]
    assert search(phone) is None
    assert not phone.sent


def test_recovery_keeps_scope_and_blocks_repeat_for_unchanged_screen(phone, monkeypatch):
    phone.frames = [EMPTY, SCREEN, SCREEN]
    hit = search(phone, sel=[{"resourceId": "open"}], within={"resourceId": "box"})
    assert hit.layer == "selector" and hit.observation
    monkeypatch.setattr(config, "TAPCHECK", True)
    monkeypatch.setattr(phone, "_probe", lambda: ("hash", None))
    monkeypatch.setattr(phone, "_tap_changed", lambda before: False)
    monkeypatch.setattr(phone, "_report_noeffect", lambda *args: None)
    phone._tap_checked(hit)
    assert len(phone.sent) == 1
    phone.frames = [EMPTY, SCREEN]
    assert search(phone, within={"resourceId": "elsewhere"}) is None


@pytest.mark.parametrize("after", [SCREEN.replace("Открыть", "Другое"), EMPTY, OSError()])
def test_changed_or_missing_screen_stops_input(phone, after):
    phone.frames = [EMPTY, SCREEN, after]
    with pytest.raises(StepFailed, match="Нажатие отменено"):
        phone._tap_checked(search(phone))
    assert not phone.sent


@pytest.mark.parametrize("frames", [[Cancelled()], [EMPTY, Cancelled()], [EMPTY, SCREEN, Cancelled()]])
def test_cancellation_reaches_caller(phone, frames):
    phone.frames = list(frames)
    with pytest.raises(Cancelled):
        phone._tap_checked(search(phone))
    assert not phone.sent


def test_recovered_tap_timeout_blocks_optional_retry(phone):
    phone.frames = [EMPTY, SCREEN, SCREEN]
    hit = search(phone)

    def timeout(cmd):
        phone.sent.append(cmd)
        raise TimeoutError()

    phone.shell = timeout
    with pytest.raises(TapUncertain):
        phone.attempt(lambda: phone._tap_checked(hit), retries=3, optional=True, delay=0)
    assert len(phone.sent) == 1 and len(phone.reads) == 3


def test_input_error_never_falls_through_to_second_click(phone, monkeypatch):
    phone.human = True
    monkeypatch.setattr(phone, "_pre_action", lambda: None)
    el = SimpleNamespace(info={"bounds": dict(left=100, top=700, right=300, bottom=780)},
                         click=lambda: pytest.fail("second click"))

    def timeout(*args):
        phone.sent.append(args)
        raise TimeoutError()

    monkeypatch.setattr(control.humanize, "tap", timeout)
    with pytest.raises(TapUncertain):
        phone.retry(lambda: phone._click_el(el), attempts=3, delay=0)
    assert len(phone.sent) == 1


def test_click_target_end_to_end_without_false_stale_selector_warning(phone):
    phone.settle = False
    phone.frames = [EMPTY, SCREEN, SCREEN]
    phone.click_target(text=["Открыть"], timeout=0)
    assert phone.sent == [["input", "tap", "200", "740"]]
    assert not phone._layer_shots
    assert any("точная цель" in line for line in phone.lines)


def test_wrong_label_blocks_id_match(phone):
    phone.frames = [EMPTY, SCREEN.replace("Открыть", "Удалить")]
    assert search(phone, sel=[{"resourceId": "open"}]) is None


def test_slow_transport_not_repeated(phone, monkeypatch):
    phone.frames = [EMPTY]
    times = iter((0.0, 5.0))
    monkeypatch.setattr(resolve, "time", SimpleNamespace(time=lambda: 0, monotonic=lambda: next(times)))
    assert search(phone) is None
    assert len(phone.reads) == 1


@pytest.mark.parametrize("action", [{"run": "solve"}, {"click": {"text": "OK"}}])
def test_guard_stops_before_next_guard_and_optional_retry(phone, action, monkeypatch):
    from farm import guards

    def timeout(*args):
        phone.sent.append(args)
        raise TimeoutError()

    phone.current_app = lambda: "demo"
    phone.exists = lambda **kwargs: True
    phone.find = lambda **kwargs: SimpleNamespace(click=timeout)
    phone.run = lambda key: phone._dispatch_click(timeout, key)
    phone.key = lambda name: pytest.fail("tried next guard after uncertain click")
    phone._guards_enabled_override = True
    monkeypatch.setattr(guards, "load", lambda pkg: [
        guards.Guard("first", [{"text": "OK"}], action, 3, "demo"),
        guards.Guard("second", [{"text": "OK"}], {"key": "back"}, 3, "demo"),
    ])
    with pytest.raises(TapUncertain):
        phone.attempt(phone._rescue, retries=2, optional=True, delay=0)
    assert len(phone.sent) == 1


@pytest.mark.parametrize("method", ["tap", "double_tap", "long_tap"])
def test_failed_dispatch_cannot_be_retried_by_parent_step(method, monkeypatch):
    sent = []
    def timeout(*args):
        sent.append(args)
        raise TimeoutError()

    ctx = DeviceContext("fake", logger=lambda msg: None)
    monkeypatch.setattr(control, method, timeout)
    with pytest.raises(TapUncertain):
        ctx.retry(lambda: getattr(ctx, method)(.1, .2), attempts=3, delay=0)
    assert len(sent) == 1


def test_text_field_focus_timeout_does_not_repeat_or_type(phone):
    def timeout():
        phone.sent.append("focus")
        raise TimeoutError()

    phone.settle = False
    phone.find = lambda **kw: SimpleNamespace(click=timeout, set_text=lambda v: pytest.fail("typed"))
    with pytest.raises(TapUncertain):
        phone.retry(lambda: phone.set_text("demo", resourceId="field"), attempts=2, delay=0)
    assert phone.sent == ["focus"]
