"""REAL AVD integration. Disabled unless a disposable AVD is explicitly named.

Run against the local running farm. Only the marker fixture uses direct ADB;
the application under test owns all snapshot and privilege actions.
"""
import json
import os
import subprocess
import time
import urllib.request
from uuid import uuid4

import pytest

from farm import adb, config
from farm.root_lab.identity import is_avd


def test_real_avd_content_round_trip(tmp_path):
    serial = os.getenv("ROOT_LAB_TEST_SERIAL", "")
    name = os.getenv("ROOT_LAB_TEST_AVD", "")
    if not name or not is_avd(serial) or os.getenv("ROOT_LAB_TEST_CONFIRM") != "DISPOSABLE_AVD":
        pytest.skip("REAL AVD: explicit test AVD, serial and confirmation required")
    origin = f"http://localhost:{config.PORT}"
    base = f"{origin}/api/devices/{serial}/root/"

    def post(action, **payload):
        req = urllib.request.Request(base + action, data=json.dumps(payload).encode(),
                                     headers={"Origin": origin, "Content-Type": "application/json",
                                              "X-Farm-Token": os.getenv("FARM_TOKEN", "")})
        with urllib.request.urlopen(req, timeout=15) as response:
            return json.load(response)

    def job(action, **payload):
        r = post(action, request_id=str(uuid4()), profile="avd_adb", **payload)
        end = time.monotonic() + 200
        while not r["terminal"]:
            assert time.monotonic() < end, r["job_id"]
            time.sleep(1)
            r = post("status", job_id=r["job_id"])
        assert not r["reason_code"] and not r["quarantine"] and r["avd_name"] == name, r
        return r

    before = job("snapshot", dry_run=True, confirm=False)
    assert before["state"] == "preview"
    expected = before["identity_digest"]
    assert expected

    def write(action, **payload):
        preview = job(action, dry_run=True, confirm=False, **payload)
        assert preview["identity_digest"] == expected
        result = job(action, dry_run=False, confirm=True, preview_id=preview["preview_id"],
                     identity_digest=expected, **payload)
        assert result["identity_digest"] == expected and result["adb_uid"] == before["adb_uid"]
        return result

    marker = "/data/local/tmp/phase1_" + uuid4().hex
    local = tmp_path / "marker"

    def fixture(*args):
        assert job("verify", dry_run=True, confirm=False)["identity_digest"] == expected
        argv = [adb.ADB, "-s", serial, *args]
        print("REAL fixture", json.dumps(argv), flush=True)
        return subprocess.run(argv, capture_output=True, check=True, timeout=6).stdout

    local.write_bytes(b"A")
    fixture("push", str(local), marker)
    baseline = write("snapshot")
    local.write_bytes(b"B")
    fixture("push", str(local), marker)
    assert fixture("shell", "cat", marker) == b"B"
    first = write("restore", snapshot_id=baseline["snapshot_ids"]["baseline"])
    assert fixture("shell", "cat", marker) == b"A"
    write("restore", snapshot_id=first["snapshot_ids"]["return"])
    assert fixture("shell", "cat", marker) == b"B"
    fixture("shell", "rm", marker)
