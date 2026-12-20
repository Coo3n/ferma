from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time
from uuid import uuid4

from fastapi import HTTPException

from .. import adb
from ..lab_avd import console_lines
from .models import LabError


PROPERTIES = ("ro.build.fingerprint", "ro.build.id", "ro.build.type", "ro.debuggable")

# Root provider probes and mutations. Fixed tuples only: the argv list is the
# audited unit, so every variant must exist here before the Runner accepts it.
WHICH_SU = ("shell", "which", "su")
SU_UID = ("shell", "su", "-c", "id -u")
SU_MAGISK_VERSION = ("shell", "su", "-c", "magisk -v")
SU_DENYLIST_LIST = ("shell", "su", "-c", "magisk --denylist ls")
PACKAGE = r"[A-Za-z0-9_]+(\.[A-Za-z0-9_]+)*"
SU_WRITE = re.compile(rf"^magisk --denylist (add|rm) {PACKAGE}$")
FASTBOOT_READS = {("fastboot", "devices"), ("fastboot", "getvar", "product")}
FASTBOOT_WRITES = {("fastboot", "reboot"), ("fastboot", "flashing", "unlock")}
FASTBOOT_FLASH = re.compile(r"^fastboot flash boot [A-Za-z0-9_./-]{1,256}$")

READS = {("shell", "id", "-u"), ("shell", "cat", "/proc/sys/kernel/random/boot_id"),
         ("emu", "avd", "name"), ("emu", "avd", "snapshot", "list"), WHICH_SU, SU_UID,
         SU_MAGISK_VERSION, SU_DENYLIST_LIST, *FASTBOOT_READS,
         *(("shell", "getprop", p) for p in PROPERTIES)}


def su_write(command):
    """A denylist mutation, as the audited argv tuple — or None if not ours."""
    if SU_WRITE.fullmatch(command):
        return ("shell", "su", "-c", command)
    return None


def fastboot_write(*args):
    joined = "fastboot " + " ".join(args)
    if args and (("fastboot", *args) in FASTBOOT_WRITES or FASTBOOT_FLASH.fullmatch(joined)):
        return ("fastboot", *args)
    return None


def settings():
    defaults = dict(read=6, write=15, wait=30, save=60, load=90, verify=20, rollback=120,
                    reboot=25, job=180)
    return {k: max(1, min(1800, int(os.getenv(f"ROOT_LAB_{k.upper()}_TIMEOUT_S", v))))
            for k, v in defaults.items()}


def execute(argv, timeout):
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        try:
            p = subprocess.run(argv, stdout=out, stderr=err, stdin=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            out.seek(0)
            err.seek(0)
            exc.output = out.read(65537).decode("utf8", "replace")
            exc.stderr = err.read(65537).decode("utf8", "replace")
            raise
        out.seek(0)
        err.seek(0)
        return subprocess.CompletedProcess(argv, p.returncode,
                                           out.read(65537).decode("utf8", "replace"),
                                           err.read(65537).decode("utf8", "replace"))


class Runner:
    def __init__(self, service, result):
        self.store, self.execute = service.store, service.execute
        self.result, self.limits = result, service.settings
        self.end = time.monotonic() + result["deadline_at"] - time.time()
        self.stage_end = self.end
        self.guard = None

    def stage(self, name):
        self.stage_end = min(self.end, time.monotonic() + self.limits[name])

    def run(self, *args):
        try:
            return self._once(args)
        except LabError as exc:
            if args not in READS or exc.code != "adb_read_failed":
                raise
        # A retry is a distinct command receipt under the same stage deadline.
        return self._once(args)

    def _once(self, args):
        if args in READS:
            kind = "read"
        elif args == ("wait-for-device",):
            kind = "wait"
        elif args in (("root",), ("unroot",)):
            kind = "write"
        elif args == ("reboot",):
            kind = "reboot"
        elif (len(args) == 4 and args[:3] == ("shell", "su", "-c")
              and SU_WRITE.fullmatch(args[3] or "")):
            kind = "write"
        elif args and args[0] == "fastboot" and (
                args in FASTBOOT_WRITES or FASTBOOT_FLASH.fullmatch("fastboot " + " ".join(args))):
            kind = "write"
        elif (len(args) == 5 and args[:3] == ("emu", "avd", "snapshot")
              and args[3] in ("save", "load") and re.fullmatch("phase1_[a-f0-9]{32}", args[4])):
            kind = args[3]
        else:
            raise LabError("command_denied")
        mutation = kind in ("write", "save", "load", "reboot")
        if mutation and (self.result["dry_run"] or not self.guard):
            raise LabError("command_denied")
        if args[0] == "fastboot":
            argv = [adb.FASTBOOT, "-s", self.result["serial"], *args[1:]]
        else:
            argv = [adb.ADB, "-s", self.result["serial"], *args]
        remaining = self.stage_end - time.monotonic()
        if kind == "load":
            remaining -= self.limits["wait"] + self.limits["verify"]
        timeout = min(self.limits[kind], remaining)
        if timeout < 0.05:
            raise LabError("deadline_exceeded")
        cid = str(uuid4())
        with self.store.tx(True) as db:
            cursor = self.store.event(db, self.result, "intent", {"command_id": cid})
            db.execute("""INSERT INTO root_commands(command_id,job_id,argv_json,started_at,
                timeout_ms,result_state,mutating,event_sequence) VALUES(?,?,?,?,?,'intent',?,?)""",
                       (cid, self.result["job_id"], json.dumps(argv), time.time(),
                        int(timeout * 1000), mutation, cursor))
        rc, stdout, stderr, reason = None, "", "", None
        try:
            if mutation:
                self.guard()
            budget = self.stage_end - time.monotonic()
            if kind == "load":
                budget -= self.limits["wait"] + self.limits["verify"]
            if budget < 0.05:
                raise LabError("deadline_exceeded")
            timeout = min(timeout, budget)
            p = self.execute(argv, timeout)
            rc, stdout, stderr = p.returncode, p.stdout, p.stderr
            if rc or len(stdout) > 65536:
                reason = "ambiguous_command_result" if mutation else "adb_read_failed"
            elif args[0] == "emu":
                try:
                    lines = console_lines(stdout)
                    if mutation and lines:
                        reason = "ambiguous_command_result"
                except HTTPException:
                    reason = "ambiguous_command_result" if mutation else "snapshot_unavailable"
        except subprocess.TimeoutExpired as exc:
            stdout = exc.output or ""
            stderr = exc.stderr or ""
            if isinstance(stdout, bytes):
                stdout = stdout.decode("utf8", "replace")
            if isinstance(stderr, bytes):
                stderr = stderr.decode("utf8", "replace")
            reason = "ambiguous_command_result" if mutation else "adb_read_failed"
        except OSError:
            reason = "ambiguous_command_result" if mutation else "adb_read_failed"
        except LabError as exc:
            reason = exc.code
        except (HTTPException, ValueError):
            reason = "lab_safety_check_failed"
        ambiguous = reason == "ambiguous_command_result"
        state = "ambiguous" if ambiguous else "failed" if reason else "ok"
        with self.store.tx(True) as db:
            cursor = self.store.event(db, self.result, "command", {"command_id": cid, "reason": reason})
            db.execute("""UPDATE root_commands SET finished_at=?,exit_code_if_known=?,result_state=?,
                stdout_bounded=?,stderr_bounded=?,ambiguity_flag=?,event_sequence=?,timeout_ms=?,
                stdout_truncated=?,stderr_truncated=? WHERE command_id=?""",
                       (time.time(), rc, state, stdout.encode()[:16384].decode(errors="ignore"),
                        stderr.encode()[:16384].decode(errors="ignore"), ambiguous, cursor,
                        int(timeout * 1000), len(stdout.encode()) > 16384, len(stderr.encode()) > 16384, cid))
        if reason:
            raise LabError(reason)
        return lines if args[0] == "emu" else stdout.strip()
