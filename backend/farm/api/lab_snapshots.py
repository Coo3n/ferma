"""Private AVD checkpoints for an operator-confirmed, empty test environment.

No Android shell, generic console command, account capture or automatic retry.
The emulator stores the snapshot itself. The farm stores only its own receipts.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
from typing import Literal

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field

from .. import accounts, adb, config, control, lab_rehearsal as rehearsal
from ..devices import registry
from ..devices.registry import DeviceUnavailable
from ..devices.runner import ACTIVE, TRIAL_DROPPED, runner

router = APIRouter(prefix='/api/devices')
_LIMIT = 8
_SECRET = secrets.token_bytes(32)
_ID = r'[0-9a-f]{32}'
_NAME = r'[A-Za-z0-9_][A-Za-z0-9_.-]{0,127}'
_STALE = 'Эмулятор или список точек изменился. Откройте карточку заново.'
_UNKNOWN = 'Итог команды не подтверждён. Проверьте эмулятор перед повтором.'


class Action(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['save', 'restore']
    avd: str = Field(pattern='^' + _NAME + '$')
    session: str = Field(pattern='^[0-9a-f]{64}$')
    confirm: bool
    point_id: str | None = Field(default=None, pattern='^' + _ID + '$')


class Rehearsal(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    action: Literal['capture', 'replay', 'clear']
    avd: str = Field(pattern='^' + _NAME + '$')
    session: str = Field(pattern='^[0-9a-f]{64}$')
    confirm: bool
    scenario: str = Field(pattern=r'^[a-z][a-z0-9_]{0,47}$')
    frames: list[str] = Field(max_length=8)


def _check(serial, device, token):
    if (registry.get(serial) is not device or not device.online or not device.lab_only
            or device.lab_state_error or device._connection_token != token
            or device.operation_block_reason or device.busy_job is not None):
        raise HTTPException(409, 'Нужен подключённый свободный AVD в режиме лаборатории.')
    with runner._lock:
        if any(job.serial == serial and job.status in ACTIVE for job in runner.jobs.values()) or any(
                trial._launch_pending and trial.state != TRIAL_DROPPED and
                (trial.serial == serial or serial in trial.rest)
                for trial in runner.trials.values()):
            raise HTTPException(409, 'Сначала завершите задания и отложенные запуски эмулятора.')
    _no_accounts(serial)


def _no_accounts(serial):
    # The normal account loader recovers a malformed file as an empty list.
    # For checkpoints, an unreadable store must not count as evidence of emptiness.
    with accounts._lock:
        path = Path(accounts.ACCOUNTS_FILE)
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except FileNotFoundError:
            if path.is_symlink() or any(path.parent.glob(path.name + '.broken-*')):
                raise ValueError() from None
            data = []
        if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
            raise ValueError()
        if (any(row.get('serial') == serial for row in data)
                or accounts.snapshot_bindings([serial]).get(serial) != []):
            raise HTTPException(409, 'К эмулятору привязаны аккаунты. Используйте пустой тестовый AVD.')


def _console(serial, *args, writing=False):
    reply = adb.raw(['emu', 'avd', *args], serial=serial, timeout=60 if writing else 6)
    if not isinstance(reply, str) or len(reply) > 65536:
        raise HTTPException(503, 'Некорректный ответ эмулятора.')
    lines = [line.strip() for line in reply.splitlines() if line.strip()]
    if not lines or lines[-1] != 'OK' or any(re.match(r'^(KO|error|failed)\b', l, re.I) for l in lines):
        raise HTTPException(503, 'Эмулятор не подтвердил операцию.')
    return lines[:-1]


def _name(serial):
    lines = _console(serial, 'name')
    if len(lines) != 1 or not re.fullmatch(_NAME, lines[0]):
        raise HTTPException(409, 'Не удалось определить имя AVD.')
    return lines[0]


def _exists(serial, point):
    # Only a complete snapshot tag in the emulator catalogue can be a match.
    tag = 'farm_' + point
    return any(tag in line.split() for line in _console(serial, 'snapshot', 'list'))


def _read(path):
    if path.is_symlink():
        raise ValueError()
    if not path.exists():
        return []
    if path.stat().st_size > 8192:
        raise ValueError()
    rows = json.loads(path.read_text(encoding='utf-8'))
    if (not isinstance(rows, list) or len(rows) > _LIMIT
            or any(not isinstance(row, dict) or set(row) != {'id','created_at','kind','ready'}
                   or not isinstance(row['id'], str) or not re.fullmatch(_ID, row['id'])
                   or type(row['created_at']) is not int or row['created_at'] <= 0
                   or row['kind'] not in ('manual','return') or type(row['ready']) is not bool
                   for row in rows) or len({r['id'] for r in rows}) != len(rows)):
        raise ValueError()
    return rows


def _write(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False)
    try:
        with tmp:
            json.dump(rows, tmp)
            tmp.flush()
            os.fsync(tmp.fileno())
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def _view(serial, name, token, rows):
    scope = json.dumps([serial, name, token, rows], sort_keys=True).encode()
    points = [{k: row[k] for k in ('id', 'created_at', 'kind')} for row in reversed(rows) if row['ready']]
    remaining = _LIMIT - len(rows)
    reason = '' if len(points) == len(rows) else 'Есть неподтверждённое сохранение. Проверьте AVD.'
    if not remaining:
        reason = 'Лимит контрольных точек исчерпан. Данные не перезаписываются.'
    return dict(available=True, session=hmac.new(_SECRET, scope, 'sha256').hexdigest(),
                avd=name, points=points, remaining=remaining, reason=reason,
                can_save=remaining > 1, can_restore=remaining > 0 and bool(points))


def _operate(serial, body=None):
    if not re.fullmatch(r'emulator-[0-9]{4}', serial):
        raise HTTPException(409, 'Контрольные точки доступны только для Android Emulator.')
    port = int(serial[9:])
    if not 5554 <= port <= 5682 or port % 2:
        raise HTTPException(409, 'Нужен стандартный чётный порт Android Emulator.')
    if isinstance(body, Rehearsal):
        return _practice(serial, body)
    if body and (not body.confirm or (body.action == 'restore') != bool(body.point_id)):
        raise HTTPException(409, 'Подтвердите операцию и выбранную контрольную точку.')
    device = registry.get(serial)
    if device is None or device.serial != serial or device.busy_action:
        raise HTTPException(409, 'Эмулятор занят или не подключён.')
    token = device._connection_token
    changed = False
    try:
        with registry.idle_action(serial):
            _check(serial, device, token)
            name = _name(serial)
            _check(serial, device, token)
            key = hashlib.sha256((serial + '/' + name).encode()).hexdigest()
            path = config.DATA_DIR / 'lab-snapshots' / (key + '.json')
            rows = _read(path)
            view = _view(serial, name, token, rows)
            if body is None:
                return view
            if body.avd != name or not hmac.compare_digest(body.session, view['session']):
                raise HTTPException(409, _STALE)
            restoring = body.action == 'restore'
            if not view['can_' + body.action]:
                raise HTTPException(409, 'Нет свободного места для точки возврата или доступных точек.')
            if restoring and (body.point_id not in {p['id'] for p in view['points']}
                              or not _exists(serial, body.point_id)):
                raise HTTPException(409, 'Выбранная точка отсутствует в журнале или на AVD.')

            def apply(verb, point):
                nonlocal changed
                _check(serial, device, token)
                if _name(serial) != name:
                    raise HTTPException(409, _STALE)
                _check(serial, device, token)
                # Account edits cannot race a state-changing console invocation.
                # Never acquire registry/runner locks inside the accounts lock.
                with accounts._lock:
                    _no_accounts(serial)
                    if device._connection_token != token or not device.online:
                        raise HTTPException(409, _STALE)
                    if verb == 'save':
                        _write(path, rows)
                    changed = True
                    if _console(serial, 'snapshot', verb, 'farm_' + point, writing=True):
                        raise HTTPException(503, _UNKNOWN)
                _check(serial, device, token)
                if _name(serial) != name:
                    raise HTTPException(409, _STALE)

            # Reserve quota before dispatch. A timeout may leave a real snapshot.
            record = dict(id=secrets.token_hex(16), created_at=int(time.time()),
                          kind='return' if restoring else 'manual', ready=False)
            rows.append(record)
            apply('save', record['id'])
            if not _exists(serial, record['id']) or _name(serial) != name:
                raise HTTPException(503, _UNKNOWN)
            _check(serial, device, token)
            record['ready'] = True
            _write(path, rows)
            if restoring:
                apply('load', body.point_id)
            _check(serial, device, token)
            return dict(_view(serial, name, token, rows), saved_id=record['id'])
    except DeviceUnavailable as e:
        raise HTTPException(409, str(e)) from None
    except HTTPException:
        if changed:
            raise HTTPException(503, _UNKNOWN) from None
        raise
    except (OSError, ValueError, RecursionError, adb.AdbError):
        raise HTTPException(503, _UNKNOWN if changed else 'Не удалось проверить AVD или журнал точек.') from None


def _practice(serial, body):
    if not body.confirm or any(not re.fullmatch(_ID, f) for f in body.frames):
        raise HTTPException(409, 'Подтвердите проверку на пустом тестовом AVD.')
    owner = hmac.new(_SECRET, json.dumps([serial, body.avd, body.session]).encode(), 'sha256').hexdigest()
    if body.action == 'clear':
        rehearsal.clear(owner, body.frames)
        return {'frames': []}
    steps, revision = rehearsal.recipe(body.scenario)
    keys = list(body.frames)
    frames = rehearsal.copies(owner, keys)
    if body.action == 'capture':
        if len(keys) >= 8:
            raise HTTPException(409, 'Для новой серии очистите предыдущие восемь экранов.')
        device = registry.get(serial)
        if device is None or device.serial != serial or device.busy_action:
            raise HTTPException(409, 'Эмулятор занят или не подключён.')
        token = device._connection_token
        try:
            with registry.idle_action(serial):
                _check(serial, device, token)
                name = _name(serial)
                key = hashlib.sha256((serial + '/' + name).encode()).hexdigest()
                rows = _read(config.DATA_DIR / 'lab-snapshots' / (key + '.json'))
                session = _view(serial, name, token, rows)['session']
                if body.avd != name or not hmac.compare_digest(session, body.session):
                    raise HTTPException(409, _STALE)
                _check(serial, device, token)
                with accounts._lock:
                    _no_accounts(serial)
                    if device._connection_token != token or not device.online:
                        raise HTTPException(409, _STALE)
                    xml = control.dump_hierarchy(serial)
                _check(serial, device, token)
                if _name(serial) != name:
                    raise HTTPException(409, _STALE)
                frames.append(rehearsal.capture(xml, device.width, device.height))
                _check(serial, device, token)
                keys.append(rehearsal.remember(owner, frames[-1]))
        except HTTPException:
            raise
        except (OSError, ValueError, RecursionError, RuntimeError, DeviceUnavailable, adb.AdbError):
            raise HTTPException(409, 'Не удалось снять копию экрана. Проверьте подключение AVD.') from None
    if not frames:
        raise HTTPException(409, 'Сначала добавьте экран.')
    return dict(rehearsal.check(steps, frames), revision=revision, frames=keys)


@router.get('/{serial}/lab-snapshots')
def inspect(serial: str, response: Response):
    response.headers['Cache-Control'] = 'no-store'
    try:
        return _operate(serial)
    except HTTPException as error:
        return dict(available=False, reason=error.detail, avd='', session='', points=[],
                    remaining=0, can_save=False, can_restore=False)


@router.post('/{serial}/lab-snapshots')
def change(serial: str, body: Action | Rehearsal):
    return _operate(serial, body)
