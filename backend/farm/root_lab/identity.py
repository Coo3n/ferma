from __future__ import annotations

import re
from uuid import UUID

from .models import LabError, digest
from .transport import PROPERTIES


def is_avd(serial):
    return bool(re.fullmatch(r"emulator-\d{4}", serial) and
                5554 <= int(serial[9:]) <= 5682 and int(serial[9:]) % 2 == 0)


def collect(runner):
    serial = runner.result["serial"]
    name = None
    if is_avd(serial):
        lines = runner.run("emu", "avd", "name")
        if len(lines) != 1 or not re.fullmatch(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}", lines[0]):
            raise LabError("avd_metadata_mismatch")
        name = lines[0]
    props = {k: runner.run("shell", "getprop", k) for k in PROPERTIES}
    try:
        boot = runner.run("shell", "cat", "/proc/sys/kernel/random/boot_id")
    except LabError as exc:
        if exc.code != "adb_read_failed":
            raise
        boot = ""
    try:
        boot = str(UUID(boot))
    except ValueError:
        boot = None
    complete = bool(boot and all(re.fullmatch(r"[ -~]{1,512}", v) and v.strip() for v in props.values())
                    and props["ro.debuggable"] in ("0", "1")
                    and props["ro.build.type"] in ("user", "userdebug", "eng"))
    return dict(version=1, serial=serial, avd_name=name, props=props, boot=boot, complete=complete)


def stable(identity):
    return digest({k: v for k, v in identity.items() if k != "boot"})


def summary(observed):
    props = observed["props"]
    return dict(avd_name=observed["avd_name"], build_id=props["ro.build.id"],
                build_type=props["ro.build.type"], debuggable=props["ro.debuggable"],
                fingerprint_digest=digest(props["ro.build.fingerprint"]) if props["ro.build.fingerprint"] else None,
                boot_digest=digest(observed["boot"]) if observed["boot"] else None,
                stable_digest=stable(observed) if observed["complete"] else None)


def changed(previous, current):
    """A new boot changes evidence, but is not by itself a device replacement."""
    if previous["avd_name"] != current["avd_name"]:
        return "avd_metadata_mismatch"
    if previous["fingerprint_digest"] != current["fingerprint_digest"]:
        return "fingerprint_mismatch"
    if previous["stable_digest"] != current["stable_digest"]:
        return "identity_mismatch"
    return None


def require_same(expected, actual, *, allow_boot=False):
    if expected["avd_name"] != actual["avd_name"]:
        raise LabError("avd_metadata_mismatch")
    if expected["props"]["ro.build.fingerprint"] != actual["props"]["ro.build.fingerprint"]:
        raise LabError("fingerprint_mismatch")
    if stable(expected) != stable(actual) or (not allow_boot and expected["boot"] != actual["boot"]):
        raise LabError("identity_mismatch")


def uid(runner):
    raw = runner.run("shell", "id", "-u")
    if not re.fullmatch(r"0|[1-9][0-9]{0,9}", raw):
        raise LabError("invalid_uid")
    return int(raw)


def compatible(identity):
    if not identity["complete"] or not identity["avd_name"]:
        return "adb_root_unavailable_on_profile"
    if identity["props"]["ro.build.type"] not in ("eng", "userdebug"):
        return "build_type_not_debuggable"
    if identity["props"]["ro.debuggable"] != "1":
        return "not_debuggable"
    return None
