"""A series may count only a retained, exact, unassisted terminal failure."""
import copy
import json
from types import SimpleNamespace

import pytest


def retained(tmp_path, number=1):
    step = {'kind': 'click', 'selector': {'call': 'click',
            'args': 'text="PRIVATE_SELECTOR"', 'fallbacks': []}}
    scenario = SimpleNamespace(execution_revision='a' * 64, execution_bundle_revision='b' * 64,
        sha256='c' * 64, execution_recipe={'code_sha256': 'c' * 64, 'steps': [step, copy.deepcopy(step)]})
    job = SimpleNamespace(id=f'{number:012x}', status='failed', scenario_key='demo',
        serial='phone', finished_at=100 + number, _scenario=scenario,
        error='StepFailed: цель не найдена ни одним слоем PRIVATE_ERROR',
        operator_actions=[], review_flags=[])
    report = {'job': job.id, 'status': job.status, 'serial': job.serial,
        'finished_at': job.finished_at, 'error': job.error,
        'execution_revision': scenario.execution_revision,
        'execution_bundle_revision': scenario.execution_bundle_revision,
        'operator_actions': [], 'review_flags': [],
        'steps': [{'i': 0, 'status': 'failed', 'label': 'PRIVATE_LABEL', 'degraded': False}]}
    directory = tmp_path / job.id
    directory.mkdir()
    path = directory / 'report.json'
    path.write_text(json.dumps(report))
    return job, report, path


def test_same_confirmed_family_is_private_and_read_only(tmp_path, monkeypatch):
    from farm.package_failure_signature import confirmed_failure
    from farm import adb, scenarios
    monkeypatch.setattr(adb, 'shell', lambda *a, **k: pytest.fail('classifier touched a device'))
    monkeypatch.setattr(scenarios, 'get', lambda *a, **k: pytest.fail('classifier used current scenario'))
    first, _, _ = retained(tmp_path, 1)
    second, report, path = retained(tmp_path, 2)
    second.error = report['error'] = 'StepFailed: цель не найдена ни одним слоем OTHER_PRIVATE_ERROR'
    path.write_text(json.dumps(report))
    before_jobs = copy.deepcopy([vars(first), vars(second)])
    before_files = {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()}
    a, b = confirmed_failure(first, tmp_path), confirmed_failure(second, tmp_path)
    assert a == b and a is not None
    assert set(a) == {'signature', 'step_index', 'error_kind'}
    assert a['step_index'] == 0 and a['error_kind'] == 'not_found'
    assert all(secret not in json.dumps(a) for secret in
               ('PRIVATE_SELECTOR', 'PRIVATE_LABEL', 'PRIVATE_ERROR', 'phone', first.id))
    assert [vars(first), vars(second)] == before_jobs
    assert {p: p.read_bytes() for p in tmp_path.rglob('*') if p.is_file()} == before_files


@pytest.mark.parametrize('dimension', ['bundle', 'revision', 'step', 'index', 'type'])
def test_different_confirmed_failure_does_not_share_signature(tmp_path, dimension):
    from farm.package_failure_signature import confirmed_failure
    first, _, _ = retained(tmp_path, 1)
    second, report, path = retained(tmp_path, 2)
    if dimension in ('bundle', 'revision'):
        key = 'execution_bundle_revision' if dimension == 'bundle' else 'execution_revision'
        setattr(second._scenario, key, 'd' * 64)
        report[key] = 'd' * 64
    elif dimension == 'step':
        second._scenario.execution_recipe['steps'][0]['selector']['args'] = 'text="DIFFERENT_TARGET"'
    elif dimension == 'index':
        report['steps'][0]['i'] = 1
    else:
        second.error = report['error'] = 'TimeoutError: цель не найдена ни одним слоем'
    path.write_text(json.dumps(report))
    a, b = confirmed_failure(first, tmp_path), confirmed_failure(second, tmp_path)
    assert a is not None and b is not None
    assert a['signature'] != b['signature']


@pytest.mark.parametrize('case', ['missing', 'json', 'oversized', 'report_link', 'job', 'serial',
    'finished_at', 'legacy', 'revision', 'bundle', 'error', 'status', 'no_failed', 'two_failed',
    'index_bool', 'unknown_error', 'call', 'code', 'job_intervened', 'job_reviewed',
    'report_intervened', 'report_reviewed', 'degraded', 'skipped', 'blind'])
def test_missing_conflicting_or_ambiguous_evidence_is_not_confirmed(tmp_path, case):
    from farm.package_failure_signature import confirmed_failure
    job, report, path = retained(tmp_path)
    if case == 'missing':
        path.unlink()
    elif case == 'json':
        path.write_text('{broken')
    elif case == 'oversized':
        path.write_bytes(b' ' * (128 * 1024 + 1))
    elif case == 'report_link':
        path.unlink()
        path.symlink_to(tmp_path / 'outside.json')
    else:
        if case in ('job', 'serial', 'error', 'status'):
            report[case] = 'conflicting'
        elif case == 'finished_at':
            report['finished_at'] -= 1
        elif case == 'legacy':
            del report['serial']
            del report['finished_at']
        elif case in ('revision', 'bundle'):
            report['execution_bundle_revision' if case == 'bundle' else 'execution_revision'] = 'd' * 64
        elif case == 'no_failed':
            report['steps'] = []
        elif case == 'two_failed':
            report['steps'].append({'i': 1, 'status': 'failed'})
        elif case == 'index_bool':
            report['steps'][0]['i'] = True
        elif case == 'unknown_error':
            job.error = report['error'] = 'UnknownError: arbitrary failure'
        elif case == 'call':
            job._scenario.execution_recipe['steps'][0] = {'kind': 'call', 'args': {'scenario': 'child'}}
        elif case == 'code':
            job._scenario.sha256 = 'd' * 64
        elif case in ('job_intervened', 'job_reviewed'):
            getattr(job, 'operator_actions' if case == 'job_intervened' else 'review_flags').append('private')
        elif case in ('report_intervened', 'report_reviewed'):
            report['operator_actions' if case == 'report_intervened' else 'review_flags'].append('private')
        elif case == 'degraded':
            report['steps'][0]['degraded'] = True
        else:
            report['steps'].append({'i': 1, 'status': case})
        path.write_text(json.dumps(report))
    assert confirmed_failure(job, tmp_path) is None


@pytest.mark.parametrize('field,value', [
    ('status', 'running'), ('status', 'passed'), ('status', 'cancelled'), ('status', 'unknown'),
    ('finished_at', None), ('finished_at', 0), ('finished_at', True),
    ('finished_at', float('nan')), ('finished_at', float('inf')),
    ('execution_revision', ''), ('execution_revision', 'legacy'),
    ('execution_bundle_revision', ''), ('execution_bundle_revision', 'B' * 64)])
def test_nonterminal_or_unversioned_job_is_not_confirmed(tmp_path, field, value):
    from farm.package_failure_signature import confirmed_failure
    job, _, _ = retained(tmp_path)
    setattr(job._scenario if field.startswith('execution_') else job, field, value)
    assert confirmed_failure(job, tmp_path) is None


@pytest.mark.parametrize('case', ['boolean_completion', 'missing_intervention_state', 'cyclic_root'])
def test_malformed_completion_metadata_never_confirms_or_raises(tmp_path, case):
    from farm.package_failure_signature import confirmed_failure
    job, report, path = retained(tmp_path)
    root = tmp_path
    if case == 'boolean_completion':
        job.finished_at = 1
        report['finished_at'] = True  # Python equality alone considers this equal to 1.
        path.write_text(json.dumps(report))
    elif case == 'missing_intervention_state':
        job.operator_actions = None
    else:
        root = tmp_path / 'cycle'
        root.symlink_to(root)
    assert confirmed_failure(job, root) is None
