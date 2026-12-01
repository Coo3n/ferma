"""A failed transport after mutation must not authorize duplicate bulk effects."""
from concurrent.futures import Future
import json
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

from farm.api import bulk, screen
from _node import require_node


def assert_ui_blocks_replay(response):
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const result = JSON.parse(process.argv[2]); let sent = 0;
const box = {dataset: {}, innerHTML: '', scrollIntoView() {}, querySelector: () => null};
const ctx = {window: {}, store: {get: () => ({})}, esc: String, deviceLabel: String,
    $: id => id === 'modal' ? {classList: {contains: () => true}} : box,
    S: {selected: new Set(['A']), devices: [{serial: 'A', online: true}]},
    document: {addEventListener() {}, querySelectorAll: () => [], activeElement: null},
    t: key => key, toast() {}, declOfNum: () => '', setInterval: () => 1, clearInterval() {},
    post: async () => {sent++; return result;}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
    await ctx.bulkAction({type: 'contacts_add'}, 'Контакты');
    assert.match(box.innerHTML, /Результат неизвестен/);
    assert.ok(!box.innerHTML.includes('onclick="bulkRetry()"'));
    ctx.bulkRetry();
    assert.strictEqual(sent, 1, 'partial contacts must never be resubmitted by retry');
})().catch(error => {console.error(error); process.exitCode = 1;});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/bulk.js"
    result = subprocess.run([require_node(), "-e", script, str(js), json.dumps(response)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.fixture
def phones(monkeypatch):
    devices = {s: SimpleNamespace(online=True, busy_job=None) for s in ("A", "B")}
    monkeypatch.setattr(bulk.registry, "get", devices.get)
    monkeypatch.setattr(bulk.registry, "_actions", set())
    return devices


@pytest.fixture(params=[None, [0, 0]], ids=["direct", "queued"])
def jitter(request, monkeypatch):
    def enqueue(serial, delay, fn):
        future = Future()
        try:
            future.set_result(fn(serial))
        except Exception as error:
            future.set_exception(error)
        return future
    monkeypatch.setattr(bulk, "_enqueue", enqueue)
    return request.param


def test_partial_contacts_cannot_be_retried(phones, jitter, monkeypatch):
    inserted = []
    def shell(serial, command, **kwargs):
        if inserted:
            raise RuntimeError("adb timeout after command was sent")
        inserted.extend(range(15))
        return ""
    monkeypatch.setattr(screen.adb, "shell", shell)
    items = [{"name": str(i), "number": f"+7999000{i:04d}"} for i in range(16)]
    result = bulk.bulk_action(["A"], {"type": "contacts_add", "items": items}, jitter, None)
    assert len(inserted) == 15
    receipt = result["results"]["A"]
    assert receipt["ok"] is False
    assert receipt["reason"] == "outcome_unknown"
    assert receipt["retryable"] is False
    assert (result["done"], result["failed"]) == (0, 1)
    assert_ui_blocks_replay(result)


def test_text_sent_before_error_cannot_be_retried(phones, jitter, monkeypatch):
    sent = []
    def text(serial, value, clear=False):
        sent.append((serial, value))
        raise RuntimeError("device offline after sending")
    monkeypatch.setattr(screen.control, "text", text)
    result = bulk.bulk_action(["A"], {"type": "text", "value": "hello"}, jitter, None)
    assert sent == [("A", "hello")]
    assert result["results"]["A"]["retryable"] is False
    assert result["results"]["A"]["reason"] == "outcome_unknown"


def test_text_lines_uses_same_execution_boundary(phones, monkeypatch):
    def text(*args, **kwargs):
        raise RuntimeError("timeout")
    monkeypatch.setattr(screen.control, "text", text)
    result = bulk.text_lines(["A"], ["hello"], "order", "", "", False)
    assert result["results"]["A"]["retryable"] is False
    assert result["results"]["A"]["reason"] == "outcome_unknown"


@pytest.mark.parametrize("action", [
    {"type": "contacts_add"},
    {"type": "contacts_add", "generate": {"prefix": "bad", "length": 11, "count": 2}},
    {"type": "resolution_set", "width": 1, "height": 1},
])
def test_local_validation_proves_no_effects(phones, jitter, monkeypatch, action):
    def forbidden(*args, **kwargs):
        pytest.fail("validation must precede device access")
    monkeypatch.setattr(screen.adb, "shell", forbidden)
    receipt = bulk.bulk_action(["A"], action, jitter, None)["results"]["A"]
    assert receipt["ok"] is False
    assert receipt["reason"] != "outcome_unknown"
    assert receipt.get("retryable", True) is True


def test_admission_rejection_remains_retryable(phones, jitter, monkeypatch):
    phones["A"].busy_job = "job"
    def forbidden(*args, **kwargs):
        pytest.fail("busy phone must not receive text")
    monkeypatch.setattr(screen.control, "text", forbidden)
    receipt = bulk.bulk_action(["A"], {"type": "text", "value": "hello"}, jitter, None)["results"]["A"]
    assert receipt["reason"] == "busy"
    assert receipt.get("retryable", True) is True
