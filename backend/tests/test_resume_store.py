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


def ready_group(path):
    store = resume_store.ResumeStore(path)
    items = []
    for source in ('source-a', 'source-b'):
        store.register_source(source, identity())
        store.record_action(source, 0, 'confirmed', 'receipt-0')
        store.record_action(source, 1, 'not_dispatched', 'before-dispatch-1')
        items.append({'checkpoint_id': store.save_checkpoint(source, 1, 'f' * 64),
                      'identity': identity()})
    return store, items


def test_group_claim_is_durable_and_replay_cannot_enqueue(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    receipts, fresh = store.claim_many(items, 'group-command')
    assert fresh and len(receipts) == 2
    restarted = resume_store.ResumeStore(store.path)
    assert restarted.claim_many(items, 'group-command') == (receipts, False)
    assert restarted.recover_interrupted() == 2
    assert restarted.claim_many(items, 'group-command') == (receipts, False)
    assert all(restarted.attempt(r['attempt_id'])['state'] == 'unknown' for r in receipts)
    assert all(not restarted.begin_attempt(r['attempt_id']) for r in receipts)


def test_group_claim_rejects_conflict_without_consuming_other_checkpoint(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    store.claim(items[1]['checkpoint_id'], 'single', identity())
    with pytest.raises(resume_store.ResumeError):
        store.claim_many(items, 'group')
    assert store.command_receipt('group') is None
    assert store.claim(items[0]['checkpoint_id'], 'free', identity())[1]


def test_group_claim_rolls_back_on_receipt_write_error(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    with sqlite3.connect(store.path) as db:
        db.execute("CREATE TRIGGER deny_group BEFORE INSERT ON commands BEGIN SELECT RAISE(ABORT, 'disk write failed'); END")
    with pytest.raises(resume_store.ResumeError):
        store.claim_many(items, 'group')
    with sqlite3.connect(store.path) as db:
        db.execute('DROP TRIGGER deny_group')
    assert store.claim_many(items, 'group')[1]


def test_group_command_and_duplicate_checkpoint_conflicts(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    with pytest.raises(resume_store.ResumeError):
        store.claim_many(items + [items[0]], 'duplicate')
    assert store.command_receipt('duplicate') is None
    receipts, fresh = store.claim_many(items, 'group')
    assert fresh
    with pytest.raises(resume_store.ResumeError):
        store.claim_many(list(reversed(items)), 'group')
    with pytest.raises(resume_store.ResumeError, match='Команда уже использована'):
        store.claim(items[0]['checkpoint_id'], 'group', identity())
    with pytest.raises(resume_store.ResumeError):
        store.claim_many(items, 'other-group')


def test_single_command_id_cannot_be_reused_for_group(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    single, fresh = store.claim(items[0]['checkpoint_id'], 'same-command', identity())
    assert fresh
    with pytest.raises(resume_store.ResumeError, match='Команда уже использована'):
        store.claim_many([items[1]], 'same-command')
    assert store.command_receipt('same-command') == single
    assert store.claim_many([items[1]], 'new-command')[1]


def test_startup_recovers_only_unstarted_group_claims(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    group, _ = store.claim_many(items, 'group')
    assert store.begin_attempt(group[0]['attempt_id'])
    pending = store.recover_delivery()
    assert pending == [group[1]]
    assert store.attempt(group[0]['attempt_id'])['state'] == 'unknown'
    assert store.attempt(group[1]['attempt_id'])['state'] == 'claimed'
    assert not store.begin_attempt(group[0]['attempt_id'])
    assert store.begin_attempt(group[1]['attempt_id'])


def test_damaged_group_receipt_does_not_block_healthy_recovery(tmp_path):
    store, good_items = ready_group(tmp_path / 'resume.db')
    good, _ = store.claim_many(good_items, 'healthy')
    assert store.begin_attempt(good[0]['attempt_id'])
    damaged_items = []
    for source in ('source-c', 'source-d'):
        store.register_source(source, identity())
        store.record_action(source, 0, 'confirmed', 'receipt-0')
        store.record_action(source, 1, 'not_dispatched', 'before-dispatch-1')
        damaged_items.append({'checkpoint_id': store.save_checkpoint(source, 1, 'f' * 64),
                              'identity': identity()})
    damaged, _ = store.claim_many(damaged_items, 'damaged')
    with sqlite3.connect(store.path) as db:
        db.execute("UPDATE commands SET response='{' WHERE id='damaged'")

    assert store.recover_delivery() == [good[1]]
    assert store.attempt(good[0]['attempt_id'])['state'] == 'unknown'
    assert store.attempt(good[1]['attempt_id'])['state'] == 'claimed'
    assert all(store.attempt(r['attempt_id'])['state'] == 'unknown' for r in damaged)


def test_startup_preserves_single_resume_fail_closed(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    single, _ = store.claim(items[0]['checkpoint_id'], 'single', identity())
    assert store.recover_delivery() == []
    assert store.attempt(single['attempt_id'])['state'] == 'unknown'
    assert not store.begin_attempt(single['attempt_id'])


def test_failed_group_restore_closes_claim_without_dispatch(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    receipts, _ = store.claim_many(items, 'group')
    assert store.fail_claimed(receipts[0]['attempt_id'], 'archive-unavailable')
    assert not store.fail_claimed(receipts[0]['attempt_id'], 'archive-unavailable')
    assert store.attempt(receipts[0]['attempt_id'])['state'] == 'failed'
    assert store.recover_delivery() == [receipts[1]]
    assert not store.begin_attempt(receipts[0]['attempt_id'])


def test_competing_group_commands_have_one_winner(tmp_path):
    store, items = ready_group(tmp_path / 'resume.db')
    def claim(i):
        try:
            return resume_store.ResumeStore(store.path).claim_many(items, f'group-{i}')
        except resume_store.ResumeError:
            return None
    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(claim, range(8)))
    assert len([result for result in results if result is not None]) == 1
    assert len([store.attempt(result['attempt_id']) for result in next(r for r in results if r)[0]]) == 2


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
