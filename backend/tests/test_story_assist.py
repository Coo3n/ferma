"""Изолированное редактирование текста. Сетевые вызовы заменены до каждого теста."""
import pytest
from fastapi import HTTPException

from farm.api import ai
from farm.vlm import client, settings


TARGET = {"url": "https://model.invalid/v1", "model": "demo"}
REQUEST = {**TARGET, "mode": "shorten", "kind": "video", "text": "Я начал бегать до работы"}


@pytest.fixture
def chats(monkeypatch):
    cfg = settings.Settings(**TARGET, key="private")
    calls = []

    def chat(messages, *, cfg):
        calls.append((messages, cfg))
        return "  Бегаю утром  "

    monkeypatch.setattr(settings, "get", lambda: cfg)
    monkeypatch.setattr(client, "chat", chat)
    return calls


@pytest.mark.parametrize("kind,mode", [("album", "draft"), ("video", "shorten"), ("post", "improve")])
def test_story_text_only(chats, kind, mode):
    payload = dict(REQUEST, kind=kind, mode=mode, files=["file.jpg"], serial="secret-serial", profile="@name")
    assert ai.story_text(payload) == {"text": "Бегаю утром"}
    [(messages, cfg)] = chats
    assert cfg.url == TARGET["url"] and cfg.key == "private"
    system, user = messages
    assert system["role"] == "system"
    assert user == {"role": "user", "content": REQUEST["text"]}
    for value in ("private", "secret-serial", "file.jpg", "@name"):
        assert value not in str(messages)


@pytest.mark.parametrize("invalid", [
    {"url": "https://else.invalid"}, {"model": "another"}, {"kind": "phone"},
    {"mode": []}, {"text": " "}, {"text": "Пароль 123"}, {"text": "я" * 4001},
])
def test_story_text_does_not_send_invalid_or_stale_requests(chats, invalid):
    with pytest.raises(HTTPException) as error:
        ai.story_text({**REQUEST, **invalid})
    assert error.value.status_code in (400, 409)
    assert not chats


@pytest.mark.parametrize("reply", ["", "я" * 4001, "Это ещё длиннее, чем исходный текст", None])
def test_bad_story_response(monkeypatch, chats, reply):
    def chat(*args, **kwargs):
        if reply is None:
            raise client.VlmError("private")
        return reply

    monkeypatch.setattr(client, "chat", chat)
    with pytest.raises(HTTPException) as error:
        ai.story_text(REQUEST)
    assert error.value.status_code == 502 and "private" not in error.value.detail
