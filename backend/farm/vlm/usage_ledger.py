"""Observed ask/chat requests, separate from the reservation/refund quota.

Only allowlisted metadata and numeric usage are retained. Missing provider usage
is unknown, including failed attempts before a retry. One process owns the file,
as for usage.py. Accounting failures must never replace a model result/error.
"""
from __future__ import annotations

import copy
import json
import os
import threading
import time
import uuid
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from .. import config

KEEP_DAYS = 14
RECENT_LIMIT = 200
_COUNTS = ("calls", "attempts", "retry_count", "errors", "latency_ms")
_TOKENS = ("input", "output", "total")
_PURPOSES = {"unknown", "advise", "agent", "analyze", "locate", "plan", "probe",
             "review", "draft", "connection_test"}
_purpose = ContextVar("ai_usage_purpose", default="unknown")
_lock = threading.RLock()
_data: dict | None = None
_data_path = ""
_error: str | None = None


@contextmanager
def purpose(name: str):
    token = _purpose.set(name if name in _PURPOSES else "unknown")
    try:
        yield
    finally:
        _purpose.reset(token)


def _today() -> str:
    return date.today().isoformat()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _path() -> Path:
    quota = Path(config.VLM_USAGE_FILE)
    return quota.with_name(quota.stem + "_calls.json")


def _empty() -> dict:
    return {**dict.fromkeys(_COUNTS, 0), "tokens": dict.fromkeys(_TOKENS, 0),
            "reported_tokens": dict.fromkeys(_TOKENS, 0),
            "unknown_token_attempts": dict.fromkeys(_TOKENS, 0)}


def _trim(data: dict) -> None:
    edge = (date.fromisoformat(_today()) - timedelta(days=KEEP_DAYS - 1)).isoformat()
    data["days"] = {day: value for day, value in data["days"].items() if day >= edge}
    data["recent"] = [r for r in data["recent"] if r["day"] >= edge][:RECENT_LIMIT]


def _valid_stats(value) -> bool:
    if not isinstance(value, dict):
        return False
    if not all(type(value.get(k)) is int and value[k] >= 0 for k in _COUNTS):
        return False
    for group in ("tokens", "reported_tokens", "unknown_token_attempts"):
        fields = value.get(group)
        if not isinstance(fields, dict) or set(fields) != set(_TOKENS):
            return False
        if not all((group == "tokens" and v is None) or (type(v) is int and v >= 0)
                   for v in fields.values()):
            return False
    return True


def _load() -> dict:
    global _data, _data_path, _error
    path = str(_path())
    if _data is None or _data_path != path:
        _data_path, _error = path, None
        _data = {"version": 1, "started_at": _now(), "complete": True, "days": {}, "recent": []}
        try:
            raw = json.loads(Path(path).read_text("utf-8"))
            if (not isinstance(raw, dict) or raw.get("version") != 1
                    or not isinstance(raw.get("started_at"), str)
                    or type(raw.get("complete")) is not bool
                    or not isinstance(raw.get("days"), dict)
                    or not all(_valid_stats(v) for v in raw["days"].values())
                    or not isinstance(raw.get("recent"), list)
                    or not all(_valid_stats(r) and isinstance(r.get("day"), str)
                               for r in raw["recent"])):
                raise ValueError("invalid ledger")
            _data = raw
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError):
            _data["complete"], _error = False, "read_failed"
    _trim(_data)
    return _data


def _write(data: dict) -> None:
    path = _path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f"{path.name}.{uuid.uuid4().hex}.tmp")
    try:
        with open(tmp, "w", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as f:
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _record(event: dict) -> None:
    global _error
    with _lock:
        data = _load()
        summary = data["days"].setdefault(event["day"], _empty())
        for key in _COUNTS:
            summary[key] += event[key]
        for key in _TOKENS:
            summary["reported_tokens"][key] += event["reported_tokens"][key]
            summary["unknown_token_attempts"][key] += event["unknown_token_attempts"][key]
            summary["tokens"][key] = (None if summary["unknown_token_attempts"][key]
                                      else summary["reported_tokens"][key])
        data["recent"].insert(0, event)
        _trim(data)
        try:
            _write(data)
        except OSError:
            _error = "write_failed"
        else:
            _error = None if data["complete"] else "read_failed"


def snapshot() -> dict:
    with _lock:
        data = _load()
        complete = data["complete"] and _error is None
        summary = copy.deepcopy(data["days"].get(_today(), _empty()))
        if not complete:
            summary["tokens"] = dict.fromkeys(_TOKENS)
        return {"day": _today(), "started_at": data["started_at"], "complete": complete,
                "accounting_error": _error, "retention_days": KEEP_DAYS,
                "recent_limit": RECENT_LIMIT, "today": summary,
                "recent": copy.deepcopy(data["recent"])}


class Call:
    """One logical client call; retry_count covers retries within that call."""

    def __init__(self, model):
        self.model = "".join(c for c in str(model or "") if c.isprintable())[:160]
        self.purpose = _purpose.get()
        self.attempts: list[dict] = []

    def __enter__(self):
        self.started = time.perf_counter()
        return self

    def attempt(self) -> None:
        self.attempts.append(dict.fromkeys(_TOKENS))

    def received(self, reply) -> None:
        usage = reply.get("usage") if isinstance(reply, dict) else None
        if not isinstance(usage, dict):
            return
        for name, aliases in (("input", ("prompt_tokens", "input_tokens")),
                              ("output", ("completion_tokens", "output_tokens")),
                              ("total", ("total_tokens",))):
            for key in aliases:
                value = usage.get(key)
                if type(value) is int and 0 <= value <= 2**63 - 1:
                    self.attempts[-1][name] = value
                    break

    def __exit__(self, exc_type, exc, tb):
        global _error
        if not self.attempts:
            return False
        try:
            event = {**_empty(), "day": _today(), "at": _now(), "purpose": self.purpose,
                     "model": self.model, "status": "error" if exc_type else "ok", "calls": 1,
                     "attempts": len(self.attempts), "retry_count": len(self.attempts) - 1,
                     "errors": int(exc_type is not None),
                     "latency_ms": max(0, round((time.perf_counter() - self.started) * 1000))}
            for name in _TOKENS:
                values = [a[name] for a in self.attempts]
                event["reported_tokens"][name] = sum(v for v in values if v is not None)
                event["unknown_token_attempts"][name] = sum(v is None for v in values)
                event["tokens"][name] = (None if None in values else event["reported_tokens"][name])
            _record(event)
        except Exception:  # Accounting is best effort; never expose an error's content.
            with _lock:
                _error = "record_failed"
                if _data is not None:
                    _data["complete"] = False
        return False
