"""Durable guard for side effects in an operator's own platform adapter.

The ledger grants one submit callback per logical operation, not exactly-once
delivery. After a crash, only an independent reconcile callback can establish
the result. Missing evidence never authorizes another submit.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import tempfile
import time
from contextlib import contextmanager
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Callable

from . import config

OPERATIONS_FILE = config.DATA_DIR / "operations.sqlite3"
_STATES = {"prepared", "submitted", "confirmed", "uncertain"}
_SCOPE = ("operation_id", "account_id", "payload_hash", "revision")
_APPLICATION_ID = 0x4641524D
_SCHEMA_VERSION = 1
_SCHEMA = ("CREATE TABLE operations ("
           "operation_id TEXT PRIMARY KEY, account_id TEXT NOT NULL, "
           "payload_hash TEXT NOT NULL, revision TEXT NOT NULL, "
           "state TEXT NOT NULL CHECK(state IN ('prepared','submitted','confirmed','uncertain')), "
           "receipt TEXT, created_at REAL NOT NULL, updated_at REAL NOT NULL)")
_COLUMNS = [("operation_id", "TEXT", 0, 1), ("account_id", "TEXT", 1, 0),
            ("payload_hash", "TEXT", 1, 0), ("revision", "TEXT", 1, 0),
            ("state", "TEXT", 1, 0), ("receipt", "TEXT", 0, 0),
            ("created_at", "REAL", 1, 0), ("updated_at", "REAL", 1, 0)]


class OperationError(RuntimeError):
    """Safe, operator-facing operation failure."""


class OperationMismatch(OperationError):
    """An ID, payload, account, revision or receipt does not match."""


class OperationUncertain(OperationError):
    """The side effect may have happened; submitting again is forbidden."""


class LedgerUnavailable(OperationError):
    """Durable state cannot be trusted; no action may be submitted."""


def _text(value, name: str, limit=256) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit or any(ord(c) < 32 for c in value):
        raise OperationMismatch(f"Операция: {name} должен быть непустым идентификатором до {limit} символов.")
    return value


def _json(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _payload(value) -> str:
    def check(item):
        if isinstance(item, dict):
            if not all(isinstance(k, str) for k in item):
                raise ValueError("non-string key")
            for v in item.values():
                check(v)
        elif isinstance(item, list):
            for v in item:
                check(v)
        elif item is not None and type(item) not in (str, int, float, bool):
            raise ValueError("non-JSON value")
    try:
        if not isinstance(value, dict):
            raise ValueError("object required")
        check(value)
        raw = _json(value)
        if len(raw.encode("utf-8")) > 1_000_000:
            raise ValueError("too large")
        return raw
    except (ValueError, TypeError, RecursionError, UnicodeError):
        raise OperationMismatch("Операция: payload должен быть JSON-объектом до 1 МБ без NaN и бесконечности.") from None


@dataclass(frozen=True)
class Operation:
    operation_id: str
    account_id: str
    payload_hash: str
    revision: str
    _payload_json: str = field(repr=False)

    @property
    def payload(self) -> dict:
        """A fresh copy: adapter mutations cannot change the accepted request."""
        return json.loads(self._payload_json)

    @property
    def idempotency_key(self) -> str:
        scope = {name: getattr(self, name) for name in _SCOPE}
        return "farm-op-" + hashlib.sha256(_json(scope).encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Receipt:
    """Metadata from independently verified remote evidence, not submit success.

    A Python type cannot prove an external fact. The reconcile adapter must
    actually read and verify the remote operation before constructing this.
    """
    operation_id: str
    account_id: str
    payload_hash: str
    revision: str
    external_id: str


@dataclass(frozen=True)
class Record:
    operation_id: str
    account_id: str
    payload_hash: str
    revision: str
    state: str
    receipt: Receipt | None
    created_at: float
    updated_at: float


def _matches(left, right) -> bool:
    return all(getattr(left, name) == getattr(right, name) for name in _SCOPE)


def _receipt(value, operation) -> Receipt:
    if not isinstance(value, Receipt) or not _matches(value, operation):
        raise OperationMismatch("Квитанция не подтверждает эту операцию, аккаунт, данные и версию. Повторная отправка заблокирована.")
    _text(value.external_id, "external_id квитанции", 512)
    return value


class Ledger:
    def __init__(self, path: Path | str | None = None):
        self.path = Path(path if path is not None else OPERATIONS_FILE)

    def _create(self):
        """Publish a fully initialized DB atomically, never an empty live file.

        Concurrent first users may each build a temporary DB, but link() grants
        exactly one publication and never replaces an existing damaged ledger.
        """
        fd, name = tempfile.mkstemp(prefix=".operations-init-", dir=self.path.parent)
        db = None
        try:
            db = sqlite3.connect(name, isolation_level=None)
            db.execute("PRAGMA synchronous=EXTRA")
            db.execute("BEGIN IMMEDIATE")
            db.execute(_SCHEMA)
            db.execute(f"PRAGMA application_id={_APPLICATION_ID}")
            db.execute(f"PRAGMA user_version={_SCHEMA_VERSION}")
            db.commit()
            db.close()
            db = None
            os.fsync(fd)
            try:
                os.link(name, self.path)
            except FileExistsError:
                return  # Another initializer published; validate its DB below.
            directory = os.open(self.path.parent, os.O_RDONLY)
            try:
                os.fsync(directory)
            finally:
                os.close(directory)
        finally:
            if db is not None:
                db.close()
            os.close(fd)
            Path(name).unlink(missing_ok=True)

    @staticmethod
    def _validate_schema(db):
        app_id = db.execute("PRAGMA application_id").fetchone()[0]
        version = db.execute("PRAGMA user_version").fetchone()[0]
        columns = [(r["name"], r["type"], r["notnull"], r["pk"])
                   for r in db.execute("PRAGMA table_info(operations)")]
        if app_id != _APPLICATION_ID or version != _SCHEMA_VERSION or columns != _COLUMNS:
            raise LedgerUnavailable("Схема журнала операций отсутствует или повреждена. Отправка остановлена; восстановите журнал.")

    @contextmanager
    def _db(self):
        db = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            if not self.path.exists():
                self._create()
            if not self.path.is_file():
                raise OSError("not a regular file")
            os.chmod(self.path, 0o600)
            # rw must not create a new file if the path disappears during open.
            db = sqlite3.connect(self.path.absolute().as_uri() + "?mode=rw", uri=True,
                                 timeout=5, isolation_level=None)
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA synchronous=EXTRA")
            db.execute("BEGIN IMMEDIATE")
            self._validate_schema(db)
            yield db
            db.commit()
        except (sqlite3.Error, OSError):
            raise LedgerUnavailable("Журнал операций недоступен. Отправка остановлена; восстановите журнал, не удаляя его.") from None
        finally:
            if db is not None:
                # Closing an uncommitted connection rolls back failed transitions.
                db.close()

    @staticmethod
    def _record(row) -> Record | None:
        if row is None:
            return None
        try:
            data = dict(row)
            encoded = data.pop("receipt")
            r = Receipt(**json.loads(encoded)) if encoded is not None else None
            record = Record(**data, receipt=r)
            for key in _SCOPE:
                _text(getattr(record, key), key)
            if record.state not in _STATES or (r is not None) != (record.state == "confirmed"):
                raise ValueError("invalid state")
            if r is not None:
                _receipt(r, record)
            return record
        except (ValueError, TypeError, OperationError):
            raise LedgerUnavailable("Запись журнала операций повреждена. Отправка остановлена; восстановите журнал.") from None

    def get(self, operation_id: str) -> Record | None:
        _text(operation_id, "operation_id")
        with self._db() as db:
            return self._record(db.execute("SELECT * FROM operations WHERE operation_id=?", (operation_id,)).fetchone())

    @staticmethod
    def _checked(db, op: Operation) -> Record:
        record = Ledger._record(db.execute("SELECT * FROM operations WHERE operation_id=?", (op.operation_id,)).fetchone())
        if record is None:
            raise LedgerUnavailable("Запись операции исчезла. Отправка остановлена; восстановите журнал.")
        if not _matches(record, op):
            raise OperationMismatch("Этот operation_id уже связан с другим аккаунтом, данными или версией. Отправка остановлена.")
        return record

    def prepare(self, operation_id: str, *, account_id: str, payload: dict, revision: str) -> Operation:
        raw = _payload(payload)
        op = Operation(_text(operation_id, "operation_id"), _text(account_id, "account_id"),
                       hashlib.sha256(raw.encode("utf-8")).hexdigest(), _text(revision, "revision"), raw)
        now = time.time()
        with self._db() as db:
            db.execute("INSERT OR IGNORE INTO operations VALUES (?,?,?,?, 'prepared', NULL,?,?)",
                       (op.operation_id, op.account_id, op.payload_hash, op.revision, now, now))
            self._checked(db, op)
        return op

    def _claim(self, op: Operation) -> tuple[Record, bool]:
        with self._db() as db:
            record = self._checked(db, op)
            if record.state != "prepared":
                return record, False
            db.execute("UPDATE operations SET state='submitted', updated_at=? WHERE operation_id=?",
                       (time.time(), op.operation_id))
            # Context-manager commit completes before the caller gets permission.
            return record, True

    def _uncertain(self, op: Operation) -> Record:
        with self._db() as db:
            self._checked(db, op)
            db.execute("UPDATE operations SET state='uncertain', updated_at=? "
                       "WHERE operation_id=? AND state='submitted'", (time.time(), op.operation_id))
            return self._checked(db, op)

    def _confirm(self, op: Operation, receipt: Receipt) -> Receipt:
        with self._db() as db:
            record = self._checked(db, op)
            if record.state == "confirmed":
                if record.receipt != receipt:
                    raise OperationMismatch("Для операции получены разные квитанции. Нужна проверка собственной платформы.")
                return record.receipt
            if record.state not in ("submitted", "uncertain"):
                raise OperationMismatch("Операция ещё не отправлялась; квитанция не принята.")
            db.execute("UPDATE operations SET state='confirmed', receipt=?, updated_at=? WHERE operation_id=?",
                       (_json(asdict(receipt)), time.time(), op.operation_id))
        return receipt

    def execute(self, operation_id: str, *, account_id: str, payload: dict, revision: str,
                submit: Callable[[Operation], object], reconcile: Callable[[Operation], Receipt | None]) -> Receipt:
        if not callable(submit) or not callable(reconcile):
            raise OperationMismatch("Операция требует submit и независимый reconcile adapter.")
        op = self.prepare(operation_id, account_id=account_id, payload=payload, revision=revision)
        record, claimed = self._claim(op)
        if record.state == "confirmed":
            return record.receipt
        if claimed:
            try:
                submit(op)  # Return value deliberately ignored: acceptance is not proof.
            except BaseException:
                self._uncertain(op)
                raise
        try:
            result = reconcile(op)
            if result is not None:
                result = _receipt(result, op)
        except BaseException:
            self._uncertain(op)
            raise
        if result is None:
            latest = self._uncertain(op)
            if latest.state == "confirmed":
                return latest.receipt
            raise OperationUncertain("Результат операции неизвестен. Повторная отправка заблокирована; повтор запуска выполнит только сверку квитанции.")
        return self._confirm(op, result)


class OperationsMixin:
    def operation(self, operation_id: str, *, account_id: str, payload: dict,
                  submit: Callable[[Operation], object], reconcile: Callable[[Operation], Receipt | None]) -> Receipt:
        """Execute/reconcile an own-platform operation under the accepted bundle.

        Use a stable logical operation ID, not job ID or a new UUID on retry.
        No frozen revision means no submit. Operation errors stop the scenario;
        retrying it can reconcile uncertainty but cannot resend the operation.
        """
        from .context import Cancelled, Finished, StepFailed

        self.check_cancel()
        # Only this invocation's evidence is exposed; never query a possibly
        # unrelated ledger row after validation fails. Keep attempts separate.
        evidence = {"operation_id": operation_id[:256] if isinstance(operation_id, str) else "",
                    "state": "unavailable"}
        note = getattr(self, "operation_note", None)
        if note:
            note(evidence)

        def observed(callback):
            if not callable(callback):
                return callback  # Preserve Ledger's validation-before-submit.
            def invoke(op):
                evidence["state"] = "uncertain"
                try:
                    return callback(op)
                except (Cancelled, Finished, StepFailed):
                    raise  # Preserve scenario cancellation and explicit control flow.
                except Exception:
                    # Adapter transports may include credentials in exceptions.
                    self.fail("Адаптер платформы не смог подтвердить результат операции.",
                              failure_kind="operation_uncertain")
            return invoke

        revision = getattr(getattr(self, "_execution_scenarios", None), "bundle_revision", "")
        if not revision:
            self.fail("Операция требует принятую версию сценария. Запустите сохранённый сценарий через ферму.",
                      failure_kind="operation_unavailable")
        try:
            result = Ledger().execute(operation_id, account_id=account_id, payload=payload,
                                      revision=revision, submit=observed(submit), reconcile=observed(reconcile))
        except OperationError as exc:
            self.fail(str(exc), failure_kind="operation_uncertain" if evidence["state"] == "uncertain"
                      else "operation_unavailable")
        evidence.update(state="confirmed", external_id=result.external_id)
        self.log("Операция подтверждена квитанцией собственной платформы.")
        return result
