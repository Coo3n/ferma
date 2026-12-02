"""Durable series transitions; no runner, scenario imports or device calls."""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest

from farm.task_package_store import TaskPackageStore


BUNDLE = 'a' * 64
FAILURE = {'signature': 'b' * 24, 'step_index': 2, 'error_kind': 'selector_not_found'}


def claim(store, count=200, *, pid='p', batch='batch', serial='A', enabled=True):
    manifest = {'package_id': pid, 'execution_bundle_revision': BUNDLE,
                'rows': [{'row_id': str(i), 'serial': serial} for i in range(count)]}
    if enabled:
        manifest['failure_pause'] = {'version': 1, 'same_failure_limit': 3}
    attempts = [{'row_id': str(i), 'attempt': 1, 'job_id': f'{pid}-{i}', 'batch': batch,
                 'phase': 'queued', 'status': 'queued', 'scenario_entered': False}
                for i in range(count)]
    store.claim(manifest, 'rev', attempts, f'accept-{pid}', f'fp-{pid}', {'package_id': pid}, create=True)
    return {'package_id': pid, 'batch': batch, 'serial': serial, 'bundle_revision': BUNDLE}


def finish(store, job, *, status='failed', failure=FAILURE, start=True):
    if start:
        assert store.series.begin_attempt(job)['decision'] == 'start'
        store.update_attempt(job, lambda item: item.update(phase='executing', scenario_entered=True))
    return store.series.finish_attempt(job, lambda item: item.update(status=status, phase='terminal'), failure)


def states(store, pid='p'):
    return {item['job_id']: item['status'] for item in store.get(pid)[3]}


def test_three_failures_park_remaining_exact_ids(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    scope = claim(store)
    claim(store, 2, pid='other', batch='other')
    claim(store, 2, pid='phone', serial='B')
    for i in range(3):
        result = finish(store, f'p-{i}')
    assert result['changed'] and len(result['parked_job_ids']) == 197
    assert result['parked_job_ids'] == [f'p-{i}' for i in range(3, 200)]
    assert list(states(store).values()).count('failed') == 3
    assert list(states(store).values()).count('parked') == 197
    assert set(states(store, 'other').values()) == {'queued'}
    assert set(states(store, 'phone').values()) == {'queued'}
    assert store.series.begin_attempt('p-3')['decision'] == 'parked'
    guard = store.series.guards('p')[0]
    assert {key: guard[key] for key in scope} == scope
    assert guard['count'] == 3 and guard['generation'] == 1 and guard['state'] == 'paused'
    assert guard['last_job_id'] == 'p-2'
    assert 'error' not in guard and 'params' not in guard


def test_terminal_cas_deduplicates_old_callbacks_after_new_results(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 8)
    finish(store, 'p-0')
    finish(store, 'p-1')
    result = finish(store, 'p-0', status='passed', failure=None, start=False)
    assert result['changed'] is False
    assert store.series.guards('p')[0]['count'] == 2
    finish(store, 'p-7', status='cancelled', failure=None, start=False)
    assert store.series.guards('p')[0]['count'] == 2  # Never-started cancellation is not an execution.
    finish(store, 'p-2')
    assert states(store)['p-3'] == 'parked'


@pytest.mark.parametrize('status,failure,count', [
    ('passed', None, 0), ('failed', None, 0), ('unknown', None, 0),
    ('cancelled', None, 0), ('failed', dict(FAILURE, signature='c'*24), 1),
])
def test_different_or_unproven_completion_breaks_streak(tmp_path, status, failure, count):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 4)
    finish(store, 'p-0')
    finish(store, 'p-1', status=status, failure=failure)
    assert store.series.guards('p')[0]['count'] == count
    assert states(store)['p-2'] == 'queued'


def test_finish_failure_rolls_back_both_terminal_and_guard(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 5)
    finish(store, 'p-0')
    finish(store, 'p-1')
    store.series.begin_attempt('p-2')
    def broken(item):
        item.update(status='failed', phase='terminal', scenario_entered=True)
        raise sqlite3.OperationalError('simulated disk failure')
    with pytest.raises(sqlite3.OperationalError):
        store.series.finish_attempt('p-2', broken, FAILURE)
    assert states(store)['p-2'] == 'running'
    assert states(store)['p-3'] == 'queued'
    assert store.series.guards('p')[0]['count'] == 2


def test_restart_only_new_never_started_is_parked_without_replay(tmp_path):
    path = tmp_path / 'store.db'
    store = TaskPackageStore(path)
    scope = claim(store, 6)
    claim(store, 1, pid='legacy', enabled=False)
    for i, phase in enumerate(('preparing', 'staging', 'executing')):
        store.series.begin_attempt(f'p-{i}')
        store.update_attempt(f'p-{i}', lambda item, phase=phase: item.update(phase=phase))
    restored = TaskPackageStore(path)
    assert states(restored) == {**{f'p-{i}': 'unknown' for i in range(3)},
                                **{f'p-{i}': 'parked' for i in range(3, 6)}}
    assert states(restored, 'legacy') == {'legacy-0': 'unknown'}
    inventory = restored.series.inventory()
    assert [r['attempt']['job_id'] for r in inventory] == ['p-3', 'p-4', 'p-5']
    assert [r['attempt']['queue_ordinal'] for r in inventory] == [3, 4, 5]
    assert all(r['manifest_revision'] == 'rev' for r in inventory)
    guard = restored.series.guards('p')[0]
    assert guard['reason'] == 'restart' and guard['generation'] == 1
    assert TaskPackageStore(path).series.guards('p')[0] == guard
    assert {k: guard[k] for k in scope} == scope


def test_continue_same_ids_receipt_generation_and_restart_boundary(tmp_path):
    path = tmp_path / 'store.db'
    store = TaskPackageStore(path)
    scope = claim(store, 10)
    for i in range(3):
        finish(store, f'p-{i}')
    response = {'package_id': 'p', 'command_id': 'continue', 'jobs': [{'id': f'p-{i}'} for i in range(3,10)]}
    result = store.series.continue_scope(scope, 'rev', 1, 'continue', 'fp', response)
    assert result['job_ids'] == [f'p-{i}' for i in range(3, 10)]
    assert result['replayed'] is False and result['response'] == response
    replay = store.series.continue_scope(scope, 'wrongrev', 0, 'continue', 'fp', {})
    assert replay['replayed'] and replay['job_ids'] == [] and replay['response'] == response
    with pytest.raises(ValueError):
        store.series.continue_scope(scope, 'rev', 1, 'continue', 'other-fp', {})
    store.series.begin_attempt('p-3')  # Import may happen only after this barrier.
    restored = TaskPackageStore(path)
    assert states(restored)['p-3'] == 'unknown'
    assert states(restored)['p-4'] == 'parked'
    assert restored.series.guards('p')[0]['generation'] == 2
    with pytest.raises(ValueError):
        restored.series.continue_scope(scope, 'rev', 1, 'stale', 'new', {})
    assert restored.command('stale', 'new') is None
    assert restored.series.continue_scope(scope, 'rev', 2, 'new', 'new', {})['job_ids'] == [f'p-{i}' for i in range(4, 10)]
    for i in range(4, 7):
        finish(restored, f'p-{i}')
    assert restored.series.guards('p')[0]['generation'] == 3
    assert states(restored)['p-7'] == 'parked'


def test_cancel_is_persistent_without_runner_and_continue_cannot_revive(tmp_path):
    path = tmp_path / 'store.db'
    store = TaskPackageStore(path)
    scope = claim(store, 4)
    for i in range(3):
        finish(store, f'p-{i}')
    manifest, revision, _, _ = store.get('p')
    store.claim(manifest, revision, [], 'cancel', 'cancel', {'package_id': 'p'}, cancel=True)
    assert states(store)['p-3'] == 'cancelled'
    assert store.series.inventory() == []
    with pytest.raises(ValueError):
        store.series.continue_scope(scope, 'rev', 1, 'continue', 'continue', {})
    assert states(TaskPackageStore(path))['p-3'] == 'cancelled'


def test_inventory_does_not_use_paginated_package_list(tmp_path):
    path = tmp_path / 'store.db'
    store = TaskPackageStore(path)
    for i in range(103):
        claim(store, 1, pid=f'p{i}')
    restored = TaskPackageStore(path)
    assert len(restored.ids()) == 100
    assert len(restored.series.inventory()) == 103


def test_claim_persists_identity_and_rejects_mismatched_metadata_atomically(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 2)
    first = store.get('p')[3][0]
    assert (first['series_protocol'], first['serial'], first['bundle_revision'], first['queue_ordinal']) == (1, 'A', BUNDLE, 0)
    manifest, revision, _, _ = store.get('p')
    bad = dict(first, job_id='new-id', attempt=2, serial='other')
    with pytest.raises(ValueError):
        store.claim(manifest, revision, [bad], 'bad', 'bad', {})
    assert store.command('bad', 'bad') is None and len(store.get('p')[3]) == 2


def test_legacy_begin_and_finish_remain_compatible(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 2, enabled=False)
    assert finish(store, 'p-0')['guard'] is None
    assert store.series.guards('p') == []
    assert store.series.begin_attempt('p-0')['decision'] == 'closed'


def test_receipt_is_only_for_exact_package_series_command(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    scope = claim(store, 4)
    assert store.series.receipt('p', 'accept-p') is None
    assert store.series.receipt('p', 'missing') is None
    for i in range(3):
        finish(store, f'p-{i}')
    response = {'package_id': 'p', 'scope': scope, 'generation': 1, 'job_ids': ['p-3']}
    store.series.continue_scope(scope, 'rev', 1, 'continue', 'fp', response)
    assert store.series.receipt('p', 'continue') == response
    assert store.series.receipt('other', 'continue') is None
    with pytest.raises(ValueError):
        store.series.continue_scope(scope, 'rev', 1, 'accept-p', 'fp-p', {})


def test_concurrent_continue_claim_has_one_delivery_and_one_receipt(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    scope = claim(store, 8)
    for i in range(3):
        finish(store, f'p-{i}')
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: store.series.continue_scope(scope, 'rev', 1, 'continue', 'fp', {}), range(2)))
    assert sorted(result['replayed'] for result in results) == [False, True]
    assert sum(len(result['job_ids']) for result in results) == 5
    assert len(store.get('p')[3]) == 8


def test_threshold_write_failure_rolls_back_completion_and_all_parking(tmp_path, monkeypatch):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 6)
    for i in range(2):
        finish(store, f'p-{i}')
    store.series.begin_attempt('p-2')
    store.update_attempt('p-2', lambda item: item.update(phase='executing', scenario_entered=True))
    original = store.series._write_guard
    def broken(db, guard):
        if guard['state'] == 'paused':
            raise sqlite3.OperationalError('simulated failed commit')
        original(db, guard)
    monkeypatch.setattr(store.series, '_write_guard', broken)
    with pytest.raises(sqlite3.OperationalError):
        finish(store, 'p-2', start=False)
    assert states(store)['p-2'] == 'running'
    assert states(store)['p-3'] == 'queued'
    assert store.series.guards('p')[0]['count'] == 2


def test_concurrent_duplicate_terminal_counts_once(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    claim(store, 5)
    finish(store, 'p-0')
    store.series.begin_attempt('p-1')
    store.update_attempt('p-1', lambda item: item.update(phase='executing', scenario_entered=True))
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: finish(store, 'p-1', start=False), range(2)))
    assert sorted(result['changed'] for result in results) == [False, True]
    assert store.series.guards('p')[0]['count'] == 2


def test_real_accepted_manifest_supplies_the_bundle_identity(tmp_path, monkeypatch):
    from test_task_packages import service, payload, accept
    from farm.task_packages import digest
    svc, _, _, _ = service(tmp_path, monkeypatch)
    accepted = accept(svc, svc.preview(payload('phone;text;count\nA;one;1\nB;two;1')))
    manifest, _, _, attempts = svc.store.get(accepted['package_id'])
    assert 'execution_bundle_revision' in manifest and 'bundle_revision' not in manifest
    # Exercise registration with the actual accepted shape, plus only the opt-in
    # policy that the service integration will add before computing its revision.
    manifest = copy.deepcopy(manifest)
    manifest['failure_pause'] = {'version': 1, 'same_failure_limit': 3}
    store = TaskPackageStore(tmp_path / 'opted-in.db')
    store.claim(manifest, digest(manifest), attempts, 'opt-in', 'fp', accepted, create=True)
    saved = store.get(manifest['package_id'])[3][0]
    assert saved['bundle_revision'] == manifest['execution_bundle_revision']
    assert saved['serial'] == 'A' and saved['series_protocol'] == 1
    assert store.series.begin_attempt(saved['job_id'])['decision'] == 'start'


def test_same_package_other_batch_and_serial_do_not_join_streak(tmp_path):
    store = TaskPackageStore(tmp_path / 'store.db')
    manifest = {'package_id': 'p', 'execution_bundle_revision': BUNDLE,
                'failure_pause': {'version': 1, 'same_failure_limit': 3},
                'rows': [{'row_id': str(i), 'serial': 'A' if i < 8 else 'B'} for i in range(10)]}
    attempts = [{'row_id': str(i), 'attempt': 1, 'job_id': f'p-{i}',
                 'batch': 'second' if 5 <= i < 8 else 'first',
                 'phase': 'queued', 'status': 'queued', 'scenario_entered': False} for i in range(10)]
    store.claim(manifest, 'rev', attempts, 'accept', 'fp', {}, create=True)
    for i in (0, 5, 1, 8, 2):
        finish(store, f'p-{i}')
    assert [job for job, state in states(store).items() if state == 'parked'] == ['p-3', 'p-4']
    assert states(store)['p-6'] == states(store)['p-9'] == 'queued'
    counts = {(g['batch'], g['serial']): g['count'] for g in store.series.guards('p')}
    assert counts == {('first', 'A'): 3, ('second', 'A'): 1, ('first', 'B'): 1}
