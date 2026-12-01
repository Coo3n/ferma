"""Corrupt receipts and failed UI dumps must never substitute positive evidence."""
import json

import pytest

from farm.environment_requirements import EnvironmentRequirements
from farm.readiness_receipts import ReceiptStore
from test_readiness_receipts import observed


@pytest.mark.parametrize('damage', [
    'null_check', 'missing_status', 'unknown_status', 'string_age',
    'negative_age', 'infinite_age', 'nested_revision', 'stored_requirements',
])
def test_corrupt_receipt_is_unavailable_not_positive_or_exception(tmp_path, damage):
    store = ReceiptStore(tmp_path / 'receipts.sqlite3')
    req = EnvironmentRequirements(schema=1, min_api=33)
    receipt = store.save(observed(req), req)
    with store.connect() as db:
        data = json.loads(db.execute('SELECT data FROM receipts WHERE id=?', (receipt,)).fetchone()[0])
        item = data['devices']['A']
        assessment = item['requirements_check']
        if damage == 'null_check':
            assessment['checks'][0] = None
        elif damage == 'missing_status':
            del assessment['checks'][0]['status']
        elif damage == 'unknown_status':
            assessment['checks'][0]['status'] = 'corrupt'
        elif damage == 'string_age':
            item['age_ms'] = 'broken'
        elif damage == 'negative_age':
            item['age_ms'] = -1
        elif damage == 'infinite_age':
            item['age_ms'] = float('inf')
        elif damage == 'nested_revision':
            assessment['requirements_revision'] = 'different-configuration'
        else:
            data['requirements']['min_api'] = 35
        db.execute('UPDATE receipts SET data=? WHERE id=?', (json.dumps(data), receipt))
    result = store.resolve(receipt, ['A'], req.revision)
    assert result['status'] == 'unavailable'
    assert result['reason'] == 'storage_unavailable'
    assert result['devices'] == {}


def test_failed_dump_does_not_return_existing_tree(monkeypatch):
    from farm.control import diagnostics as dg
    monkeypatch.setattr(dg.u2pool, 'get', lambda _: None)
    files = {dg.DUMP_PATH: b'<hierarchy><node text="old screen"/></hierarchy>'}
    # Android can report a dump failure in stdout despite exit status zero.
    monkeypatch.setattr(dg.adb, 'shell', lambda *args, **kwargs: 'ERROR: null root node returned by UiTestAutomationBridge.')
    def read(serial, cmd, **kwargs):
        if cmd[-1] not in files:
            raise dg.adb.AdbError('No such file')
        return files[cmd[-1]]
    monkeypatch.setattr(dg.adb, 'exec_out', read)
    with pytest.raises(dg.adb.AdbError):
        dg.dump_hierarchy('synthetic')


def test_concurrent_dumps_keep_each_tree_and_clean_only_own_file(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    import threading
    from farm.control import diagnostics as dg
    monkeypatch.setattr(dg.u2pool, 'get', lambda _: None)
    files = {}
    writes = []
    lock, both_written = threading.Lock(), threading.Barrier(2)
    def shell(serial, cmd, **kwargs):
        if cmd[0] == 'rm':
            with lock:
                files.pop(cmd[-1], None)
        else:
            with lock:
                tree = f'<hierarchy><node text="screen {len(writes)}"/></hierarchy>'.encode()
                writes.append(tree)
                files[cmd[-1]] = tree
            both_written.wait(timeout=2)
        return ''
    def read(serial, cmd, **kwargs):
        with lock:
            return files[cmd[-1]]
    monkeypatch.setattr(dg.adb, 'shell', shell)
    monkeypatch.setattr(dg.adb, 'exec_out', read)
    with ThreadPoolExecutor(max_workers=2) as pool:
        calls = [pool.submit(dg.dump_hierarchy, 'synthetic') for _ in range(2)]
        trees = {call.result(timeout=3) for call in calls}
    assert trees == {'<hierarchy><node text="screen 0"/></hierarchy>',
                     '<hierarchy><node text="screen 1"/></hierarchy>'}
    assert files == {}


def test_cleanup_failure_does_not_discard_collected_tree(monkeypatch):
    from farm.control import diagnostics as dg
    monkeypatch.setattr(dg.u2pool, 'get', lambda _: None)
    def shell(serial, cmd, **kwargs):
        if cmd[0] == 'rm':
            raise dg.adb.AdbError('device disconnected after collection')
        return ''
    monkeypatch.setattr(dg.adb, 'shell', shell)
    monkeypatch.setattr(dg.adb, 'exec_out', lambda *args, **kwargs: b'<hierarchy/>')
    assert dg.dump_hierarchy('synthetic') == '<hierarchy/>'
