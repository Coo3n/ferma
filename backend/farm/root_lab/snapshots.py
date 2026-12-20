from __future__ import annotations

import time
from uuid import uuid4

from . import root_providers
from .identity import require_same, stable
from .models import LabError, digest


class Snapshots:
    """Only locally owned, confirmed Phase-1 receipts can select console tags.

    Emulator devices use console snapshots (``backend="console"``).  Physical
    devices have no console: their checkpoints are evidence receipts plus the
    provider undo plan recorded at save time (``backend="evidence"``).
    """
    def __init__(self, job):
        self.job = job
        self.owner = job.service.owner
        self.store = job.service.store

    def baseline(self, identity):
        return next((p for p in self.store.points(identity["serial"])
                     if p["owner"] == self.owner and p["role"] == "baseline"
                     and p["identity"]["avd_name"] == identity["avd_name"]), None)

    def exists(self, tag):
        return any(tag in line.split() for line in
                   self.job.runner.run("emu", "avd", "snapshot", "list"))

    @staticmethod
    def evidence_point(point):
        return point.get("backend") == "evidence"

    def target(self):
        job = self.job
        point = next((p for p in self.store.points(job.serial) if p["id"] == job.body.snapshot_id), None)
        if not point:
            raise LabError("snapshot_unavailable")
        if point["owner"] != self.owner or point["serial"] != job.serial:
            raise LabError("snapshot_ownership_mismatch")
        if self.evidence_point(point):
            if (point["version"] != 2 or point["identity_digest"] != digest(point["identity"])
                    or point.get("tag") is not None or not point.get("evidence")):
                raise LabError("snapshot_incompatible_metadata")
        elif (point["version"] != 1 or point["identity_digest"] != digest(point["identity"])
                or point["tag"] != "phase1_" + point["id"].replace("-", "")):
            raise LabError("snapshot_incompatible_metadata")
        if job.incident:
            allowed = job.incident.get("snapshot_ids", {})
            if (job.incident.get("owner") != self.owner
                    or point["id"] not in (allowed.get("recovery"), allowed.get("baseline"))):
                raise LabError("snapshot_ownership_mismatch")
        require_same(point["identity"], job.identity, allow_boot=True)
        if not self.evidence_point(point) and not self.exists(point["tag"]):
            raise LabError("snapshot_unavailable")
        return point

    def save(self, role):
        job = self.job
        # Leave room for a return point and never prevent emergency rollback
        # merely because older local receipts filled the ordinary quota.
        if not job.incident and sum(stable(p["identity"]) == stable(job.identity)
                                    for p in self.store.points(job.serial)) >= (15 if role == "return" else 14):
            raise LabError("snapshot_capacity")
        key = uuid4()
        now = time.time()
        if job.physical:
            job.stage("saving_" + role)
            evidence = job.probe()
            point = dict(id=str(key), tag=None, role=role, owner=self.owner, version=2,
                         backend="evidence", identity=job.identity,
                         identity_digest=digest(job.identity), serial=job.serial,
                         job_id=job.result["job_id"], created_at=now,
                         uid=job.result["adb_uid"], su_uid=evidence.get("su_uid"),
                         evidence=evidence,
                         evidence_digest=root_providers.evidence_digest(evidence))
        else:
            tag = "phase1_" + key.hex
            if self.exists(tag):
                raise LabError("snapshot_ownership_mismatch")
            job.stage("saving_" + role)
            job.write("emu", "avd", "snapshot", "save", tag)
            if not self.exists(tag):
                raise LabError("snapshot_unavailable")
            job.recheck()
            point = dict(id=str(key), tag=tag, role=role, owner=self.owner, version=1,
                         backend="console", identity=job.identity, identity_digest=digest(job.identity),
                         serial=job.serial, job_id=job.result["job_id"], created_at=now,
                         uid=job.result["adb_uid"])
        with self.store.tx(True) as db:
            self.store.event(db, job.result, "snapshot_verified", point, str(key))
        job.result["snapshot_ids"][role] = str(key)
        job.update_fence()
        return point
