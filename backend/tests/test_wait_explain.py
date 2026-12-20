"""Screen conditions and transport timeouts have different operator actions."""
import pytest

from farm.context import DeviceContext, StepFailed
from farm.explain import explain


def test_missing_wb_feed_is_a_screen_wait_timeout():
    info = explain("StepFailed: не дождался: «mainContentList» не появится за 3 с")
    assert info["kind"] == "timeout" and info["timeout"] is True
    assert info["wait_kind"] == "wait"
    assert info["title"] == "Элемент не появился за 3 с"
    assert "условие поиска" in info["hint"]
    assert "mainContentList" not in str(info)


@pytest.mark.parametrize("gone", [False, True])
def test_real_wait_messages_do_not_echo_or_classify_the_selector(monkeypatch, gone):
    ctx = DeviceContext("test", logger=lambda _: None)
    monkeypatch.setattr(ctx, "_wait_features", lambda *_: gone)
    monkeypatch.setattr(ctx, "_situation_probe", lambda *_: False)
    wait = ctx.wait_for_gone if gone else ctx.wait_for
    sensitive = "offline, блок «PRIVATE» не исчезнет за 42 с\nне найден элемент PRIVATE за 12 с"
    with pytest.raises(StepFailed) as err:
        wait([{"text": sensitive}, {"resourceId": "PRIVATE_ID"}], timeout=0)
    for msg in (str(err.value), "StepFailed: " + str(err.value)):
        info = explain(msg)
        assert info["kind"] == "timeout" and info["timeout"] is True
        assert info["wait_kind"] == ("wait_gone" if gone else "wait")
        assert info["title"] == ("Элемент не исчез за 0 с" if gone else "Элемент не появился за 0 с")
        assert "PRIVATE" not in str(info)


def test_wait_gone_preserves_fractional_deadline_and_specific_guidance():
    info = explain("не дождался: «PRIVATE» не исчезнет за 2.5 с")
    assert info["title"] == "Элемент не исчез за 2.5 с"
    assert "закрывается" in info["hint"]
    assert "PRIVATE" not in str(info)


@pytest.mark.parametrize("message,kind", [
    ("AdbError: adb таймаут: shell input text PRIVATE", "device"),
    ("ReadTimeout: PRIVATE", "other"),
    ("TimeoutExpired: не дождался: «PRIVATE» не появится за 3 с", "other"),
    ("TimeoutError: PRIVATE", "other"),
    ("ConnectTimeout: PRIVATE", "other"),
    ("StepFailed: не дождался: «offline PRIVATE", "other"),
])
def test_transport_or_incomplete_errors_are_not_screen_timeouts(message, kind):
    info = explain(message)
    assert info["kind"] == kind and info["timeout"] is False
    assert "wait_kind" not in info and "PRIVATE" not in str(info)


@pytest.mark.parametrize("kind", ["resume_guarded", "operation_uncertain", "operation_unavailable"])
def test_explicit_recovery_guard_takes_precedence_over_wait_words(kind):
    info = explain("StepFailed: не дождался: «PRIVATE» не появится за 3 с", kind=kind)
    assert info["kind"] == kind and info["timeout"] is False
    assert "wait_kind" not in info and "PRIVATE" not in str(info)
