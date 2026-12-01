"""HTTP receipt adapter for an operator-controlled test-draft service.

This is a client contract, not a hosted service or a social-platform adapter.
Only Ledger/ctx.operation grants a submit attempt; this transport never retries.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
import math
import ssl
import time
from urllib.parse import quote, unquote, urlsplit

from .operations import Operation, OperationError, Receipt

_SCOPE = ("operation_id", "account_id", "payload_hash", "revision")


class PlatformReceiptError(OperationError):
    """Redacted transport/contract failure safe for scenario error reporting."""


def _invalid(message):
    raise PlatformReceiptError(message) from None


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _invalid_constant(_value):
    raise ValueError("non-finite JSON constant")


class OwnTestPlatform:
    """Fixed-origin HTTPS client; HTTP requires explicit literal-loopback opt-in.

    Token is caller-supplied (for example from an environment variable), kept
    only in memory, and never included in errors. No redirects, proxies, retry,
    credential discovery, logging, or persistent configuration are performed.
    timeout bounds socket operations and the response-body read deadline; DNS
    resolution is subject to the operating system resolver's own timeout.
    """

    def __init__(self, base_url: str, token: str, *, allow_loopback_http: bool = False,
                 timeout: float = 10.0, max_response_bytes: int = 65_536):
        try:
            if (not isinstance(base_url, str) or not base_url or
                    any(ord(c) <= 32 or ord(c) >= 127 for c in base_url) or
                    any(c in base_url for c in "?#\\")):
                raise ValueError("base URL")
            parsed = urlsplit(base_url)
            if (not parsed.hostname or parsed.username is not None or parsed.password is not None
                    or parsed.scheme not in ("http", "https")):
                raise ValueError("origin")
            port = parsed.port  # Validate malformed/out-of-range ports before network use.
            path = unquote(parsed.path)
            if (any(part in (".", "..") for part in path.split("/")) or
                    any(ord(c) < 32 for c in path) or "\\" in path):
                raise ValueError("path")
            if parsed.scheme == "http":
                if allow_loopback_http is not True or not ipaddress.ip_address(parsed.hostname).is_loopback:
                    raise ValueError("HTTPS required")
            if (type(timeout) not in (float, int) or not math.isfinite(timeout) or not 0 < timeout <= 60
                    or type(max_response_bytes) is not int or not 0 < max_response_bytes <= 1_000_000):
                raise ValueError("bounds")
            if (not isinstance(token, str) or not token or len(token) > 8192 or
                    any(ord(c) < 33 or ord(c) > 126 for c in token)):
                raise ValueError("token")
        except (ValueError, TypeError, UnicodeError):
            _invalid("Настройки собственной тестовой платформы некорректны: проверьте HTTPS URL, токен и лимиты.")
        self._scheme = parsed.scheme
        self._host = parsed.hostname
        self._port = port
        self._path = parsed.path.rstrip("/")
        self._token = token
        self._timeout = float(timeout)
        self._max_response_bytes = max_response_bytes

    def _request(self, path: str, *, body: dict | None = None, key: str | None = None):
        connection = None
        try:
            headers = {"Authorization": "Bearer " + self._token, "Accept": "application/json"}
            encoded = None
            if body is not None:
                encoded = json.dumps(body, ensure_ascii=False, sort_keys=True,
                                     separators=(",", ":"), allow_nan=False).encode("utf-8")
                if len(encoded) > 1_010_000:
                    _invalid("Запрос собственной тестовой платформы превышает допустимый размер.")
                headers["Content-Type"] = "application/json"
            if key is not None:
                headers["Idempotency-Key"] = key
            if self._scheme == "https":
                connection = http.client.HTTPSConnection(self._host, self._port, timeout=self._timeout,
                                                          context=ssl.create_default_context())
            else:
                connection = http.client.HTTPConnection(self._host, self._port, timeout=self._timeout)
            connection.request("GET" if body is None else "POST", self._path + path,
                               body=encoded, headers=headers)
            sock = connection.sock
            with connection.getresponse() as response:
                # http.client does not follow redirects or use environment proxy settings.
                if response.status == 404 and body is None:
                    return None
                if not 200 <= response.status < 300:
                    _invalid(f"Собственная тестовая платформа вернула HTTP {response.status}; результат не подтверждён.")
                media_type = response.getheader("Content-Type", "").split(";", 1)[0].strip().lower()
                if media_type != "application/json":
                    _invalid("Собственная тестовая платформа вернула ответ неверного формата.")
                deadline = time.monotonic() + self._timeout
                raw = bytearray()
                while not response.isclosed():
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise TimeoutError()
                    sock.settimeout(remaining)
                    chunk = response.read1(min(65_536, self._max_response_bytes + 1 - len(raw)))
                    if not chunk:
                        break
                    raw.extend(chunk)
                    if len(raw) > self._max_response_bytes:
                        _invalid("Ответ собственной тестовой платформы превышает допустимый размер.")
                if response.length not in (None, 0):
                    _invalid("Собственная тестовая платформа вернула неполный ответ.")
                result = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_object,
                                    parse_constant=_invalid_constant)
                # Reject overflowed numbers and lone Unicode surrogates at any depth.
                json.dumps(result, ensure_ascii=False, allow_nan=False).encode("utf-8")
                if not isinstance(result, dict):
                    _invalid("Собственная тестовая платформа вернула ответ неверного формата.")
                return result
        except (OSError, http.client.HTTPException, ValueError, UnicodeError, RecursionError):
            _invalid("Ответ собственной тестовой платформы не получен или некорректен. Повторная отправка не разрешена; нужна сверка.")
        finally:
            if connection is not None:
                connection.close()

    def submit(self, op: Operation) -> None:
        """Send once under the ledger's grant; POST success is never a receipt."""
        self._request("/test-drafts", key=op.idempotency_key,
                      body={**{name: getattr(op, name) for name in _SCOPE}, "payload": op.payload})

    def reconcile(self, op: Operation) -> Receipt | None:
        """Independently verify saved scope/result; unknown never allows resubmit."""
        result = self._request("/operations/" + quote(op.operation_id, safe=""))
        if result is None:
            return None
        status = result.get("status")
        if status in ("pending", "unknown"):
            # Missing evidence is allowed; contradictory scope is never accepted.
            if any(name in result and result[name] != getattr(op, name) for name in _SCOPE):
                _invalid("Квитанция собственной тестовой платформы не совпала с операцией.")
            return None
        expected = {name: getattr(op, name) for name in _SCOPE}
        external_id = result.get("result_id")
        if (status != "committed" or any(result.get(name) != value for name, value in expected.items())
                or not isinstance(external_id, str) or not external_id.strip() or len(external_id) > 512
                or any(ord(c) < 32 for c in external_id)):
            _invalid("Квитанция собственной тестовой платформы некорректна или не совпала с операцией.")
        return Receipt(**expected, external_id=external_id)
