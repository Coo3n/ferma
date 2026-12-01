"""Own test-platform transport against a real, isolated loopback HTTP service."""
import hashlib
import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote

import pytest

from farm.operations import Ledger, OperationUncertain
from farm.platform_receipts import OwnTestPlatform, PlatformReceiptError

SCOPE = dict(account_id="test-account", payload={"title": "секретный черновик"}, revision="rev-1")
TOKEN = "private-test-token"


@contextmanager
def service(*, post_delay=0, response=None, get_status=200, raw=None, post_status=202, get_body_delay=0):
    state = {"posts": [], "gets": [], "records": {}}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass

        def reply(self, status, body, delay=0):
            encoded = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(encoded)))
            if 300 <= status < 400:
                self.send_header("Location", "/redirect-target")
            self.end_headers()
            time.sleep(delay)
            try:
                self.wfile.write(encoded)
            except (BrokenPipeError, ConnectionResetError):
                pass

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            state["posts"].append((self.path, dict(self.headers), body))
            # The service computes the hash from stored payload rather than echoing it.
            canonical = json.dumps(body["payload"], ensure_ascii=False, sort_keys=True,
                                   separators=(",", ":"), allow_nan=False)
            record = {k: body[k] for k in ("operation_id", "account_id", "revision")}
            record.update(payload_hash=hashlib.sha256(canonical.encode()).hexdigest(),
                          status="committed", result_id="draft-from-server")
            state["records"][body["operation_id"]] = record
            time.sleep(post_delay)
            self.reply(post_status, {"status": "accepted"})

        def do_GET(self):
            state["gets"].append(self.path)
            operation_id = unquote(self.path.removeprefix("/api/operations/"))
            record = state["records"].get(operation_id, {})
            body = response(record) if response else record
            self.reply(get_status, raw if raw is not None else body, get_body_delay)

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/api", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def execute(ledger, adapter):
    return ledger.execute("draft/a ?#ю", **SCOPE, submit=adapter.submit, reconcile=adapter.reconcile)


def test_commit_timeout_reconciles_after_ledger_restart_without_second_post(tmp_path):
    with service(post_delay=0.2) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True, timeout=0.05)
        path = tmp_path / "ledger.sqlite3"
        with pytest.raises(PlatformReceiptError) as caught:
            execute(Ledger(path), adapter)
        assert TOKEN not in str(caught.value)
        assert Ledger(path).get("draft/a ?#ю").state == "uncertain"
        receipt = execute(Ledger(path), adapter)
        assert receipt.external_id == "draft-from-server"
        assert execute(Ledger(path), adapter) == receipt
        assert len(state["posts"]) == 1
        assert state["gets"] == ["/api/operations/draft%2Fa%20%3F%23%D1%8E"]
        route, headers, body = state["posts"][0]
        assert route == "/api/test-drafts"
        assert headers["Authorization"] == "Bearer " + TOKEN
        assert headers["Idempotency-Key"].startswith("farm-op-")
        assert body["payload"] == SCOPE["payload"]
        assert body["payload_hash"] == receipt.payload_hash


def test_successful_submit_requires_independent_get(tmp_path):
    with service() as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True)
        assert execute(Ledger(tmp_path / "ledger"), adapter).external_id == "draft-from-server"
        assert len(state["gets"]) == len(state["posts"]) == 1


@pytest.mark.parametrize("status,response", [
    (404, None), (200, lambda record: {**record, "status": "pending"}),
    (200, lambda record: {**record, "status": "unknown"}),
])
def test_missing_or_pending_evidence_never_resubmits(tmp_path, status, response):
    with service(get_status=status, response=response) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True)
        for _ in range(2):
            with pytest.raises(OperationUncertain):
                execute(Ledger(tmp_path / "ledger"), adapter)
        assert len(state["posts"]) == 1
        assert len(state["gets"]) == 2


@pytest.mark.parametrize("change", [
    {"operation_id": "other"}, {"account_id": "other"}, {"revision": "other"},
    {"payload_hash": "other"}, {"result_id": ""}, {"result_id": 3},
    {"result_id": "bad\nidentifier"}, {"result_id": "\ud800"}, {"status": "surprising"},
])
def test_malformed_or_mismatched_receipt_fails_without_resubmission(tmp_path, change):
    with service(response=lambda record: {**record, **change}) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True)
        for _ in range(2):
            with pytest.raises(PlatformReceiptError):
                execute(Ledger(tmp_path / "ledger"), adapter)
        assert len(state["posts"]) == 1


@pytest.mark.parametrize("status,raw", [
    (302, b'private-response'), (500, b'private-response'), (200, b'not json'),
    (200, b'[]'), (200, b'{"status":"pending","status":"committed"}'),
    (200, b'{"status":"pending","extra":1e999}'), (200, b'{"status":NaN}'), (200, b'"' + b'x' * 1024 + b'"'),
])
def test_redirect_errors_and_invalid_bodies_are_bounded_and_redacted(tmp_path, status, raw):
    with service(get_status=status, raw=raw) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True, max_response_bytes=512)
        with pytest.raises(PlatformReceiptError) as caught:
            execute(Ledger(tmp_path / "ledger"), adapter)
        assert len(state["gets"]) == 1  # Redirect target must never be requested.
        assert "private-response" not in str(caught.value)
        assert TOKEN not in str(caught.value)
        assert SCOPE["payload"]["title"] not in str(caught.value)
        assert caught.value.__suppress_context__


@pytest.mark.parametrize("base,options", [
    ("http://example.org", {"allow_loopback_http": True}),
    ("http://127.0.0.1", {}), ("https://user:password@example.org", {}),
    ("https://example.org?token=secret", {}), ("https://example.org#fragment", {}),
    ("https://example.org/\nheader", {}), ("file:///tmp/server", {}),
    ("https://example.org/../other", {}), ("https://example.org", {"timeout": float("inf")}),
    ("https://example.org", {"timeout": 0}),
    ("https://example.org", {"max_response_bytes": 0}),
])
def test_invalid_configuration_is_rejected_without_network(base, options):
    with pytest.raises(PlatformReceiptError):
        OwnTestPlatform(base, TOKEN, **options)


def test_token_cannot_inject_headers():
    with pytest.raises(PlatformReceiptError):
        OwnTestPlatform("https://example.org", "token\r\nOther: value")


def test_post_redirect_never_follows_or_resubmits(tmp_path):
    with service(post_status=307) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True)
        ledger = Ledger(tmp_path / "ledger")
        with pytest.raises(PlatformReceiptError):
            execute(ledger, adapter)
        assert len(state["posts"]) == 1
        assert state["gets"] == []
        assert execute(ledger, adapter).external_id == "draft-from-server"
        assert len(state["posts"]) == 1


def test_stalled_response_body_times_out_without_second_post(tmp_path):
    with service(get_body_delay=0.2) as (base, state):
        adapter = OwnTestPlatform(base, TOKEN, allow_loopback_http=True, timeout=0.05)
        for _ in range(2):
            with pytest.raises(PlatformReceiptError):
                execute(Ledger(tmp_path / "ledger"), adapter)
        assert len(state["posts"]) == 1
        assert len(state["gets"]) == 2
