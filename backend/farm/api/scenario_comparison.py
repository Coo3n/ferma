"""Compare existing snapshots, without model calls, writes or execution."""
import re
from fastapi import APIRouter, HTTPException
from .. import scenario_comparison as comparison

router = APIRouter(prefix='/api/scenario-comparison', tags=['scenarios'])


def _read(key):
    try:
        return comparison.read_snapshots(key)
    except comparison.SnapshotError as exc:
        raise HTTPException(422, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get('/{key}')
def catalog(key: str):
    data = _read(key)
    rows = [comparison.metadata(v, r) for v, r in data.items()]
    rows.sort(key=lambda r: r['created_at'] or 0, reverse=True)
    return {'scope': comparison.SCOPE, 'versions': rows}


@router.get('/{key}/compare')
def compare(key: str, before: str, after: str):
    if not all(re.fullmatch(r'[a-f0-9]{12}', value) for value in (before, after)):
        raise HTTPException(400, 'Некорректный идентификатор версии.')
    data = _read(key)
    if before not in data or after not in data:
        raise HTTPException(404, 'Одна из выбранных версий больше недоступна. Обновите историю.')
    try:
        result = comparison.compare_steps(data[before]['steps'], data[after]['steps'])
    except comparison.SnapshotError as exc:
        raise HTTPException(422, str(exc)) from exc
    return {'scope': comparison.SCOPE, 'before': comparison.metadata(before, data[before]),
            'after': comparison.metadata(after, data[after]), **result}
