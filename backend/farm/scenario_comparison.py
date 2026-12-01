"""Read-only comparison of AI step snapshots; never normalize historical steps."""
from __future__ import annotations

import json
import math
from difflib import SequenceMatcher
from . import versions

SCOPE = 'ai_saved_steps'
MAX_STEPS = 2000


class SnapshotError(ValueError):
    pass


def _invalid_constant(value):
    raise ValueError('non-finite JSON number: ' + value)


def read_snapshots(key):
    path = versions._path(key)
    try:
        if path.stat().st_size > 16 * 1024 * 1024:
            raise SnapshotError('История слишком велика для сравнения (больше 16 МБ).')
        data = json.loads(path.read_text('utf-8'), parse_constant=_invalid_constant)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError, RecursionError) as exc:
        raise SnapshotError('Не удалось прочитать сохранённую историю версий.') from exc
    if not isinstance(data, dict):
        raise SnapshotError('Формат истории версий повреждён.')
    for version, record in data.items():
        if not isinstance(record, dict) or not isinstance(record.get('steps'), list):
            raise SnapshotError('В истории есть повреждённый снимок шагов.')
        if not all(isinstance(step, dict) and isinstance(step.get('kind', ''), str) for step in record['steps']):
            raise SnapshotError('В истории есть повреждённый шаг.')
        try:
            actual_version = versions.version_of(record['steps'])
        except (ValueError, TypeError, RecursionError) as exc:
            raise SnapshotError('Сохранённые шаги имеют неподдерживаемый формат.') from exc
        if actual_version != version:
            raise SnapshotError('Содержимое сохранённой версии не совпадает с её идентификатором.')
    return data


def metadata(version, record):
    stamp = record.get('created_at')
    return {'version': version, 'label': str(record.get('label') or ''),
            'created_at': stamp if isinstance(stamp, (int, float)) and 0 <= stamp <= 253402300799 and math.isfinite(stamp) else None,
            'steps_count': len(record['steps'])}


def _canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)


def _fields(before, after, path=()):
    if isinstance(before, dict) and isinstance(after, dict):
        out = []
        for key in sorted(before.keys() | after.keys()):
            if key in before and key in after:
                out.extend(_fields(before[key], after[key], path + (key,)))
            else:
                out.append({'path': list(path + (key,)), 'before_present': key in before,
                            'after_present': key in after, 'before': before.get(key), 'after': after.get(key)})
        return out
    if _canonical(before) == _canonical(after):
        return []
    return [{'path': list(path), 'before_present': True, 'after_present': True,
             'before': before, 'after': after}]


def compare_steps(before, after):
    if max(len(before), len(after)) > MAX_STEPS:
        raise SnapshotError(f'Сравнение доступно для версий до {MAX_STEPS} шагов. Данные не сокращены.')
    counts = dict(added=0, removed=0, changed=0, unchanged=0)
    changes = []

    def add(kind, i=None, j=None):
        counts[kind] += 1
        old, new = before[i] if i is not None else None, after[j] if j is not None else None
        changes.append({'kind': kind, 'before_index': i, 'after_index': j,
                        'before': old, 'after': new,
                        'fields': _fields(old, new) if kind == 'changed' else []})

    matcher = SequenceMatcher(None, [_canonical(s) for s in before], [_canonical(s) for s in after], autojunk=False)
    for tag, a, b, c, d in matcher.get_opcodes():
        if tag == 'equal':
            counts['unchanged'] += b - a
            continue
        # Within unmatched spans, align action kinds so an insertion next to an
        # edited step does not become a spurious change of the inserted action.
        spans = [(tag, a, b, c, d)]
        if tag == 'replace':
            kinds = SequenceMatcher(None, [s.get('kind', '') for s in before[a:b]],
                                    [s.get('kind', '') for s in after[c:d]], autojunk=False)
            spans = [(t, a + x, a + y, c + u, c + v) for t, x, y, u, v in kinds.get_opcodes()]
        for subtag, x, y, u, v in spans:
            paired = min(y - x, v - u) if subtag in ('replace', 'equal') else 0
            for offset in range(paired):
                add('changed', x + offset, u + offset)
            for i in range(x + paired, y):
                add('removed', i=i)
            for j in range(u + paired, v):
                add('added', j=j)
    return {'counts': counts, 'changes': changes}
