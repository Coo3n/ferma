"""Learn a locally checked selector only after an observed tap change.

This is evidence of screen change, NOT of the requested business outcome.
Reuse requires the same frozen execution bundle, app and pre-action tree.
No raw model coordinates are shared between devices.
"""
from __future__ import annotations

import hashlib
import json
import os
import uuid
import logging
import threading
import time
from pathlib import Path
from dataclasses import dataclass, field

from .. import config
from ..ui import scope, selectors, tree
from . import safety

log = logging.getLogger("farm.vlm")
_lock = threading.RLock()
MAX_ENTRIES = 512
RETENTION_SECONDS = 30 * 86400
MAX_FLIGHTS = 64
LEASE_SECONDS = 120
WAIT_SECONDS = 15
_flights = {}


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     default=str).encode()).hexdigest()


def _revision(ctx):
    return getattr(getattr(ctx, '_execution_scenarios', None), 'bundle_revision', '')


def key(ctx, sel, text, img, at) -> str:
    revision = _revision(ctx)
    if not revision:
        return ''  # Live/unversioned code cannot safely share learned repair.
    return _digest([revision, getattr(ctx, 'scenario_key', ''),
                    getattr(ctx, '_stack', []), getattr(ctx, 'step_label', ''),
                    sel or [], list(text or []),
                    str(img or ''), list(at) if at else []])


def _nodes(ctx):
    return tree.parse(ctx.dump_hierarchy(), *ctx.size)


def _node_signature(node):
    return [node.resource_id, node.text, node.description, node.cls, node.package,
            node.clickable, node.enabled, node.checkable, node.password,
            [round(v, 4) for v in node.bounds], node.parent]


def _context(ctx, nodes):
    revision = _revision(ctx)
    if not revision or not nodes or safety.secret_screen(nodes):
        return None
    package = ctx.current_app()
    if not package or package not in {n.package for n in nodes}:
        return None
    # No serial, job id, screen pixels or raw hierarchy is persisted.
    return {'revision': revision, 'package': package,
            'screen': _digest([_node_signature(n) for n in nodes])}


def _node(nodes, sel):
    if not isinstance(sel, dict) or not sel or 'instance' in sel:
        return None
    found = scope.find(nodes, sel)
    if len(found) != 1:
        return None
    node = found[0]
    target, _ = selectors.resolve_target(nodes, node)
    if (not node.enabled or not target.enabled or not target.clickable
            or safety.irreversible(node.text, node.description, target.text, target.description)):
        return None
    return node


def _tap_area(nodes, node):
    """A label delegates its click to the parent; overlays can belong to ancestors."""
    target, _ = selectors.resolve_target(nodes, node)
    over = [n for n in nodes if n.clickable and scope.inside(nodes, n, target)]
    ancestor = target
    while ancestor.parent is not None:
        over.extend(tree.coverers(nodes, ancestor))
        ancestor = nodes[ancestor.parent]
    return target, over


def _point_valid(nodes, node, point):
    target, over = _tap_area(nodes, node)
    return (tree._contains(target.bounds, *point)
            and not any(tree._contains(n.bounds, *point) for n in over))


@dataclass
class Flight:
    identity: str
    created: float
    done: threading.Event = field(default_factory=threading.Event)


@dataclass(frozen=True)
class Candidate:
    key: str
    context: dict
    selector: dict
    node_signature: str
    point: tuple
    flight: Flight | None = None


def claim(ctx, k, nodes):
    """(flight, leader); no context means ordinary, unlearned VLM lookup."""
    from ..context import Cancelled
    try:
        context = _context(ctx, nodes) if k else None
    except Cancelled:
        raise
    except Exception:
        context = None
    if context is None:
        return None, True
    identity = _digest([k, context])
    with _lock:
        now = time.monotonic()
        for old in list(_flights.values()):
            if now - old.created >= LEASE_SECONDS:
                _flights.pop(old.identity, None)
                old.done.set()
        if identity in _flights:
            return _flights[identity], False
        if len(_flights) >= MAX_FLIGHTS:
            return None, False  # Bound state and provider pressure.
        flight = Flight(identity, now)
        _flights[identity] = flight
        return flight, True


def release(flight):
    if flight is None:
        return
    with _lock:
        if _flights.get(flight.identity) is flight:
            _flights.pop(flight.identity, None)
        flight.done.set()


def wait(ctx, flight, k):
    if flight is None:
        return None
    deadline = time.monotonic() + WAIT_SECONDS
    while True:
        ctx.check_cancel()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return None  # Never turn a timed-out follower into another leader.
        if flight.done.wait(min(0.1, remaining)):
            hit = replay(ctx, k)
            return hit if hit and _digest([k, hit.repair.context]) == flight.identity else None


def candidate(ctx, k, nodes, x, y, flight):
    if not k or flight is None:
        return None
    context = _context(ctx, nodes)
    sel = selector_for_point(nodes, x, y)
    node = _node(nodes, sel) if sel else None
    if context is None or node is None:
        return None
    if not _point_valid(nodes, node, (x, y)):
        return None
    if _digest([k, context]) != flight.identity:
        return None
    return Candidate(k, context, sel, _digest(_node_signature(node)), (x, y), flight)


def valid(ctx, candidate):
    """Fresh deterministic pre-tap check, also for a replayed selector."""
    from ..context import Cancelled
    try:
        nodes = _nodes(ctx)
        if _context(ctx, nodes) != candidate.context:
            return False
        node = _node(nodes, candidate.selector)
        return (node is not None and _digest(_node_signature(node)) == candidate.node_signature
                and _point_valid(nodes, node, candidate.point))
    except Cancelled:
        raise
    except Exception:  # unavailable observation is not a valid repair
        return False


def _read() -> dict:
    try:
        data = json.loads(Path(config.VLM_LEARNED_FILE).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def replay(ctx, k, nodes=None):
    """Return a uniquely resolved local Hit; legacy/unverified entries are ignored."""
    if not k:
        return None
    from ..context import Cancelled
    try:
        with _lock:
            entries = [e for e in _read().values() if isinstance(e, dict)
                       and e.get('key') == k and e.get('evidence') == 'tap_changed'
                       and e.get('schema') == 2 and time.time() - e.get('at', 0) < RETENTION_SECONDS]
        if not entries:
            return None
        nodes = _nodes(ctx) if nodes is None else nodes
        context = _context(ctx, nodes)
        for entry in entries:
            if context is None or entry.get('context') != context:
                continue
            sel = entry.get('selector')
            node = _node(nodes, sel)
            if node is None or _digest(_node_signature(node)) != entry.get('node'):
                continue
            target, over = _tap_area(nodes, node)
            point = tree.tap_point(target, over)
            if point is None:
                continue
            from ..resolve import Hit
            repair = Candidate(k, context, sel, entry['node'], point)
            return Hit(*point, 'selector', str(sel), checkable=target.checkable, repair=repair)
    except Cancelled:
        raise
    except Exception as e:
        log.debug('learned selector unavailable: %s', e)
    return None


def lookup(k: str, ctx=None) -> list:
    hit = replay(ctx, k) if ctx is not None else None
    return [hit.repair.selector] if hit else []


def finish(candidate, changed):
    """Called in the tap's finally block; unknown/failed actions never teach."""
    if candidate is None or candidate.flight is None:
        return
    try:
        if changed is True:
            _remember(candidate)
    except Exception as e:
        log.warning('не удалось сохранить проверенный селектор: %s', e)
    finally:
        release(candidate.flight)


def _remember(candidate):
    with _lock:
        flight = candidate.flight
        if (_flights.get(flight.identity) is not flight
                or time.monotonic() - flight.created >= LEASE_SECONDS):
            return  # Expired/abandoned leader cannot publish into a newer flight.
        now = time.time()
        data = {k: e for k, e in _read().items() if isinstance(e, dict)
                and e.get('schema') == 2 and now - e.get('at', 0) < RETENTION_SECONDS}
        data[flight.identity] = {'schema': 2, 'key': candidate.key, 'at': now,
                                'context': candidate.context, 'selector': candidate.selector,
                                'node': candidate.node_signature, 'evidence': 'tap_changed'}
        data = dict(sorted(data.items(), key=lambda item: item[1]['at'])[-MAX_ENTRIES:])
        path = Path(config.VLM_LEARNED_FILE)
        path.parent.mkdir(parents=True, exist_ok=True)
        # Поддерживается один процесс фермы: межпроцессного замка нет. Имя
        # tmp уникальное, чтобы два потока не писали в один файл.
        tmp = path.with_name(f"{path.name}.{os.getpid()}.{uuid.uuid4().hex}.tmp")
        try:
            tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), "utf-8")
            os.replace(tmp, path)
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def selector_for_point(nodes, x: float, y: float) -> dict | None:
    """Устойчивый селектор кликабельного узла под точкой или None."""
    node = tree.node_at(nodes, x, y)
    if node is None:
        return None
    target, _ = selectors.resolve_target(nodes, node)
    sel_node = target
    if not selectors._labeled(target):
        sel_node = selectors.resolve_down(nodes, target) or target
    for c in selectors.build_selectors(nodes, sel_node):
        if (c["call"] != "click" or c["matches"] != 1 or c.get("dynamic")
                or c.get("fragile") or c.get("oversized")):
            continue
        try:
            d = scope.parse_args(c["args"])
        except scope.ScopeError:
            continue
        if d and all(k in selectors_keys() for k in d):
            return d
    return None


def selectors_keys():
    from ..context import SEL_KEY_TYPES
    return SEL_KEY_TYPES
