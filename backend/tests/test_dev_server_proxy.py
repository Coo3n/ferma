"""The local frontend must explain API downtime instead of dropping the connection."""
import importlib.util
from email.message import Message
from io import BytesIO
from pathlib import Path


def test_unavailable_api_returns_readable_502(monkeypatch):
    path = Path(__file__).resolve().parents[2] / "frontend" / "dev_server.py"
    spec = importlib.util.spec_from_file_location("farm_dev_proxy", path)
    proxy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(proxy)

    class Offline:
        def __init__(self, *args, **kwargs):
            pass

        def request(self, *args, **kwargs):
            raise ConnectionRefusedError("offline")

        def close(self):
            pass

    monkeypatch.setattr(proxy.http.client, "HTTPConnection", Offline)
    handler = object.__new__(proxy.Handler)
    handler.command = "GET"
    handler.path = "/api/status"
    handler.request_version = "HTTP/1.1"
    handler.requestline = "GET /api/status HTTP/1.1"
    handler.headers = Message()
    handler.wfile = BytesIO()
    handler.log_error = lambda *args: None
    handler.log_request = lambda *args: None
    handler._proxy()
    headers, body = handler.wfile.getvalue().split(b"\r\n\r\n", 1)
    assert headers.startswith(b"HTTP/1.0 502 Bad Gateway\r\n")
    assert "сервер фермы недоступен" in body.decode("utf-8")
    assert "offline" in body.decode("utf-8")
