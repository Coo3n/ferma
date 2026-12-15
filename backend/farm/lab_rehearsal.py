"""Read-only rehearsal against short-lived UI copies. No interpreter or gestures."""
from __future__ import annotations

from dataclasses import dataclass
import hashlib
from pathlib import Path
import secrets
import threading
import time

from fastapi import HTTPException

from . import config, failure_replay as replay
from .ui import scope

TTL = 900
_LOCK = threading.Lock()
_FRAMES = {}


@dataclass
class Frame:
    session: str
    expires: float
    nodes: list
    timer: threading.Timer


def _discard(key):
    with _LOCK:
        frame = _FRAMES.pop(key, None)
        if frame:
            frame.timer.cancel()


def capture(xml, width, height):
    if (not isinstance(xml, str) or len(xml.encode('utf8')) > 524288
            or any(type(n) is not int or not 0 < n <= 16384 for n in (width, height))):
        raise HTTPException(409, 'Проверьте размер экрана и дерева элементов.')
    try:
        nodes, raw = replay._parse(xml, width, height)
    except replay.Unavailable:
        raise HTTPException(409, 'Не удалось прочитать структуру этого экрана.') from None
    if any((el.get('password') or '').lower() in ('true', '1') for el, _, _ in raw):
        raise HTTPException(409, 'На экране есть поле пароля. Откройте другой экран.')
    if not nodes or len(nodes) > 1600:
        raise HTTPException(409, 'Нужен экран с 1–1600 элементами.')
    for node, (_, hidden, known) in zip(nodes, raw):
        if hidden or not known:
            node.bounds = (0, 0, 0, 0)
    # Retain structure, never the entered contents of text fields.
    for node in nodes:
        if node.cls.endswith('EditText'):
            node.text = node.description = ''
    return nodes


def remember(session, nodes):
    with _LOCK:
        if len(_FRAMES) >= 24:
            raise HTTPException(409, 'Память репетиций заполнена. Очистите серию или подождите 15 минут.')
        key = secrets.token_hex(16)
        timer = threading.Timer(TTL, _discard, args=(key,))
        timer.daemon = True
        _FRAMES[key] = Frame(session, time.monotonic() + TTL, nodes, timer)
        timer.start()
        return key


def copies(session, keys):
    with _LOCK:
        frames = [_FRAMES.get(key) for key in keys]
        if (len(set(keys)) != len(keys)
                or any(not f or f.session != session or f.expires <= time.monotonic() for f in frames)):
            raise HTTPException(409, 'Копии устарели. Очистите серию и добавьте экраны заново.')
        return [f.nodes for f in frames]


def clear(session, keys):
    for key in keys:
        with _LOCK:
            frame = _FRAMES.get(key)
        if frame and frame.session == session:
            _discard(key)


def recipe(key):
    # The caller validates a recorder key. Never import or execute the script.
    root = Path(config.SCENARIOS_DIR).resolve()
    assets, script = root / (key + '_assets'), root / (key + '.py')
    try:
        if assets.is_symlink() or assets.resolve().parent != root:
            raise ValueError()
        data = replay._json(assets, 'recipe.json')
        code = replay._read(root, script.name, 2 * 1024 * 1024)
        sha = hashlib.sha256(code.encode()).hexdigest()
        steps = data.get('steps')
        if (sha != data.get('code_sha256') or not isinstance(steps, list)
                or not 1 <= len(steps) <= 120):
            raise ValueError()
        return steps, sha[:10]
    except (ValueError, OSError, RuntimeError):
        raise HTTPException(409, 'Выберите сохранённый сценарий конструктора с 1–120 шагами и совпадающей версией кода.') from None


def _match(nodes, targets, kind, strict=False):
    for index, target in enumerate(targets):
        found = scope.find(nodes, target)
        if not found:
            continue
        if kind == 'wait_gone':
            return 'present'
        if len(found) > 1:
            return 'ambiguous'
        if found[0].area <= 0 or (kind == 'click' and not found[0].enabled):
            return 'blocked'
        if strict and kind == 'click' and not found[0].clickable:
            return 'blocked'
        return 'fallback' if index else 'found'
    return 'absent' if kind == 'wait_gone' else 'missing'


def check(steps, frames):
    """Align in order, never reuse a pre-tap screen as proof of the next UI."""
    rows, cursor, coverage = [], 0, 0
    for i, step in enumerate(steps, 1):
        try:
            targets = replay._targets(step)
        except (replay.Unavailable, TypeError, RecursionError):
            rows.append(dict(step=i, kind='other', result='unsupported', screen=None))
            continue
        kind = step['kind']
        result, screen = 'need_screen', None
        for j in range(cursor, len(frames)):
            status = _match(frames[j], targets, kind)
            if status in ('found', 'fallback', 'absent'):
                result, screen = status, j + 1
                cursor = j + int(kind == 'click')
                coverage += 1
                break
            if screen is None or status in ('blocked', 'ambiguous'):
                result, screen = status, j + 1
        rows.append(dict(step=i, kind=kind, result=result, screen=screen))
    return dict(rows=rows, matched=coverage, simulation=simulate(steps, frames))


def simulate(steps, frames):
    """Advance exactly one copied screen per tap. No skipping or device calls."""
    cursor = 0
    trace = []
    for i, step in enumerate(steps, 1):
        try:
            targets = replay._targets(step)
            kind = step['kind']
            if step.get('param') or step.get('expected_screen') or step.get('arms'):
                raise replay.Unavailable()
            if cursor >= len(frames):
                result = 'need_screen'
            else:
                result = _match(frames[cursor], targets, kind, strict=True)
        except (replay.Unavailable, TypeError, RecursionError):
            result, kind = 'unsupported', 'other'
        trace.append(dict(step=i, kind=kind, result=result,
                          screen=cursor + 1 if cursor < len(frames) else None))
        if result not in ('found', 'fallback', 'absent'):
            return dict(completed=i-1, stopped=i, reason=result, trace=trace)
        if kind == 'click':
            cursor += 1
    return dict(completed=len(trace), stopped=None, reason=None, trace=trace)
