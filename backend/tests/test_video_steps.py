"""Screen recording proposals use only confirmed frames, never a phone session."""
import base64
import io
import json
from dataclasses import replace

import pytest
from fastapi import HTTPException
from PIL import Image

from farm import config
from farm.api import ai
from farm.vlm import client, settings, usage, video_steps


def image(width=180, height=320, fmt="JPEG"):
    out = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(out, fmt)
    return "data:image/jpeg;base64," + base64.b64encode(out.getvalue() + b"hidden metadata").decode()


CFG = settings.Settings(enabled=True, url="http://127.0.0.1:8080/v1", model="vision", key="secret")
FRAME = {"t": .4, "image": image()}
DATA = dict(url=CFG.url, model=CFG.model, consent=True, frames=[FRAME, dict(FRAME, t=1, x=.2, y=.4)])
TAP = dict(kind="tap", frame=0, x=.4, y=.7, element="Далее", window="Меню", confidence="high")
SWIPE = dict(TAP, kind="swipe", frame=1, x2=.45, y2=.1, duration=.3)


@pytest.fixture
def calls(monkeypatch, tmp_path):
    log = []
    monkeypatch.setattr(config, "VLM_USAGE_FILE", tmp_path / "usage.json")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(settings, "get", lambda: CFG)

    def stub(messages, **kwargs):
        log.append((messages, kwargs))
        return json.dumps({"steps": [TAP, SWIPE]})

    monkeypatch.setattr(client, "chat", stub)
    return log


def test_ordered_frames_only(calls):
    route = next(r for r in ai.router.routes if r.path == "/api/ai/video-steps")
    assert route.methods == {"POST"}
    assert route.endpoint(dict(DATA, account="private account")) == {"steps": [TAP, SWIPE]}
    [(messages, kwargs)] = calls
    assert kwargs["cfg"] == CFG
    assert len(kwargs["images"]) == 2
    assert all(im.startswith(b"\xff\xd8") and b"hidden metadata" not in im for im in kwargs["images"])
    assert "private account" not in str(messages) and "secret" not in str(messages)
    assert usage.used_today() == 1


@pytest.mark.parametrize("override", [
    dict(consent=1), dict(consent=False), dict(url="http://other.invalid"), dict(model="other"),
    dict(frames=[FRAME] * 13), dict(frames=[]), dict(frames=[FRAME, FRAME]),
    dict(frames=[dict(FRAME, t=-1)]), dict(frames=[dict(FRAME, t=True)]),
    dict(frames=[dict(FRAME, x=.2)]), dict(frames=[dict(FRAME, x=.33, y=2)]),
    dict(frames=[dict(FRAME, image="data:image/jpeg;base64,ZZZ")]),
    dict(frames=[dict(FRAME, image=image(481, 481))]),
    dict(frames=[dict(FRAME, image=image(400, 855))]),
    dict(frames=[dict(FRAME, image=image(fmt="PNG"))]),
    dict(frames=[dict(FRAME, image="https://else.invalid/image.jpg")]),
    dict(frames=[dict(FRAME, image="data:image/jpeg;base64," + "A" * 350000)]),
])
def test_invalid_request_never_leaves_farm(calls, override):
    with pytest.raises(HTTPException) as exc:
        ai.video_steps(dict(DATA, **override))
    assert exc.value.status_code in (400, 409)
    assert not calls and not usage.used_today()


@pytest.mark.parametrize("override,code", [
    (dict(enabled=False), 409), (dict(vision="no"), 409), (dict(max_per_day=0), 429),
])
def test_server_limits(calls, monkeypatch, override, code):
    monkeypatch.setattr(settings, "get", lambda: replace(CFG, **override))
    with pytest.raises(HTTPException) as exc:
        ai.video_steps(DATA)
    assert exc.value.status_code == code and not calls


@pytest.mark.parametrize("items", [
    [dict(TAP, kind="type")], [dict(TAP, kind="shell")], [dict(TAP, command="oops")],
    [dict(TAP, element="Опубликовать")], [dict(TAP, window="Пароль")],
    [dict(TAP, element="Оплатить")], [dict(TAP, element="<script>")], [dict(TAP, window="")],
    [dict(TAP, element="Код 123456")], [dict(TAP, frame=False)], [dict(TAP, frame=2)],
    [dict(TAP, confidence=1)], [dict(TAP, x=True)], [dict(TAP, y=float("nan"))],
    [dict(TAP, y=1.1)], [dict(TAP, kind="swipe")], [dict(SWIPE, duration=-3)],
    [SWIPE, TAP], [TAP, TAP], [TAP, SWIPE, TAP],
])
def test_never_return_partial_or_invalid_steps(calls, monkeypatch, items):
    monkeypatch.setattr(client, "chat", lambda *a, **k: json.dumps({"steps": items}))
    with pytest.raises(HTTPException) as exc:
        ai.video_steps(DATA)
    assert exc.value.status_code == 502 and not usage.used_today()


def test_network_failure_is_private(calls, monkeypatch):
    def fail(*a, **kw):
        raise client.VlmError("secret")
    monkeypatch.setattr(client, "chat", fail)
    with pytest.raises(HTTPException) as exc:
        ai.video_steps(DATA)
    assert exc.value.status_code == 502 and "secret" not in exc.value.detail
    assert not usage.used_today()


def test_no_events_and_uncertain_hold():
    assert video_steps.decode_reply('{"steps":[]}', 3) == {"steps": []}
    hold = dict(TAP, kind="long_tap")
    result = video_steps.decode_reply(json.dumps({"steps": [hold]}), 1)
    assert result["steps"] == [dict(hold, duration=.8, confidence="low")]


def test_local_camera_only_names_observed_touches(calls, monkeypatch):
    target = replace(CFG, model="AutoGLM-Phone-9B")
    monkeypatch.setattr(settings, "get", lambda: target)

    def local(messages, **options):
        assert options["response_format"]["type"] == "json_schema"
        assert len(options["images"]) == 1
        assert Image.open(io.BytesIO(options["images"][0])).height == 128
        return '{"steps":[{"element":"Обрезать","window":"Клип"}]}'

    monkeypatch.setattr(client, "chat", local)
    result = ai.video_steps(dict(DATA, model=target.model))
    assert result["steps"] == [dict(TAP, frame=1, x=.2, y=.4, confidence="low", element="Обрезать", window="Клип")]
