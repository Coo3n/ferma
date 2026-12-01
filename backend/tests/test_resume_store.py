"""Durable continuation ownership, without devices or execution integration."""
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import pytest
from farm import resume_store


def identity():
    return dict(execution_revision='a' * 64, bundle_revision='b' * 64,
                serial='phone-1', params_digest='c' * 64,
                bindings_digest='d' * 64, assets_digest='e' * 64, step_count=3)


def ready(path):
    store = resume_store.ResumeStore(path)
    store.register_source('source', identity())
    store.record_action('source', 0, 'confirmed', 'receipt-0')
    store.record_action('source', 1, 'not_dispatched', 'before-dispatch-1')
    return store, store.save_checkpoint('source', 1, 'f' * 64)


def test_source_and_checkpoint_are_immutable(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    store.register_source('source', identity())
    assert store.save_checkpoint('source', 1, 'f' * 64) == cp
    for key in identity():
        changed = identity()
        changed[key] = 4 if key == 'step_count' else 'changed'
        with pytest.raises(resume_store.ResumeError):
            store.register_source('source', changed)
    with pytest.raises(resume_store.ResumeError):
        store.save_checkpoint('source', 1, '0' * 64)


def test_receipt_replay_cannot_grant_second_claim(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    first, created = store.claim(cp, 'command-1', identity())
    assert created is True
    second, created = resume_store.ResumeStore(store.path).claim(cp, 'command-1', identity())
    assert second == first
    assert created is False
    assert store.begin_attempt(first['attempt_id']) is True
    assert store.begin_attempt(first['attempt_id']) is False
    with pytest.raises(resume_store.ResumeError):
        store.claim(cp, 'command-2', identity())
    with pytest.raises(resume_store.ResumeError):
        store.claim(cp, 'command-1', identity() | {'serial': 'other-phone'})


def test_competing_instances_claim_one_attempt(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    def claim(i):
        try:
            return resume_store.ResumeStore(store.path).claim(cp, f'command-{i}', identity())
        except resume_store.ResumeError:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(16)))
    assert len([r for r in results if r is not None]) == 1


@pytest.mark.parametrize('begun', [False, True])
def test_restart_marks_inflight_unknown_and_never_redispatches(tmp_path, begun):
    store, cp = ready(tmp_path / 'resume.db')
    receipt, _ = store.claim(cp, 'command', identity())
    if begun:
        assert store.begin_attempt(receipt['attempt_id'])
    restarted = resume_store.ResumeStore(store.path)
    assert restarted.recover_interrupted() == 1
    assert restarted.recover_interrupted() == 0
    assert restarted.attempt(receipt['attempt_id'])['state'] == 'unknown'
    assert restarted.claim(cp, 'command', identity()) == (receipt, False)
    assert not restarted.begin_attempt(receipt['attempt_id'])
    with pytest.raises(resume_store.ResumeError):
        restarted.claim(cp, 'new-command', identity())
    with pytest.raises(resume_store.ResumeError):
        restarted.finish_attempt(receipt['attempt_id'], 'confirmed', 'late-result')


def test_terminal_attempt_is_not_recovered_or_reopened(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    receipt, _ = store.claim(cp, 'command', identity())
    aid = receipt['attempt_id']
    assert store.begin_attempt(aid)
    store.finish_attempt(aid, 'confirmed', 'verified-suffix')
    store.finish_attempt(aid, 'confirmed', 'verified-suffix')
    assert store.recover_interrupted() == 0
    assert store.attempt(aid)['evidence'] == 'verified-suffix'
    assert not store.begin_attempt(aid)
    with pytest.raises(resume_store.ResumeError):
        store.finish_attempt(aid, 'failed', 'other')


@pytest.mark.parametrize('state', ['dispatch_claimed', 'unknown', 'confirmed'])
def test_checkpoint_requires_proven_not_dispatched_boundary(tmp_path, state):
    store = resume_store.ResumeStore(tmp_path / 'resume.db')
    store.register_source('source', identity())
    store.record_action('source', 0, 'confirmed', 'receipt')
    store.record_action('source', 1, state, 'fact')
    with pytest.raises(resume_store.ResumeError):
        store.save_checkpoint('source', 1, 'f' * 64)


def test_checkpoint_rejects_missing_prefix_or_later_actions(tmp_path):
    store = resume_store.ResumeStore(tmp_path / 'resume.db')
    store.register_source('source', identity())
    store.record_action('source', 1, 'not_dispatched', 'fact')
    with pytest.raises(resume_store.ResumeError):
        store.save_checkpoint('source', 1, 'f' * 64)
    store.record_action('source', 0, 'confirmed', 'receipt')
    store.record_action('source', 2, 'confirmed', 'later')
    with pytest.raises(resume_store.ResumeError):
        store.save_checkpoint('source', 1, 'f' * 64)


def test_action_facts_cannot_be_reset_and_stale_checkpoint_cannot_claim(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    store.record_action('source', 1, 'dispatch_claimed', 'dispatch-marker')
    store.record_action('source', 1, 'unknown', 'lost-result')
    with pytest.raises(resume_store.ResumeError):
        store.record_action('source', 1, 'not_dispatched', 'reset')
    with pytest.raises(resume_store.ResumeError):
        store.claim(cp, 'command', identity())


def test_claim_and_command_receipt_commit_atomically(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TRIGGER deny_command BEFORE INSERT ON commands BEGIN SELECT RAISE(ABORT, 'disk write failed'); END")
    with pytest.raises(resume_store.ResumeError):
        store.claim(cp, 'command', identity())
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TRIGGER deny_command')
    assert store.claim(cp, 'command', identity())[1] is True


@pytest.mark.parametrize('damage', ['empty', 'schema', 'version'])
def test_existing_damaged_database_is_not_reinitialized(tmp_path, damage):
    path = tmp_path / 'resume.db'
    if damage == 'empty':
        path.touch()
    else:
        ready(path)
        with sqlite3.connect(path) as db:
            db.execute('DROP TABLE attempts' if damage == 'schema' else 'PRAGMA user_version=999')
    with pytest.raises(resume_store.ResumeError):
        resume_store.ResumeStore(path).register_source('other', identity())


def test_same_command_race_has_one_enqueue_permission(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    def claim(_):
        return resume_store.ResumeStore(store.path).claim(cp, 'same-command', identity())
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(16)))
    assert sum(created for _, created in results) == 1
    assert len({receipt['attempt_id'] for receipt, _ in results}) == 1


def test_process_death_after_claim_preserves_consumed_checkpoint(tmp_path):
    import json
    import os
    from pathlib import Path
    import subprocess
    import sys
    store, cp = ready(tmp_path / 'resume.db')
    script = '''
import json, os, sys
from farm.resume_store import ResumeStore
store = ResumeStore(sys.argv[1])
store.claim(sys.argv[2], 'crashed-command', json.loads(sys.argv[3]))
os._exit(37)
'''
    result = subprocess.run([sys.executable, '-c', script, str(store.path), cp, json.dumps(identity())],
                            env={**os.environ, 'PYTHONPATH': str(Path(__file__).parents[1])})
    assert result.returncode == 37
    restarted = resume_store.ResumeStore(store.path)
    assert restarted.recover_interrupted() == 1
    receipt, created = restarted.claim(cp, 'crashed-command', identity())
    assert created is False
    assert restarted.attempt(receipt['attempt_id'])['state'] == 'unknown'
    assert not restarted.begin_attempt(receipt['attempt_id'])
    with pytest.raises(resume_store.ResumeError):
        restarted.claim(cp, 'replacement-command', identity())


def test_live_facts_cannot_change_after_ownership_transfer(tmp_path):
    store, cp = ready(tmp_path / 'resume.db')
    store.claim(cp, 'command', identity())
    with pytest.raises(resume_store.ResumeError):
        store.record_action('source', 1, 'dispatch_claimed', 'late-source-dispatch')
    # Recording the same evidence is harmless and remains idempotent.
    store.record_action('source', 0, 'confirmed', 'receipt-0')


@pytest.mark.parametrize('bad_step', [-1, 3, True, 1.5])
def test_invalid_step_cannot_be_recorded_or_sealed(tmp_path, bad_step):
    store = resume_store.ResumeStore(tmp_path / 'resume.db')
    store.register_source('source', identity())
    with pytest.raises(resume_store.ResumeError):
        store.record_action('source', bad_step, 'not_dispatched', 'fact')
    with pytest.raises(resume_store.ResumeError):
        store.save_checkpoint('source', bad_step, 'f' * 64)


def test_confirmed_fact_cannot_be_replaced_by_different_evidence(tmp_path):
    store, _ = ready(tmp_path / 'resume.db')
    with pytest.raises(resume_store.ResumeError):
        store.record_action('source', 0, 'confirmed', 'different-receipt')
