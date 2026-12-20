"""Read-only evidence providers and laboratory monitor integration."""
from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from . import identity
from .models import LabError, RootRequest, digest, evidence_digest

log = logging.getLogger(__name__)


class AdbUid:
    name = "adb_uid"

    @staticmethod
    def measure(runner):
        uid = identity.uid(runner)
        return {"adb_uid": uid, "method_used": AdbUid.name,
                "root_status": "verified_adb_root" if uid == 0 else "missing"}


class AvdBaseline:
    name = "avd_baseline"

    @staticmethod
    def compare(observed, uid, baseline, evidence=None):
        if not observed["complete"]:
            return "unknown_due_to_missing_evidence", []
        if not baseline:
            return "missing", []
        old = baseline["identity"]
        differences = [key for key in ("serial", "avd_name", "boot", "version")
                       if old.get(key) != observed.get(key)]
        differences.extend(p for p in observed["props"] if old["props"].get(p) != observed["props"][p])
        if uid != baseline["uid"]:
            differences.append("adb_uid")
        if baseline.get("evidence_digest") and evidence is not None \
                and baseline["evidence_digest"] != evidence_digest(evidence):
            differences.append("root_evidence")
        if not differences and baseline["identity_digest"] != digest(observed):
            differences.append("identity_digest")
        return ("mismatch" if differences else "matching"), differences


class PermissionCheckProvider:
    """All reads are bound to an audited runner and the lease of its serial."""
    def __init__(self):
        self.uid = AdbUid()
        self.baseline = AvdBaseline()

    def device_identity(self, runner):
        return identity.collect(runner)

    def adb_root_status(self, runner):
        return self.uid.measure(runner)

    def baseline_status(self, observed, uid, baseline, evidence=None):
        return self.baseline.compare(observed, uid, baseline, evidence)

    def reconnect_recheck(self, previous, current):
        if not current["stable_digest"]:
            return "identity_incomplete"
        return identity.changed(previous, current) if previous else None


@dataclass(frozen=True)
class RootHidingProbeResult:
    status: str = "provider_absent"
    reason_code: str = "provider_absent_root_hiding"


class PhysicalDeviceRootProvider(Protocol):
    def capability(self, summary: dict) -> dict: ...


class MagiskRootHidingProvider(Protocol):
    def capability(self, summary: dict) -> dict: ...
    def evidence(self, summary: dict) -> RootHidingProbeResult: ...


def capability(status, reason=None, scope=None):
    return dict(status=status, available=status == "available", reason_code=reason, scope=scope)


class AdbRootProvider:
    """Admission policy for the existing experimental AVD path only."""
    @staticmethod
    def resolve(summary, enabled, blocked):
        if not enabled:
            return capability("unavailable", "device_root_provider_disabled")
        if blocked:
            return capability("unavailable", blocked)
        if not summary or not summary.get("stable_digest") or not summary.get("avd_name"):
            return capability("unavailable", "reconnect_recheck_required")
        if summary["build_type"] not in ("eng", "userdebug"):
            return capability("unavailable", "build_type_not_debuggable")
        if summary["debuggable"] != "1":
            return capability("unavailable", "not_debuggable")
        return capability("available", scope="adb_shell")


class CapabilityProviderRegistry:
    """Static provider catalogue. Configuration alone never installs a provider."""
    def resolve(self, serial, summary, enabled=False, blocked=None):
        avd = identity.is_avd(serial)
        absent = capability("provider_absent", "provider_absent_root_acquisition")
        return {
            "adb_uid": capability("available", scope="adb_shell"),
            "avd_baseline": (capability("available", scope="avd") if avd else
                             capability("not_applicable", "profile_not_lab_configurable")),
            "auto_root": (AdbRootProvider.resolve(summary, enabled, blocked) if avd else
                          capability("provider_absent", "physical_device_root_not_supported")),
            "physical_root": absent,
            "app_root": capability("provider_absent", "app_root_provider_absent"),
            "masking": capability("provider_absent", "provider_absent_root_hiding"),
        }

    def decorate(self, result, enabled=False, blocked=None, caps=None):
        if result["quarantine"]:
            blocked = "quarantine_active"
        resolved = self.resolve(result["serial"], result.get("identity_summary"), enabled, blocked)
        if caps is not None:
            resolved = {**resolved, **caps}
        # Feature flags and blockers apply to every source of capabilities.
        for key in ("auto_root", "masking"):
            cap = resolved[key]
            if cap["status"] == "provider_absent":
                continue
            if not enabled:
                resolved[key] = capability("unavailable", "device_root_provider_disabled")
            elif blocked and (key == "auto_root" or cap.get("available")):
                resolved[key] = capability("unavailable", blocked)
        evidence = result.get("provider_evidence") or {}
        mask_status = result.get("mask_status") or "provider_absent"
        if resolved["masking"]["status"] == "provider_absent" and mask_status not in (
                "masked_verified", "unmasked_verified", "in_progress"):
            mask_status = "provider_absent"
        result.update(capability=resolved, providers=resolved, mask_status=mask_status,
                      feature_flags={"adb_root": enabled, "avd": identity.is_avd(result["serial"])})
        if result["device_state"] == "isolated_ok":
            result["device_state"] = "normal"
        if result["baseline_status"] == "unknown_due_to_identity_loss":
            result["baseline_status"] = "unknown_due_to_identity_mismatch"
        result["adb_root_status"] = ("verified_adb_scope" if result["root_status"] == "verified_adb_root"
                                     else "verified_su_scope" if (result["root_status"] == "missing"
                                                                  and evidence.get("su_uid") == 0)
                                     else result["root_status"])
        if result["adb_root_status"] == "verified_su_scope":
            result["root_status"] = "verified_su_scope"
        reasons = [result["reason_code"], *result["warnings"]]
        if result["quarantine"]:
            reasons.append("quarantine_active")
        if result["baseline_status"] in ("missing", "mismatch"):
            reasons.append("baseline_" + result["baseline_status"])
        if result["adb_root_status"] == "verified_adb_scope":
            reasons.append("adb_scope_only")
        elif result["adb_root_status"] == "verified_su_scope":
            reasons.append("su_scope_only")
        if result["reason_code"] == "physical_device_root_not_supported":
            reasons.append("provider_absent_root_acquisition")
        result["reason_codes"] = list(dict.fromkeys(filter(None, reasons)))
        if result["baseline_status"] == "unknown_due_to_identity_mismatch":
            ready = "blocked_identity_mismatch"
        elif result["quarantine"]:
            ready = "blocked_quarantine"
        elif not result["identity_digest"] or result["adb_uid"] is None:
            ready = "blocked_missing_evidence"
        elif result["ready_for_adb_tests"] and not blocked and not result.get("dry_run"):
            ready = "ready_for_adb_scope_tests"
        else:
            ready = "not_ready"
        result["readiness"] = ready
        result["ready_for_adb_tests"] = ready == "ready_for_adb_scope_tests"
        return result


class Recheck:
    """Detect edges without holding a monitor lock while submitting any work."""
    def __init__(self, service, *, check_initial=False):
        self.service = service
        self.check_initial = check_initial
        self.previous = {}
        self.pending = {}

    def sample(self, devices, sample):
        """Transport edges do not depend on the optional telemetry schedule."""
        boots = {}
        if not sample.get("error"):
            for entry in sample.get("history", []):
                for serial, row in entry["devices"].items():
                    count = (row.get("report") or {}).get("runtime", {}).get("boot_count")
                    if type(count) is int:
                        boots.setdefault(serial, count)
        return self.tick(devices, boots)

    def tick(self, devices, boots):
        jobs = []
        eligible = {d.serial: d for d in devices if d.lab_only and not d.lab_state_error}
        self.previous = {k: v for k, v in self.previous.items() if k in eligible}
        self.pending = {k: v for k, v in self.pending.items() if k in eligible}
        for serial, d in eligible.items():
            pending = self.pending.get(serial)
            retry = False
            if pending:
                if not pending.done():
                    continue
                retry = pending.cancelled() or pending.exception() is not None
                if not retry:
                    retry = pending.result().get("reason_code") in (
                        "device_busy", "audit_storage_unavailable", "dispatcher_unavailable",
                        "offline_device", "disconnected_device", "unauthorized_device")
                if not retry:
                    self.pending.pop(serial)
            token = d._connection_token if d.online else None
            old_token, old_boot = self.previous.get(serial, (token, None))
            boot = boots.get(serial)
            if type(boot) is not int:
                boot = old_boot
            trigger = None
            if retry:
                trigger = "reconnect"
            elif self.check_initial and serial not in self.previous and d.online:
                trigger = "initial"
            elif old_token != token:
                trigger = "reconnect"
            elif old_boot is not None and boot != old_boot:
                trigger = "boot_change"
            if trigger and d.online:
                if d.busy_action or d.busy_job or not d.enabled:
                    continue
                try:
                    job = self.service.submit(serial, "verify", RootRequest(request_id=str(uuid4())),
                                              trigger=trigger)
                except LabError as exc:
                    if exc.code in ("queue_full", "device_busy"):
                        continue
                    raise
                job.add_done_callback(self._completed)
                self.pending[serial] = job
                jobs.append(job)
            self.previous[serial] = token, boot
        return jobs

    @staticmethod
    def _completed(job):
        if not job.cancelled() and job.exception():
            log.error("Root Lab: не удалось завершить автоматическую проверку %s", job.job_id)


def start_monitor(watch, devices, get_service):
    """Always watch isolated transports; reuse optional telemetry boot counters."""
    stopped = threading.Event()

    def monitor():
        checker = None
        while not stopped.wait(3):
            try:
                sample = watch.snapshot()
                if checker is None:
                    checker = Recheck(get_service(), check_initial=True)
                checker.sample(devices.all(), sample)
            except Exception:
                log.exception("Root Lab: ошибка наблюдения за подключениями")
                if stopped.wait(30):
                    return

    worker = threading.Thread(target=monitor, name="root-lab-recheck", daemon=True)
    worker.start()

    def stop():
        stopped.set()
        worker.join()
    return stop
