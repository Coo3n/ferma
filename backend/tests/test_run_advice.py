"""Model traffic is restricted to operator-approved aggregate data."""
import json

import pytest
from fastapi import HTTPException

from farm.api import ai
from farm.vlm import client, settings


TARGET = {"url": "https://model.invalid/v1", "model": "demo"}
FACTS = dict(ready=2, busy=1, login=0, skipped=1, repeat=1, trial=True,
             steps=None, branches=None, passed=5, failed=2)
REQUEST = dict(**TARGET, consent=True, facts=FACTS)
ADVICE = {"risk": "Один телефон занят.", "check": "Проверьте очередь."}


@pytest.fixture
def chats(monkeypatch):
    cfg = settings.Settings(**TARGET, key="private")
    calls = []

    def chat(messages, *, cfg):
        calls.append((messages, cfg))
        return json.dumps(ADVICE)

    monkeypatch.setattr(settings, "get", lambda: cfg)
    monkeypatch.setattr(client, "chat", chat)
    return calls


def test_run_advice_only_sends_numeric_summary(chats):
    assert ai.run_advice({**REQUEST, "account": "secret", "screens": ["private.png"]}) == ADVICE
    [(messages, cfg)] = chats
    assert cfg.url == TARGET["url"] and cfg.key == "private"
    assert json.loads(messages[1]["content"]) == FACTS
    assert "secret" not in str(messages) and "private" not in str(messages)


@pytest.mark.parametrize("override", [
    {"url": "https://else.invalid"}, {"model": "other"}, {"consent": False},
    {"consent": 1}, {"facts": None}, {"facts": {}}, {"facts": dict(FACTS, extra="secret")},
    {"facts": dict(FACTS, trial=1)}, {"facts": dict(FACTS, ready=True)},
    {"facts": dict(FACTS, steps="secret")}, {"facts": dict(FACTS, ready=199)},
    {"facts": dict(FACTS, ready=0)}, {"facts": dict(FACTS, repeat=0)},
    {"facts": dict(FACTS, steps=1, branches=2)},
])
def test_run_advice_does_not_send_invalid_or_stale_context(chats, override):
    with pytest.raises(HTTPException) as error:
        ai.run_advice({**REQUEST, **override})
    assert error.value.status_code in {400, 409}
    assert not chats


@pytest.mark.parametrize("reply", [
    None, "[]", "no", "x" * 4001, json.dumps(dict(ADVICE, check=" ")),
    json.dumps(dict(ADVICE, risk="<div>")), json.dumps(dict(ADVICE, extra=True)),
    json.dumps(dict(ADVICE, check="https://else.invalid")), json.dumps(dict(ADVICE, check="a" * 241)),
])
def test_run_advice_malformed_reply(monkeypatch, chats, reply):
    def respond(*args, **kwargs):
        if reply is None:
            raise client.VlmError("private")
        return reply
    monkeypatch.setattr(client, "chat", respond)
    with pytest.raises(HTTPException) as error:
        ai.run_advice(REQUEST)
    assert error.value.status_code == 502 and "private" not in error.value.detail
