"""Shared emulator checks, with no route dispatch or lease acquisition."""
import json
import re
from pathlib import Path

from fastapi import HTTPException

from . import accounts


def no_accounts(serial):
    with accounts._lock:
        path = Path(accounts.ACCOUNTS_FILE)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            if path.is_symlink() or any(path.parent.glob(path.name + ".broken-*")):
                raise ValueError() from None
            data = []
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise ValueError()
        if (any(row.get("serial") == serial for row in data)
                or accounts.snapshot_bindings([serial]).get(serial) != []):
            raise HTTPException(409, "К эмулятору привязаны аккаунты. Используйте пустой тестовый AVD.")


def console_lines(reply):
    if not isinstance(reply, str) or len(reply) > 65536:
        raise HTTPException(503, "Некорректный ответ эмулятора.")
    lines = [line.strip() for line in reply.splitlines() if line.strip()]
    if (not lines or lines[-1] != "OK" or "OK" in lines[:-1]
            or any(re.match(r"^(KO|error|failed)\b", s, re.I) for s in lines)):
        raise HTTPException(503, "Эмулятор не подтвердил операцию.")
    return lines[:-1]
