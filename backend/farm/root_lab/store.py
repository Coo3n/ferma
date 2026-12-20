from __future__ import annotations

import json
import sqlite3
import time
from contextlib import contextmanager, closing
from pathlib import Path
from uuid import uuid4

from .models import LabError, digest, initial
from . import safety


class Store:
    def __init__(self, path):
        self.path = path
        with closing(self.connect()) as db:
            version = db.execute("PRAGMA user_version").fetchone()[0]
            if version > 3:
                raise LabError("audit_storage_unavailable", 503)
            db.execute("PRAGMA journal_mode=WAL")
            if version == 0:
                db.executescript(Path(__file__).with_name("schema.sql").read_text(encoding="utf8"))
            if version < 2:
                db.executescript(Path(__file__).with_name("migration_002.sql").read_text(encoding="utf8"))
            if version < 3:
                db.executescript(Path(__file__).with_name("migration_003.sql").read_text(encoding="utf8"))

    def connect(self):
        db = sqlite3.connect(self.path, timeout=3)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        return db

    @contextmanager
    def tx(self, write=False):
        try:
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                yield db
        except (sqlite3.Error, OSError, json.JSONDecodeError):
            raise LabError("audit_storage_unavailable", 503) from None

    @staticmethod
    def event(db, result, kind, payload, snapshot_id=None):
        cursor = db.execute(
            "INSERT INTO root_events(job_id,serial,event_type,timestamp,json_payload,snapshot_id)"
            " VALUES(?,?,?,?,?,?)", (result["job_id"], result["serial"], kind, time.time(),
                                     json.dumps(payload), snapshot_id))
        return cursor.lastrowid

    def admit(self, serial, action, body, settings, validate, *, provider_cfg=None):
        payload = body.model_dump()
        key = digest([action, payload])
        with self.tx(True) as db:
            row = db.execute("SELECT * FROM root_jobs WHERE serial=? AND request_id=?",
                             (serial, body.request_id)).fetchone()
            if row:
                if key != row["payload_digest"]:
                    raise LabError("request_id_conflict")
                return json.loads(row["result_json"]), False
            if db.execute("SELECT 1 FROM root_jobs WHERE serial=? AND active=1", (serial,)).fetchone():
                raise LabError("device_busy")
            if db.execute("SELECT count(*) FROM root_jobs WHERE active=1").fetchone()[0] >= 34:
                raise LabError("queue_full")
            connection = validate()
            provider_digest = digest(self._provider_config(db, serial))
            if provider_cfg is not None and digest(provider_cfg) != provider_digest:
                raise LabError("preview_stale")
            now = time.time()
            if action != "verify" and not body.dry_run:
                preview = db.execute(
                    "SELECT * FROM root_jobs WHERE id_uuid=? AND serial=? AND action=? AND dry_run=1"
                    " AND state='preview' AND active=0 AND preview_used=0 AND identity_digest=?",
                    (body.preview_id, serial, action, body.identity_digest)).fetchone()
                if (not preview or preview["connection_digest"] != connection
                        or preview["updated_at"] + 120 <= now
                        or json.loads(preview["result_json"]).get("provider_digest") != provider_digest):
                    raise LabError("preview_stale")
                prior = json.loads(preview["request_json"])
                if any(prior.get(k) != payload.get(k) for k in ("profile", "snapshot_id", "packages")):
                    raise LabError("preview_stale")
                db.execute("UPDATE root_jobs SET preview_used=1 WHERE id_uuid=?", (body.preview_id,))
            result = initial(serial)
            result["provider_digest"] = provider_digest
            result.update(job_id=str(uuid4()), request_id=body.request_id, terminal=False, action=action, dry_run=body.dry_run,
                          identity_digest=body.identity_digest, deadline_at=now + settings["job"])
            db.execute("""INSERT INTO root_jobs(id_uuid,serial,action,state,requested_profile,
                dry_run,confirm,request_id,payload_digest,created_at,updated_at,deadline_at,
                active,result_json,connection_digest,request_json) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?,?,?)""",
                       (result["job_id"], serial, action, "pending", body.profile, body.dry_run,
                        body.confirm, body.request_id, key, now, now, result["deadline_at"],
                        json.dumps(result), connection, json.dumps(payload)))
            self.event(db, result, "admitted", {"timeouts": settings, "action": action})
            return result, True

    def publish(self, result, connection, terminal=False):
        with self.tx(True) as db:
            now = time.time()
            result["terminal"] = terminal
            if terminal and result.get("released_fence"):
                self.event(db, result, "fence_released", {"job_id": result["released_fence"]})
            if terminal and result.get("trigger") in ("reconnect", "boot_change", "initial"):
                self.event(db, result, "reconnect_recheck", {
                    "trigger": result["trigger"], "old_identity": result.get("old_identity"),
                    "new_identity": result.get("identity_summary"), "adb_uid": result["adb_uid"],
                    "reason_code": result["reason_code"], "baseline_status": result["baseline_status"],
                    "quarantine": result["quarantine"]})
            if (terminal and result.get("identity_summary") and result["identity_digest"]
                    and not result["quarantine"] and not result["reason_code"]
                    and "ro.build.fingerprint" not in result.get("baseline_diff", ())):
                self.event(db, result, "trusted_identity", {
                    "identity": result["identity_summary"], "snapshot_ids": result["snapshot_ids"],
                    "connection": connection})
            result["event_cursor"] = self.event(db, result, result["state"], {
                k: result[k] for k in ("reason_code", "root_status", "snapshot_ids", "baseline_status",
                                       "identity_digest", "adb_uid", "quarantine", "warnings")})
            points = result["snapshot_ids"]
            db.execute("""UPDATE root_jobs SET state=?,updated_at=?,active=?,result_json=?,
                connection_digest=?,avd_name=?,identity_digest=?,baseline_snapshot_id=?,
                recovery_snapshot_id=?,error_code=?,error_message=? WHERE id_uuid=?""",
                       (result["state"], now, not terminal, json.dumps(result), connection,
                        result.get("avd_name"), result["identity_digest"], points.get("baseline"),
                        points.get("recovery"), result["reason_code"], result["reason_code"], result["job_id"]))
            if terminal and result["identity_digest"]:
                db.execute("""INSERT OR REPLACE INTO root_devices
                    (serial,avd_name,identity_digest,last_action,adb_root_status,app_root_status,
                    mask_status,adb_uid_at_check,method_used,compatibility_reason_code,quarantine,
                    quarantined_at,baseline_snapshot_id,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                           (result["serial"], result.get("avd_name"), result["identity_digest"],
                            result["action"], result.get("adb_root_status", result["root_status"]), result["app_root_status"],
                            result["mask_status"], result["adb_uid"], result["method_used"],
                            result["reason_code"], result["quarantine"], now if result["quarantine"] else None,
                            points.get("baseline"), now))

    def recover(self, owner):
        with self.tx(True) as db:
            # Recover the last barrier decision even if the filesystem receipt
            # vanished or the process died between SQLite commit and unlink.
            decisions = db.execute("""SELECT * FROM root_events WHERE id_sequence IN
                (SELECT max(id_sequence) FROM root_events WHERE event_type IN
                ('fence','fence_released') GROUP BY serial)""").fetchall()
            for event in decisions:
                record = json.loads(event["json_payload"])
                serial = event["serial"]
                existing = safety.incident(serial)
                if event["event_type"] == "fence" and existing is None:
                    safety.guard(record, record["owner"])
                elif (event["event_type"] == "fence_released" and existing
                      and existing.get("owner") == owner and existing.get("job_id") == record["job_id"]):
                    safety.release(serial, record["job_id"])
            rows = db.execute("SELECT * FROM root_jobs WHERE active=1").fetchall()
            db.execute("""UPDATE root_commands SET result_state='interrupted',
                       ambiguity_flag=mutating,finished_at=? WHERE result_state='intent'""", (time.time(),))
        for row in rows:
            result = json.loads(row["result_json"])
            result.update(state="error", reason_code="interrupted", ready_for_adb_tests=False,
                          root_status="unverified", adb_root_status="unverified",
                          readiness="not_ready", telemetry_paused=False)
            if safety.fenced(row["serial"]):
                result.update(quarantine=True, device_state="quarantined", reason_code="ambiguous_command_result")
            self.publish(result, None, True)

    @staticmethod
    def _config_entry(name, payload):
        row = dict(payload or {})
        row.pop("provider", None)
        return {"provider": name, **row} if name else {}

    def provider_config(self, serial):
        with self.tx() as db:
            return self._provider_config(db, serial)

    @staticmethod
    def _provider_config(db, serial):
        row = db.execute("SELECT * FROM root_provider_config WHERE serial=?", (serial,)).fetchone()
        if not row:
            return {}
        return {kind: {"provider": row[f"{kind}_provider"], **json.loads(row[f"{kind}_json"] or "{}")}
                for kind in ("acquisition", "hiding") if row[f"{kind}_provider"]}

    def set_provider_config(self, serial, **kinds):
        with self.tx(True) as db:
            if db.execute("SELECT 1 FROM root_jobs WHERE serial=? AND active=1", (serial,)).fetchone():
                raise LabError("device_busy")
            row = db.execute("SELECT * FROM root_provider_config WHERE serial=?",
                             (serial,)).fetchone()
            stored = {kind: (row[f"{kind}_provider"], row[f"{kind}_json"]) for kind in ("acquisition", "hiding")} \
                if row else {kind: (None, "{}") for kind in ("acquisition", "hiding")}
            for kind, value in kinds.items():
                if value is None:
                    stored[kind] = (None, "{}")
                else:
                    name, params = value.get("provider"), {k: v for k, v in value.items() if k != "provider"}
                    stored[kind] = (name, json.dumps(params, sort_keys=True))
            db.execute("""INSERT INTO root_provider_config
                (serial,acquisition_provider,acquisition_json,hiding_provider,hiding_json,updated_at)
                VALUES(?,?,?,?,?,?)
                ON CONFLICT(serial) DO UPDATE SET acquisition_provider=excluded.acquisition_provider,
                acquisition_json=excluded.acquisition_json, hiding_provider=excluded.hiding_provider,
                hiding_json=excluded.hiding_json, updated_at=excluded.updated_at""",
                       (serial, stored["acquisition"][0], stored["acquisition"][1],
                        stored["hiding"][0], stored["hiding"][1], time.time()))
        return self.provider_config(serial)

    def trusted(self, serial):
        with self.tx() as db:
            row = db.execute("SELECT json_payload FROM root_events WHERE serial=? AND "
                             "event_type='trusted_identity' ORDER BY id_sequence DESC LIMIT 1", (serial,)).fetchone()
            return json.loads(row[0]) if row else None

    def latest(self, serial, job_id=None, request_id=None):
        with self.tx() as db:
            return self._latest(db, serial, job_id, request_id)

    @staticmethod
    def _latest(db, serial, job_id=None, request_id=None):
        where, args = "serial=?", [serial]
        if job_id:
            where += " AND id_uuid=?"
            args.append(job_id)
        if request_id:
            where += " AND request_id=?"
            args.append(request_id)
        row = db.execute("SELECT result_json,connection_digest FROM root_jobs WHERE " + where +
                         " ORDER BY created_at DESC,rowid DESC LIMIT 1", args).fetchone()
        if (job_id or request_id) and not row:
            raise LabError("job_not_found", 404)
        return (json.loads(row[0]), row[1]) if row else (initial(serial), None)

    def status_view(self, serial, owner, job_id=None, request_id=None):
        """One consistent read transaction; only project the 32 visible points."""
        with self.tx() as db:
            result, token = self._latest(db, serial, job_id, request_id)
            if job_id or request_id:
                latest = db.execute("SELECT id_uuid FROM root_jobs WHERE serial=?"
                                    " ORDER BY created_at DESC,rowid DESC LIMIT 1", (serial,)).fetchone()
                if latest and latest[0] != result["job_id"]:
                    result.update(ready_for_adb_tests=False, historical=True)
            result["event_cursor"] = db.execute(
                "SELECT coalesce(max(id_sequence),0) FROM root_events WHERE serial=?", (serial,)).fetchone()[0]
            points = [dict(row) for row in db.execute(
                """SELECT snapshot_id AS id, json_extract(json_payload,'$.role') AS role,
                          json_extract(json_payload,'$.created_at') AS created_at
                   FROM root_events WHERE serial=? AND event_type='snapshot_verified'
                     AND snapshot_id IS NOT NULL AND json_extract(json_payload,'$.owner')=?
                   ORDER BY id_sequence DESC LIMIT 32""", (serial, owner))]
            return result, token, self._provider_config(db, serial), points

    def points(self, serial):
        with self.tx() as db:
            return [json.loads(r[0]) for r in db.execute(
                "SELECT json_payload FROM root_events WHERE serial=? AND snapshot_id IS NOT NULL"
                " ORDER BY id_sequence DESC", (serial,))]

    def preview_identity(self, job_id):
        with self.tx() as db:
            row = db.execute("SELECT json_payload FROM root_events WHERE job_id=?"
                             " AND event_type='preview_identity'", (job_id,)).fetchone()
            if not row:
                raise LabError("preview_stale")
            return json.loads(row[0])

    def logs(self, serial, after):
        with self.tx() as db:
            events = [dict(r) for r in db.execute(
                "SELECT * FROM root_events WHERE serial=? AND id_sequence>? ORDER BY id_sequence LIMIT 100",
                (serial, after))]
            cursor = events[-1]["id_sequence"] if events else after
            commands = [dict(r) for r in db.execute(
                "SELECT c.* FROM root_commands c JOIN root_events e ON c.event_sequence=e.id_sequence"
                " WHERE e.serial=? AND e.id_sequence>? AND e.id_sequence<=? ORDER BY e.id_sequence",
                (serial, after, cursor))]
            return dict(events=events, commands=commands, event_cursor=cursor)
