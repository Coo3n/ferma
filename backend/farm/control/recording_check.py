"""One read-only ADB round trip to check prerequisites for screen recordings."""
from __future__ import annotations

import math
import re

from .. import adb
from ..device_capabilities import MAX_OUTPUT, TIMEOUT
from .display import parse_wm_size
from .facts import parse_free_gb

# No device input or request parameters are interpolated in the commands.
# Check for the CLI without starting a recording, unlocking or changing settings.
_SCRIPT = """printf '__farm_record_uid__\\n'
id -u 2>/dev/null
printf '__farm_record_cli__\\n'
command -v screenrecord >/dev/null 2>&1
printf '%s\\n' "$?"
printf '__farm_record_touches__\\n'
settings --user current get system show_touches 2>/dev/null
printf '__farm_record_size__\\n'
wm size 2>/dev/null
printf '__farm_record_space__\\n'
df /data 2>/dev/null
true"""


def parse(data: str) -> dict:
    if not isinstance(data, str) or len(data) > MAX_OUTPUT:
        raise ValueError
    parts = re.split(r'^__farm_record_(\w+)__\r?\n', data, flags=re.MULTILINE)
    if parts[1::2] != ['uid', 'cli', 'touches', 'size', 'space']:
        raise ValueError
    uid, cli, touch, size, space = (s.strip() for s in parts[2::2])
    root = int(uid) == 0 if re.fullmatch(r'[0-9]{1,10}', uid) else None
    size = parse_wm_size(size)['current'] if len(size) <= 256 else None
    if not size or not all(0 < v <= 65535 for v in size):
        size = (None, None)
    try:
        free = parse_free_gb(space)
    except (ValueError, OverflowError):
        free = None
    return {
        'shell_root': root,
        'recorder': {'0': True, '1': False, '127': False}.get(cli),
        'show_touches': {'0': False, '1': True}.get(touch),
        'width': size[0], 'height': size[1],
        'free_gb': free if free is not None and math.isfinite(free) and free >= 0 else None,
    }


def read(serial: str) -> dict:
    return parse(adb.shell(serial, _SCRIPT, timeout=TIMEOUT))
