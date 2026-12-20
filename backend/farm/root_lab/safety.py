"""A durable write barrier independent of SQLite availability."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path

from .. import config
from .models import digest, LabError


def path(serial):
    return Path(config.DATA_DIR) / "root-lab" / "fences" / digest(serial)


def fenced(serial):
    try:
        path(serial).lstat()
    except FileNotFoundError:
        return False
    except OSError:
        return True
    return True


def incident(serial):
    p = path(serial)
    if not fenced(serial):
        return None
    try:
        if not p.is_symlink() and p.stat().st_size < 4096:
            data = json.loads(p.read_text(encoding="utf8"))
            if isinstance(data, dict) and data.get("serial") == serial and data.get("job_id"):
                return data
    except (ValueError, OSError):
        pass
    return {"invalid": True}


def sync_folder(folder):
    if os.name == "posix":
        fd = os.open(folder, os.O_RDONLY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


def guard(result, owner):
    p = path(result["serial"])
    p.parent.mkdir(parents=True, exist_ok=True)
    if p.parent.is_symlink() or p.is_symlink():
        raise LabError("quarantine_active")
    record = dict(serial=result["serial"], job_id=result["job_id"], owner=owner,
                  identity_digest=result["identity_digest"], snapshot_ids=result["snapshot_ids"])
    with tempfile.NamedTemporaryFile(mode="w", dir=p.parent, delete=False) as tmp:
        json.dump(record, tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, p)
    sync_folder(p.parent)


def release(serial, job_id):
    if (incident(serial) or {}).get("job_id") != job_id:
        raise LabError("quarantine_active")
    path(serial).unlink()
    sync_folder(path(serial).parent)
