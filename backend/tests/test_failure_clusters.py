"""Failure families require frozen evidence; reads never repair or retry."""
import copy
import json
from types import SimpleNamespace

import pytest

from farm import failure_clusters as C


def job(tmp_path, n, **changes):
    recipe = {'code_sha256': 'code', 'steps': [{'kind': 'click', 'selector': {
        'call': 'click', 'args': 'resourceId="app:id/continue"', 'fallbacks': []}}]}
    sc = SimpleNamespace(execution_revision='revision', execution_bundle_revision='bundle',
                         execution_recipe=recipe, sha256='code')
    j = SimpleNamespace(id=f'{n:012x}', status='failed', scenario_key='demo', scenario_name='Demo',
                        serial=f'device{n}', device_name=f'Phone {n}', _scenario=sc,
                        error='StepFailed: цель не найдена ни одним слоем', artifacts=[], finished_at=n)
    for key, value in changes.items():
        setattr(j, key, value)
    directory = tmp_path / j.id
    directory.mkdir()
    report = {'job': j.id, 'status': 'failed', 'error': j.error,
              'execution_revision': sc.execution_revision, 'execution_bundle_revision': sc.execution_bundle_revision,
              'steps': [{'i': 0, 'status': 'failed', 'label': 'Continue'}]}
    (directory / 'report.json').write_text(json.dumps(report))
    return j


def test_same_evidence_groups_and_does_not_mutate(tmp_path):
    jobs = [job(tmp_path, i) for i in (1, 2)]
    before = copy.deepcopy([vars(j) for j in jobs])
    result = C.summarize(jobs, tmp_path)
    group = result['groups'][0]
    assert group['count'] == 2 and group['remaining_count'] == 1
    assert len(group['devices']) == 2 and group['representative']['job_id'] == jobs[1].id
    assert group['job_ids'] == [jobs[1].id, jobs[0].id]
    assert result['ungrouped_count'] == 0
    assert [vars(j) for j in jobs] == before


@pytest.mark.parametrize('different', ['bundle', 'revision', 'step', 'kind', 'scenario'])
def test_same_text_is_not_enough_to_merge(tmp_path, different):
    a, b = job(tmp_path, 1), job(tmp_path, 2)
    report_path = tmp_path / b.id / 'report.json'
    report = json.loads(report_path.read_text())
    if different in ('bundle', 'revision'):
        key = 'execution_bundle_revision' if different == 'bundle' else 'execution_revision'
        setattr(b._scenario, key, 'changed')
        report[key] = 'changed'
    elif different == 'step':
        b._scenario.execution_recipe['steps'][0]['selector']['args'] = 'text="Other"'
    elif different == 'kind':
        b.error = 'TimeoutError: цель не найдена ни одним слоем'
        report['error'] = b.error
    else:
        b.scenario_key = 'other'
    report_path.write_text(json.dumps(report))
    assert len(C.summarize([a, b], tmp_path)['groups']) == 2


@pytest.mark.parametrize('missing', ['report', 'recipe', 'mismatch', 'step', 'unknown_kind', 'call', 'symlink'])
def test_missing_evidence_stays_separate(tmp_path, missing):
    jobs = [job(tmp_path, i) for i in (1, 2)]
    for j in jobs:
        path = tmp_path / j.id / 'report.json'
        report = json.loads(path.read_text())
        if missing == 'report':
            path.unlink()
        elif missing == 'recipe':
            j._scenario.execution_recipe = None
        elif missing == 'mismatch':
            report['execution_bundle_revision'] = 'stale'
            path.write_text(json.dumps(report))
        elif missing == 'step':
            report['steps'][0]['i'] = -1
            path.write_text(json.dumps(report))
        elif missing == 'unknown_kind':
            j.error = 'Something broke'
            report['error'] = j.error
            path.write_text(json.dumps(report))
        elif missing == 'call':
            j._scenario.execution_recipe['steps'] = [{'kind': 'call', 'args': {'scenario': 'child'}}]
        else:
            path.unlink()
            path.symlink_to(tmp_path / 'outside')
    result = C.summarize(jobs, tmp_path)
    assert len(result['groups']) == 2 and result['ungrouped_count'] == 2
    assert all(g['evidence_note'] for g in result['groups'])


def test_bound_and_nonfailed_exclusion(tmp_path):
    jobs = [job(tmp_path, i) for i in (1, 2, 3)]
    jobs[0].status = 'passed'
    result = C.summarize(jobs, tmp_path, limit=2)
    assert result['scanned'] == 2 and result['failed_count'] == 1 and result['truncated']


def test_api_readonly_and_bounded(monkeypatch, tmp_path):
    from fastapi import FastAPI
    import asyncio
    from farm.api import failure_clusters as api
    jobs = [job(tmp_path, i) for i in (1, 2)]
    monkeypatch.setattr(api.config, 'ARTIFACTS_DIR', tmp_path)
    monkeypatch.setattr(api.runner, 'list_jobs', lambda limit: [{'id': j.id} for j in jobs])
    monkeypatch.setattr(api.runner, 'get', lambda jid: next(j for j in jobs if j.id == jid))
    app = FastAPI()
    app.include_router(api.router)
    async def request(method='GET', query=b''):
        messages = []
        async def receive():
            return {'type': 'http.request', 'body': b''}
        async def send(message):
            messages.append(message)
        await app({'type': 'http', 'asgi': {'version': '3.0'}, 'http_version': '1.1',
                   'method': method, 'path': '/api/failure-clusters', 'scheme': 'http',
                   'query_string': query, 'headers': [], 'client': ('127.0.0.1', 1),
                   'server': ('localhost', 80)}, receive, send)
        status = next(m['status'] for m in messages if m['type'] == 'http.response.start')
        body = b''.join(m.get('body', b'') for m in messages)
        return status, body
    status, body = asyncio.run(request())
    assert status == 200 and json.loads(body)['groups'][0]['count'] == 2
    assert asyncio.run(request(query=b'limit=501'))[0] == 422
    assert asyncio.run(request(method='POST'))[0] == 405
