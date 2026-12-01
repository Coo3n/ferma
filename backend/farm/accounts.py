"""Менеджер аккаунтов: логины, пароли, прокси и привязка к телефону.

Сценарий не должен хранить логин в коде — он спрашивает у фермы
«какой аккаунт VK у этого телефона» через ``ctx.account("vk")``.
Хранится локально в accounts.json рядом с фермой.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import config

log = logging.getLogger("farm.accounts")

ACCOUNTS_FILE = config.DATA_DIR / "accounts.json"

# Статусы понятны без расшифровки: живой, нужен вход, заблокирован.
STATUSES = ("new", "active", "login", "banned")
# Ферма работает с четырьмя соцсетями; ключ — то, что пишут в ctx.account("vk").
PLATFORMS = ("vk", "inst", "tiktok", "tg")
FIELDS = ("platform", "login", "password", "phone", "proxy", "note", "serial", "status")

_lock = threading.RLock()
_items: list[dict] | None = None
_generation = 0


class SaveError(OSError):
    """Сохранение не состоялось; текст безопасен для ответа API."""


class BindingChanged(ValueError):
    """Accepted farm binding is no longer usable; contains no credentials."""


@contextmanager
def _edit():
    """Изменяем копию под замком; при ошибке возвращаем прежний снимок."""
    global _items, _generation
    with _lock:
        before = _load()
        _items = [dict(a) for a in before]
        try:
            yield _items
        except BaseException:
            _items = before
            raise
        else:
            _generation += 1


# Пароли: файл читает только владелец. Права выставляются и при чтении —
# файл мог появиться раньше этой защиты с 644.
FILE_MODE = 0o600


def _restrict(path: Path) -> None:
    try:
        if path.exists() and (path.stat().st_mode & 0o777) != FILE_MODE:
            os.chmod(path, FILE_MODE)
    except OSError as e:
        log.warning("не удалось закрыть права на %s: %s", path.name, e)


def _load() -> list[dict]:
    global _items
    if _items is None:
        path = Path(ACCOUNTS_FILE)
        _restrict(path)
        try:
            data = json.loads(path.read_text("utf-8"))
            _items = data if isinstance(data, list) else []
        except FileNotFoundError:
            _items = []
        except Exception as e:  # noqa: BLE001
            # Битый файл не затираем первым же сохранением: откладываем копию.
            backup = path.with_name(f"{path.name}.broken-{int(time.time())}")
            try:
                os.replace(path, backup)
                _restrict(backup)
            except OSError:
                pass
            log.warning("accounts.json не читается (%s), копия: %s", type(e).__name__, backup.name)
            _items = []
    return _items


def _save() -> None:
    """Атомарно и сразу с правами 600: пароли не лежат открытыми ни мгновения."""
    path = Path(ACCOUNTS_FILE)
    tmp = path.with_name(path.name + ".tmp")
    try:
        data = json.dumps(_items, ensure_ascii=False, indent=2).encode("utf-8")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, FILE_MODE)
        with os.fdopen(fd, "wb") as fh:
            if hasattr(os, "fchmod"):
                os.fchmod(fh.fileno(), FILE_MODE)
            else:  # Windows: fchmod отсутствует, chmod поддерживает writable.
                os.chmod(tmp, FILE_MODE)
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception as e:  # noqa: BLE001
        # Только тип: текст исключения мог бы утащить содержимое в лог.
        log.warning("не удалось сохранить аккаунты: %s", type(e).__name__)
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise SaveError("Не удалось сохранить аккаунты. Проверьте свободное место и права на папку данных.") from None


def _clean(data: dict) -> dict:
    out = {k: str(data.get(k) or "") for k in FIELDS if k in data}
    out = {k: v if k == "password" else v.strip() for k, v in out.items()}
    if "platform" in out:
        out["platform"] = out["platform"].lower()
        if out["platform"] not in PLATFORMS:
            raise ValueError(f"платформа должна быть одной из: {', '.join(PLATFORMS)}")
    if out.get("status") and out["status"] not in STATUSES:
        out["status"] = "new"
    return out


def all_accounts() -> list[dict]:
    with _lock:
        return [dict(a) for a in _load()]


def get(account_id: str) -> dict | None:
    with _lock:
        return next((dict(a) for a in _load() if a["id"] == account_id), None)


def _new_item(data: dict) -> dict:
    item = {k: "" for k in FIELDS}
    item.update(_clean(data))
    item["status"] = item["status"] or "new"
    item["id"] = uuid.uuid4().hex[:10]
    item["updated"] = time.time()
    return item


def create(data: dict) -> dict:
    item = _new_item(data)
    with _edit() as items:
        items.append(item)
        _save()
    return dict(item)


def update(account_id: str, data: dict) -> dict | None:
    with _edit() as items:
        for a in items:
            if a["id"] == account_id:
                cleaned = _clean(data)
                if 'login' in cleaned and cleaned['login'] != a.get('login', ''):
                    # Same record ID must not silently become another user for
                    # already accepted jobs. Random token contains no credentials;
                    # changing the login back must not revive old acceptance.
                    a['identity_revision'] = uuid.uuid4().hex
                a.update(cleaned)
                a["updated"] = time.time()
                _save()
                return dict(a)
    return None


def delete(account_id: str) -> bool:
    with _edit() as items:
        before = len(items)
        items[:] = [a for a in items if a["id"] != account_id]
        if len(items) != before:
            _save()
            return True
    return False


def delete_many(ids: list[str]) -> int:
    """Удалить пачку одним сохранением: 500 отдельных запросов DELETE
    переписывали бы файл 500 раз и шли бы минуту."""
    wanted = {str(i) for i in ids or ()}
    with _edit() as items:
        before = len(items)
        items[:] = [a for a in items if a["id"] not in wanted]
        removed = before - len(items)
        if removed:
            _save()
        return removed


def unbind_many(ids: list[str]) -> int:
    """Отвязать пачку от телефонов. Считаем только тех, кто был привязан."""
    wanted = {str(i) for i in ids or ()}
    with _edit() as items:
        count = 0
        for a in items:
            if a["id"] in wanted and a.get("serial"):
                a["serial"] = ""
                a["updated"] = time.time()
                count += 1
        if count:
            _save()
        return count


# Разделители по старшинству. Запятая — последней: она бывает в паролях,
# а «логин,пароль» без других знаков встречается в выгрузках из таблиц.
# Тот же порядок повторяет предпросмотр импорта в accounts.js.
SEPARATORS = ("\t", ";", ":", ",")


def parse_lines(text: str, platform: str) -> list[dict]:
    """Строки «логин:пароль[:прокси]» или через ; / таб / запятую — как их отдают продавцы."""
    rows = []
    for line in (text or "").splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        for sep in SEPARATORS:
            if sep in line:
                parts = [p if i == 1 else p.strip() for i, p in enumerate(line.split(sep))]
                break
        else:
            parts = [line.strip()]
        row = {"platform": platform, "login": parts[0]}
        if len(parts) > 1:
            row["password"] = parts[1]
        if len(parts) > 2:
            row["proxy"] = sep.join(parts[2:])
        rows.append(row)
    return rows


def import_lines(text: str, platform: str) -> list[dict]:
    return import_report(text, platform)["created"]


def import_report(text: str, platform: str) -> dict:
    """Импорт списка без дублей и мусора.

    Тот же логин той же платформы второй раз не заводится (повторная вставка
    списка или двойной клик давали двойников — два телефона в одном аккаунте
    = бан). Строка без пароля не импортируется, а называется номером: иначе
    в базе оставался аккаунт, которым не войти."""
    platform_key = platform.strip().lower()
    created, duplicates, bad = [], 0, []
    pending = []
    for lineno, raw in enumerate((text or "").splitlines(), 1):
        if not raw.strip() or raw.strip().startswith("#"):
            continue
        rows = parse_lines(raw, platform)
        if not rows:
            continue
        row = rows[0]
        if not row.get("login", "").strip() or not row.get("password"):
            bad.append(lineno)
            continue
        pending.append(_new_item(row))
    # Проверка дублей и публикация всего импорта — одна транзакция.
    # Парсинг вне замка: он не читает хранилище и не блокирует другие запросы.
    with _edit() as items:
        known = {a["login"].lower() for a in items if a["platform"] == platform_key}
        for item in pending:
            key = item["login"].lower()
            if key in known:
                duplicates += 1
                continue
            known.add(key)
            items.append(item)
            created.append(dict(item))
        if created:
            _save()
    return {"created": created, "duplicates": duplicates, "bad_lines": bad}


def auto_bind(platform: str, serials: list[str]) -> int:
    """Раздать свободные аккаунты платформы телефонам, у которых такого ещё нет."""
    platform = platform.lower()
    with _edit() as items:
        taken = {a["serial"] for a in items if a["platform"] == platform and a["serial"]}
        free = [a for a in items if a["platform"] == platform and not a["serial"]
                and a["status"] != "banned"]
        bound = 0
        for serial in serials:
            if serial in taken or not free:
                continue
            acc = free.pop(0)
            acc["serial"] = serial
            taken.add(serial)
            acc["updated"] = time.time()
            bound += 1
        if bound:
            _save()
        return bound


def summary_for(serial: str) -> list[dict]:
    """Платформа и статус аккаунтов телефона — для плитки фермы. Без логинов
    и паролей: /api/devices читается каждые 3 секунды и логируется браузером."""
    with _lock:
        return [{"platform": a["platform"], "status": a["status"]}
                for a in _load() if a["serial"] == serial]


def for_device(serial: str, platform: str | None = None) -> dict | None:
    with _lock:
        for a in _load():
            if a["serial"] == serial and (platform is None or a["platform"] == platform.lower()):
                return dict(a)
    return None


def _identity(account):
    identity = {key: account.get(key, '') for key in ('id', 'platform', 'serial')}
    # Untouched legacy records retain their existing snapshots. The first login
    # edit persists a revision atomically with the edit, invalidating old jobs.
    if account.get('identity_revision'):
        identity['identity_revision'] = account['identity_revision']
    return identity


def snapshot_bindings(serials: list[str]) -> dict[str, list[dict]]:
    """One accepted batch snapshot; never copy login/password/proxy into jobs."""
    with _lock:
        items = _load()
        return {serial: [_identity(a) for a in items if a.get('serial') == serial]
                for serial in serials}


def binding_generation() -> int:
    with _lock:
        return _generation


def _validate_status(current: list[dict]) -> None:
    if any(a.get('status') not in (None, '', 'new', 'active', 'login')
           or a.get('disabled') or a.get('enabled') is False for a in current):
        raise BindingChanged('Привязанный аккаунт заблокирован или отключён. '
                             'Проверьте раздел «Аккаунты» перед новым запуском.')


def _validate_binding(serial: str, expected: list[dict], platforms: list[str] | None = None) -> list[dict]:
    current = [a for a in _load() if a.get('serial') == serial]
    identities = [_identity(a) for a in current]
    if (len(identities) != len(expected) or any(e not in identities for e in expected)
            or any(not e.get('id') or e.get('serial') != serial for e in expected)):
        raise BindingChanged('Привязка аккаунтов изменилась после постановки запуска. '
                             'Проверьте раздел «Аккаунты» и запустите сценарий заново.')
    selected = current
    if platforms is not None:
        # Same first accepted ID per platform that bound_account will resolve.
        ids = {next((e['id'] for e in expected if e['platform'] == p), None) for p in platforms}
        selected = [a for a in current if a['id'] in ids]
    _validate_status(selected)
    return current


def validate_binding(serial: str, expected: list[dict], platforms: list[str] | None = None) -> int:
    with _lock:
        _validate_binding(serial, expected, platforms)
        return _generation


def bound_account(serial: str, expected: list[dict], platform: str | None = None) -> dict | None:
    """Resolve the accepted ID under the same lock as validation.

    Credentials remain live (rotation is allowed); this is not app-session proof.
    """
    with _lock:
        current = _validate_binding(serial, expected, [])
        for identity in expected:
            if platform is None or identity['platform'] == platform.lower():
                account = next(dict(a) for a in current if a['id'] == identity['id'])
                _validate_status([account])
                return account
    return None
