from dataclasses import replace

import pytest
from fastapi import HTTPException

from farm.api import ai_local
from farm.localmodel import ollama
from farm.vlm import settings


@pytest.fixture
def local(monkeypatch):
    cfg = [settings.Settings()]
    monkeypatch.setattr(settings, "get", lambda: cfg[0])
    monkeypatch.setattr(settings, "locked", lambda: [])
    monkeypatch.setattr(settings, "save", lambda patch: cfg.__setitem__(0, replace(cfg[0], **patch)))
    return cfg


def connect():
    return ai_local.local_connect({"model": "qwen2.5vl:3b", "auto_setup": True})


GOOD = {"reachable": True, "text_ok": True, "vision": "yes"}


def test_only_working_model_saved(local, monkeypatch):
    def probe(candidate):
        assert local[0].url == "" and candidate.key == "" and candidate.url == ollama.V1_URL
        return GOOD

    monkeypatch.setattr(ai_local, "_probe", probe)
    assert connect()["probe"] == GOOD
    assert local[0].url == ollama.V1_URL and local[0].vision == "yes"
    assert not local[0].enabled


@pytest.mark.parametrize("response", [None, {}, {**GOOD, "text_ok": False},
                                     {**GOOD, "vision": "unknown"}, {**GOOD, "vision": "no"}])
def test_bad_candidate_does_not_change_config(local, monkeypatch, response):
    monkeypatch.setattr(ai_local, "_probe", lambda _: response)
    with pytest.raises(HTTPException) as exc:
        connect()
    assert exc.value.status_code == 409 and local[0] == settings.Settings()


@pytest.mark.parametrize("patch", [{"key": "other"}, {"url": "https://other.invalid"}, {"model": "other"}])
def test_existing_provider_is_preserved(local, monkeypatch, patch):
    local[0] = settings.Settings(**patch)
    monkeypatch.setattr(ai_local, "_probe", lambda _: pytest.fail("unexpected probe"))
    with pytest.raises(HTTPException):
        connect()
    assert local[0] == settings.Settings(**patch)


def test_edit_during_probe_wins(local, monkeypatch):
    def probe(candidate):
        local[0] = settings.Settings(url="https://other.invalid")
        return GOOD

    monkeypatch.setattr(ai_local, "_probe", probe)
    with pytest.raises(HTTPException):
        connect()
    assert local[0].url == "https://other.invalid"
