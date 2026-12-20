"""Small, read-only snapshot for an explicit preparation preview."""
from __future__ import annotations

import re

from .. import adb
from . import recording_check

# No user-supplied values. List only apps visible to the current user. A partial
# list is useful for positive matches, never proof that another app is missing.
_SCRIPT = """user=$(am get-current-user 2>/dev/null)
case "$user" in ''|*[!0-9]*) exit 1;; esac
dumpsys activity activities 2>/dev/null | grep -m 1 -E 'topResumedActivity|mResumedActivity'
echo __launcher__
cmd package query-activities --brief --user "$user" -a android.intent.action.MAIN -c android.intent.category.LAUNCHER 2>/dev/null
echo __installed__
pm list packages --user "$user" --show-versioncode 2>/dev/null && echo __end__
"""
_PACKAGE = r'[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)*'


def inventory(raw: str) -> dict:
    focus, sep, body = raw.replace('\r', '').partition('__installed__\n')
    if not sep or len(raw) > 1024 * 1024:
        return {}
    rows = body.strip().splitlines()
    complete = bool(rows and rows[-1] == '__end__')
    versions = {}
    for line in rows[:-1] if complete else rows:
        match = re.fullmatch(rf'package:({_PACKAGE})(?:\s+versionCode:(\d{{1,24}}))?', line.strip())
        if match:
            versions[match[1]] = match[2]
        else:
            complete = False
    focus, _, launcher = focus.partition('__launcher__')
    visible = set(re.findall(rf'^\s*({_PACKAGE})/', launcher, re.MULTILINE))
    current = re.search(rf'\b({_PACKAGE})/', focus)
    if current:
        visible.add(current[1])
    return dict(current=current[1] if current else '', versions=versions, visible=sorted(visible),
                complete=complete and 'android' in versions)


def read(serial: str) -> dict:
    result = {}
    try:
        result.update(inventory(adb.shell(serial, _SCRIPT, timeout=5)))
    except (adb.AdbError, ValueError, OSError):
        pass
    try:
        result.update(recording_check.read(serial))
    except (adb.AdbError, ValueError, OSError):
        pass
    return result
