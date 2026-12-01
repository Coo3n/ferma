"""Prepare-only successor drafts and provenance boundaries, without devices."""
import copy
import csv
import importlib
import io

import pytest
from test_task_packages import service, payload, accept
from test_task_assets import upload, asset_preview


def prepare(svc, package, **extra):
    return svc.prepare_remainder(package['package_id'], {
        'scenario': 'fixed', 'manifest_revision': package['manifest_revision'], **extra})


def fixed_scenario(sc, monkeypatch):
    from farm import scenarios
    from pathlib import Path
    path = Path(sc.path).with_name('fixed.py')
    path.write_text(Path(sc.path).read_text())
    fixed = scenarios._load_file(path)
    monkeypatch.setattr(scenarios, 'get', lambda key: {'sample': sc, 'fixed': fixed}.get(key))
    return fixed


def add_attempt(svc, pid, row_id, status='pending'):
    manifest, revision, _, _ = svc.store.get(pid)
    attempt = {'row_id': row_id, 'attempt': 1, 'job_id': 'synthetic-'+row_id,
               'status': status, 'phase': 'terminal', 'scenario_entered': True,
               'clean_trial': False, 'error': '', 'outcome_evidence': 'needs_review'}
    svc.store.claim(manifest, revision, [attempt], 'synthetic-'+row_id, row_id, {})


def test_prepare_fourteen_of_twenty_uses_attempts_not_pending_status(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    result = accept(svc, svc.preview(payload('phone;text;count\n' + '\n'.join(
        f'A;text {i};2' for i in range(20)))))
    for i, status in enumerate(['passed', 'unknown', 'failed', 'pending', 'cancelled'], 2):
        add_attempt(svc, result['package_id'], str(i), status)
    before = copy.deepcopy(svc.store.get(result['package_id']))
    old_previews = copy.deepcopy(svc.previews)
    response = prepare(svc, result)
    assert response['launched'] is False
    assert response['counts'] == {'total': 20, 'included': 14, 'excluded': 6}
    assert [r['source_row_id'] for r in response['draft']['rows']] == [str(i) for i in range(7, 21)]
    assert response['excluded'][4]['reason'] == 'attempted'
    assert response['excluded'][2]['reason'] == 'unknown'
    for draft, source in zip(response['draft']['rows'], before[0]['rows'][6:]):
        for name in ('serial', 'account_id', 'account_bindings', 'params', 'files'):
            assert draft[name] == source[name]
    assert response['validation']['valid']
    assert 'preview_id' not in response['validation']
    assert svc.store.get(result['package_id']) == before
    assert svc.previews == old_previews
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


def test_assets_and_lineage_round_trip_and_new_trial_is_explicit(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    meta = upload(svc.assets)
    source = accept(svc, asset_preview(svc, meta))
    prepared = prepare(svc, source)
    draft = prepared['draft']
    assert draft['rows'][0]['files'][0]['id'] == meta['id']
    assert draft['assets'] == {meta['name']: meta['id']}
    preview = svc.preview(draft)
    assert preview['valid']
    assert len(runner.jobs) == 1
    successor = accept(svc, preview, 'explicit-successor')
    stored = svc.store.get(successor['package_id'])[0]
    assert stored['source_lineage'] == draft['remainder_source']
    assert stored['rows'][0]['source_row_id'] == '2'
    assert stored['rows'][0]['files'][0]['id'] == meta['id']
    assert svc.get(successor['package_id'])['source_lineage'] == draft['remainder_source']
    assert len(runner.jobs) == 2


def test_schema_removed_field_and_binding_drift_are_blocking_without_dropping_rows(tmp_path, monkeypatch):
    from farm import accounts
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed = fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    fixed.params = {'text': {'required': True}, 'new_required': {'required': True}}
    monkeypatch.setattr(accounts, '_items', [{'id': 'changed', 'serial': 'B', 'platform': 'vk', 'status': 'active'}])
    prepared = prepare(svc, source)
    assert prepared['counts']['included'] == 1
    assert prepared['draft']['rows'][0]['params']['count'] == 2
    validation = prepared['validation']
    assert not validation['valid'] and len(validation['rows']) == 1
    columns = {e['column'] for e in validation['errors'] + validation['rows'][0]['errors']}
    assert {'param:count', 'param:new_required', 'account_id'} <= columns
    assert len(runner.jobs) == 1


@pytest.mark.parametrize('when', ['after_prepare', 'after_preview'])
def test_new_source_attempt_blocks_preview_or_accept(tmp_path, monkeypatch, when):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    draft = prepare(svc, source)['draft']
    preview = svc.preview(draft) if when == 'after_preview' else None
    add_attempt(svc, source['package_id'], '2')
    with pytest.raises(module.PackageError, match='исходн|Исходн|остат'):
        if preview:
            accept(svc, preview, 'must-not-launch')
        else:
            svc.preview(draft)
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


@pytest.mark.parametrize('mutation', ['serial', 'asset', 'omit', 'duplicate', 'revision'])
def test_untrusted_lineage_cannot_change_exact_receivers_assets_or_source_set(tmp_path, monkeypatch, mutation):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    meta = upload(svc.assets)
    source = accept(svc, asset_preview(svc, meta))
    draft = prepare(svc, source)['draft']
    if mutation == 'serial':
        draft['csv'] = draft['csv'].replace('B,', 'A,')
    elif mutation == 'asset':
        other = upload(svc.assets, data=b'other')
        draft['assets'][meta['name']] = other['id']
    elif mutation == 'omit':
        draft['remainder_source']['row_ids'] = []
    elif mutation == 'duplicate':
        draft['remainder_source']['row_ids'] *= 2
    else:
        draft['remainder_source']['manifest_revision'] = 'wrong'
    with pytest.raises(module.PackageError):
        svc.preview(draft)
    assert len(runner.jobs) == 1


def test_missing_source_and_explicit_new_scenario_and_empty_remainder(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1')))
    with pytest.raises(module.PackageError):
        prepare(svc, source, scenario=None)
    with pytest.raises(module.PackageError) as error:
        svc.prepare_remainder('absent', {'scenario': 'fixed', 'manifest_revision': 'x'})
    assert error.value.status == 404
    result = prepare(svc, source)
    assert result['counts'] == {'total': 1, 'included': 0, 'excluded': 1}
    assert not result['validation']['valid'] and result['validation']['errors']
    assert len(runner.jobs) == 1


def test_prepare_does_not_evict_full_preview_cache_and_invalid_asset_stays_visible(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    meta = upload(svc.assets)
    source = accept(svc, asset_preview(svc, meta))
    template = copy.deepcopy(next(iter(svc.previews.values())))
    svc.previews = {str(i): copy.deepcopy(template) for i in range(100)}
    before = copy.deepcopy(svc.previews)
    (svc.assets.root / meta['id']).unlink()
    result = prepare(svc, source)
    assert result['counts']['included'] == 1 and len(result['draft']['rows']) == 1
    assert not result['validation']['valid']
    assert result['draft']['rows'][0]['files'][0]['id'] == meta['id']
    assert svc.previews == before
    assert len(runner.jobs) == 1


def test_edited_scalar_params_remain_reviewable_and_source_is_immutable(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    before = copy.deepcopy(svc.store.get(source['package_id']))
    draft = prepare(svc, source)['draft']
    draft['csv'] = draft['csv'].replace('second', 'repaired')
    preview = svc.preview(draft)
    assert preview['valid'] and preview['rows'][0]['params_preview']['text'] == 'repaired'
    assert svc.store.get(source['package_id']) == before


def test_prepare_api_returns_draft_without_a_launch_token(tmp_path, monkeypatch):
    import asyncio
    import json
    from fastapi import FastAPI
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    api = importlib.import_module('farm.api.task_packages')
    monkeypatch.setattr(api, 'get_service', lambda: svc)
    app = FastAPI()
    app.include_router(api.router)
    async def request():
        messages = []
        async def receive():
            return {'type': 'http.request', 'more_body': False, 'body': json.dumps({
                'scenario': 'fixed', 'manifest_revision': source['manifest_revision']}).encode()}
        async def send(message):
            messages.append(message)
        path = '/api/task-packages/'+source['package_id']+'/prepare-remainder'
        await app({'type': 'http', 'method': 'POST', 'path': path, 'query_string': b'',
                   'headers': [(b'content-type', b'application/json')]}, receive, send)
        return messages
    messages = asyncio.run(request())
    assert messages[0]['status'] == 200
    response = json.loads(b''.join(m.get('body', b'') for m in messages))
    assert response['validation']['valid'] and response['launched'] is False
    assert 'preview_id' not in response['validation']
    assert response['draft']['remainder_source']['row_ids'] == ['2']
    assert len(runner.jobs) == 1 and svc.store.package_count() == 1


def test_source_cancellation_after_preparation_requires_fresh_draft(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    draft = prepare(svc, source)['draft']
    svc.command(source['package_id'], 'cancel', {
        'command_id': 'cancel-source', 'manifest_revision': source['manifest_revision']})
    with pytest.raises(module.PackageError):
        svc.preview(draft)
    fresh = prepare(svc, source)
    assert fresh['validation']['valid']
    assert fresh['validation']['rows'][0]['source_row_id'] == '2'


def test_two_successors_cannot_claim_same_remainder(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    draft = prepare(svc, source)['draft']
    first, second = svc.preview(draft), svc.preview(draft)
    successor = accept(svc, first, 'successor-one')
    with pytest.raises(module.PackageError):
        accept(svc, second, 'successor-two')
    assert len(runner.jobs) == 2 and svc.store.package_count() == 2
    from farm.task_package_store import RemainderConflict
    forged = copy.deepcopy(svc.store.get(successor['package_id'])[0])
    forged['package_id'] = 'another-successor'
    with pytest.raises(RemainderConflict):
        svc.store.claim(forged, 'another-revision', [], 'another-command', 'another', {}, create=True)
    assert svc.store.get('another-successor') is None
    repeated = prepare(svc, source)
    assert repeated['counts']['included'] == 0
    assert repeated['excluded'][1]['reason'] == 'transferred'
    assert repeated['excluded'][1]['successor_package_id'] == successor['package_id']


def test_source_enqueue_is_blocked_durably_after_successor_accept(tmp_path, monkeypatch):
    from test_task_package_waves import finish
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    finish(svc, runner, source['jobs'][0])
    draft = prepare(svc, source)['draft']
    successor = accept(svc, svc.preview(draft), 'successor')
    detail = svc.get(source['package_id'])
    assert not detail['can_start']
    assert detail['rows'][1]['transferred_to_package_id'] == successor['package_id']
    with pytest.raises(module.PackageError):
        svc.command(source['package_id'], 'start', {'manifest_revision': source['manifest_revision'], 'command_id': 'source-start'})
    # The database gate also rejects callers that bypass the service/read guard.
    from farm.task_package_store import RemainderConflict, TaskPackageStore
    store = TaskPackageStore(svc.store.path)
    manifest, revision, _, _ = store.get(source['package_id'])
    with pytest.raises(RemainderConflict):
        store.claim(manifest, revision, [{'row_id': '2', 'attempt': 1, 'job_id': 'forbidden', 'status': 'queued'}], 'forbidden', 'f', {})
    assert len(svc.store.get(source['package_id'])[3]) == 1
    assert svc.store.package_count() == 2 and len(runner.jobs) == 2


def test_source_attempt_racing_with_successor_claim_rolls_back(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    preview = svc.preview(prepare(svc, source)['draft'])
    original_claim = svc.store.claim
    def race(manifest, revision, attempts, *args, **kwargs):
        if kwargs.get('create') and manifest.get('source_lineage'):
            source_manifest, source_revision, _, _ = svc.store.get(source['package_id'])
            original_claim(source_manifest, source_revision,
                [{'row_id': '2', 'attempt': 1, 'job_id': 'racing', 'status': 'queued'}], 'racing', 'racing', {})
        return original_claim(manifest, revision, attempts, *args, **kwargs)
    monkeypatch.setattr(svc.store, 'claim', race)
    with pytest.raises(module.PackageError):
        accept(svc, preview, 'racing-successor')
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


@pytest.mark.parametrize('finish_before_transfer', [True, False])
def test_transferred_source_releases_bundle_and_capacity(tmp_path, monkeypatch, finish_before_transfer):
    from test_task_package_waves import finish
    from farm.devices.runner import Runner
    from farm.task_package_store import TaskPackageStore
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    monkeypatch.setattr(module, 'MAX_LIVE_BUNDLES', 2)
    for index in range(2):
        source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')), 'source-'+str(index))
        if finish_before_transfer:
            finish(svc, runner, source['jobs'][0])
        successor = accept(svc, svc.preview(prepare(svc, source)['draft']), 'successor-'+str(index))
        if not finish_before_transfer:
            assert source['package_id'] in svc.bundles
            finish(svc, runner, source['jobs'][0])
        assert source['package_id'] not in svc.bundles
        assert svc.get(source['package_id'])['snapshot_state'] == 'completed'
        finish(svc, runner, successor['jobs'][0])
        assert not svc.bundles
    recovered = module.TaskPackages(TaskPackageStore(svc.store.path), Runner())
    assert recovered.get(source['package_id'])['snapshot_state'] == 'completed'
    assert prepare(recovered, source)['counts']['included'] == 0


@pytest.mark.parametrize('state', ['queued', 'running', 'unknown', 'retryable'])
def test_transfer_preserves_bundle_for_unresolved_source_attempt(tmp_path, monkeypatch, state):
    from test_task_package_waves import finish
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    if state == 'running':
        job = runner.get(source['jobs'][0]['id'])
        svc.before_job(job)
        job.status = 'running'
    elif state in ('unknown', 'retryable'):
        finish(svc, runner, source['jobs'][0], status='unknown' if state == 'unknown' else 'failed', entered=state == 'unknown')
    accept(svc, svc.preview(prepare(svc, source)['draft']), 'successor')
    assert source['package_id'] in svc.bundles
    assert svc.get(source['package_id'])['snapshot_state'] == 'available'
    if state == 'retryable':
        retry = svc.command(source['package_id'], 'retry-failed', {
            'manifest_revision': source['manifest_revision'], 'command_id': 'retry-source'})
        assert len(retry['jobs']) == 1


def test_failed_successor_claim_does_not_release_source(tmp_path, monkeypatch):
    from test_task_package_waves import finish
    from farm.task_package_store import RemainderConflict
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    finish(svc, runner, source['jobs'][0])
    preview = svc.preview(prepare(svc, source)['draft'])
    def reject_claim(*args, **kwargs):
        raise RemainderConflict('Synthetic pre-commit conflict')
    monkeypatch.setattr(svc.store, 'claim', reject_claim)
    with pytest.raises(module.PackageError):
        accept(svc, preview, 'successor')
    assert source['package_id'] in svc.bundles
    assert not svc.store.remainder_claims(source['package_id'])
    assert svc.get(source['package_id'])['can_start']
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


@pytest.mark.parametrize('original_spec, original_value, repaired_spec', [
    ({'type': 'string'}, '', {'type': 'string', 'default': 'CHANGED'}),
    ({'type': 'string', 'default': ''}, '', {'type': 'string', 'default': 'CHANGED'}),
    ({'type': 'string'}, '123', {'type': 'int'}),
])
def test_original_scalar_conversion_cannot_be_bypassed_by_preview_or_edits(
        tmp_path, monkeypatch, original_spec, original_value, repaired_spec):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    sc.params['optional'] = original_spec
    data = payload('phone;text;count;optional\nA;first;1;' + original_value +
                   '\nB;second;2;' + original_value)
    data['mapping']['optional'] = 'param:optional'
    source = accept(svc, svc.preview(data))
    fixed = fixed_scenario(sc, monkeypatch)
    fixed.params['optional'] = repaired_spec
    prepared = prepare(svc, source)
    assert not prepared['validation']['valid']
    for edit in (False, True):
        draft = copy.deepcopy(prepared['draft'])
        if edit:
            # Editing another scalar or the converted scalar cannot approve a
            # schema-level implicit conversion of the immutable source data.
            rows = list(csv.reader(io.StringIO(draft['csv'])))
            rows[1][rows[0].index('param:optional')] = '456'
            out = io.StringIO(newline='')
            csv.writer(out).writerows(rows)
            draft['csv'] = out.getvalue()
        checked = svc.preview(draft)
        assert not checked['valid']
        assert any('Исправьте схему' in error['message']
                   for error in checked['rows'][0]['errors'])
        with pytest.raises(module.PackageError):
            accept(svc, checked, 'must-not-convert-' + str(edit))
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


def test_original_scalar_conversion_rechecked_at_accept(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    sc.params['optional'] = {'type': 'string'}
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    fixed = fixed_scenario(sc, monkeypatch)
    fixed.params['optional'] = {'type': 'string'}
    draft = prepare(svc, source)['draft']
    checked = svc.preview(draft)
    assert checked['valid']
    fixed.params['optional'] = {'type': 'string', 'default': 'CHANGED'}
    with pytest.raises(module.PackageError):
        accept(svc, checked, 'must-not-convert-after-preview')
    assert svc.store.package_count() == 1 and len(runner.jobs) == 1


def test_compatible_remainder_schema_still_allows_manual_scalar_edits(tmp_path, monkeypatch):
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    draft = prepare(svc, source)['draft']
    rows = list(csv.reader(io.StringIO(draft['csv'])))
    rows[1][rows[0].index('param:text')] = 'manually edited'
    rows[1][rows[0].index('param:count')] = '4'
    out = io.StringIO(newline='')
    csv.writer(out).writerows(rows)
    draft['csv'] = out.getvalue()
    checked = svc.preview(draft)
    assert checked['valid']
    assert checked['rows'][0]['params_preview']['text'] == 'manually edited'
    assert checked['rows'][0]['params_preview']['count'] == 4
    successor = accept(svc, checked, 'explicit-manual-edit')
    assert svc.store.get(successor['package_id'])[0]['rows'][0]['params']['count'] == 4
    assert len(runner.jobs) == 2


@pytest.mark.parametrize('cancelled', [False, True])
def test_transfer_summary_separates_handed_off_rows_in_detail_and_list(tmp_path, monkeypatch, cancelled):
    from test_task_package_waves import finish
    svc, runner, sc, module = service(tmp_path, monkeypatch)
    fixed_scenario(sc, monkeypatch)
    source = accept(svc, svc.preview(payload('phone;text;count\nA;first;1\nB;second;2')))
    finish(svc, runner, source['jobs'][0])
    if cancelled:
        svc.command(source['package_id'], 'cancel', {
            'command_id': 'cancel-source', 'manifest_revision': source['manifest_revision']})
    successor = accept(svc, svc.preview(prepare(svc, source)['draft']), 'next')
    result = svc.get(source['package_id'])
    expected = {'version': 1, 'total_rows': 1, 'pending_rows': 0 if cancelled else 1,
                'attention_rows': 1 if cancelled else 0,
                'successor_package_ids': [successor['package_id']]}
    assert result['transfer_summary'] == expected
    assert result['next_wave_count'] == 0 and result['next_wave_row_ids'] == []
    assert result['can_start'] is False
    assert next(item for item in svc.list() if item['package_id'] == source['package_id'])['transfer_summary'] == expected
    assert len(runner.jobs) == 2
