"""Здоровье телефона: память, место и загрузка процессора.

Чистый разбор вывода adb, без самого adb. Всё читается ОДНОЙ командой за
проход опроса: сорок телефонов раз в 20 секунд не должны получать по четыре
вызова. Загрузка CPU считается между двумя проходами (по /proc/stat), поэтому
ждать полсекунды на телефоне не нужно.
"""
from __future__ import annotations

import re

HEALTH_CMD = "head -n 5 /proc/meminfo; echo '#df'; df /data; echo '#stat'; head -n 1 /proc/stat"
# Keep the two subsystem exit statuses independent. In particular, a failed
# dumpsys must not prevent the resource commands from running (no && chain).
POLL_CMD = ("echo '__FARM_BATTERY_BEGIN__'; dumpsys battery; "
            "printf '\\n__FARM_BATTERY_END__:%s\\n' \"$?\"; "
            "echo '__FARM_RESOURCES_BEGIN__'; (" + HEALTH_CMD + "); "
            "printf '\\n__FARM_RESOURCES_END__:%s\\n' \"$?\"")

_MEM = re.compile(r"^(\w+):\s+(\d+)\s*kB", re.M)
_PCT = re.compile(r"(\d{1,3})%")


def parse_battery(text) -> dict:
    """Existing dumpsys battery fields; an absent field remains absent."""
    out = {}
    for line in (text or '').splitlines():
        if ':' not in line:
            continue
        key, _, value = line.strip().partition(':')
        key, value = key.strip(), value.strip()
        try:
            if key == 'level' and value.isdigit():
                level = int(value)
                if 0 <= level <= 100:
                    out['level'] = level
            elif key == 'temperature' and value.lstrip('-').isdigit():
                out['temperature'] = int(value) / 10.0
            elif key == 'status' and value.isdigit():
                out['status'] = {1: 'unknown', 2: 'charging', 3: 'discharging',
                                 4: 'not charging', 5: 'full'}.get(int(value), value)
            elif key in ('AC powered', 'USB powered', 'Wireless powered') and value == 'true':
                out['plugged'] = key.split()[0]
        except (ValueError, OverflowError):
            # One malformed numeric field must not hide a measured danger in
            # another field (isdigit also accepts non-integer glyphs like ²).
            continue
    return out


def parse_poll_observation(text) -> dict:
    """Only a complete, uniquely delimited, successful section is usable.

This also handles partial stdout after a transport timeout. Never parse an
unfinished battery prefix as a complete measurement or borrow resource data
from an adjacent section. Resource subfields retain their existing semantics.
"""
    text = (text or '').replace('\r\n', '\n')
    def section(name):
        begin, end = f'__FARM_{name}_BEGIN__', f'__FARM_{name}_END__'
        matches = re.findall(r'^' + begin + r'\n(.*?)^' + end + r':([0-9]+)$', text, re.M | re.S)
        if (len(matches) != 1 or len(re.findall(r'^' + begin + r'$', text, re.M)) != 1
                or len(re.findall(r'^' + end + r':', text, re.M)) != 1):
            return None
        body, status = matches[0]
        if status != '0' or '__FARM_' in body:
            return None
        return body.strip()
    battery_text = section('BATTERY')
    flags = dict(re.findall(r'^\s*(AC|USB|Wireless) powered:\s*(true|false)\s*$',
                            battery_text or '', re.M))
    # One positive source proves power; one negative source cannot prove that
    # another (e.g. missing USB) is unplugged. Wireless is honored when present.
    charging_known = ('true' in flags.values()
                      or (flags.get('AC') == flags.get('USB') == 'false'
                          and flags.get('Wireless', 'false') == 'false'))
    return {'battery': parse_battery(battery_text), 'resources': section('RESOURCES'),
            'battery_valid': battery_text is not None,
            'charging_known': charging_known}


def parse_poll_snapshot(text) -> tuple[dict, str | None]:
    """Compatibility view for callers that only need the measured values."""
    observation = parse_poll_observation(text)
    return observation['battery'], observation['resources']


def split_sections(out) -> dict:
    """Вывод HEALTH_CMD на три части; чего нет — пустая строка."""
    text = out or ""
    mem, _, rest = text.partition("#df")
    df, _, stat = rest.partition("#stat")
    return {"mem": mem.strip(), "df": df.strip(), "stat": stat.strip()}


def parse_meminfo(text):
    fields = {k: int(v) for k, v in _MEM.findall(text or "")}
    if not fields.get("MemTotal"):
        return None
    available = fields.get("MemAvailable")
    if available is None:                     # старые Android: свободно + буферы + кэш
        available = fields.get("MemFree", 0) + fields.get("Buffers", 0) + fields.get("Cached", 0)
    return {"total_kb": fields["MemTotal"], "available_kb": available}


def ram_free_pct(info):
    if not info or not info["total_kb"]:
        return None
    return int(round(100 * info["available_kb"] / info["total_kb"]))


def parse_df(text):
    """Процент занятого места на /data из вывода df."""
    for line in reversed((text or "").splitlines()):
        match = _PCT.search(line)
        if match:
            return int(match.group(1))
    return None


def parse_cpu_stat(text):
    """(занято, всего) из строки «cpu  user nice system idle iowait …»."""
    parts = (text or "").split()
    if len(parts) < 5 or parts[0] != "cpu":
        return None
    try:
        nums = [int(p) for p in parts[1:]]
    except ValueError:
        return None
    total = sum(nums[:8])
    idle = nums[3] + (nums[4] if len(nums) > 4 else 0)
    return total - idle, total


def cpu_percent(prev, cur):
    """Загрузка между двумя образцами; нет прошлого или нулевой промежуток — None."""
    if not prev or not cur or cur[1] <= prev[1]:
        return None
    return int(round(100 * (cur[0] - prev[0]) / (cur[1] - prev[1])))


def read(out, prev):
    """Метрики из вывода HEALTH_CMD и новый образец CPU для следующего прохода."""
    parts = split_sections(out)
    sample = parse_cpu_stat(parts["stat"])
    metrics = {"ram_free": ram_free_pct(parse_meminfo(parts["mem"])),
               "rom_used": parse_df(parts["df"]),
               "cpu": cpu_percent(prev, sample)}
    return metrics, sample
