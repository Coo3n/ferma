"""Actual model requests: fake HTTP responses, isolated files, no model/network access."""
import base64
import json
import threading
import urllib.error
from concurrent.futures import ThreadPoolExecutor

import pytest

from farm import config
from farm.vlm import client, settings, usage


class Response:
    def __init__(self, data):
        self.data = json.dumps(data).encode()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return self.data


def reply(tokens=None, content="private-answer"):
    return {"choices": [{"message": {"content": content}}], "usage": tokens}


def cfg(url="https://provider.invalid/v1"):
    return settings.Settings(url=url, model="model-a", key="private-key")


@pytest.mark.parametrize("method,tokens", [
    ("ask", {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18}),
    ("chat", {"input_tokens": 11, "output_tokens": 7, "total_tokens": 18}),
])
def test_actual_usage_records_both_clients_without_contents_or_quota_changes(monkeypatch, method, tokens):
    from farm.vlm import usage_ledger as ledger
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply(tokens)))
    monkeypatch.setattr(client, "shrink", lambda b, w: b)
    assert usage.reserve("ledger", 3, 50)[0]
    quota = usage.used_today()
    with ledger.purpose("review"):
        out = (client.ask(b"private-image", "private-prompt", cfg()) if method == "ask"
               else client.chat([{"role": "user", "content": "private-prompt"}], cfg(),
                                images=[b"private-image"]))
    assert out == "private-answer" and usage.used_today() == quota
    actual = ledger.snapshot()
    event = actual["recent"][0]
    assert actual["complete"] and actual["accounting_error"] is None
    assert event["purpose"] == "review" and event["model"] == "model-a"
    assert event["tokens"] == {"input": 11, "output": 7, "total": 18}
    assert event["attempts"] == 1 and event["retry_count"] == 0
    assert event["latency_ms"] >= 0 and actual["today"]["calls"] == 1
    stored = config.VLM_USAGE_FILE.with_name(config.VLM_USAGE_FILE.stem + "_calls.json").read_text()
    for secret in ("private-key", "private-prompt", "private-image", "private-answer",
                   "provider.invalid", base64.b64encode(b"private-image").decode()):
        assert secret not in stored
    usage.refund("ledger")
    assert ledger.snapshot()["today"] == actual["today"]


@pytest.mark.parametrize("tokens,expected", [
    (None, {"input": None, "output": None, "total": None}),
    ({"prompt_tokens": 0, "completion_tokens": 2}, {"input": 0, "output": 2, "total": None}),
    ({"prompt_tokens": True, "completion_tokens": -2, "total_tokens": "8"},
     {"input": None, "output": None, "total": None}),
])
def test_missing_or_invalid_tokens_remain_unknown(monkeypatch, tokens, expected):
    from farm.vlm import usage_ledger as ledger
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply(tokens)))
    assert client.chat([], cfg()) == "private-answer"
    actual = ledger.snapshot()["today"]
    assert actual["tokens"] == expected
    assert actual["unknown_token_attempts"] == {k: int(v is None) for k, v in expected.items()}


def test_retry_keeps_partial_usage_explicit_and_errors_keep_their_contract(monkeypatch):
    from farm.vlm import usage_ledger as ledger
    calls = []

    def provider(req, **kwargs):
        calls.append(req)
        if len(calls) == 1:
            raise urllib.error.HTTPError(req.full_url, 400, "private-error", {}, None)
        return Response(reply({"prompt_tokens": 8, "completion_tokens": 3, "total_tokens": 11}))

    monkeypatch.setattr(client.urllib.request, "urlopen", provider)
    assert client.chat([], cfg("https://api.openai.com/v1")) == "private-answer"
    event = ledger.snapshot()["recent"][0]
    assert event["attempts"] == 2 and event["retry_count"] == 1
    assert event["tokens"] == {"input": None, "output": None, "total": None}
    assert event["reported_tokens"] == {"input": 8, "output": 3, "total": 11}
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response({
        "usage": {"prompt_tokens": 4, "completion_tokens": 1, "total_tokens": 5}}))
    with pytest.raises(client.VlmError, match="неожиданном формате"):
        client.chat([], cfg())
    error = ledger.snapshot()["recent"][0]
    assert error["status"] == "error" and error["tokens"]["total"] == 5


def test_purpose_is_nested_and_thread_local_and_resets_after_error(monkeypatch):
    from farm.vlm import usage_ledger as ledger
    gate = threading.Barrier(2)
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply()))

    @ledger.purpose("probe")
    def nested():
        client.chat([], cfg())
        raise ValueError("leave scope")

    def worker(name):
        with ledger.purpose(name):
            gate.wait(timeout=5)
            client.chat([], cfg())
            with pytest.raises(ValueError):
                nested()
            client.chat([], cfg())

    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(worker, ["review", "draft"]))
    client.chat([], cfg())
    purposes = [item["purpose"] for item in ledger.snapshot()["recent"]]
    assert purposes.count("review") == purposes.count("draft") == purposes.count("probe") == 2
    assert purposes[0] == "unknown"


def test_disk_failure_does_not_break_model_result_and_is_visible_in_api(monkeypatch):
    from farm.api import vlm
    from farm.vlm import usage_ledger as ledger
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply({
        "prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3})))

    def fail_write(*args):
        raise OSError("private-disk-path")

    with monkeypatch.context() as patch:
        patch.setattr(ledger, "_write", fail_write)
        assert client.chat([], cfg()) == "private-answer"
        result = vlm.get_usage()
        assert {k: result[k] for k in ("day", "used", "limit")} == {
            "day": usage.today(), "used": usage.used_today(), "limit": settings.get().max_per_day}
        actual = result["actual"]
        assert not actual["complete"] and actual["accounting_error"] == "write_failed"
        assert actual["today"]["tokens"] == {"input": None, "output": None, "total": None}
        assert "private-disk-path" not in json.dumps(actual)
    assert client.chat([], cfg()) == "private-answer"
    assert ledger.snapshot()["today"]["calls"] == 2
    assert ledger.snapshot()["complete"]


def test_history_is_bounded_and_survives_reload(monkeypatch):
    from farm.vlm import usage_ledger as ledger
    monkeypatch.setattr(ledger, "RECENT_LIMIT", 2)
    monkeypatch.setattr(ledger, "KEEP_DAYS", 2)
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply()))
    for day in ("2026-11-27", "2026-11-28", "2026-11-29", "2026-11-29"):
        monkeypatch.setattr(ledger, "_today", lambda: day)
        client.chat([], cfg())
    monkeypatch.setattr(ledger, "_data", None)
    actual = ledger.snapshot()
    assert actual["today"]["calls"] == 2 and len(actual["recent"]) == 2
    stored = json.loads(config.VLM_USAGE_FILE.with_name(config.VLM_USAGE_FILE.stem + "_calls.json").read_text())
    assert set(stored["days"]) == {"2026-11-28", "2026-11-29"}


def test_text_tools_and_probe_are_counted_with_explicit_purposes(monkeypatch):
    from farm.vlm import analyze, probe, review, usage_ledger as ledger
    settings.save({"url": cfg().url, "model": cfg().model, "key": cfg().key})

    def provider(req, **kwargs):
        content = json.loads(req.data)["messages"][0]["content"]
        if isinstance(content, list):
            answer = "red"
        elif "Draft an Android" in content:
            answer = '{"questions":["Какое приложение?"]}'
        elif "Review this Android" in content:
            answer = '{"findings":[]}'
        elif "Analyze the result" in content:
            answer = '{"observations":[],"suggestions":[]}'
        else:
            answer = "OK"
        return Response(reply({"prompt_tokens": 1, "completion_tokens": 2, "total_tokens": 3}, answer))

    monkeypatch.setattr(client.urllib.request, "urlopen", provider)
    review.draft_text("private-task", [])
    review.review([])
    analyze.run([], {}, {}, "")
    assert probe.run(settings.get())["vision"] == "yes"
    actual = ledger.snapshot()
    assert [r["purpose"] for r in actual["recent"]] == ["probe", "probe", "analyze", "review", "draft"]
    assert actual["today"]["calls"] == 5 and actual["today"]["tokens"]["total"] == 15


@pytest.mark.parametrize("method", ["ask", "chat"])
def test_transport_error_is_recorded_without_error_content(monkeypatch, method):
    from farm.vlm import usage_ledger as ledger

    def down(*args, **kwargs):
        raise urllib.error.URLError("private-provider-error")

    monkeypatch.setattr(client.urllib.request, "urlopen", down)
    with pytest.raises(client.VlmError, match="нейросеть недоступна"):
        if method == "ask":
            client.ask(b"image", "prompt", cfg())
        else:
            client.chat([], cfg())
    actual = ledger.snapshot()
    assert actual["today"]["errors"] == 1 and actual["today"]["attempts"] == 1
    assert actual["today"]["tokens"] == {"input": None, "output": None, "total": None}
    assert "private-provider-error" not in json.dumps(actual)


def test_corrupt_journal_does_not_claim_complete_history(monkeypatch):
    from farm.vlm import usage_ledger as ledger
    path = config.VLM_USAGE_FILE.with_name(config.VLM_USAGE_FILE.stem + "_calls.json")
    path.write_text("not json")
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply()))
    assert client.chat([], cfg()) == "private-answer"
    actual = ledger.snapshot()
    assert not actual["complete"] and actual["accounting_error"] == "read_failed"
    assert actual["today"]["calls"] == 1


def test_connection_test_has_explicit_purpose(monkeypatch):
    from farm.api import vlm
    from farm.vlm import usage_ledger as ledger
    monkeypatch.setattr(client.urllib.request, "urlopen", lambda *a, **k: Response(reply(content="OK")))
    result = vlm.test_connection({"url": cfg().url, "model": cfg().model, "key": cfg().key})
    assert result == {"ok": True, "reply": "OK"}
    assert ledger.snapshot()["recent"][0]["purpose"] == "connection_test"
