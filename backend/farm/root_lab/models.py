from __future__ import annotations

import hashlib
import json
import re
from uuid import UUID

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, StrictBool, field_validator


class LabError(Exception):
    def __init__(self, code, status=409):
        super().__init__(code)
        self.code = code
        self.status = status


class RootRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    request_id: str
    profile: str = Field(default="avd_adb", max_length=64)
    dry_run: StrictBool = True
    confirm: StrictBool = False
    identity_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    preview_id: str | None = None
    snapshot_id: str | None = Field(default=None, validation_alias=AliasChoices("snapshot_id", "recovery_id"))
    packages: list[str] | None = Field(default=None, max_length=64)

    @field_validator("request_id", "preview_id", "snapshot_id")
    @classmethod
    def canonical(cls, value):
        return str(UUID(value)) if value is not None else None

    @field_validator("packages")
    @classmethod
    def valid_packages(cls, value):
        if value is None:
            return None
        for package in value:
            if not isinstance(package, str) or not re.fullmatch(r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*", package):
                raise ValueError("invalid package name")
        return sorted(set(value))


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def evidence_digest(evidence):
    """One digest over the root-evidence facts that providers re-measure."""
    return digest({k: (evidence or {}).get(k) for k in ("uid", "su_uid", "magisk", "denylist")})


def initial(serial):
    return dict(job_id=None, serial=serial, identity_digest=None, state="pending",
                root_status="unverified", app_root_status="not_checked_provider_absent",
                mask_status="provider_absent", method_used=None, reason_code=None,
                snapshot_ids={}, event_cursor=0, warnings=[], baseline_status="missing",
                device_state="normal", quarantine=False, ready_for_adb_tests=False,
                identity_summary=None, readiness="not_ready", adb_root_status="unverified",
                telemetry_paused=False, terminal=True, adb_uid=None, checked_at=None,
                provider=None, provider_evidence=None)
