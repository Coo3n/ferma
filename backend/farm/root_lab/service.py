from __future__ import annotations

import logging
import os
import threading
import time
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException

from .. import accounts, config
from ..devices.registry import DeviceUnavailable
from ..devices.runner import ACTIVE, TRIAL_DROPPED, runner as farm_runner
from ..lab_avd import no_accounts
from . import identity, root_providers, safety, transport
from .models import LabError, digest
from .providers import CapabilityProviderRegistry, PermissionCheckProvider
from .root_providers import RootProviderRegistry
from .snapshots import Snapshots
from .store import Store

log = logging.getLogger(__name__)
MISMATCH = {"avd_metadata_mismatch", "fingerprint_mismatch", "identity_mismatch"}
RESTORE = {"restore", "rollback"}
READ_ONLY = {"verify", "preview"}
PROVIDERS = {"app_root": "app_root_provider_absent", "mask": "provider_absent_root_hiding",
             "exploit": "exploit_provider_absent", "fastboot": "fastboot_provider_absent",
             "bootloader": "bootloader_provider_absent"}
# profile -> its explicit reason code plus a (family, adapter) expectation.
# The profile is the client's assertion about which provider must run: the
# device has to be configured for exactly that family or the request is
# rejected with that provider's reason code before any ADB command.
PROFILE_REASONS = {**PROVIDERS, "physical_root": "physical_device_root_not_supported",
                   "root_hiding": "provider_absent_root_hiding",
                   "magisk": "magisk_provider_absent",
                   "adb_debuggable": "adb_root_unavailable_on_profile",
                   "magisk_su": "magisk_provider_absent",
                   "adb_root_avd": "adb_root_unavailable_on_profile"}
PROFILE_HINTS = {"adb_root_avd": ("acquisition", "adb_root_avd"),
                 "adb_debuggable": ("acquisition", "adb_debuggable"),
                 "magisk_su": ("acquisition", "magisk_su"),
                 "fastboot": ("acquisition", "fastboot"),
                 "exploit": ("acquisition", "exploit"),
                 "physical_root": ("acquisition", None),
                 "root_hiding": ("hiding", None),
                 "mask": ("hiding", None),
                 "magisk": (None, "magisk")}
PROFILES = {"avd_adb", *PROFILE_REASONS}


def offline(device):
    if not device:
        return "disconnected_device"
    if not device.online:
        return "unauthorized_device" if device.state == "unauthorized" else "offline_device"
    return None


def connection(device):
    return digest(device._connection_token) if device and device.online else None


def health_block(d):
    if d.temperature is not None and d.temperature >= config.TEMP_ALERT_C:
        return "temperature_anomaly"
    if d.ram_free is not None and d.ram_free <= config.RAM_ALERT_FREE_PCT:
        return "memory_anomaly"
    if (d.operation_block_reason or d.temperature is None or d.ram_free is None
            or not d.power_observed_at or time.time() - d.power_observed_at > max(120, config.HEALTH_INTERVAL * 8)):
        return "telemetry_unavailable"
    return None


class Service:
    def __init__(self, registry, *, execute=transport.execute, enable_root=None):
        self.registry, self.execute = registry, execute
        self.enable_root = (os.getenv("ROOT_LAB_ENABLE_ADB_ROOT", "").lower() in ("true", "1")
                            if enable_root is None else enable_root)
        self.settings = transport.settings()
        self.providers = PermissionCheckProvider()
        self.capabilities = CapabilityProviderRegistry()
        folder = Path(config.DATA_DIR) / "root-lab"
        folder.mkdir(parents=True, exist_ok=True)
        self.lockfile = (folder / "dispatcher.lock").open("a+b")
        try:
            if os.name == "posix":
                import fcntl
                fcntl.flock(self.lockfile, fcntl.LOCK_EX | fcntl.LOCK_NB)
            else:
                import msvcrt
                self.lockfile.seek(0)
                msvcrt.locking(self.lockfile.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            self.lockfile.close()
            raise LabError("dispatcher_unavailable", 503) from None
        try:
            owner = folder / "lab-id"
            if not owner.exists():
                with owner.open("x") as f:
                    f.write(str(uuid4()))
                    f.flush()
                    os.fsync(f.fileno())
            self.owner = str(UUID(owner.read_text()))
            self.store = Store(folder / "audit.sqlite3")
            self.store.recover(self.owner)
        except Exception:
            self.lockfile.close()
            raise
        self.lock = threading.Lock()
        self.root_registry = RootProviderRegistry()
        self.pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="root-lab")
        self.closed = False

    def close(self):
        with self.lock:
            self.closed = True
        self.pool.shutdown(wait=True)
        self.lockfile.close()

    def logs(self, serial, after):
        return self.store.logs(serial, after)

    def provider_config(self, serial):
        return self.store.provider_config(serial)

    def root_adapter(self, serial, action, body, cfg):
        """Resolve the provider that must run, or reject with its reason code."""
        profile = body.profile
        hint_family, hint_name = PROFILE_HINTS.get(profile, (None, None))
        if profile in ("app_root", "bootloader"):
            raise LabError(PROVIDERS[profile])
        avd = identity.is_avd(serial)
        if profile == "physical_root" and avd:
            raise LabError(PROFILE_REASONS[profile])
        hiding = self.root_registry.configured(cfg, "hiding")
        acquisition = (self.root_registry.acquisition["adb_root_avd"] if avd
                       else self.root_registry.configured(cfg, "acquisition"))
        if action in ("mask", "unmask"):
            adapter = hiding
        elif action in RESTORE:
            adapter = hiding or acquisition
        else:
            adapter = acquisition
        if hint_family and (adapter is None or adapter.kind != hint_family):
            raise LabError(PROFILE_REASONS[profile])
        if hint_name == "magisk":
            if not adapter or adapter.name not in ("magisk_su", "magisk_denylist"):
                raise LabError("magisk_provider_absent")
        elif hint_name and (not adapter or adapter.name != hint_name):
            raise LabError(PROFILE_REASONS[profile])
        if adapter is None:
            default = ("provider_absent_root_hiding" if action in ("mask", "unmask")
                       else "adb_root_unavailable_on_profile" if avd
                       else "physical_device_root_not_supported")
            raise LabError(PROFILE_REASONS.get(profile, default) if profile != "avd_adb" else default)
        return adapter

    def decorate(self, result, cfg=None):
        device = self.registry.get(result["serial"])
        blocked = offline(device)
        if not blocked and (not device.lab_only or device.lab_state_error or not device.enabled):
            blocked = "profile_not_lab_configurable"
        if not blocked:
            blocked = health_block(device)
        if not blocked and device.busy_job:
            blocked = "device_busy"
        if cfg is None:
            try:
                cfg = self.provider_config(result["serial"])
            except LabError:
                cfg = {}
        caps = self.root_registry.capabilities(result["serial"], result.get("identity_summary"), cfg)
        return self.capabilities.decorate(result, self.enable_root, blocked, caps=caps)

    def status(self, serial, job_id=None, request_id=None):
        result, token, cfg, points = self.store.status_view(serial, self.owner, job_id, request_id)
        device = self.registry.get(serial)
        if result["terminal"] and (not token or token != connection(device)):
            result.update(ready_for_adb_tests=False, adb_uid=None, root_status="unverified",
                          identity_digest=None, identity_summary=None, baseline_diff=[],
                          provider_evidence=None, provider=None, mask_status="not_checked",
                          baseline_status="unknown_due_to_missing_evidence" if result["job_id"] else "missing")
            if result["state"] in ("verified_root_adb_scope", "verified_root_via_su", "root_unconfirmed",
                                   "preview", "restored_adb_rooted", "restored_adb_unrooted",
                                   "mask_verified", "unmask_verified",
                                   "restored_root_acquired", "restored_root_absent"):
                result.update(state="verification_required", preview_id=None,
                              reason_code="reconnect_recheck_required")
            if offline(device):
                result.update(root_status="unauthorized" if device and device.state == "unauthorized"
                              else "disconnected", reason_code=offline(device))
        incident = safety.incident(serial)
        if incident and result["terminal"]:
            result.update(quarantine=True, device_state="quarantined", ready_for_adb_tests=False)
        allowed = (incident or {}).get("snapshot_ids", {})
        result["points"] = [
            dict(id=p["id"], role=p["role"], created_at=p["created_at"],
                 rollback_allowed=not incident or p["id"] in (allowed.get("baseline"), allowed.get("recovery")))
            for p in points]
        return self.decorate(result, cfg)

    def submit(self, serial, action, body, *, trigger="manual"):
        if trigger != "manual" and (action != "verify" or not body.dry_run
                                    or trigger not in ("boot_change", "reconnect", "initial")):
            raise LabError("command_denied")
        if body.profile not in PROFILES:
            raise LabError("invalid_profile", 422)
        if action == "preview" and (not body.dry_run or body.confirm or body.snapshot_id or body.preview_id):
            raise LabError("invalid_preview", 422)
        if action not in READ_ONLY | {"auto-root", "snapshot", "restore", "rollback", "mask", "unmask"}:
            raise LabError("invalid_action", 422)

        device = self.registry.get(serial)
        token = connection(device)
        cfg = self.provider_config(serial)
        try:
            adapter = self.root_adapter(serial, action, body, cfg)
        except LabError:
            if body.profile != "avd_adb":
                raise
            if action in READ_ONLY:
                # A status read still runs without a provider; the capability
                # map reports the reason instead of blocking the report.
                adapter = None
            else:
                raise

        def validate():
            if action not in READ_ONLY:
                if offline(device):
                    raise LabError(offline(device))
                if action in ("auto-root", "mask", "unmask") and not self.enable_root:
                    raise LabError("device_root_provider_disabled")
                if not device.lab_only or device.lab_state_error:
                    raise LabError("lab_isolation_required")
                if safety.fenced(serial) and action not in RESTORE:
                    raise LabError("quarantine_active")
                if not body.dry_run and not (body.confirm and body.identity_digest and body.preview_id):
                    raise LabError("confirmation_required")
            if (action in RESTORE) != bool(body.snapshot_id):
                raise LabError("snapshot_unavailable")
            return token

        with self.lock:
            if self.closed:
                raise LabError("dispatcher_unavailable", 503)
            result, new = self.store.admit(serial, action, body, self.settings, validate, provider_cfg=cfg)
            if new:
                result["trigger"] = trigger
                self.decorate(result)
                try:
                    future = self.pool.submit(Job(self, result, body, device, token,
                                                  cfg, adapter).run)
                except RuntimeError:
                    result.update(state="error", device_state="error", reason_code="dispatcher_unavailable")
                    self.decorate(result)
                    self.store.publish(result, token, True)
                    raise LabError("dispatcher_unavailable", 503) from None
            else:
                future = Future()
                future.set_result(self.status(serial, result["job_id"]))
            future.job_id = result["job_id"]
            return future


class Job:
    def __init__(self, service, result, body, device, token, cfg=None, adapter=None):
        self.service, self.result, self.body = service, result, body
        self.device, self.token = device, token
        self.serial, self.action = result["serial"], result["action"]
        self.cfg = cfg or {}
        self.adapter = adapter
        self.physical = not identity.is_avd(self.serial)
        self.runner = transport.Runner(service, result)
        self.snapshots = Snapshots(self)
        self.incident = safety.incident(self.serial)
        self.identity = None
        self.trusted = None
        self.armed = False
        self.evidence_data = None
        self.probe_enabled = bool(self.cfg) and self.physical

    def stage(self, state):
        self.result["state"] = state
        self.service.decorate(self.result)
        self.service.store.publish(self.result, self.token)

    def check(self):
        d = self.device
        if (self.service.registry.get(self.serial) is not d or not d.online
                or self.token != connection(d)):
            raise LabError("identity_mismatch")
        if self.action in READ_ONLY:
            if self.result["trigger"] != "manual" and (not d.lab_only or d.lab_state_error or not d.enabled):
                raise LabError("lab_isolation_required")
            return
        if not d.lab_only or d.lab_state_error or d.busy_job or not d.busy_action:
            raise LabError("lab_isolation_required")
        from ..api.screen import recording_active
        from ..api.devices import scrcpy_active
        if recording_active(self.serial) or scrcpy_active(self.serial):
            raise LabError("device_busy")
        problem = health_block(d)
        if problem:
            raise LabError(problem)
        with farm_runner._lock:
            if any(j.serial == self.serial and j.status in ACTIVE for j in farm_runner.jobs.values()) or any(
                    t._launch_pending and t.state != TRIAL_DROPPED and
                    (t.serial == self.serial or self.serial in t.rest) for t in farm_runner.trials.values()):
                raise LabError("device_busy")

    def recheck(self):
        self.check()
        identity.require_same(self.identity, identity.collect(self.runner))
        if identity.uid(self.runner) != self.result["adb_uid"]:
            raise LabError("identity_mismatch")
        self.check()

    def update_fence(self):
        if not self.incident:
            safety.guard(self.result, self.service.owner)
            self.armed = True
            with self.service.store.tx(True) as db:
                self.service.store.event(db, self.result, "fence", safety.incident(self.serial))
        self.armed = True

    def write(self, *args):
        self.recheck()
        if ((args[0] in ("root", "unroot", "reboot", "fastboot") or args[:3] == ("shell", "su", "-c"))
                and not self.service.enable_root):
            raise LabError("adb_root_unavailable_on_profile")
        self.update_fence()
        expected = (self.incident or self.result)["job_id"]

        def guard():
            if (safety.incident(self.serial) or {}).get("job_id") != expected:
                raise LabError("quarantine_active")
            if not self.device.online or self.token != connection(self.device):
                raise LabError("identity_mismatch")
            if (not self.device.busy_action or not self.device.lab_only or self.device.lab_state_error
                    or self.device.operation_block_reason or self.device.busy_job):
                raise LabError("lab_isolation_required")
            problem = health_block(self.device)
            if problem:
                raise LabError(problem)
            no_accounts(self.serial)

        self.runner.guard = guard
        with accounts._lock:
            # The account lock can have been held by another long console call.
            # No registry/runner locks inside it; re-read the actual transport.
            identity.require_same(self.identity, identity.collect(self.runner))
            if identity.uid(self.runner) != self.result["adb_uid"]:
                raise LabError("identity_mismatch")
            self.runner.run(*args)

    def measure(self, expected=None, allow_boot=False):
        previous_end = self.runner.stage_end
        self.runner.stage_end = min(previous_end, time.monotonic() + self.runner.limits["verify"])
        providers = self.service.providers
        observed = providers.device_identity(self.runner)
        if expected:
            identity.require_same(expected, observed, allow_boot=allow_boot)
        measured = providers.adb_root_status(self.runner)
        self.check()
        self.identity = observed
        root_evidence = self.probe()
        evidence = digest(observed) if observed["complete"] else None
        self.result.update(identity_digest=evidence, identity_summary=identity.summary(observed),
                           avd_name=observed["avd_name"],
                           checked_at=time.time(), **measured)
        if root_evidence is not None:
            self.result.update(provider=self.provider_name(),
                               provider_evidence=self.evidence())
        baseline = self.snapshots.baseline(observed)
        if baseline:
            self.result["snapshot_ids"]["baseline"] = baseline["id"]
        status, diff = providers.baseline_status(observed, measured["adb_uid"], baseline,
                                                 evidence=self.evidence())
        self.result.update(baseline_status=status, baseline_diff=diff)
        with self.service.store.tx(True) as db:
            self.service.store.event(db, self.result, "evidence", {
                key: self.result[key] for key in ("trigger", "checked_at", "method_used", "adb_uid",
                                                   "identity_digest", "identity_summary", "baseline_status",
                                                   "baseline_diff", "provider", "provider_evidence")})
        self.runner.stage_end = previous_end

    def provider_name(self):
        parts = [self.cfg.get(kind, {}).get("provider") for kind in ("acquisition", "hiding")]
        return next((p for p in parts if p), None)

    def probe(self):
        """Fresh root evidence.  Only providers trigger su/magisk probes; a
        bare physical device without a provider is measured read-only."""
        if self.probe_enabled:
            self.check()
            self.evidence_data = root_providers.probe(self.runner)
            return self.evidence_data
        return None

    def evidence(self):
        if self.evidence_data is not None:
            return dict(self.evidence_data, uid=self.result["adb_uid"] or self.evidence_data.get("uid"))
        return dict(uid=self.result["adb_uid"], which_su=None, su_uid=None,
                    magisk=None, denylist=[], complete=False)

    def freshen(self, mode="reconnect", *, rebooted=False):
        """New evidence after an adbd restart ('reconnect') or a full reboot
        ('reboot', performed here unless the provider just rebooted through
        fastboot).  Nothing is claimed from memory: identity and root evidence
        are re-measured on the new connection, and a reboot must show a new
        boot id."""
        previous_boot = self.identity["boot"] if self.identity else None
        if mode == "reboot" and not rebooted:
            self.stage("rebooting")
            self.write("reboot")
        self.reconnect(self.identity, allow_boot=mode == "reboot")
        if mode == "reboot" and (not self.identity["boot"] or self.identity["boot"] == previous_boot):
            raise LabError("root_evidence_mismatch")
        evidence = self.probe()
        if evidence is not None:
            self.result.update(provider=self.provider_name(), provider_evidence=self.evidence())
        return self.evidence()

    @staticmethod
    def same_evidence(fresh, point):
        target = point.get("evidence") or {}
        return (fresh.get("uid") == target.get("uid")
                and fresh.get("su_uid") == target.get("su_uid")
                and sorted(fresh.get("denylist") or []) == sorted(target.get("denylist") or []))

    def reconnect(self, expected, allow_boot=False):
        self.stage("waiting_for_device")
        deadline = min(self.runner.stage_end, time.monotonic() + self.runner.limits["wait"])
        try:
            self.runner.run("wait-for-device")
        except LabError as exc:
            if exc.code == "adb_read_failed":
                raise LabError("reconnect_failed_after_root" if self.action == "auto-root"
                               else "restore_verification_failed") from None
            raise
        while (not self.device.online or self.device.temperature is None or self.device.ram_free is None):
            if self.service.registry.get(self.serial) is not self.device:
                raise LabError("identity_mismatch")
            if time.monotonic() >= deadline:
                raise LabError("reconnect_failed_after_root" if self.action == "auto-root"
                               else "restore_verification_failed")
            time.sleep(0.05)
        self.token = connection(self.device)
        self.measure(expected, allow_boot)

    def restore(self, point, automatic=False):
        if self.snapshots.evidence_point(point):
            return self.restore_evidence(point, automatic)
        self.result.update(device_state="recovering", ready_for_adb_tests=False)
        if not automatic:
            self.snapshots.save("return")
        if self.action == "rollback" or automatic:
            self.runner.stage("rollback")
        self.stage("restoring")
        if not self.snapshots.exists(point["tag"]):
            raise LabError("snapshot_unavailable")
        self.write("emu", "avd", "snapshot", "load", point["tag"])
        self.reconnect(point["identity"])
        if self.result["adb_uid"] != point["uid"]:
            if (not self.service.enable_root or identity.compatible(self.identity)
                    or point["uid"] not in (0, 2000)):
                raise LabError("restore_verification_failed")
            self.write("root" if point["uid"] == 0 else "unroot")
            self.reconnect(point["identity"])
        if self.result["adb_uid"] != point["uid"]:
            raise LabError("restore_verification_failed")
        self.result.update(state="restored_adb_rooted" if point["uid"] == 0 else "restored_adb_unrooted",
                           device_state="normal")

    def execute(self):
        self.check()
        r = self.result
        trusted = self.service.store.trusted(self.serial) or {}
        self.trusted = trusted
        # A manual read may win the race with the monitor after reconnect.
        # Do not let it bless a replacement or discard the old recovery point.
        if (trusted and trusted.get("connection") != self.token and self.device.lab_only
                and self.action in READ_ONLY and not self.incident and r["trigger"] == "manual"):
            r["trigger"] = "reconnect"
        recheck = r["trigger"] != "manual" or (
            trusted and trusted.get("connection") != self.token and self.action not in READ_ONLY
            and not self.incident)
        if recheck:
            r["old_identity"] = trusted.get("identity")
            r["snapshot_ids"].update(trusted.get("snapshot_ids", {}))
        self.stage("connected")
        self.measure()
        if trusted and self.device.lab_only and not self.identity["complete"]:
            r["snapshot_ids"].update(trusted.get("snapshot_ids", {}))
            raise LabError("identity_incomplete")
        # A transport token is a registry observation, not proof of ownership.
        if (not recheck and trusted and not self.incident and self.device.lab_only
                and self.identity["complete"]):
            mismatch = identity.changed(trusted["identity"], r["identity_summary"])
            if mismatch:
                r["snapshot_ids"] = trusted["snapshot_ids"]
                self.update_fence()
                raise LabError(mismatch)
        if recheck:
            mismatch = self.service.providers.reconnect_recheck(r["old_identity"], r["identity_summary"])
            if mismatch:
                r["snapshot_ids"] = trusted.get("snapshot_ids", {})
                if self.action not in READ_ONLY:
                    self.update_fence()
                raise LabError(mismatch)
        if self.action in READ_ONLY:
            if self.body.identity_digest and self.body.identity_digest != r["identity_digest"]:
                raise LabError("identity_mismatch")
            if self.device.temperature is not None and self.device.temperature >= config.TEMP_ALERT_C:
                r["warnings"].append("temperature_anomaly")
            if self.device.ram_free is not None and self.device.ram_free <= config.RAM_ALERT_FREE_PCT:
                r["warnings"].append("memory_anomaly")
            if not r["identity_digest"]:
                r["warnings"].append("identity_incomplete")
            self.stage("verify_root")
            evidence = r.get("provider_evidence") or {}
            r["state"] = ("preview" if self.action == "preview" else
                          "verified_root_adb_scope" if r["adb_uid"] == 0
                          else "verified_root_via_su" if evidence.get("su_uid") == 0
                          else "root_unconfirmed")
            return
        if not self.body.dry_run:
            expected = self.service.store.preview_identity(self.body.preview_id)
            identity.require_same(expected, self.identity)
        if self.body.identity_digest and r["identity_digest"] != self.body.identity_digest:
            raise LabError("identity_mismatch")
        if not self.identity["complete"]:
            raise LabError("avd_metadata_mismatch")
        no_accounts(self.serial)
        if self.action == "auto-root":
            reason = self.compatibility()
            if reason:
                r.update(reason_code=reason, root_status="unsupported", state="adb_root_unsupported")
                return
        point = self.snapshots.target() if self.action in RESTORE else None
        if self.body.dry_run:
            if self.physical:
                self.probe()
            else:
                self.runner.run("emu", "avd", "snapshot", "list")
            self.check()
            with self.service.store.tx(True) as db:
                self.service.store.event(db, r, "preview_identity", self.identity)
            r.update(state="preview", preview_id=r["job_id"], preview_expires_at=time.time() + 120)
            return
        r["telemetry_paused"] = True
        if self.action == "snapshot":
            self.snapshots.save("baseline")
            r.update(state="snapshot_saved", baseline_status="matching", baseline_diff=[])
        elif point:
            self.restore(point)
        elif self.action == "auto-root":
            self.auto_root()
        elif self.action in ("mask", "unmask"):
            self.masking()

    def compatibility(self):
        """Why acquisition cannot run here, or None when it can."""
        if not self.physical:
            return identity.compatible(self.identity)
        cfg = self.cfg.get("acquisition") or {}
        cap = self.adapter.capability(cfg, self.result["identity_summary"]) if self.adapter else None
        if cap and cap.get("available"):
            return None
        return (cap or {}).get("reason_code") or "physical_device_root_not_supported"

    def pre_mutation(self, role):
        """Automatic pre-mutation baseline and recovery points."""
        if self.physical and not self.snapshots.baseline(self.identity):
            self.snapshots.save("baseline")
        return self.snapshots.save(role)

    def auto_root(self):
        r = self.result
        if r["adb_uid"] == 0 and (self.adapter.name if self.adapter else "") in (
                "adb_root_avd", "adb_debuggable"):
            self.stage("rooted_already")
        else:
            recovery = self.pre_mutation("recovery")
            r["root_status"] = "in_progress"
            self.stage("root_attempt")
            r["provider"] = self.adapter.name if self.adapter else self.provider_name()
            try:
                fresh = self.adapter.acquire(self, self.cfg.get("acquisition") or {})
            except LabError as exc:
                # A clean evidence verdict means the mutation was acknowledged
                # but did not take: roll back.  Anything ambiguous stays out of
                # here and quarantines through fail().
                if exc.code != "root_evidence_mismatch":
                    raise
                fresh = self.evidence()
            if not self.adapter.acquired(fresh):
                self.stage("root_failed")
                r["reason_code"] = ("adb_root_unavailable_on_profile" if not self.physical
                                    else "root_evidence_mismatch")
                self.restore(recovery, automatic=True)
                return
        r["state"] = ("verified_root_via_su"
                      if (r.get("provider_evidence") or {}).get("su_uid") == 0 and r["adb_uid"] != 0
                      else "verified_root_adb_scope")

    def masking(self):
        r = self.result
        cfg = self.cfg.get("hiding") or {}
        packages = self.body.packages or cfg.get("packages") or []
        if self.action == "mask" and not packages:
            raise LabError("packages_required")
        recovery = self.pre_mutation("recovery")
        r["mask_status"] = "in_progress"
        r["provider"] = self.adapter.name if self.adapter else self.provider_name()
        self.stage("mask_attempt" if self.action == "mask" else "unmask_attempt")
        try:
            fresh = (self.adapter.hide(self, cfg, packages) if self.action == "mask"
                     else self.adapter.unhide(self, cfg, packages))
        except LabError as exc:
            if exc.code != "hiding_evidence_mismatch":
                raise
            fresh = self.evidence()
        r["provider_evidence"] = self.evidence()
        have = set(fresh.get("denylist") or [])
        wanted = set(packages)
        acknowledged = (wanted <= have) if self.action == "mask" else not (have & (wanted or have))
        if not acknowledged:
            self.stage("mask_failed" if self.action == "mask" else "unmask_failed")
            r["reason_code"] = "hiding_evidence_mismatch"
            self.restore(recovery, automatic=True)
            return
        r["mask_status"] = "masked_verified" if self.action == "mask" else "unmasked_verified"
        r["state"] = "mask_verified" if self.action == "mask" else "unmask_verified"

    def restore_evidence(self, point, automatic=False):
        r = self.result
        r.update(device_state="recovering", ready_for_adb_tests=False)
        if not automatic:
            self.snapshots.save("return")
        if self.action == "rollback" or automatic:
            self.runner.stage("rollback")
        self.stage("restoring")
        target = point.get("evidence") or {}
        current = self.probe() or self.evidence()
        if self.same_evidence(current, point) and r["adb_uid"] == point["uid"]:
            r["state"] = "restored_root_acquired" if point["uid"] == 0 or target.get("su_uid") == 0 \
                else "restored_root_absent"
            r["device_state"] = "normal"
            return
        hiding = self.service.root_registry.configured(self.cfg, "hiding")
        acquisition = self.service.root_registry.configured(self.cfg, "acquisition")
        undo = []
        if sorted(target.get("denylist") or []) != sorted(current.get("denylist") or []) and hiding:
            undo.append((hiding, "hiding"))
        if (current.get("su_uid") != target.get("su_uid") or r["adb_uid"] != point["uid"]) and acquisition:
            undo.append((acquisition, "acquisition"))
        if not undo:
            raise LabError("provider_undo_unavailable")
        fresh = current
        for adapter, kind in undo:
            fresh = (adapter.restore(self, self.cfg.get("hiding") or {}, point) if kind == "hiding"
                     else adapter.undo(self, self.cfg.get("acquisition") or {}, point)) or self.evidence()
        if not self.same_evidence(fresh, point) or self.result["adb_uid"] != point["uid"]:
            raise LabError("restore_verification_failed")
        r["state"] = "restored_root_acquired" if point["uid"] == 0 or target.get("su_uid") == 0 \
            else "restored_root_absent"
        r["device_state"] = "normal"

    def fail(self, reason):
        r = self.result
        failed_recheck = (r["trigger"] != "manual" and reason not in
                          ("device_busy", "lab_isolation_required", "audit_storage_unavailable"))
        failed_restore = self.action in RESTORE and not self.body.dry_run and reason in (
            "snapshot_unavailable", "snapshot_incompatible_metadata", "restore_verification_failed")
        failed_evidence = bool(self.trusted) and reason in (
            "identity_incomplete", "invalid_uid", "adb_read_failed", *MISMATCH)
        if failed_evidence:
            r["snapshot_ids"].update(self.trusted.get("snapshot_ids", {}))
        if (failed_recheck or failed_restore or failed_evidence) and not self.armed and self.device.lab_only:
            self.update_fence()
        if reason in MISMATCH:
            state = "identity_mismatch_quarantine"
            r["baseline_status"] = "unknown_due_to_identity_mismatch"
            if self.action not in READ_ONLY and not self.body.dry_run and not self.armed:
                self.update_fence()
        elif failed_recheck or failed_evidence:
            state = "quarantine"
            r["baseline_status"] = "unknown_due_to_missing_evidence"
        elif self.action in RESTORE and self.armed:
            state = "restore_failed"
        elif reason == "reconnect_failed_after_root":
            state = reason
        elif self.armed:
            state = ("root_failed" if self.action == "auto-root"
                     else "mask_failed" if self.action in ("mask", "unmask") else "quarantine")
        else:
            state = "error"
        r.update(reason_code=reason, state=state, root_status="failed" if self.armed else "error",
                 ready_for_adb_tests=False, device_state="error")

    def finish(self):
        r = self.result
        success = r["state"] in ("snapshot_saved", "verified_root_adb_scope", "verified_root_via_su",
                                 "mask_verified", "unmask_verified",
                                 "restored_adb_rooted", "restored_adb_unrooted",
                                 "restored_root_acquired", "restored_root_absent")
        clearing = self.armed and success and (not self.incident or self.action in RESTORE)
        if safety.fenced(self.serial) and not clearing:
            r.update(quarantine=True, device_state="quarantined")
        r.update(telemetry_paused=False, ready_for_adb_tests=(
            not self.body.dry_run and not r["quarantine"] and r["state"] == "verified_root_adb_scope"
            and r["trigger"] == "manual" and r["baseline_status"] in ("missing", "matching")
            and self.device.lab_only and not r["warnings"]
            and not self.device.lab_state_error and not self.device.operation_block_reason))
        if clearing:
            r["released_fence"] = (self.incident or r)["job_id"]
            r["quarantine_cleared"] = bool(self.incident)
        self.service.decorate(r)
        self.service.store.publish(r, self.token, True)
        if clearing:
            safety.release(self.serial, (self.incident or r)["job_id"])
        return r

    def run(self):
        reason = offline(self.device)
        if reason:
            self.result.update(state="disconnected", reason_code=reason,
                               root_status="unauthorized" if reason == "unauthorized_device" else "disconnected")
            return self.finish()
        try:
            with self.service.registry.idle_action(self.serial, root_recovery=self.action in READ_ONLY | RESTORE):
                try:
                    self.execute()
                except LabError as exc:
                    self.fail(exc.code)
                except (HTTPException, ValueError, OSError):
                    self.fail("lab_safety_check_failed")
                except Exception:
                    log.exception("Root Lab job failed: %s", self.result["job_id"])
                    self.fail("internal_error")
                return self.finish()
        except DeviceUnavailable:
            self.fail("device_busy")
            return self.finish()
