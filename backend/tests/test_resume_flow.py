import pytest
from farm import resume
from farm.resume_store import ResumeError


def recipe():
    wait = lambda text: {'kind': 'wait', 'args': {'on_fail': 'fail', 'timeout': 1},
                         'any': [f'text="{text}", packageName="org.example"']}
    return {'meta': {'name': 'safe', 'watch_popups': False, 'human': False,
                     'resume': {'schema': 1, 'scope': 'screen'}}, 'params': {},
            'steps': [wait('A'), {'kind': 'tap', 'args': {'x': .5, 'y': .5}}, wait('B'),
                      {'kind': 'tap', 'args': {'x': .4, 'y': .4}}, wait('C')]}


def test_contract_only_explicit_linear_screen_flow():
    contract = resume.contract(recipe())
    assert len(contract['actions']) == 2
    assert contract['actions'][1]['step_index'] == 3
    for change in ['loop', 'call', 'type']:
        data = recipe()
        data['steps'][1]['kind'] = change
        with pytest.raises(ResumeError):
            resume.contract(data)


def test_contract_refuses_ambiguous_checkpoint_and_preamble():
    for key in ['watch_popups', 'human']:
        data = recipe()
        data['meta'][key] = True
        with pytest.raises(ResumeError): resume.contract(data)
    data = recipe()
    data['steps'][2]['any'].append('text="other", packageName="org.example"')
    with pytest.raises(ResumeError): resume.contract(data)


def test_checkpoint_requires_exact_unique_visible_node():
    selector = {'text': 'A', 'package': 'org.example'}
    node = '<node text="A" package="org.example" bounds="[0,0][40,40]" />'
    assert resume.matches('<hierarchy>' + node + '</hierarchy>', selector)
    assert not resume.matches('<hierarchy>' + node * 2 + '</hierarchy>', selector)
    assert not resume.matches('<hierarchy />', selector)


@pytest.fixture
def flow(tmp_path, monkeypatch):
    import hashlib
    import json
    import queue
    from farm import execution, scenarios
    from farm.recorder.codegen import render_mapped
    from farm.devices import runner as R
    from farm.devices.registry import registry
    source = tmp_path / 'scenario'
    source.mkdir()
    data = recipe()
    code, mapping = render_mapped(data['meta'], {}, data['steps'])
    data.update(line_map=mapping, code_sha256=hashlib.sha256(code.encode()).hexdigest())
    (source / 'safe.py').write_text(code)
    assets = source / 'safe_assets'
    assets.mkdir()
    (assets / 'recipe.json').write_text(json.dumps(data))
    sc = execution.freeze(scenarios._load_file(source / 'safe.py'))
    service = resume.ResumeService(tmp_path / 'resume')
    from types import SimpleNamespace
    monkeypatch.setattr(registry, 'get', lambda serial: SimpleNamespace(online=True, enabled=True, rest='', name=serial))
    monkeypatch.setattr(registry, 'acquire', lambda *args: True)
    monkeypatch.setattr(registry, 'release', lambda *args: None)
    monkeypatch.setattr(resume.accounts, 'snapshot_bindings', lambda serials: {'phone': []})
    env = dict(package='org.example', activity='org.example/.Main', version='1', width=100, height=200, rotation=0)
    state = {'text': 'A', 'reads': 0, 'taps': [], 'fail_before_second': True}
    def observe(serial, package):
        state['reads'] += 1
        # First preparation, first pre, first post succeed. The next pre fails
        # independently; timeline success does not authorize anything.
        if state['fail_before_second'] and state['reads'] == 4:
            raise RuntimeError('read unavailable before second tap')
        return dict(env), f'<hierarchy><node text="{state["text"]}" package="org.example" bounds="[0,0][40,40]" /></hierarchy>'
    def shell(serial, args, **kwargs):
        assert args[:2] == ['input', 'tap']
        state['taps'].append(args[2:])
        state['text'] = 'B' if len(state['taps']) == 1 else 'C'
    monkeypatch.setattr(resume, 'observe', observe)
    monkeypatch.setattr(resume.adb, 'shell', shell)
    monkeypatch.setattr(resume.adb, 'exec_out', lambda *args, **kwargs: b'invalid test screenshot')
    job = R.Job(id='abcdef123456', scenario_key='safe', scenario_name='safe',
                serial='phone', device_name='phone', params={}, account_bindings=[],
                account_platforms=[], _scenario=sc)
    service.prepare(job)
    runner = R.Runner()
    q = queue.Queue()
    monkeypatch.setattr(runner, '_queue_for', lambda serial: q)
    return service, job, runner, state, env, q


def fail_original(flow):
    service, job, runner, state, env, q = flow
    with pytest.raises(RuntimeError, match='before second'):
        service.execute(job, lambda i: None)
    assert len(state['taps']) == 1
    assert service.store.checkpoint(job.id)['boundary'] == 1
    return service.preview(job.id)


def eligible_group(flow):
    from dataclasses import replace
    service, original, runner, state, env, q = flow
    first = fail_original(flow)
    state['text'] = 'A'
    second = replace(original, id='123456abcdef', serial='phone-2', device_name='phone-2')
    service.prepare(second)
    service.store.record_action(second.id, 0, 'confirmed', 'first-check-confirmed')
    service.store.record_action(second.id, 1, 'not_dispatched', 'before-second-tap')
    second_cp = service.store.save_checkpoint(second.id, 1, 'f' * 64)
    return service, runner, q, [
        {'source_job_id': original.id, 'preview_revision': first['preview_revision']},
        {'source_job_id': second.id, 'preview_revision': second_cp},
    ]


def claimed_group(flow):
    service, runner, q, items = eligible_group(flow)
    receipts, fresh = service.store.claim_many([
        {'checkpoint_id': item['preview_revision'], 'identity': service.store.source(item['source_job_id'])}
        for item in items
    ], 'group')
    assert fresh
    return service, runner, q, receipts


def test_startup_delivers_only_unstarted_group_attempts(flow):
    service, runner, q, receipts = claimed_group(flow)
    assert service.store.begin_attempt(receipts[0]['attempt_id'])
    resume.ResumeService(service.root).recover_delivery(runner)
    assert q.get_nowait() == receipts[1]['attempt_id']
    assert q.empty()
    assert service.store.attempt(receipts[0]['attempt_id'])['state'] == 'unknown'
    assert service.store.attempt(receipts[1]['attempt_id'])['state'] == 'claimed'
    assert runner.get(receipts[1]['attempt_id']) is not None


def test_startup_keeps_single_resume_claim_fail_closed(flow):
    service, original, runner, state, env, q = flow
    preview = fail_original(flow)
    accepted = service.accept(runner, original.id,
                              {'preview_revision': preview['preview_revision'], 'command_id': 'single'})
    assert q.qsize() == 1
    resume.ResumeService(service.root).recover_delivery(runner)
    assert q.qsize() == 1
    assert service.store.attempt(accepted['job_id'])['state'] == 'unknown'
    assert not service.store.begin_attempt(accepted['job_id'])


def test_startup_queue_failure_closes_group_before_workers_can_act(flow, monkeypatch):
    from types import SimpleNamespace
    service, runner, q, receipts = claimed_group(flow)
    calls = 0
    def broken_put(job_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError('queue unavailable')
        q.put(job_id)
    monkeypatch.setattr(runner, '_queue_for', lambda serial: SimpleNamespace(put=broken_put))
    with pytest.raises(OSError, match='queue unavailable'):
        service.recover_delivery(runner)
    assert all(service.store.attempt(r['attempt_id'])['state'] == 'failed' for r in receipts)
    assert all(runner.get(r['attempt_id']) is None for r in receipts)


def test_startup_missing_archive_is_terminal_without_dispatch(flow):
    service, runner, q, receipts = claimed_group(flow)
    (service.root / (receipts[1]['source_job_id'] + '.json')).write_text('{}')
    resume.ResumeService(service.root).recover_delivery(runner)
    assert q.get_nowait() == receipts[0]['attempt_id']
    assert q.empty()
    assert service.store.attempt(receipts[1]['attempt_id'])['state'] == 'failed'
    assert not service.store.begin_attempt(receipts[1]['attempt_id'])


def test_batch_acceptance_replays_after_source_file_changes(flow):
    service, runner, q, items = eligible_group(flow)
    payload = {'items': items, 'command_id': 'group-command'}
    accepted = service.accept_batch(runner, payload)
    assert len(accepted['items']) == 2 and q.qsize() == 2
    (service.root / (items[1]['source_job_id'] + '.json')).write_text('{}')
    assert service.accept_batch(runner, payload) == accepted
    assert q.qsize() == 2


def test_batch_acceptance_queue_failure_is_terminal_before_dispatch(flow, monkeypatch):
    from types import SimpleNamespace
    service, runner, q, items = eligible_group(flow)
    calls = 0
    def broken_put(job_id):
        nonlocal calls
        calls += 1
        if calls == 2:
            raise OSError('queue unavailable')
        q.put(job_id)
    monkeypatch.setattr(runner, '_queue_for', lambda serial: SimpleNamespace(put=broken_put))
    with pytest.raises(OSError, match='queue unavailable'):
        service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})
    receipts = service.store.command_receipt('group-command')
    assert len(receipts) == 2
    assert all(service.store.attempt(r['attempt_id'])['state'] == 'failed' for r in receipts)
    assert all(runner.get(r['attempt_id']) is None for r in receipts)


def test_batch_resume_api_accepts_once_and_replays_receipt(flow, monkeypatch):
    from farm.api import jobs as api
    service, runner, queue, items = eligible_group(flow)
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(api, 'runner', runner)
    assert any(route.path == '/api/jobs/resume-batch' and 'POST' in route.methods
               for route in api.router.routes)
    payload = {'items': items, 'command_id': 'batch-api-command'}
    first = api.resume_batch(payload)
    assert len(first['items']) == 2
    assert queue.qsize() == 2
    assert api.resume_batch(payload) == first
    assert queue.qsize() == 2


def test_batch_rejects_distinct_failed_sources_on_one_phone(flow):
    from dataclasses import replace
    service, original, runner, state, env, q = flow
    first = fail_original(flow)
    state['text'] = 'A'
    second = replace(original, id='123456abcdef')
    service.prepare(second)
    service.store.record_action(second.id, 0, 'confirmed', 'first-check-confirmed')
    service.store.record_action(second.id, 1, 'not_dispatched', 'before-second-tap')
    second_cp = service.store.save_checkpoint(second.id, 1, 'f' * 64)
    items = [
        {'source_job_id': original.id, 'preview_revision': first['preview_revision']},
        {'source_job_id': second.id, 'preview_revision': second_cp},
    ]
    with pytest.raises(ResumeError, match='телефон'):
        service.accept_batch(runner, {'items': items, 'command_id': 'same-phone'})
    assert q.empty()
    assert service.store.command_receipt('same-phone') is None


def test_cancelled_queued_batch_attempt_is_not_recovered(flow):
    import queue
    from farm.devices import runner as R
    service, runner, q, items = eligible_group(flow)
    receipts = service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})['items']
    cancelled = receipts[0]['attempt_id']
    assert runner.cancel(cancelled)
    assert service.store.attempt(cancelled)['state'] == 'failed'
    restarted_runner = R.Runner()
    restarted_queue = queue.Queue()
    restarted_runner._queue_for = lambda serial: restarted_queue
    recovered = resume.ResumeService(service.root).recover_delivery(restarted_runner)
    assert cancelled not in recovered
    assert recovered == [receipts[1]['attempt_id']]


def test_cancel_before_resume_begin_reports_cancellation(flow):
    from farm.context import Cancelled
    from farm.devices import runner as R
    service, runner, q, items = eligible_group(flow)
    receipt = service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})['items'][0]
    job = runner.get(receipt['attempt_id'])
    job.status = R.RUNNING  # Worker passed queue lookup but has not begun the attempt.
    assert runner.cancel(job.id)
    with pytest.raises(Cancelled):
        service.execute(job, lambda i: None)
    assert service.store.attempt(job.id)['state'] == 'failed'


@pytest.mark.parametrize('stop', ['rest', 'cancel_waiting', 'timeout', 'cancel_after_acquire'])
def test_batch_attempt_stopped_before_execute_is_not_recovered(flow, monkeypatch, stop):
    from types import SimpleNamespace
    from farm.devices.registry import registry
    from farm.devices import runner as R
    service, runner, q, items = eligible_group(flow)
    receipt = service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})['items'][0]
    job = runner.get(receipt['attempt_id'])
    if stop == 'rest':
        monkeypatch.setattr(registry, 'get', lambda serial:
                            SimpleNamespace(rest='maintenance'))
    elif stop == 'cancel_waiting':
        job._cancel.set()
        monkeypatch.setattr(registry, 'acquire', lambda *args: False)
    elif stop == 'timeout':
        monkeypatch.setattr(registry, 'acquire', lambda *args: False)
        ticks = iter([100, 221])
        monkeypatch.setattr(R.time, 'monotonic', lambda: next(ticks, 222))
    else:
        def acquire(*args):
            job._cancel.set()
            return True
        monkeypatch.setattr(registry, 'acquire', acquire)
    R._execute(job)
    assert service.store.attempt(job.id)['state'] == 'failed'
    pending = resume.ResumeService(service.root).store.recover_delivery()
    assert job.id not in [row['attempt_id'] for row in pending]


def test_batch_setup_failure_before_resume_begin_is_not_recovered(flow, monkeypatch, tmp_path):
    from farm import config
    from farm.devices import runner as R
    service, runner, q, items = eligible_group(flow)
    receipt = service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})['items'][0]
    job = runner.get(receipt['attempt_id'])
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(R, '_step_labels', lambda sc: (_ for _ in ()).throw(RuntimeError('setup failed')))
    monkeypatch.setattr(R, '_record_failure', lambda *args: None)
    R._execute(job)
    assert job.status == R.FAILED
    assert service.store.attempt(job.id)['state'] == 'failed'
    pending = resume.ResumeService(service.root).store.recover_delivery()
    assert job.id not in [row['attempt_id'] for row in pending]


@pytest.mark.parametrize('bad_items', ['wrong-type', 'duplicate', 'stale'])
def test_batch_resume_api_rejects_bad_group_without_dispatch(flow, monkeypatch, bad_items):
    import json
    from farm.api import jobs as api
    service, runner, queue, items = eligible_group(flow)
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(api, 'runner', runner)
    if bad_items == 'wrong-type':
        items = 'not-a-list'
    elif bad_items == 'duplicate':
        items = [items[0], items[0]]
    else:
        items = [{**items[0], 'preview_revision': 'stale'}, items[1]]
    response = api.resume_batch({'items': items, 'command_id': 'bad-batch'})
    assert response.status_code == 409
    assert json.loads(response.body)['command_consumed'] is False
    assert queue.empty()


def test_batch_resume_api_reports_consumed_command_on_conflict(flow, monkeypatch):
    import json
    from farm.api import jobs as api
    service, runner, queue, items = eligible_group(flow)
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(api, 'runner', runner)
    api.resume_batch({'items': items, 'command_id': 'batch-api-command'})
    response = api.resume_batch({'items': list(reversed(items)), 'command_id': 'batch-api-command'})
    assert response.status_code == 409
    assert json.loads(response.body)['command_consumed'] is True
    assert queue.qsize() == 2


def test_batch_resume_api_does_not_guess_when_receipt_is_unreadable(flow, monkeypatch):
    import json
    from farm.api import jobs as api
    service, runner, queue, items = eligible_group(flow)
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(api, 'runner', runner)
    def unavailable(*_args, **_kwargs):
        raise ResumeError('Хранилище продолжений недоступно.')
    monkeypatch.setattr(service, 'accept_batch', unavailable)
    monkeypatch.setattr(service.store, 'command_receipt', unavailable)
    response = api.resume_batch({'items': items, 'command_id': 'unknown-command'})
    assert response.status_code == 409
    assert json.loads(response.body)['command_consumed'] is None
    assert queue.empty()


def test_queue_rollback_blocks_worker_before_any_resume_action(flow, monkeypatch):
    import threading
    from types import SimpleNamespace
    from farm.devices import runner as runner_module
    service, runner, q, items = eligible_group(flow)
    runner.WORKER_IDLE = .05
    executed = []
    monkeypatch.setattr(runner_module, '_execute', lambda job: executed.append(job.id))
    worker = threading.Thread(target=runner._worker, args=('phone', q), daemon=True)
    worker.start()
    def broken_put(job_id):
        raise OSError('second queue unavailable')
    monkeypatch.setattr(runner, '_queue_for', lambda serial: q if serial == 'phone' else SimpleNamespace(put=broken_put))
    with pytest.raises(OSError, match='second queue unavailable'):
        service.accept_batch(runner, {'items': items, 'command_id': 'group-command'})
    worker.join(timeout=1)
    assert not worker.is_alive() and not executed
    receipts = service.store.command_receipt('group-command')
    assert all(service.store.attempt(r['attempt_id'])['state'] == 'failed' for r in receipts)


def test_startup_recovery_error_does_not_stop_server(monkeypatch):
    import asyncio
    from farm import server
    from farm import resume as resume_module
    from farm import task_packages
    monkeypatch.setattr(task_packages, 'get_service', lambda: None)
    events = []
    monkeypatch.setattr(server.security, 'validate_network', lambda: None)
    monkeypatch.setattr(server.registry, 'start', lambda: events.append('registry'))
    monkeypatch.setattr(server.registry, 'stop', lambda: events.append('registry-stop'))
    monkeypatch.setattr(server.net, 'start', lambda: events.append('network'))
    monkeypatch.setattr(server.net, 'stop', lambda: events.append('network-stop'))
    monkeypatch.setattr(server.scheduler, 'start', lambda: events.append('scheduler'))
    monkeypatch.setattr(server.scheduler, 'stop', lambda: events.append('scheduler-stop'))
    monkeypatch.setattr(server.tls, 'browser_url', lambda: 'https://localhost')
    def broken_recovery(runner):
        events.append('recovery')
        raise ResumeError('damaged receipt')
    monkeypatch.setattr(resume_module.service, 'recover_delivery', broken_recovery)
    async def start():
        async with server.lifespan(None):
            events.append('ready')
    asyncio.run(start())
    assert events[:4] == ['registry', 'recovery', 'network', 'scheduler']
    assert 'ready' in events


def test_failed_before_dispatch_continues_suffix_once(flow):
    service, original, runner, state, env, q = flow
    preview = fail_original(flow)
    assert preview['eligible'] and preview['boundary'] == 3
    assert [s['index'] for s in preview['remaining_steps']] == [3, 4]
    payload = {'preview_revision': preview['preview_revision'], 'command_id': 'same-command'}
    accepted = service.accept(runner, original.id, payload)
    duplicate = service.accept(runner, original.id, payload)
    assert duplicate['job_id'] == accepted['job_id'] and q.qsize() == 1
    child = runner.get(accepted['job_id'])
    service.execute(child, lambda i: None)
    assert state['taps'] == [['50', '100'], ['40', '80']]
    assert service.store.attempt(child.id)['state'] == 'confirmed'
    with pytest.raises(ResumeError): service.execute(child, lambda i: None)
    with pytest.raises(ResumeError): service.accept(runner, original.id, {**payload, 'command_id': 'different'})
    assert len(state['taps']) == 2


@pytest.mark.parametrize('drift', ['version', 'bindings', 'screen', 'bundle'])
def test_worker_rechecks_after_preview_before_dispatch(flow, monkeypatch, drift):
    service, original, runner, state, env, q = flow
    preview = fail_original(flow)
    accepted = service.accept(runner, original.id, {'preview_revision': preview['preview_revision'], 'command_id': 'cmd'})
    if drift == 'version': env['version'] = '2'
    elif drift == 'bindings': monkeypatch.setattr(resume.accounts, 'snapshot_bindings', lambda serials: {'phone': [{'id': 'changed'}]})
    elif drift == 'screen': state['text'] = 'different'
    else:
        data, _ = service.load(original.id)
        (service.bundles.root / original.id / 'snapshot' / 'safe.py').write_text('def run(ctx): pass')
    with pytest.raises((ResumeError, ValueError)):
        service.execute(runner.get(accepted['job_id']), lambda i: None)
    assert len(state['taps']) == 1
    assert service.store.attempt(accepted['job_id'])['state'] == 'failed'


def test_timeout_after_dispatch_never_creates_checkpoint(flow, monkeypatch):
    service, job, runner, state, env, q = flow
    def unknown(*args, **kwargs):
        state['taps'].append('possibly sent')
        raise TimeoutError('unknown transport outcome')
    monkeypatch.setattr(resume.adb, 'shell', unknown)
    with pytest.raises(TimeoutError): service.execute(job, lambda i: None)
    assert len(state['taps']) == 1
    assert not service.preview(job.id)['eligible']
    assert service.store.checkpoint(job.id) is None


def test_restart_consumes_accepted_attempt_without_dispatch(flow):
    service, original, runner, state, env, q = flow
    preview = fail_original(flow)
    payload = {'preview_revision': preview['preview_revision'], 'command_id': 'cmd'}
    accepted = service.accept(runner, original.id, payload)
    assert service.store.recover_interrupted() == 1
    with pytest.raises(ResumeError): service.execute(runner.get(accepted['job_id']), lambda i: None)
    assert service.accept(runner, original.id, payload)['attempt']['state'] == 'unknown'
    assert q.qsize() == 1 and len(state['taps']) == 1


def test_api_refuses_arbitrary_boundary_or_inputs(flow):
    service, original, runner, state, env, q = flow
    preview = fail_original(flow)
    for key in ['start_step', 'params', 'serial', 'operation_id']:
        with pytest.raises(ResumeError):
            service.accept(runner, original.id, {'preview_revision': preview['preview_revision'], 'command_id': 'cmd', key: 1})
    assert q.empty()


def test_runner_execution_uses_guarded_interpreter_not_python_module(flow, monkeypatch, tmp_path):
    from farm.devices import runner as R
    from farm import config
    service, job, runner, state, env, q = flow
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    monkeypatch.setattr(R.compatibility_environment, 'seal_run_environment', lambda job: None)
    monkeypatch.setattr(R, '_collect_failure_artifacts', lambda *args: None)
    monkeypatch.setattr(R, '_mark_failed_step', lambda *args: None)
    monkeypatch.setattr(R, '_record_failure', lambda *args: None)
    def forbidden(*args, **kwargs):
        pytest.fail('guarded execution must not construct context/run Python or rescue')
    monkeypatch.setattr(R, 'DeviceContext', forbidden)
    monkeypatch.setattr(job._scenario.module, 'run', forbidden)
    R._execute(job)
    assert job.status == R.FAILED and len(state['taps']) == 1
    assert job.to_dict()['resume']['enabled']
    preview = service.preview(job.id)
    result = service.accept(runner, job.id, {'preview_revision': preview['preview_revision'], 'command_id': 'worker'})
    child = runner.get(result['job_id'])
    monkeypatch.setattr(child._scenario.module, 'run', forbidden)
    R._execute(child)
    assert child.status == R.PASSED and child._resume_result == 'confirmed'
    assert len(state['taps']) == 2
    assert job.status == R.FAILED, 'suffix success must not rewrite source result'


def test_api_contract_rejects_bad_opt_in_at_creation():
    from farm.api.recorder import _parse
    from fastapi import HTTPException
    payload = recipe()
    assert _parse(payload)[0]['resume'] == {'schema': 1, 'scope': 'screen'}
    payload['steps'][1] = {'kind': 'key', 'args': {'name': 'back'}}
    with pytest.raises(HTTPException) as exc: _parse(payload)
    assert exc.value.status_code == 400


def test_checkpoint_evidence_is_durable_not_timeline(flow):
    import json
    service, job, runner, state, env, q = flow
    fail_original(flow)
    files = list((service.root / 'observations').glob('*.json'))
    assert files
    evidence = [json.loads(p.read_text()) for p in files]
    assert all(e['environment']['version'] == '1' for e in evidence)
    assert any(e['selector']['text'] == 'B' and 'text="B"' in e['xml'] for e in evidence)


def test_cancel_between_read_and_dispatch_does_not_send(flow, monkeypatch):
    service, job, runner, state, env, q = flow
    original = service._check
    def cancel_after_read(data, index):
        result = original(data, index)
        job._cancel.set()
        return result
    monkeypatch.setattr(service, '_check', cancel_after_read)
    from farm.context import Cancelled
    with pytest.raises(Cancelled): service.execute(job, lambda i: None)
    assert state['taps'] == []


def test_disabled_after_preview_never_dispatches(flow, monkeypatch):
    from farm.devices.registry import registry
    from types import SimpleNamespace
    service, job, runner, state, env, q = flow
    preview = fail_original(flow)
    payload = {'preview_revision': preview['preview_revision'], 'command_id': 'disabled'}
    result = service.accept(runner, job.id, payload)
    monkeypatch.setattr(registry, 'get', lambda serial: SimpleNamespace(online=True, enabled=False, rest=''))
    with pytest.raises(ResumeError, match='отключён'):
        service.execute(runner.get(result['job_id']), lambda i: None)
    assert len(state['taps']) == 1
    assert service.accept(runner, job.id, payload)['attempt']['state'] == 'failed'


def test_group_preparation_failure_enqueues_nothing(flow, monkeypatch):
    from farm.devices import runner as R
    service, job, runner, state, env, q = flow
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(resume.accounts, 'snapshot_bindings', lambda serials: {s: [] for s in serials})
    def device_read(serial, package):
        if serial == 'bad': raise ResumeError('second device invalid')
        return dict(env), '<hierarchy><node text="A" package="org.example" bounds="[0,0][40,40]" /></hierarchy>'
    monkeypatch.setattr(resume, 'observe', device_read)
    with pytest.raises(ResumeError, match='second device'):
        runner.submit('safe', ['good', 'bad'], _scenario=job._scenario)
    assert q.empty() and not runner.jobs


def test_group_all_prepared_before_any_queue_put(flow, monkeypatch):
    service, job, runner, state, env, q = flow
    monkeypatch.setattr(resume, 'service', service)
    monkeypatch.setattr(resume.accounts, 'snapshot_bindings', lambda serials: {s: [] for s in serials})
    observed = []
    def device_read(serial, package):
        observed.append(serial)
        assert q.empty()
        return dict(env), '<hierarchy><node text="A" package="org.example" bounds="[0,0][40,40]" /></hierarchy>'
    monkeypatch.setattr(resume, 'observe', device_read)
    monkeypatch.setattr(runner, '_prune', lambda: None)
    jobs = runner.submit('safe', ['one', 'two'], _scenario=job._scenario)
    assert observed == ['one', 'two']
    assert len(jobs) == 2 and q.qsize() == 2
    assert all(service.store.source(j.id)['serial'] == j.serial for j in jobs)


@pytest.mark.parametrize('marker', ['mResumedActivity:', 'topResumedActivity='])
@pytest.mark.parametrize('rotation_format', ['legacy', 'android17'])
def test_read_only_probe_uses_fresh_dump_and_no_recovery(monkeypatch, marker, rotation_format):
    calls = []
    def shell(serial, args, **kwargs):
        calls.append(args)
        if args == ['dumpsys', 'activity', 'activities']:
            return marker + 'ActivityRecord{123 u0 org.example/.Main t1}'
        if args == ['dumpsys', 'package', 'org.example']:
            return 'versionCode=123 minSdk=23'
        if args == ['dumpsys', 'input']:
            return ('SurfaceOrientation: 0' if rotation_format == 'legacy' else
                    'Viewport INTERNAL: displayId=-1, orientation=0, isActive=[0]')
        if args == ['dumpsys', 'display']:
            assert rotation_format == 'android17'
            return ANDROID_DISPLAY_VIEWPORT
        if args[:2] == ['uiautomator', 'dump']:
            return 'UI hierchary dumped to: ' + args[2]
        if args[0] == 'cat':
            return '<hierarchy><node /></hierarchy>'
        if args[:2] == ['rm', '-f']: return ''
        pytest.fail('unexpected screen action ' + repr(args))
    monkeypatch.setattr(resume.adb, 'shell', shell)
    monkeypatch.setattr(resume.adb, 'screen_size', lambda serial: (100, 200))
    from farm import resume_observation
    reads = []
    def hierarchy(serial):
        reads.append(serial)
        return '<hierarchy rotation="0"><node /></hierarchy>'
    monkeypatch.setattr(resume_observation, 'read_hierarchy', hierarchy)
    first, xml = resume.observe('phone', 'org.example')
    resume.observe('phone', 'org.example')
    assert reads == ['phone', 'phone']
    assert first['version'] == '123' and first['activity'] == 'org.example/.Main'
    assert calls.count(['dumpsys', 'activity', 'activities']) == 4
    assert not any(a[0] in ('uiautomator', 'input', 'cat', 'rm') for a in calls)


# Actual Android 17 emulator dumpsys display mViewports format. The input dump
# also contains historical/inactive orientation=0 entries and is NOT proof.
ANDROID_DISPLAY_VIEWPORT = "  mViewports=[DisplayViewport{type=INTERNAL, valid=true, isActive=true, displayId=0, uniqueId='local:4619827259835644672', physicalPort=0, orientation=0, densityDpi=440, xDpi=440.0, yDpi=440.0, logicalFrame=Rect(0, 0 - 1080, 2340), physicalFrame=Rect(0, 0 - 1080, 2340), deviceWidth=1080, deviceHeight=2340}]"


def test_android_default_display_orientation():
    assert resume.default_display_rotation(ANDROID_DISPLAY_VIEWPORT) == 0


@pytest.mark.parametrize('bad', [
    '',
    ANDROID_DISPLAY_VIEWPORT.replace('valid=true', 'valid=false'),
    ANDROID_DISPLAY_VIEWPORT.replace('isActive=true', 'isActive=false'),
    ANDROID_DISPLAY_VIEWPORT.replace('displayId=0', 'displayId=1'),
    ANDROID_DISPLAY_VIEWPORT.replace('orientation=0', 'orientation=1'),
    ANDROID_DISPLAY_VIEWPORT.replace('orientation=0', 'orientation=2'),
    ANDROID_DISPLAY_VIEWPORT.replace('orientation=0', 'orientation=3'),
    ANDROID_DISPLAY_VIEWPORT.replace('orientation=0', 'orientation=unknown'),
    ANDROID_DISPLAY_VIEWPORT + '\n' + ANDROID_DISPLAY_VIEWPORT,
    ANDROID_DISPLAY_VIEWPORT.replace('orientation=0', 'orientation=0, orientation=1'),
    ANDROID_DISPLAY_VIEWPORT.replace('type=INTERNAL', 'type=EXTERNAL'),
])
def test_android_default_display_unknown_ambiguous_rotated_fail_closed(bad):
    with pytest.raises(ResumeError): resume.default_display_rotation(bad)


def test_actual_guarded_failure_never_uses_recovering_artifacts(flow, monkeypatch, tmp_path):
    import json
    from farm.devices import runner as R
    from farm.devices import pool
    from farm import config
    service, job, runner, state, env, q = flow
    monkeypatch.setattr(config, 'ARTIFACTS_DIR', tmp_path / 'artifacts')
    calls = []
    def forbidden(*args, **kwargs):
        calls.append('unsafe-control-helper')
        raise RuntimeError('recovering control helper forbidden')
    for name in ('dump_hierarchy', 'screenshot', 'save_screenshot', 'logcat_tail', 'size', 'current_app'):
        monkeypatch.setattr(R.control, name, forbidden)
    monkeypatch.setattr(pool, 'reset_uiautomator', forbidden)
    recorded = []
    monkeypatch.setattr(R.dv.deviations, 'record', lambda **kwargs: recorded.append(kwargs))
    # Exercise optional step capture too: it must not indirectly connect/recover.
    job.step_shots = True
    R._execute(job)  # Actual collect/mark/report paths, no wrapper mocked away.
    assert job.status == R.FAILED
    assert job.failure_kind == 'resume_guarded'
    assert calls == []
    assert len(state['taps']) == 1
    assert service.store.checkpoint(job.id)['boundary'] == 1
    report = json.loads((tmp_path / 'artifacts' / job.id / 'report.json').read_text())
    assert all(not step.get('shot') for step in report['steps'])
    assert recorded and not recorded[0]['shot'] and not recorded[0]['obstacle_file']
    assert any('восстановления' in line for line in job.lines)


def test_environment_change_during_server_observation_is_rejected(monkeypatch):
    from farm import resume_observation
    env={'package':'org.example','activity':'org.example/.Main','version':'1','width':100,'height':200,'rotation':0}
    reads=iter([env,{**env,'version':'2'}])
    monkeypatch.setattr(resume,'_observe_environment',lambda *args:next(reads))
    monkeypatch.setattr(resume_observation,'read_hierarchy',lambda serial:'<hierarchy><node /></hierarchy>')
    with pytest.raises(ResumeError,match='изменилось'):resume.observe('phone','org.example')


def test_actual_guarded_failure_links_only_successful_raw_screenshot(flow,monkeypatch,tmp_path):
    import io,json
    from PIL import Image
    from farm import config
    from farm.devices import runner as R
    service,job,runner,state,env,q=flow
    monkeypatch.setattr(config,'ARTIFACTS_DIR',tmp_path/'artifacts')
    monkeypatch.setattr(R.dv.deviations,'record',lambda **kwargs:None)
    raw=io.BytesIO();Image.new('RGB',(100,200),'green').save(raw,format='PNG')
    captures=[]
    def capture(serial,command,timeout):captures.append(command);return raw.getvalue()
    monkeypatch.setattr(resume.adb,'exec_out',capture)
    R._execute(job)
    assert job.status==R.FAILED and captures==[['screencap','-p']]
    path=tmp_path/'artifacts'/job.id
    assert (path/'99_failure.jpg').is_file()
    report=json.loads((path/'report.json').read_text())
    assert report['steps'][-1]['shot']=='99_failure.jpg'
