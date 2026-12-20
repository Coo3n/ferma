"""Opt-in local monitoring of isolated QA phones. Never changes the device."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from . import config, device_capabilities
from .devices import registry
from .devices.registry import DeviceUnavailable

log = logging.getLogger(__name__)

_RETRY_DELAY_S = 1.0
_RETRYABLE = {"partial", "error", "reconnected"}


class WatchSettings(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    minutes: Literal[0, 5, 15, 60] = 0
    low_charge: int = Field(default=20, ge=5, le=90)
    high_temp: int = Field(default=42, ge=25, le=55)


def _counter(value):
    return value if type(value) is int and 0 <= value < 10**12 else None


def _events(row, past):
    """Compare measurements without inventing evidence for gaps or resets."""
    if row is None:
        return None
    if row["status"] == "offline":
        row["issues"] = ["offline"]
        if past and past[0].get("status") == "offline":
            row["confirmed"] = ["offline"]
        return row
    if "report" not in row:
        return row
    issues = row["issues"]
    if past and past[0].get("status") in ("offline", "reconnected", "error"):
        issues.append("back_online")
    data = row["report"]
    reports = [r for r in past if isinstance(r.get("report"), dict)]
    confirmed = []
    for key in ("adb_shell_root", "su_present", "bootloader_locked"):
        if not isinstance(data.get(key), bool):
            continue
        prior = next((r for r in reports if isinstance(r["report"].get(key), bool)), None)
        if prior is None:
            continue
        before = prior["report"][key]
        if before != data[key]:
            issues.append(key)
        elif key in prior.get("issues", []):
            confirmed.append(key)
    if row.get("ram_free") is not None and row["ram_free"] <= config.RAM_ALERT_FREE_PCT:
        issues.append("ram_pressure")
        if past and "ram_pressure" in past[0].get("issues", []):
            confirmed.append("ram_pressure")
    if confirmed:
        row["confirmed"] = confirmed
    now = data["runtime"]
    # Only use the immediate previous measured sample. A missed boot counter
    # cannot prove that two kernel counters came from the same boot.
    old = (reports[0]["report"].get("runtime") or {}) if reports else {}
    first, last = _counter(old.get("boot_count")), now["boot_count"]
    then, current = _counter(old.get("uptime_s")), now["uptime_s"]
    elapsed_known = then is not None and current is not None
    if first is not None and last is not None and last != first:
        issues.append("reboot" if last > first else "boot_reset")
    elif elapsed_known and current < then:
        issues.append("boot_reset")
    elif last is not None and first == last and elapsed_known:
        previous, total = _counter(old.get("oom_kill")), now["oom_kill"]
        if previous is not None and total is not None and total > previous:
            issues.append("oom")
            row["oom_delta"] = total - previous
    if "reboot" in issues and reports and past[0] is reports[0]:
        prior = reports[0]["report"].get("adb_shell_root")
        current = data.get("adb_shell_root")
        if type(prior) is bool and type(current) is bool:
            row["adb_after_reboot"] = "unchanged" if prior == current else "changed"
    return row


def _observe(devices, probe, serial, settings, previous):
    """Check lease, isolation and connection again at execution time."""
    try:
        with devices.idle_action(serial):
            d = devices.get(serial)
            if not d or not d.lab_only or d.lab_state_error:
                return None
            if d.operation_block_reason:
                return {"status": "paused"}
            connection = d._connection_token
            report = probe(serial)
            if devices.get(serial) is not d or not d.online or d._connection_token != connection:
                return {"status": "reconnected"}
            if not d.lab_only or d.lab_state_error:
                return None
            if d.operation_block_reason:
                return {"status": "paused"}
            # Persist just the measurements. No app inventory, accounts or raw shell output.
            data = {k: report.get(k) if isinstance(report.get(k), bool) else None
                    for k in ("adb_shell_root", "su_present")}
            locked = (report.get("boot") or {}).get("bootloader_locked")
            if type(locked) is bool:
                data["bootloader_locked"] = locked
            runtime = report.get("runtime") or {}
            data["runtime"] = {key: _counter(runtime.get(key))
                               for key in ("boot_count", "uptime_s", "oom_kill")}
            data["os"] = {k: report.get("os", {}).get(k) for k in ("release", "security_patch")}
            issues = []
            if d.battery is not None and d.battery <= settings.low_charge:
                issues.append("battery")
            if d.temperature is not None and d.temperature >= settings.high_temp:
                issues.append("temperature")
            for key in ("release", "security_patch"):
                old = previous.get("os", {}).get(key)
                if old and data["os"][key] and old != data["os"][key]:
                    issues.append(key)
            partial = any(data[k] is None for k in ("adb_shell_root", "su_present")) or report.get("status") == "partial"
            return {"status": "partial" if partial else "measured", "report": data,
                    "ram_free": d.ram_free if type(d.ram_free) is int and 0 <= d.ram_free <= 100 else None,
                    "issues": issues, "battery": d.battery, "temperature": d.temperature, "at": int(time.time())}
    except DeviceUnavailable:
        d = devices.get(serial)
        if not d or not d.lab_only or d.lab_state_error:
            return None
        return {"status": "busy" if d and d.online else "offline"}
    except Exception:
        return {"status": "error"}


class LabWatch:
    def __init__(self, path, devices, probe):
        self.path = Path(path)
        self.devices = devices
        self.probe = probe
        self.lock = threading.RLock()
        self.stopped = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        self.running = False
        self.revision = 0
        self.next_at = 0
        self.error = False
        self.settings = WatchSettings()
        self.history = []
        try:
            state = json.loads(self.path.read_text("utf-8"))
            history = state["history"]
            if not isinstance(history, list) or not all(isinstance(s, dict) and isinstance(s["devices"], dict)
                                                        and isinstance(s["at"], int) for s in history):
                raise ValueError()
            self.settings = WatchSettings.model_validate(state["settings"])
            self.history = history[:8]
            if self.settings.minutes:
                self.next_at = (self.history[0]["at"] + self.settings.minutes * 60) if self.history else 0
        except FileNotFoundError:
            pass
        except (KeyError, OSError, TypeError, ValueError, RecursionError):
            self.error = True
            log.warning("Повреждён журнал наблюдения лаборатории. Автопроверки отключены.")

    def _save(self, settings, history):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False)
        try:
            with tmp:
                json.dump({"settings": settings.model_dump(), "history": history}, tmp, allow_nan=False)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, self.path)
        finally:
            Path(tmp.name).unlink(missing_ok=True)

    def configure(self, settings, revision):
        with self.lock:
            if self.revision != revision:
                raise ValueError("Настройки изменились в другой вкладке. Обновите список.")
            self._save(settings, self.history)
            self.settings = settings
            self.error = False
            self.revision += 1
            self.next_at = 0
            self.wake.set()
            return self.snapshot()

    def snapshot(self):
        with self.lock:
            return dict(settings=self.settings.model_dump(), history=self.history, running=self.running,
                        revision=self.revision, next_at=self.next_at, error=self.error)

    def _valid(self, revision):
        return not self.stopped.is_set() and self.revision == revision

    def tick(self):
        with self.lock:
            if self.running or not self.settings.minutes or self.stopped.is_set() or self.next_at > time.time():
                return
            self.running = True
            revision, settings = self.revision, self.settings
            history = self.history
        try:
            targets = [d.serial for d in self.devices.all() if d.lab_only and not d.lab_state_error]
            past = {s: [e["devices"][s] for e in history if s in e["devices"]] for s in targets}

            def read(serial):
                if not self._valid(revision):
                    return None
                prior = next((r["report"] for r in past[serial] if r.get("report")), {})
                return _observe(self.devices, self.probe, serial, settings, prior)

            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="lab-read") as pool:
                rows = {s: r for s, r in zip(targets, pool.map(read, targets)) if r}
                retry = {s: r["status"] for s, r in rows.items() if r["status"] in _RETRYABLE}
                if retry and self._valid(revision):
                    # One delay for the whole fleet, without leases. Each retry
                    # acquires a fresh lease and validates its own connection.
                    if self.stopped.wait(_RETRY_DELAY_S) or not self._valid(revision):
                        return
                    for serial, result in zip(retry, pool.map(read, retry)):
                        if result is None:
                            rows.pop(serial)
                            continue
                        status = result["status"]
                        outcome = ("recovered" if status == "measured" else
                                   "failed" if status in _RETRYABLE else "skipped")
                        result["retry"] = {"reason": retry[serial], "outcome": outcome}
                        rows[serial] = result
            # Two attempts in one cycle are not independent confirmations.
            for serial, row in rows.items():
                _events(row, past[serial])
            with self.lock:
                if not self._valid(revision):
                    return
                now = int(time.time())
                if rows:
                    updated = [{"at": now, "devices": rows}, *history[:7]]
                    self._save(settings, updated)
                    self.history = updated
                self.next_at = now + (settings.minutes * 60 if rows else 30)
                self.error = False
        except Exception:
            with self.lock:
                if self._valid(revision):
                    self.error = True
                    self.next_at = int(time.time()) + 60
                    log.warning("Не удалось записать замер лаборатории.")
        finally:
            with self.lock:
                self.running = False

    def _loop(self):
        while not self.stopped.is_set():
            self.wake.clear()
            self.tick()
            with self.lock:
                delay = max(1, min(30, self.next_at - time.time())) if self.settings.minutes else 60
            if not self.stopped.is_set():
                self.wake.wait(delay)

    def start(self):
        if self.thread and self.thread.is_alive():
            return
        self.stopped.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="lab-watch")
        self.thread.start()

    def stop(self):
        self.stopped.set()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=device_capabilities.TIMEOUT + 2)


watch = LabWatch(config.DATA_DIR / "lab-watch.json", registry, device_capabilities.collect_lab)
