"""One recorded trajectory, one dispatch. All phone transports are fakes."""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, Response

from farm import control, situation_teaching
from farm.api import screen
from farm.context import DeviceContext, TapUncertain
from farm.control import geometry
from farm.control.path import validate_path
from farm.devices import pool


@pytest.fixture
def phone(monkeypatch):
    calls = []
    device = SimpleNamespace(swipe_points=lambda points, duration: calls.append((points, duration)) or True)
    monkeypatch.setattr(pool, "get", lambda s: device)
    monkeypatch.setattr(pool, "drop", lambda s: None)
    monkeypatch.setattr(geometry, "size", lambda serial: (400, 800))
    monkeypatch.setattr(screen.adb, "shell", lambda *a, **k: pytest.fail("unexpected adb fallback"))
    monkeypatch.setattr(screen, "fenced", lambda s: False)
    monkeypatch.setattr(screen, "_require_online", lambda s: None)
    monkeypatch.setattr(screen.registry, "get", lambda s: None)
    monkeypatch.setattr(situation_teaching, "has_active_session", lambda s: False)
    monkeypatch.setattr(screen.streaming, "note_action", lambda s: None)
    monkeypatch.setattr(control.humanize, "swipe", lambda *a: pytest.fail("unexpected randomization"))
    monkeypatch.setattr(DeviceContext, "_pre_action", lambda self: None)
    return device, calls


SWIPE = dict(type="swipe", x1=0, y1=1, x2=0, y2=1, duration=0.9,
             path=[[0.5, 0.25], [1, 0.75]])


@pytest.mark.parametrize("route", ["record", "play", "human"])
def test_open_and_closed_trajectory_roundtrip(phone, route):
    device, calls = phone
    if route == "record":
        assert screen.action("A", Response(), SWIPE) == {"ok": True}
    else:
        ctx = DeviceContext("A")
        if route == "human":
            ctx.humanize()
        ctx.swipe(0, 1, 0, 1, 0.9, path=SWIPE["path"])
        assert ctx.recent_scroll
    assert len(calls) == 1
    assert calls[0][0] == [(0, 799), (200, 200), (399, 600), (0, 799)]
    assert calls[0][1] == pytest.approx(0.3)


@pytest.mark.parametrize("path", [None, [], [[0, 1]] * 17, [1, 0], [[0, 1, 2]], [[-0.01, 1]],
                                  [[0, 1.1]], [[False, 1]], [[0, "0.5"]], [[0, float("nan")]],
                                  [[float("inf"), 0]], {"x": 0.1, "y": 0.2}])
def test_bad_path_rejected_before_background_ack(phone, path):
    with pytest.raises(ValueError):
        validate_path(path)
    with pytest.raises(HTTPException) as error:
        screen.action("A", Response(), dict(SWIPE, path=path))
    assert error.value.status_code == 400
    assert not phone[1]


def test_maximum_path_and_normalized_integer_boundaries():
    raw = [[0, 1]] * 16
    normalized = validate_path(raw)
    assert len(normalized) == 16 and normalized[0] == [0.0, 1.0]
    assert all(type(v) is float for point in normalized for v in point)
    normalized[0][0] = 0.4
    assert raw[0][0] == 0


@pytest.mark.parametrize("result", [False, TimeoutError()])
def test_dispatch_failure_never_replays_even_with_automatic_retries(phone, result):
    device, calls = phone
    def fail(points, duration):
        calls.append(points)
        if isinstance(result, Exception):
            raise result
        return result
    device.swipe_points = fail
    ctx = DeviceContext("A")
    with pytest.raises(TapUncertain):
        ctx.attempt(lambda: ctx.swipe(0.1, 0.1, 0.9, 0.9, path=[[0.3, 0.5]]), retries=2, delay=0)
    assert calls == [[(40, 80), (120, 400), (360, 720)]]


def test_no_client_never_degrades_into_straight_line(phone, monkeypatch):
    monkeypatch.setattr(pool, "get", lambda s: None)
    with pytest.raises(HTTPException) as error:
        screen.action("A", Response(), SWIPE)
    assert "uiautomator2" in error.value.detail and not phone[1]


def test_straight_swipe_contract_unchanged(phone, monkeypatch):
    monkeypatch.setattr(control, "swipe", lambda *a: phone[1].append(a))
    screen._swipe("A", dict(x1=0.1, y1=0.2, x2=0.3, y2=0.4))
    assert phone[1] == [("A", 0.1, 0.2, 0.3, 0.4, 0.25)]
