"""Root provider registry: real acquisition and root-hiding adapters.

Every adapter follows one rule — a provider never claims a result that it did
not re-measure on a fresh connection (after adbd restart) or a fresh boot
(after reboot).  A provider that is not configured for a device never touches
ADB and answers with its explicit reason code.
"""
from __future__ import annotations

import re
from typing import Protocol

from . import identity, transport
from .models import LabError, evidence_digest
from .providers import capability

# Explicit reasons.  Absence of a provider is a fact, not a silent skip.
ABSENT = {
    "physical_root": "physical_device_root_not_supported",
    "magisk": "magisk_provider_absent",
    "fastboot": "fastboot_provider_absent",
    "exploit": "exploit_provider_absent",
    "root_hiding": "provider_absent_root_hiding",
    "app_root": "app_root_provider_absent",
    "physical_device": "physical_device_root_not_supported",
}
PACKAGE = re.compile(r"^[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*$")


def absent(name):
    code = ABSENT.get(name, "provider_absent_root_acquisition")
    return dict(capability("provider_absent", code), provider=None)


def _named(cap, name):
    return dict(cap, provider=name)


# ---------------------------------------------------------------- evidence --

def _read(runner, *args):
    try:
        return runner.run(*args)
    except LabError as exc:
        if exc.code in ("adb_read_failed", "invalid_uid"):
            return None
        raise


def _read_lines(runner, *args):
    raw = _read(runner, *args)
    if raw is None:
        return None
    return [line.strip() for line in raw.splitlines() if line.strip()][:256]


def _read_uid(runner, *args):
    raw = _read(runner, *args)
    if raw is None or not re.fullmatch(r"0|[1-9][0-9]{0,9}", raw):
        return None
    return int(raw)


def probe(runner):
    """Bounded, read-only root evidence for one fresh transport."""
    uid = identity.uid(runner)
    which_su = _read(runner, *transport.WHICH_SU)
    su_uid = _read_uid(runner, *transport.SU_UID)
    magisk = _read(runner, *transport.SU_MAGISK_VERSION)
    denylist = _read_lines(runner, *transport.SU_DENYLIST_LIST)
    return dict(uid=uid, which_su=which_su, su_uid=su_uid,
                magisk=(magisk or None), denylist=denylist or [],
                complete=which_su is not None and su_uid is not None)


# --------------------------------------------------------------- contracts --

class AcquisitionProvider(Protocol):
    name: str
    kind = "acquisition"

    def capability(self, cfg, summary) -> dict: ...
    def acquire(self, job, cfg) -> dict: ...
    def acquired(self, fresh) -> bool: ...
    def undo(self, job, cfg, point) -> None: ...


class HidingProvider(Protocol):
    name: str
    kind = "hiding"

    def capability(self, cfg, summary) -> dict: ...
    def hide(self, job, cfg, packages) -> dict: ...
    def unhide(self, job, cfg, packages) -> dict: ...
    def restore(self, job, cfg, point) -> dict: ...


# ---------------------------------------------------- acquisition adapters --

class AdbRootAvdProvider:
    """Debuggable AVD.  The emulator-console pipeline lives in Job/Snapshots."""
    name = "adb_root_avd"
    kind = "acquisition"

    def capability(self, cfg, summary):
        if not summary or not summary.get("stable_digest") or not summary.get("avd_name"):
            return capability("unavailable", "reconnect_recheck_required")
        if summary["build_type"] not in ("eng", "userdebug"):
            return capability("unavailable", "build_type_not_debuggable")
        if summary["debuggable"] != "1":
            return capability("unavailable", "not_debuggable")
        return capability("available", scope="adb_shell")

    def acquire(self, job, cfg):
        job.write("root")
        return job.freshen(cfg.get("verify", "reconnect"))

    def acquired(self, fresh):
        return fresh["uid"] == 0

    def undo(self, job, cfg, point):
        job.write("root" if point.get("uid") == 0 else "unroot")
        fresh = job.freshen("reconnect")
        if fresh["uid"] != point.get("uid"):
            raise LabError("restore_verification_failed")


class AdbDebuggableRootProvider:
    """Physical eng/userdebug device: adbd itself restarts as root."""
    name = "adb_debuggable"
    kind = "acquisition"

    def capability(self, cfg, summary):
        if not summary or not summary.get("stable_digest"):
            return capability("unavailable", "identity_incomplete")
        if summary["build_type"] not in ("eng", "userdebug"):
            return capability("unavailable", "build_type_not_debuggable")
        if summary["debuggable"] != "1":
            return capability("unavailable", "not_debuggable")
        return capability("available", scope="adb_shell")

    def acquire(self, job, cfg):
        job.write("root")
        return job.freshen(cfg.get("verify", "reconnect"))

    def acquired(self, fresh):
        return fresh["uid"] == 0

    def undo(self, job, cfg, point):
        job.write("root" if point.get("uid") == 0 else "unroot")
        fresh = job.freshen("reconnect")
        if fresh["uid"] != point.get("uid"):
            raise LabError("restore_verification_failed")


class MagiskSuRootProvider:
    """Physical device with a Magisk su daemon that grants the shell root."""
    name = "magisk_su"
    kind = "acquisition"

    def capability(self, cfg, summary):
        if not summary or not summary.get("stable_digest"):
            return capability("unavailable", "identity_incomplete")
        return capability("available", scope="adb_shell")

    def acquire(self, job, cfg):
        job.stage("root_attempt")
        evidence = job.probe()
        if evidence["which_su"] is None or evidence["su_uid"] is None:
            raise LabError("su_unavailable")
        if evidence["su_uid"] != 0:
            raise LabError("root_grant_denied")
        verify = cfg.get("verify", "reboot")
        return job.freshen(verify)

    def acquired(self, fresh):
        return fresh["su_uid"] == 0

    def undo(self, job, cfg, point):
        # Magisk grants are administered by Magisk itself; adb cannot revoke
        # them.  Say so instead of pretending a rollback happened.
        raise LabError("provider_undo_unavailable")


class FastbootRootProvider:
    """Future fastboot flashing adapter: real commands, strict preconditions."""
    name = "fastboot"
    kind = "acquisition"

    def capability(self, cfg, summary):
        if not cfg:
            return capability("provider_absent", "fastboot_provider_absent")
        if not cfg.get("image") or not cfg.get("allow_flash"):
            return capability("unavailable", "fastboot_image_missing")
        return capability("available", scope="bootloader")

    def acquire(self, job, cfg):
        if not cfg.get("image") or not cfg.get("allow_flash"):
            raise LabError("fastboot_image_missing")
        product = job.runner.run("fastboot", "getvar", "product")
        job.check()
        if cfg.get("product") and cfg["product"] not in product:
            raise LabError("fastboot_product_mismatch")
        job.stage("flashing_boot")
        job.write(*transport.fastboot_write("flashing", "unlock"))
        job.write(*transport.fastboot_write("flash", "boot", cfg["image"]))
        job.write(*transport.fastboot_write("reboot"))
        return job.freshen("reboot", rebooted=True)

    def acquired(self, fresh):
        return fresh["uid"] == 0 or fresh["su_uid"] == 0

    def undo(self, job, cfg, point):
        original = cfg.get("original_image")
        if not original:
            raise LabError("provider_undo_unavailable")
        job.write(*transport.fastboot_write("flash", "boot", original))
        job.write(*transport.fastboot_write("reboot"))
        fresh = job.freshen("reboot", rebooted=True)
        if fresh["uid"] != point.get("uid") or fresh["su_uid"] != point.get("su_uid"):
            raise LabError("restore_verification_failed")


class ExploitRootProvider:
    """Future exploit adapter: the interface exists, no implementation claims."""
    name = "exploit"
    kind = "acquisition"

    def capability(self, cfg, summary):
        return capability("provider_absent", "exploit_provider_absent")

    def acquire(self, job, cfg):
        raise LabError("exploit_provider_absent")

    def acquired(self, fresh):
        return False

    def undo(self, job, cfg, point):
        raise LabError("exploit_provider_absent")


# -------------------------------------------------------- hiding adapters --

class MagiskDenyListHidingProvider:
    """Root hiding through the Magisk denylist, verified after a fresh boot."""
    name = "magisk_denylist"
    kind = "hiding"

    def capability(self, cfg, summary):
        if not cfg:
            return capability("provider_absent", "provider_absent_root_hiding")
        return capability("available", scope="adb_shell")

    def _apply(self, job, packages, add):
        command = "magisk --denylist " + ("add" if add else "rm")
        for package in sorted(set(packages)):
            argv = transport.su_write(f"{command} {package}")
            if not argv:
                raise LabError("hiding_evidence_mismatch")
            job.write(*argv)

    def _verify(self, job, cfg, packages, add):
        fresh = job.freshen(cfg.get("verify", "reboot"))
        have = set(fresh["denylist"])
        wanted = set(packages)
        if (add and not wanted <= have) or (not add and wanted & have):
            raise LabError("hiding_evidence_mismatch")
        return fresh

    def hide(self, job, cfg, packages):
        fresh = job.freshen("reconnect")
        if fresh["su_uid"] != 0:
            raise LabError("su_unavailable" if fresh["su_uid"] is None else "root_grant_denied")
        if not packages:
            raise LabError("packages_required")
        self._apply(job, packages, True)
        return self._verify(job, cfg, packages, True)

    def unhide(self, job, cfg, packages):
        fresh = job.freshen("reconnect")
        if fresh["su_uid"] != 0:
            raise LabError("su_unavailable" if fresh["su_uid"] is None else "root_grant_denied")
        target = set(packages) if packages else set(fresh["denylist"])
        self._apply(job, target, False)
        return self._verify(job, cfg, target, False)

    def restore(self, job, cfg, point):
        """Return the denylist to the exact state recorded in the point."""
        target = list((point.get("evidence") or {}).get("denylist") or [])
        fresh = job.freshen("reconnect")
        if fresh["su_uid"] != 0:
            raise LabError("restore_verification_failed")
        have = set(fresh["denylist"])
        add = [p for p in target if p not in have]
        remove = [p for p in have if p not in target]
        self._apply(job, add, True)
        self._apply(job, remove, False)
        fresh = job.freshen(cfg.get("verify", "reconnect"))
        if sorted(fresh["denylist"]) != sorted(target):
            raise LabError("restore_verification_failed")
        return fresh


class RootHidingProvider:
    """Future Shamiko/LSPosed style hiding: interface only, explicit reason."""
    name = "shamiko"
    kind = "hiding"

    def capability(self, cfg, summary):
        return capability("provider_absent", "provider_absent_root_hiding")

    def hide(self, job, cfg, packages):
        raise LabError("provider_absent_root_hiding")

    def unhide(self, job, cfg, packages):
        raise LabError("provider_absent_root_hiding")

    def restore(self, job, cfg, point):
        raise LabError("provider_absent_root_hiding")


# --------------------------------------------------------------- registry --

ACQUISITION = (AdbRootAvdProvider, AdbDebuggableRootProvider, MagiskSuRootProvider,
               FastbootRootProvider, ExploitRootProvider)
HIDING = (MagiskDenyListHidingProvider, RootHidingProvider)


def packages(value):
    if not isinstance(value, list) or len(value) > 64:
        raise LabError("invalid_profile", 422)
    for package in value:
        if not isinstance(package, str) or not PACKAGE.fullmatch(package):
            raise LabError("invalid_profile", 422)
    return sorted(set(value))


class RootProviderRegistry:
    """Catalogue of adapters.  Configuration never installs code: adapters are
    compiled in, configuration only selects one and supplies its parameters."""

    def __init__(self):
        self.acquisition = {a.name: a() for a in ACQUISITION}
        self.hiding = {h.name: h() for h in HIDING}

    def resolve(self, kind, name):
        table = self.acquisition if kind == "acquisition" else self.hiding
        return table.get(name)

    def describe(self, kind, name, cfg, summary):
        adapter = self.resolve(kind, name) if name else None
        if adapter is None:
            return absent(name or ("root_hiding" if kind == "hiding" else "physical_root"))
        return adapter.capability(cfg, summary)

    def configured(self, cfg, kind):
        entry = (cfg or {}).get(kind) or {}
        return self.resolve(kind, entry.get("provider"))

    def capabilities(self, serial, summary, cfg):
        """Capability map for one device: compiled adapters + stored config."""
        acquisition = (cfg or {}).get("acquisition") or {}
        hiding = (cfg or {}).get("hiding") or {}
        avd = identity.is_avd(serial)
        if avd:
            caps = {"auto_root": _named(self.acquisition["adb_root_avd"].capability(acquisition, summary),
                                       "adb_root_avd"),
                    "masking": absent("root_hiding")}
        else:
            adapter = self.configured(cfg, "acquisition")
            hadapter = self.configured(cfg, "hiding")
            caps = {"auto_root": _named(adapter.capability(acquisition, summary), adapter.name)
                    if adapter else absent("physical_root"),
                    "masking": _named(hadapter.capability(hiding, summary), hadapter.name)
                    if hadapter else absent("root_hiding")}
        return caps
