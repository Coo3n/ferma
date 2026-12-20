"""Реестр устройств: обнаружение, здоровье, занятость, авто-восстановление."""
from __future__ import annotations

import json
import logging
import os
import tempfile
import threading
import time
import uuid
from contextlib import contextmanager
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .. import adb, config, health, streaming
from ..root_lab.safety import fenced
from . import pool, power
from .network import net

log = logging.getLogger("farm.devices")

LABELS_FILE = config.DATA_DIR / "devices.json"
GROUPS_FILE = config.DATA_DIR / "groups.json"
TAGS_FILE = config.DATA_DIR / "tags.json"
LAB_FILE = config.DATA_DIR / "lab_phones.json"
MAX_TAGS = 10
MAX_TAG_LEN = 24


class DeviceUnavailable(ValueError):
    """The phone cannot be reserved for a manual/bulk operation."""


def clean_tags(tags) -> list[str]:
    """Без пробелов по краям, без повторов (без учёта регистра), ≤10 штук по ≤24 символа."""
    out: list[str] = []
    seen: set[str] = set()
    for t in tags or []:
        t = " ".join(str(t).split())[:MAX_TAG_LEN].strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
    return out[:MAX_TAGS]


@dataclass
class Device:
    serial: str
    state: str = "offline"  # device | offline | unauthorized | unknown
    label: str = ""
    group: str = ""  # одна группа на телефон: «VK-10», «Тест» — фильтр и массовые действия
    tags: list[str] = field(default_factory=list)  # сколько угодно меток: «прогрет», «новый»
    model: str = ""
    brand: str = ""
    android: str = ""
    sdk: str = ""
    width: int = 0
    height: int = 0
    battery: int | None = None
    temperature: float | None = None
    ram_free: int | None = None    # % оперативной памяти свободно
    rom_used: int | None = None    # % места на /data занято
    cpu: int | None = None         # % загрузки процессора между опросами
    charging: str = ""
    busy_job: str | None = None
    busy_action: bool = False
    enabled: bool = True  # можно вывести устройство из ротации вручную
    last_seen: float = 0.0
    first_seen: float = field(default_factory=time.time)
    error: str = ""
    rest: str = ""  # причина «отдыха» (разряд/перегрев); пусто — телефон в строю, см. power.py
    power_observation_error: str = ""
    power_observed_at: float | None = None
    _power_known_fields: tuple[str, ...] = ()
    _connection_token: str = field(default_factory=lambda: uuid.uuid4().hex)
    _transport_id: str = ""
    lab_only: bool = False
    lab_state_error: bool = False

    @property
    def online(self) -> bool:
        return self.state == "device"

    @property
    def available(self) -> bool:
        return self.online and not self.start_block_reason and self.busy_job is None and not self.busy_action

    @property
    def lab_block_reason(self) -> str:
        if self.lab_state_error:
            return "Не удалось прочитать список лаборатории. Восстановите lab_phones.json и перезапустите сервер."
        if self.lab_only:
            return "Телефон в лаборатории. Запуски сценариев приостановлены."
        return ""

    @property
    def start_block_code(self) -> str:
        if self.lab_state_error:
            return "lab_state_error"
        if self.lab_only:
            return "lab_only"
        if not self.enabled:
            return "device_disabled"
        if self.rest:
            return "device_resting"
        return self.power_observation_error

    @property
    def start_block_reason(self) -> str:
        return self.lab_block_reason or self.operation_block_reason

    @property
    def operation_block_reason(self) -> str:
        if not self.enabled:
            return "Телефон выведен из работы."
        if self.rest:
            return self.rest
        if self.power_observation_error:
            return "Не удалось проверить заряд и температуру. Дождитесь следующей проверки."
        return ""

    @property
    def name(self) -> str:
        return self.label or self.model or self.serial

    @property
    def network(self) -> bool:
        """Подключено по TCP, а не проводом."""
        return adb.is_network_serial(self.serial)

    def forget_health(self) -> None:
        """Забыть метрики живого устройства: у отключённого их знать неоткуда."""
        self.battery = None
        self.temperature = None
        self.ram_free = self.rom_used = self.cpu = None
        self.charging = ""

    def warnings(self) -> list[str]:
        w = []
        if self.online:
            if self.temperature is not None and self.temperature >= config.TEMP_ALERT_C:
                w.append(f"перегрев {self.temperature:.0f}°C")
            if self.battery is not None:
                if self.battery <= config.BATTERY_LOW:
                    w.append(f"заряд {self.battery}%")
                elif self.battery >= config.BATTERY_HIGH and self.charging:
                    w.append(f"держит {self.battery}% на зарядке")
            if self.rom_used is not None and self.rom_used >= config.ROM_ALERT_PCT:
                w.append(f"память почти заполнена: занято {self.rom_used}%")
            if self.ram_free is not None and self.ram_free <= config.RAM_ALERT_FREE_PCT:
                w.append(f"мало оперативной памяти: свободно {self.ram_free}%")
        if self.rest:
            w.append(self.rest)
        elif self.power_observation_error:
            w.append(self.operation_block_reason)
        if self.state == "unauthorized":
            # У платы без монитора подтвердить ключ пальцем негде — только
            # прописать публичный ключ хоста в образ.
            w.append("нет доступа — на плате не прописан ключ этого компьютера (adbkey.pub, см. README)"
                     if self.network else
                     "нет доступа — нажмите «Разрешить» в окне отладки на телефоне")
        if self.error:
            w.append(self.error)
        return w

    def to_dict(self) -> dict:
        d = asdict(self)
        d.pop('_power_known_fields', None)
        d.pop('_connection_token', None)
        d.pop('_transport_id', None)
        d["online"] = self.online
        d["available"] = self.available
        d["name"] = self.name
        d["warnings"] = self.warnings()
        d["u2"] = pool.is_connected(self.serial)
        d["network"] = self.network
        d["transport"] = "tcp" if self.network else "usb"
        d["power"] = power.guard.view(self.serial)
        # Guard state survives missing readings; its remembered level is not a
        # new observation and must not reach UI/notifications as current charge.
        d["power"]["level"] = self.battery if self.online else None
        from .. import accounts   # registry грузится раньше accounts — импорт по месту
        d["accounts"] = accounts.summary_for(self.serial)
        # {"on", "locked"} или None — ещё не проверяли (кадров не просили).
        d["screen"] = streaming.screen_info(self.serial) if self.online else None
        d["mirror"] = streaming.mirror_status(self.serial) if self.online else None
        if not self.online:
            # Показывать заряд отключённого телефона нечестно: цифра старая,
            # а выглядит как текущая. Чистим на выдаче, а не только в момент
            # отключения — иначе метрики переживут перезапуск сервера.
            d["battery"] = None
            d["temperature"] = None
            d["ram_free"] = d["rom_used"] = d["cpu"] = None
            d["charging"] = ""
        return d


class Registry:
    def __init__(self) -> None:
        self._devices: dict[str, Device] = {}
        self._actions: set[str] = set()
        self._release_waiters: dict[str, set[threading.Event]] = {}
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_health: dict[str, float] = {}
        self._cpu_prev: dict[str, tuple] = {}
        self._labels: dict[str, str] = self._load_labels()
        self._groups: dict[str, str] = self._load_json(GROUPS_FILE)
        self._tags: dict[str, list[str]] = self._load_json(TAGS_FILE)
        self._lab_serials: set[str] = set()
        self._lab_state_error = False
        try:
            stored = json.loads(LAB_FILE.read_text("utf-8"))
            if not isinstance(stored, list) or not all(isinstance(s, str) and s.strip() for s in stored):
                raise ValueError("invalid serial list")
            self._lab_serials = set(stored)
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError):
            # A corrupt policy must not silently return lab phones to production.
            self._lab_state_error = True
            log.error("Не удалось прочитать lab_phones.json. Запуски приостановлены.")
        self.adb_version = ""

    # ---------- метки ----------
    def _load_labels(self) -> dict[str, str]:
        try:
            return json.loads(Path(LABELS_FILE).read_text("utf-8"))
        except Exception:
            return {}

    def _save_labels(self) -> None:
        try:
            Path(LABELS_FILE).write_text(json.dumps(self._labels, ensure_ascii=False, indent=2), "utf-8")
        except Exception as e:  # noqa: BLE001
            log.warning("не удалось сохранить метки: %s", e)

    def set_label(self, serial: str, label: str) -> None:
        with self._lock:
            self._labels[serial] = label
            self._save_labels()
            if serial in self._devices:
                self._devices[serial].label = label

    @staticmethod
    def _load_json(path) -> dict:
        try:
            return json.loads(Path(path).read_text("utf-8"))
        except Exception:
            return {}

    def set_group(self, serial: str, group: str) -> None:
        group = (group or "").strip()
        with self._lock:
            if group:
                self._groups[serial] = group
            else:
                self._groups.pop(serial, None)
            try:
                Path(GROUPS_FILE).write_text(json.dumps(self._groups, ensure_ascii=False, indent=2), "utf-8")
            except Exception as e:  # noqa: BLE001
                log.warning("не удалось сохранить группы: %s", e)
            if serial in self._devices:
                self._devices[serial].group = group

    def groups(self) -> list[str]:
        with self._lock:
            return sorted(set(self._groups.values()), key=str.lower)

    # ---------- теги ----------
    def tags_of(self, serial: str) -> list[str]:
        with self._lock:
            return list(self._tags.get(serial, []))

    def set_tags(self, serial: str, tags) -> list[str]:
        tags = clean_tags(tags)
        with self._lock:
            if tags:
                self._tags[serial] = tags
            else:
                self._tags.pop(serial, None)
            try:
                Path(TAGS_FILE).write_text(json.dumps(self._tags, ensure_ascii=False, indent=2), "utf-8")
            except Exception as e:  # noqa: BLE001
                log.warning("не удалось сохранить теги: %s", e)
            if serial in self._devices:
                self._devices[serial].tags = list(tags)
        return tags

    def add_tags(self, serial: str, tags) -> list[str]:
        return self.set_tags(serial, self.tags_of(serial) + list(tags or []))

    def remove_tags(self, serial: str, tags) -> list[str]:
        drop = {t.lower() for t in clean_tags(tags)}
        return self.set_tags(serial, [t for t in self.tags_of(serial) if t.lower() not in drop])

    def all_tags(self) -> list[str]:
        with self._lock:
            return sorted({t for ts in self._tags.values() for t in ts}, key=str.lower)

    # ---------- доступ ----------
    def all(self) -> list[Device]:
        with self._lock:
            return sorted(self._devices.values(), key=lambda d: (not d.online, d.name.lower()))

    def get(self, serial: str) -> Device | None:
        with self._lock:
            return self._devices.get(serial)

    def online_serials(self) -> list[str]:
        return [d.serial for d in self.all() if d.online and d.enabled and not d.lab_block_reason]

    def set_lab_only(self, serial: str, enabled: bool) -> None:
        """Persist the ADB serial and publish the policy under the acquisition lock."""
        with self._lock:
            d = self._devices.get(serial)
            if d is None:
                raise KeyError(serial)
            if self._lab_state_error:
                raise OSError("lab policy unreadable")
            if not enabled and fenced(serial):
                raise DeviceUnavailable("Root Lab: активен карантин. Требуется проверенный откат.")
            if d.busy_job is not None or d.busy_action or serial in self._actions:
                raise DeviceUnavailable("Телефон занят. Дождитесь окончания задания или действия.")
            if enabled == d.lab_only:
                return
            updated = self._lab_serials | {serial} if enabled else self._lab_serials - {serial}
            LAB_FILE.parent.mkdir(parents=True, exist_ok=True)
            tmp = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=LAB_FILE.parent, delete=False)
            try:
                with tmp:
                    json.dump(sorted(updated), tmp)
                    tmp.flush()
                    os.fsync(tmp.fileno())
                os.replace(tmp.name, LAB_FILE)
            except BaseException:
                Path(tmp.name).unlink(missing_ok=True)
                raise
            self._lab_serials = updated
            d.lab_only = enabled
            self._notify_waiters(serial)

    def set_enabled(self, serial: str, enabled: bool) -> None:
        with self._lock:
            if serial in self._devices:
                self._devices[serial].enabled = enabled
                self._notify_waiters(serial)

    def forget(self, serial: str) -> bool:
        """Убрать устройство из реестра совсем.

        Для сетевого адреса, снятого со стойки: иначе плитка так и висит
        offline до перезапуска сервера.
        """
        with self._lock:
            d = self._devices.pop(serial, None)
        if d is None:
            return False
        self._last_health.pop(serial, None)
        self._cpu_prev.pop(serial, None)
        pool.drop(serial)
        return True

    # ---------- занятость ----------
    @contextmanager
    def idle_action(self, serial: str, *, root_recovery=False):
        """Reserve ownership under the same lock as acquire(), not across I/O.

        A scenario cannot start during an install or a delayed gesture. Manual
        ownership is separate from busy_job, which must always name a real job.
        """
        with self._lock:
            dev = self.get(serial)
            if dev is None or not dev.online:
                raise DeviceUnavailable("телефон не в сети")
            if not root_recovery and fenced(serial):
                raise DeviceUnavailable("Root Lab: активен карантин.")
            if getattr(dev, "busy_job", None) or serial in self._actions:
                raise DeviceUnavailable("телефон занят сценарием или другим действием")
            self._actions.add(serial)
            dev.busy_action = True
        try:
            yield
        finally:
            with self._lock:
                self._actions.discard(serial)
                dev.busy_action = False
                self._notify_waiters(serial)

    def _notify_waiters(self, serial: str) -> None:
        """Caller holds _lock. A wakeup is only a hint to retry acquire()."""
        for wake in self._release_waiters.get(serial, ()):
            wake.set()

    def wait_for_release(self, serial: str, wake: threading.Event,
                         cancelled: threading.Event, timeout: float) -> None:
        """Subscribe atomically with the busy check, never while doing device I/O."""
        with self._lock:
            d = self._devices.get(serial)
            if cancelled.is_set() or (d and d.start_block_reason):
                return
            if d and d.online and d.busy_job is None and serial not in self._actions:
                # The owner left between acquire() and this subscription.
                return
            if d is not None:
                self._release_waiters.setdefault(serial, set()).add(wake)
        if d is None:
            # There is no registered device to signal a change. Keep polling.
            time.sleep(timeout)
            return
        try:
            wake.wait(timeout)
        finally:
            with self._lock:
                waiters = self._release_waiters[serial]
                waiters.discard(wake)
                if not waiters:
                    del self._release_waiters[serial]

    def acquire(self, serial: str, job_id: str) -> bool:
        with self._lock:
            d = self._devices.get(serial)
            if d is None or not d.online or d.start_block_reason or d.busy_job is not None or serial in self._actions or fenced(serial):
                return False
            d.busy_job = job_id
            return True

    def release(self, serial: str, job_id: str | None = None) -> None:
        with self._lock:
            d = self._devices.get(serial)
            if d and (job_id is None or d.busy_job == job_id):
                d.busy_job = None
                self._notify_waiters(serial)

    # ---------- опрос ----------
    def refresh_once(self) -> None:
        found = adb.list_devices()
        now = time.time()
        seen: set[str] = set()

        with self._lock:
            for a in found:
                seen.add(a.serial)
                d = self._devices.get(a.serial)
                if d is None:
                    d = Device(serial=a.serial, lab_only=a.serial in self._lab_serials,
                               lab_state_error=self._lab_state_error, label=self._labels.get(a.serial, ""),
                               group=self._groups.get(a.serial, ""),
                               tags=list(self._tags.get(a.serial, [])))
                    self._devices[a.serial] = d
                    log.info("новое устройство: %s (%s)", a.serial, a.state)
                was_online = d.online
                transport_id = a.props.get('transport_id', '')
                if d.state != a.state or d._transport_id != transport_id:
                    # A reconnect may happen entirely between readiness requests.
                    # A changed ADB transport ID catches some reconnects with no
                    # offline poll; IDs may be reused after an ADB server restart.
                    d._connection_token = uuid.uuid4().hex
                d._transport_id = transport_id
                d.state = a.state
                d.last_seen = now
                if a.props.get("model"):
                    d.model = a.props["model"].replace("_", " ")
                if not was_online and d.online:
                    d.error = ""
                    self._last_health.pop(a.serial, None)
                    self._cpu_prev.pop(a.serial, None)
                elif was_online and not d.online:
                    d.forget_health()

            # Известные платы показываем в ферме всегда, даже если adb их
            # никогда не видел: 20 плиток, из которых часть красная, полезнее
            # пустого списка — сразу ясно, кого чинить.
            for target in net.all():
                if target.address not in self._devices:
                    self._devices[target.address] = Device(
                        serial=target.address,
                        lab_only=target.address in self._lab_serials,
                        lab_state_error=self._lab_state_error,
                        label=self._labels.get(target.address, "") or target.label,
                        group=self._groups.get(target.address, ""),
                        tags=list(self._tags.get(target.address, [])),
                    )

            for serial, d in self._devices.items():
                if serial not in seen and d.state != "offline":
                    log.warning("устройство пропало: %s", serial)
                    d.state = "offline"
                    d._connection_token = uuid.uuid4().hex
                    # busy_job не трогаем: задача ещё идёт (или падает) и
                    # сама освободит телефон в finally runner'а. Сброс здесь
                    # делал вернувшийся телефон «свободным» посреди задачи.
                    d.forget_health()
                    pool.drop(serial)

        # медленные запросы — вне блокировки
        for d in list(self._devices.values()):
            if not d.online:
                continue
            # Телефон на экране у человека: dumpsys делит канал adb с касаниями
            # и добавляет лаг. Пока его смотрят, опрашиваем в 6 раз реже.
            every = config.HEALTH_INTERVAL * (6 if streaming.is_live(d.serial) else 1)
            if now - self._last_health.get(d.serial, 0) < every:
                continue
            self._last_health[d.serial] = now
            self._read_health(d)

    def _read_health(self, d: Device) -> None:
        try:
            if not d.android:
                d.android = adb.getprop(d.serial, "ro.build.version.release")
                d.sdk = adb.getprop(d.serial, "ro.build.version.sdk")
                d.brand = adb.getprop(d.serial, "ro.product.brand")
                if not d.model:
                    d.model = adb.getprop(d.serial, "ro.product.model")
            if not d.width:
                size = adb.screen_size(d.serial)
                if size:
                    d.width, d.height = size
            observed_at = time.time()
            observation = adb.polling_health_observation(d.serial)
            b, resources = observation['battery'], observation['resources']
            # Publish the observation, its admission state and power transition
            # together with lease acquisition. ADB itself never holds this lock.
            with self._lock:
                known = set(d._power_known_fields)
                known.update(key for key, value in (('level', d.battery), ('temperature', d.temperature))
                             if value is not None)
                current = {key for key in ('level', 'temperature') if key in b}
                if observation['charging_known']:
                    current.add('charging')
                missing = known - current
                d._power_known_fields = tuple(sorted(known | current))
                d.battery, d.temperature = b.get('level'), b.get('temperature')
                d.charging = b.get('plugged', '')
                if not observation['battery_valid']:
                    d.power_observation_error = 'power_poll_failed'
                elif missing or (d.power_observation_error and not (current - {'charging'})):
                    d.power_observation_error = 'power_observation_incomplete'
                else:
                    d.power_observation_error = ''
                if current - {'charging'}:
                    d.power_observed_at = observed_at
                try:
                    metrics, sample = health.read(resources, self._cpu_prev.get(d.serial))
                    d.ram_free, d.rom_used, d.cpu = (metrics["ram_free"], metrics["rom_used"], metrics["cpu"])
                    if sample:
                        self._cpu_prev[d.serial] = sample
                except Exception:  # noqa: BLE001 — resources cannot suppress a measured danger
                    d.ram_free = d.rom_used = d.cpu = None
                # Partial observations may still prove overheating or low power.
                entered_rest = (self._apply_power(d, charging_known=observation['charging_known'])
                                if observation['battery_valid'] else False)
                d.error = ""
            if entered_rest:
                from .runner import runner
                try:
                    runner.stop_for_power(d.serial, d.rest)
                except Exception as e:  # noqa: BLE001
                    log.warning("не удалось снять запуски с %s: %s", d.serial, e)
        except Exception as e:  # noqa: BLE001
            d.error = str(e)[:200]

    def _apply_power(self, d: Device, *, charging_known: bool = True) -> bool:
        """Caller holds _lock and supplies only this poll's measured values."""
        res = power.guard.update(d.serial, d.battery, d.temperature,
                                 bool(d.charging) if charging_known else None)
        d.rest = res["rest_reason"]
        return res['entered_rest']

    def recover(self, serial: str) -> str:
        """Попытка вернуть отвалившееся устройство в строй."""
        if adb.is_network_serial(serial):
            return self._recover_network(serial)
        msgs = [adb.reconnect_offline().strip()]
        pool.drop(serial)
        time.sleep(1.0)
        self.refresh_once()
        d = self.get(serial)
        if d and d.online:
            msgs.append("устройство в сети")
        else:
            # Перезапуск adb-сервера здесь рвал связь со всей фермой ради
            # одного телефона. Общее переподключение — отдельная кнопка в
            # шапке, с подтверждением.
            msgs.append("телефон всё ещё не в сети — проверьте кабель или Wi-Fi; "
                        "крайняя мера — «Переподключить телефоны» в шапке (затронет всю ферму)")
        return " | ".join(m for m in msgs if m)

    def _recover_network(self, serial: str) -> str:
        """Сетевую плату чинит не `reconnect`, а переподключение по адресу.

        Перезапускать ради неё adb-сервер нельзя: это уронит все остальные
        устройства фермы.
        """
        pool.drop(serial)
        if net.get(serial) is None:
            net.add(serial)  # подключались вручную мимо списка — запомним
        ok, message = net.connect_now(serial)
        msgs = [message.strip()]
        if ok:
            time.sleep(1.0)
            self.refresh_once()
            d = self.get(serial)
            msgs.append("устройство в сети" if d and d.online else "adb принял адрес, устройство ещё не поднялось")
        return " | ".join(m for m in msgs if m)

    # ---------- фон ----------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        adb.start_server()
        self.adb_version = adb.version()
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="device-poller", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                self.refresh_once()
            except Exception as e:  # noqa: BLE001
                log.exception("сбой опроса: %s", e)
            self._stop.wait(config.POLL_INTERVAL)


registry = Registry()
