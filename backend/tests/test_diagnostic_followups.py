"""Server-owned diagnostic comparisons, no real device transport or dispatch."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import sqlite3
import threading
import time
from types import SimpleNamespace

import pytest
from farm.environment_requirements import EnvironmentRequirements, evaluate_requirements
from farm.readiness_receipts import ReceiptStore
from farm.diagnostic_followups import Followups, FollowupError


def result(rules, version='41', serials=('A', 'B'), age=0):
    now = time.time()
    stamp = datetime.fromtimestamp(now-age-.01, timezone.utc).isoformat()
    return {'checked_at': stamp, 'devices': {serial: {
        'status': 'measured', 'checked_at': stamp, 'age_ms': age*1000,
        'observation_started_at': datetime.fromtimestamp(now, timezone.utc).isoformat(),
        'report': {'private': 'DO NOT STORE'},
        'requirements_check': evaluate_requirements(rules, {'checked_at': stamp},
            {'com.example.app': {'version_code': version, 'observed_at': stamp}}, now=now),
    } for serial in serials}}


@pytest.fixture
def setup(tmp_path):
    rules = EnvironmentRequirements(schema=1, apps=[{'package': 'com.example.app', 'version_code': '42'}])
    receipts = ReceiptStore(tmp_path/'receipts.db')
    rid = receipts.save(result(rules), rules)
    calls = []
    def checker(serials, *, force, requirements, save):
        calls.append((serials, force, requirements.revision))
        return result(requirements, '42', serials)
    svc = Followups(tmp_path/'followups.db', receipts=receipts,
                    packages_path=tmp_path/'packages.db', checker=SimpleNamespace(check=checker),
                    device_name=lambda serial: 'Phone '+serial)
    return svc, receipts, rules, rid, calls


def create(setup):
    svc, _, _, rid, _ = setup
    return svc.create({'receipt_id': rid, 'serial': 'B'})


def test_frozen_single_device_restart_dedup_and_no_raw_data(setup):
    svc, receipts, rules, rid, calls = setup
    card = create(setup)
    assert card['requirements_revision'] == rules.revision
    assert card['baseline']['requirements_check']['status'] == 'mismatch'
    assert svc.create({'receipt_id': rid, 'serial': 'B'}) == card
    after = svc.recheck(card['id'], 'request-1')
    assert calls == [(['B'], True, rules.revision)]
    change = after['rechecks'][0]['changes'][0]
    assert (change['before']['observed'], change['after']['observed'], change['status']) == ('41', '42', 'resolved')
    assert after['baseline'] == card['baseline']
    restarted = Followups(svc.path, receipts=receipts, packages_path=svc.packages_path,
                         checker=SimpleNamespace(check=lambda *a, **k: pytest.fail('replayed probe')))
    assert restarted.recheck(card['id'], 'request-1') == after
    assert restarted.get(card['id']) == after
    assert restarted.list()['items'][0]['latest_status'] == 'matched'
    assert 'DO NOT STORE' not in svc.path.read_bytes().decode('utf-8', errors='ignore')
    assert svc.path.stat().st_mode & 0o777 == 0o600
    assert not svc.packages_path.exists()  # no package, attempt or dispatch was constructed


def test_old_receipt_keeps_original_mismatch_not_current(setup, monkeypatch):
    svc, receipts, rules, rid, _ = setup
    import farm.readiness_receipts as source
    real_now = time.time()
    monkeypatch.setattr(source.time, 'time', lambda: real_now+40)
    assert receipts.resolve(rid, ['A','B'], rules.revision)['devices']['B']['requirements_check']['status'] == 'unknown'
    card = create(setup)
    assert card['baseline']['requirements_check']['status'] == 'mismatch'
    assert card['baseline']['age_ms'] == 0
    assert card['baseline']['checked_at'] < card['created_at']


@pytest.mark.parametrize('bad', ['missing','scope','revision','corrupt','expired','no_rules'])
def test_reject_unavailable_sources(setup, bad):
    svc, receipts, rules, rid, _ = setup
    serial = 'B'
    if bad == 'missing': rid = 'a'*32
    elif bad == 'scope': serial = 'C'
    else:
        with receipts.connect() as db:
            raw = json.loads(db.execute('SELECT data FROM receipts WHERE id=?',(rid,)).fetchone()[0])
            if bad == 'revision': raw['requirements_revision'] = 'forged'
            if bad == 'corrupt': raw['devices']['B']['requirements_check']['checks'][0]['expected'] = '43'
            if bad == 'no_rules': raw['requirements'] = None; raw['requirements_revision'] = None
            db.execute('UPDATE receipts SET data=? WHERE id=?',(json.dumps(raw),rid))
            if bad == 'expired': db.execute('UPDATE receipts SET created_at=? WHERE id=?',(time.time()-3601,rid))
    with pytest.raises(FollowupError) as error: svc.create({'receipt_id':rid,'serial':serial})
    assert error.value.status == 409
    assert svc.list()['items'] == []


def package_source(setup):
    svc, _, rules, _, _ = setup
    from farm.task_package_store import TaskPackageStore
    store = TaskPackageStore(svc.packages_path)
    manifest = {'package_id':'pkg','rows':[{'serial':'B'}],
                'requirements':rules.model_dump(by_alias=True, exclude_none=True),'requirements_revision':rules.revision}
    evidence = {'command_id':'cmd','manifest_revision':'manifest-v1','requirements_revision':rules.revision,
                'checked_serials':['A','B'],'status':'recorded','devices':result(rules)['devices']}
    original = evidence['devices']['B']['requirements_check']
    evidence['devices']['B']['source_requirements_check'] = original
    evidence['devices']['B']['source_age_ms'] = 0
    evidence['devices']['B']['requirements_check'] = {**original,'status':'unknown','checks':[{**original['checks'][0],'status':'unknown','reason':'stale_observation'}]}
    store.claim(manifest,'manifest-v1',[],'cmd','fp',{},create=True,readiness_evidence=evidence)
    return store


def test_saved_package_source_survives_receipt_prune_without_mutations(setup):
    svc, receipts, _, _, _ = setup
    store = package_source(setup)
    with receipts.connect() as db: db.execute('DELETE FROM receipts')
    before = svc.packages_path.read_bytes()
    card = svc.create({'package_id':'pkg','command_id':'cmd','serial':'B'})
    assert card['baseline']['requirements_check']['status'] == 'mismatch'
    assert svc.recheck(card['id'],'again')['rechecks'][0]['changes'][0]['status'] == 'resolved'
    assert svc.packages_path.read_bytes() == before
    assert store.command_count('pkg') == 1
    assert store.get('pkg')[2] is False and store.get('pkg')[3] == []


@pytest.mark.parametrize('field,value', [('manifest_revision','other'),('requirements_revision','other'),('status','unavailable'),('checked_serials',['A'])])
def test_package_source_validates_saved_context(setup, field, value):
    svc, *_ = setup
    store = package_source(setup)
    with store.connect() as db:
        raw = json.loads(db.execute('SELECT data FROM readiness_evidence').fetchone()[0]); raw[field] = value
        db.execute('UPDATE readiness_evidence SET data=?',(json.dumps(raw),))
    with pytest.raises(FollowupError): svc.create({'package_id':'pkg','command_id':'cmd','serial':'B'})


def test_concurrent_same_and_different_request_never_probe_twice(setup):
    svc, _, _, _, calls = setup
    card = create(setup)
    started, release = threading.Event(), threading.Event()
    original = svc.checker.check
    def blocked(*a, **k):
        started.set(); assert release.wait(5); return original(*a, **k)
    svc.checker = SimpleNamespace(check=blocked)
    with ThreadPoolExecutor(2) as pool:
        future = pool.submit(svc.recheck,card['id'],'request-1')
        assert started.wait(5)
        for request in ['request-1','request-2']:
            other = Followups(svc.path, receipts=svc.receipts, checker=svc.checker)
            with pytest.raises(FollowupError) as error: other.recheck(card['id'],request)
            assert error.value.status == 409
        release.set(); after = future.result()
    assert len(calls) == 1
    assert svc.recheck(card['id'],'request-1') == after


@pytest.mark.parametrize('mode,expected', [('offline','unknown'),('error','unknown'),('stale','unknown'),('mismatch','remaining'),('exception','unknown')])
def test_unknown_stale_failed_rechecks_never_resolved(setup, mode, expected):
    svc, _, rules, _, _ = setup
    card = create(setup)
    def checker(*a, **k):
        if mode == 'exception': raise OSError('private transport content')
        if mode in ('offline','error'): return {'devices':{'B':{'status':mode,'error':{'message':'private'},'requirements_check':evaluate_requirements(rules, now=time.time())}}}
        return result(rules,'41' if mode=='mismatch' else '42',('B',),age=31 if mode=='stale' else 0)
    svc.checker = SimpleNamespace(check=checker)
    after = svc.recheck(card['id'],'test')
    assert after['rechecks'][0]['changes'][0]['status'] == expected
    assert 'private' not in json.dumps(after)
    assert len(svc.recheck(card['id'],'test')['rechecks']) == 1


def test_interrupted_reservation_becomes_unknown_without_retry(setup):
    svc, _, _, _, calls = setup
    card = create(setup)
    svc._claim(card['id'],'crashed')
    with sqlite3.connect(svc.path) as db:
        db.execute('UPDATE cards SET pending_at=?',(time.time()-120,))
    restarted = Followups(svc.path, receipts=svc.receipts, checker=svc.checker)
    after = restarted.recheck(card['id'],'crashed')
    assert after['rechecks'][0]['observation']['requirements_check']['status'] == 'unknown'
    assert calls == []


def test_limits_before_probe_no_eviction_and_storage_error(setup, monkeypatch):
    import farm.diagnostic_followups as module
    svc, _, _, rid, calls = setup
    card = create(setup)
    monkeypatch.setattr(module,'MAX_CARDS',1)
    with pytest.raises(FollowupError): svc.create({'receipt_id':rid,'serial':'A'})
    monkeypatch.setattr(module,'MAX_RECHECKS',1)
    svc.recheck(card['id'],'one')
    with pytest.raises(FollowupError): svc.recheck(card['id'],'two')
    assert len(calls) == 1
    assert len(svc.recheck(card['id'],'one')['rechecks']) == 1
    monkeypatch.setattr(module,'MAX_RECHECKS',20)
    monkeypatch.setattr(module,'MAX_TOTAL_BYTES',1)
    with pytest.raises(FollowupError): svc.recheck(card['id'],'three')
    assert len(calls) == 1
    assert svc.get(card['id'])['baseline'] == card['baseline']


def test_api_strict_input_and_storage_failure(setup, monkeypatch):
    from fastapi import HTTPException
    from pydantic import ValidationError
    from farm.api import diagnostic_followups as api
    svc, _, _, rid, _ = setup
    monkeypatch.setattr(api,'get_service',lambda:svc)
    for payload in [{'receipt_id':rid,'serial':'B','requirements':{}},{'receipt_id':rid,'package_id':'p','command_id':'c','serial':'B'}, {'serial':'B'}]:
        with pytest.raises(ValidationError): api.Source.model_validate(payload)
    card = api.create(api.Source(receipt_id=rid,serial='B'))
    assert api.list_cards()['items'][0]['id'] == card['id']
    with pytest.raises(ValidationError): api.Recheck(request_id='same',facts={})
    assert api.recheck(card['id'],api.Recheck(request_id='same'))['rechecks']
    with pytest.raises(HTTPException) as missing: api.get_card('missing')
    assert missing.value.status_code == 404
    monkeypatch.setattr(svc,'get',lambda *_: (_ for _ in ()).throw(sqlite3.OperationalError('private path')))
    with pytest.raises(HTTPException) as failure: api.get_card(card['id'])
    assert failure.value.status_code == 503 and 'private' not in failure.value.detail


def test_unknown_to_fresh_match_is_confirmed_not_fixed(setup):
    svc, receipts, rules, _, _ = setup
    rid = receipts.save(result(rules,None),rules)
    card = svc.create({'receipt_id':rid,'serial':'B'})
    assert card['baseline']['requirements_check']['status'] == 'unknown'
    event = svc.recheck(card['id'],'new-data')['rechecks'][0]
    assert event['changes'][0]['status'] == 'confirmed'


def test_missing_actual_start_cannot_claim_resolved(setup):
    svc, _, rules, _, _ = setup
    card = create(setup)
    response = result(rules,'42',('B',))
    del response['devices']['B']['observation_started_at']
    svc.checker = SimpleNamespace(check=lambda *a, **k:response)
    event = svc.recheck(card['id'],'missing-start')['rechecks'][0]
    assert event['changes'][0]['status'] == 'unknown'
    check = event['observation']['requirements_check']['checks'][0]
    assert check['observed'] == '42' and check['reason'] == 'observation_predates_recheck'
    assert check['observed_at'] == response['devices']['B']['requirements_check']['checks'][0]['observed_at']


def test_actual_checker_inflight_join_is_old_then_fresh_recheck_resolves(setup, monkeypatch):
    from farm import device_readiness as module
    svc, _, rules, _, _ = setup
    card = create(setup)
    checker = module.ReadinessChecker()
    svc.checker = checker
    started, release = threading.Event(), threading.Event()
    probes = []
    monkeypatch.setattr(module.registry,'get',lambda serial:SimpleNamespace(online=True))
    def collect(serial):
        probes.append(serial); started.set(); assert release.wait(5)
        # Collector stamps AFTER transport, so this alone cannot prove new work.
        return {'status':'complete','checked_at':datetime.now(timezone.utc).isoformat()}
    monkeypatch.setattr(module.capabilities,'collect',collect)
    monkeypatch.setattr(module.compatibility_environment,'probe_many',
        lambda *a, **k: {'com.example.app':{'version_code':'42','observed_at':time.time()}})
    original_future = checker._future
    joined = threading.Event()
    def future(*args, **kwargs):
        value = original_future(*args, **kwargs)
        if args[2] is True: joined.set()
        return value
    monkeypatch.setattr(checker,'_future',future)
    try:
        with ThreadPoolExecutor(2) as pool:
            first = pool.submit(checker.check,['B'],requirements=rules,save=lambda *a,**k:{})
            assert started.wait(5)
            second = pool.submit(svc.recheck,card['id'],'joined')
            assert joined.wait(5)
            release.set()
            raw, card = first.result(), second.result()
        observation_start = raw['devices']['B']['observation_started_at']
        assert observation_start <= raw['devices']['B']['checked_at']
        cached = checker.check(['B'],requirements=rules,save=lambda *a,**k:{})
        assert cached['devices']['B']['observation_started_at'] == observation_start
        event = card['rechecks'][0]
        assert event['changes'][0]['status'] == 'unknown'
        assert event['observation']['requirements_check']['checks'][0]['observed'] == '42'
        assert len(probes) == 1
        after = svc.recheck(card['id'],'fresh')
        assert after['rechecks'][-1]['changes'][0]['status'] == 'resolved'
        assert probes == ['B','B']
    finally:
        release.set(); checker._pool.shutdown(wait=True,cancel_futures=True)


def test_write_failure_after_probe_has_no_saved_claim_and_no_reprobe(setup):
    svc, _, _, _, calls = setup
    card = create(setup)
    with svc.connect() as db:
        db.execute("CREATE TRIGGER disk_full BEFORE UPDATE ON cards WHEN OLD.pending_request IS NOT NULL AND NEW.pending_request IS NULL BEGIN SELECT RAISE(ABORT,'disk full'); END")
    with pytest.raises(sqlite3.IntegrityError): svc.recheck(card['id'],'uncertain')
    assert svc.get(card['id'])['rechecks'] == []
    with pytest.raises(FollowupError): svc.recheck(card['id'],'uncertain')
    assert len(calls) == 1
    with svc.connect() as db:
        db.execute('DROP TRIGGER disk_full')
        db.execute('UPDATE cards SET pending_at=?',(time.time()-120,))
    saved = svc.recheck(card['id'],'uncertain')
    assert saved['rechecks'][0]['changes'][0]['status'] == 'unknown'
    assert len(calls) == 1


def test_card_byte_bound_checked_before_probe(setup, monkeypatch):
    import farm.diagnostic_followups as module
    svc, _, _, _, calls = setup
    card = create(setup)
    monkeypatch.setattr(module,'MAX_CARD_BYTES',len(json.dumps(card).encode())+10)
    with pytest.raises(FollowupError): svc.recheck(card['id'],'too-large')
    assert calls == []


def test_source_from_actual_package_accept_uses_manifest_after_restart(setup, tmp_path, monkeypatch):
    from test_task_packages import service, payload
    svc, _, rules, _, calls = setup
    packages, runner, _, module = service(tmp_path,monkeypatch)
    preview = packages.preview(payload('phone;text;count\nA;one;1\nB;two;2'))
    rid = packages.receipts.save(result(rules),rules)
    accepted = packages.accept({'preview_id':preview['preview_id'],'preview_revision':preview['preview_revision'],
        'trial_row_id':preview['rows'][0]['row_id'],'command_id':'actual-accept',
        'requirements':rules.model_dump(by_alias=True,exclude_none=True),'readiness_receipt_id':rid})
    svc.packages_path = packages.store.path
    before = packages.store.get(accepted['package_id'])
    jobs = list(runner.jobs)
    with packages.receipts.connect() as db: db.execute('DELETE FROM receipts')
    card = svc.create({'package_id':accepted['package_id'],'command_id':'actual-accept','serial':'B'})
    saved = svc.recheck(card['id'],'actual-recheck')
    assert saved['rechecks'][0]['changes'][0]['status'] == 'resolved'
    assert card['requirements'] == before[0]['requirements']
    assert packages.store.get(accepted['package_id']) == before
    assert list(runner.jobs) == jobs and len(jobs) == 1
    restarted = Followups(svc.path, packages_path=svc.packages_path, receipts=svc.receipts,checker=svc.checker)
    assert restarted.get(card['id']) == saved
    assert restarted.recheck(card['id'],'actual-recheck') == saved
    assert len(calls) == 1


def test_concurrent_create_deduplicates_server_source(setup):
    svc, _, _, rid, _ = setup
    with ThreadPoolExecutor(2) as pool:
        cards = list(pool.map(lambda _:svc.create({'receipt_id':rid,'serial':'B'}),range(2)))
    assert cards[0] == cards[1]
    assert len(svc.list()['items']) == 1
