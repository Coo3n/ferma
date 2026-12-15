"""One API for remembered situations and held demonstration sessions."""
from __future__ import annotations

import logging
import json
from pathlib import Path
from fastapi import APIRouter, Body, HTTPException
from .. import situations, config
from ..situation_teaching import get_service, TeachingConflict

router = APIRouter(prefix='/api/situations')
log = logging.getLogger('farm.situations')


def _call(fn, *args, **kwargs):
    try:
        return fn(*args, **kwargs)
    except (TeachingConflict, situations.SituationConflict) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None
    except OSError:
        log.exception('Could not persist situation operation')
        raise HTTPException(503, 'Не удалось сохранить решение. Откройте сеанс заново и проверьте его состояние.') from None


def _events():
    found = []
    root = Path(config.ARTIFACTS_DIR)
    paths = sorted(root.glob('*/situations.jsonl'), key=lambda p: p.stat().st_mtime, reverse=True)[:60]
    for path in paths:
        try:
            for line in path.read_text('utf-8').splitlines()[-100:]:
                try:
                    event = json.loads(line)
                    if isinstance(event, dict):
                        found.append(event)
                except ValueError:
                    continue
        except OSError:
            continue
    return sorted(found, key=lambda e: float(e.get('at') or 0), reverse=True)


@router.get('')
def rules(scenario: str = '', package: str = ''):
    result = _call(situations.list_rules, scenario=scenario, package=package)
    events = _events()
    labels = {'verified': 'Сработало автоматически', 'result_failed': 'Результат не подтвердился',
              'started': 'Обход начат, результат пока не подтверждён'}
    for rule in result['rules']:
        last = next((e for e in events if e.get('rule_id') == rule['id']
                     and e.get('revision') == rule['revision']), None)
        if last:
            rule.update(last_outcome=labels.get(last.get('outcome'), 'Нужна проверка'), last_at=last.get('at'))
    return result


@router.get('/rules/{identity}/history')
def history(identity: str, revision: str = ''):
    return {'events': [e for e in _events() if e.get('rule_id') == identity
                       and (not revision or e.get('revision') == revision)][:50]}


@router.get('/rules/{identity}/compare')
def compare(identity: str, serial: str, revision: str, scenario: str = '', package: str = ''):
    from ..devices import registry
    from ..situation_runtime import compare_window
    device = registry.get(serial)
    if not device or not device.online:
        raise HTTPException(409, 'Телефон недоступен. Подключите его или выберите другой.')
    ruleset = _call(situations.list_rules, scenario=scenario, package=package)
    rule = next((r for r in ruleset['rules'] if r['id'] == identity and r['revision'] == revision), None)
    if not rule:
        raise HTTPException(409, 'Решение изменилось или удалено. Откройте список заново.')
    try:
        return compare_window(rule, serial)
    except ValueError as error:
        raise HTTPException(409, str(error)) from None
    except Exception:
        raise HTTPException(503, 'Не удалось прочитать экран. Проверьте подключение и повторите.') from None


@router.put('/rules/{identity}')
def update(identity: str, payload: dict = Body(...)):
    rule = dict(payload.get('rule') or {})
    if rule.get('id') not in (None, '', identity):
        raise HTTPException(400, 'Идентификатор решения не совпадает с запросом.')
    rule['id'] = identity
    return _call(situations.save_rule, rule, scenario=payload.get('scenario') or rule.get('scenario', ''),
                 expected_revision=payload.get('expected_revision', ''), command_id=payload.get('command_id', ''))


@router.delete('/rules/{identity}')
def delete(identity: str, scope: str, scenario: str = '', package: str = '', expected_revision: str = ''):
    return _call(situations.delete_rule, identity, scope, scenario=scenario, package=package,
                 expected_revision=expected_revision)


@router.post('/teaching')
def begin(payload: dict = Body(...)):
    return _call(get_service().begin, payload)


@router.get('/teaching/active')
def active(job_id: str, held_at: float):
    return {'session': _call(get_service().active, job_id, held_at)}


@router.get('/teaching/{identity}')
def session(identity: str):
    return _call(get_service().get, identity)


@router.post('/teaching/{identity}/actions')
def action(identity: str, payload: dict = Body(...)):
    return _call(get_service().action, identity, payload)


@router.post('/teaching/{identity}/finish')
def finish(identity: str, payload: dict = Body(...)):
    return _call(get_service().finish, identity, payload)


@router.post('/teaching/{identity}/continue')
def continue_(identity: str, payload: dict = Body(...)):
    return _call(get_service().continue_, identity, payload)


@router.post('/teaching/{identity}/cancel')
def cancel(identity: str, payload: dict = Body(...)):
    return _call(get_service().cancel, identity, payload)
