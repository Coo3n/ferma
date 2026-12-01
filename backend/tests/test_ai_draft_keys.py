"""Текстовый черновик: имя клавиши только из реальной таблицы (модель копировала «back|home|enter»)."""
import json

import pytest

from farm.vlm import client, plan, review


def test_placeholder_key_name_is_dropped():
    assert review._text_step({"kind": "key", "args": {"name": "back|home|enter"}}) is None


def test_real_key_name_is_kept_lowercased():
    s = review._text_step({"kind": "key", "args": {"name": "HOME"}})
    assert s and s["args"]["name"] == "home"


@pytest.mark.parametrize("bad", [
    {"kind": "click", "args": ["unexpected"]},
    {"kind": "key", "args": ["unexpected"]},
    {"kind": ["key"], "args": {"name": "home"}},
])
def test_malformed_text_step_returns_a_clear_error_instead_of_partial_draft(monkeypatch, bad):
    body = {"steps": [{"kind": "key", "args": {"name": "home"}}, bad]}
    monkeypatch.setattr(client, "chat", lambda *a, **k: json.dumps(body))
    with pytest.raises(review.ModelReplyError, match="шаг 2"):
        review.draft_text("открой приложение", [])


def test_text_draft_does_not_truncate_extra_steps(monkeypatch):
    body = {"steps": [{"kind": "key", "args": {"name": "home"}}] * (plan.MAX_STEPS + 1)}
    monkeypatch.setattr(client, "chat", lambda *a, **k: json.dumps(body))
    with pytest.raises(review.ModelReplyError, match="больше"):
        review.draft_text("открой приложение", [])
