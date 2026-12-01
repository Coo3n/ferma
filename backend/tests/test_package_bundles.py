"""Durable snapshots preserve accepted bytes without loading code on inspection."""
import json
from pathlib import Path

import pytest
from farm import execution, scenarios


def bundle_store(root):
    from farm.package_bundles import BundleStore
    return BundleStore(root)


def frozen_fixture(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    marker = tmp_path / 'imports.txt'
    (source / 'main.py').write_text(
        'from pathlib import Path\n'
        f'with Path({str(marker)!r}).open("a") as out: out.write("import\\n")\n'
        'def run(ctx):\n'
        '    import helper\n'
        '    return helper.read()\n')
    (source / 'helper.py').write_text(
        'from pathlib import Path\n'
        'def read(): return "accepted:" + Path(__file__).with_name("data.txt").read_text()\n')
    (source / 'child.py').write_text('def run(ctx): return "child accepted"\n')
    (source / 'data.txt').write_text('asset accepted')
    frozen = execution.freeze(scenarios._load_file(source / 'main.py'))
    marker.unlink()
    return source, marker, frozen


def test_reopened_store_restores_exact_private_dependencies_and_assets(tmp_path):
    source, marker, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg-1', frozen)
    accepted_revision = frozen.execution_revision
    accepted_bundle = frozen.execution_bundle_revision
    frozen.execution_scenarios.release()
    (source / 'main.py').write_text('def run(ctx): return "changed main"\n')
    (source / 'helper.py').write_text('def read(): return "changed helper"\n')
    (source / 'child.py').write_text('def run(ctx): return "changed child"\n')
    (source / 'data.txt').write_text('changed asset')
    reopened = bundle_store(tmp_path / 'bundles')
    assert reopened.available('pkg-1', descriptor)
    assert not marker.exists(), 'inspection must not import accepted code'
    restored = reopened.restore('pkg-1', descriptor)
    second = reopened.restore('pkg-1', descriptor)
    try:
        assert marker.read_text() == 'import\nimport\n'
        assert restored.execution_revision == accepted_revision
        assert restored.execution_bundle_revision == accepted_bundle
        assert restored.module.run(None) == 'accepted:asset accepted'
        assert restored.execution_scenarios.get('child').module.run(None) == 'child accepted'
        assert restored.module.__name__ != second.module.__name__
        restored.execution_scenarios.release()
        assert second.module.run(None) == 'accepted:asset accepted'
        reopened.remove('pkg-1')
        assert not reopened.available('pkg-1', descriptor)
        assert second.module.run(None) == 'accepted:asset accepted'
    finally:
        restored.execution_scenarios.release()
        second.execution_scenarios.release()


@pytest.mark.parametrize('damage', ['corrupt', 'missing', 'extra', 'file_symlink', 'dir_symlink'])
def test_damage_rejected_before_root_import(tmp_path, damage):
    _, marker, frozen = frozen_fixture(tmp_path)
    root = tmp_path / 'bundles'
    store = bundle_store(root)
    descriptor = store.save('pkg', frozen)
    snapshot = root / 'pkg' / 'snapshot'
    data = snapshot / 'data.txt'
    if damage == 'corrupt':
        data.write_text('broken')
    elif damage == 'missing':
        data.unlink()
    elif damage == 'extra':
        (snapshot / 'unexpected.py').write_text('raise RuntimeError("never load")')
    elif damage == 'file_symlink':
        external = tmp_path / 'external.txt'
        external.write_bytes(data.read_bytes())
        data.unlink()
        data.symlink_to(external)
    else:
        snapshot.rename(root / 'moved')
        snapshot.symlink_to(root / 'moved', target_is_directory=True)
    assert not store.available('pkg', descriptor)
    with pytest.raises(ValueError):
        store.restore('pkg', descriptor)
    assert not marker.exists()


@pytest.mark.parametrize('field,value', [
    ('root_key', '../outside'), ('package_id', 'other'), ('schema', 99),
    ('bundle_revision', '0' * 64), ('execution_revision', '0' * 64),
    ('inventory_sha256', '0' * 64),
])
def test_descriptor_binding_rejects_tampering(tmp_path, field, value):
    _, marker, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    descriptor[field] = value
    assert not store.available('pkg', descriptor)
    with pytest.raises(ValueError):
        store.restore('pkg', descriptor)
    assert not marker.exists()


@pytest.mark.parametrize('package_id', ['../escape', '/absolute', '.', '', 'a/b', 'a\\b'])
def test_package_path_validation_and_readonly_missing_store(tmp_path, package_id):
    root = tmp_path / 'absent'
    store = bundle_store(root)
    assert not store.available(package_id, {})
    with pytest.raises(ValueError):
        store.restore(package_id, {})
    with pytest.raises(ValueError):
        store.remove(package_id)
    assert not root.exists()


def test_snapshot_save_is_idempotent_and_does_not_replace_accepted_bytes(tmp_path):
    source, _, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    first = store.save('pkg', frozen)
    assert store.save('pkg', frozen) == first
    (source / 'data.txt').write_text('newer')
    newer = execution.freeze(scenarios._load_file(source / 'main.py'))
    with pytest.raises(ValueError):
        store.save('pkg', newer)
    restored = store.restore('pkg', first)
    assert restored.module.run(None) == 'accepted:asset accepted'


def test_bounded_snapshot_rejects_before_publishing(tmp_path, monkeypatch):
    from farm import package_bundles
    _, _, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    monkeypatch.setattr(package_bundles, 'MAX_BYTES', 10)
    with pytest.raises(ValueError):
        store.save('pkg', frozen)
    assert not (tmp_path / 'bundles' / 'pkg').exists()


def test_inventory_traversal_rejected_even_with_matching_metadata_hash(tmp_path):
    import hashlib
    _, marker, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    path = tmp_path / 'bundles' / 'pkg' / 'inventory.json'
    inventory = json.loads(path.read_text())
    inventory['files']['../outside.py'] = inventory['files'].pop('main.py')
    raw = json.dumps(inventory).encode()
    path.write_bytes(raw)
    descriptor['inventory_sha256'] = hashlib.sha256(raw).hexdigest()
    assert not store.available('pkg', descriptor)
    with pytest.raises(ValueError):
        store.restore('pkg', descriptor)
    assert not marker.exists()


def test_empty_resource_directories_survive_recovery(tmp_path):
    source, _, frozen = frozen_fixture(tmp_path)
    (source / 'empty_resource').mkdir()
    frozen = execution.freeze(scenarios._load_file(source / 'main.py'))
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    restored = store.restore('pkg', descriptor)
    assert (restored.execution_scenarios.directory / 'empty_resource').is_dir()


def test_failure_during_publication_leaves_no_available_partial_bundle(tmp_path, monkeypatch):
    from farm import package_bundles
    _, _, frozen = frozen_fixture(tmp_path)
    root = tmp_path / 'bundles'
    store = bundle_store(root)
    original = package_bundles._write
    def interrupted(path, raw):
        original(path, raw)
        raise OSError('simulated disk failure')
    monkeypatch.setattr(package_bundles, '_write', interrupted)
    with pytest.raises(ValueError):
        store.save('pkg', frozen)
    assert list(root.iterdir()) == []


def test_rejects_mutation_of_already_frozen_bytes(tmp_path):
    _, _, frozen = frozen_fixture(tmp_path)
    (frozen.execution_scenarios.directory / 'data.txt').write_text('post-freeze mutation')
    store = bundle_store(tmp_path / 'bundles')
    with pytest.raises(ValueError):
        store.save('pkg', frozen)
    assert not (tmp_path / 'bundles' / 'pkg').exists()


@pytest.mark.parametrize('limit,value', [('MAX_FILES', 1), ('MAX_FILE_BYTES', 2)])
def test_limits_reject_save_and_existing_archive(tmp_path, monkeypatch, limit, value):
    from farm import package_bundles
    _, marker, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    monkeypatch.setattr(package_bundles, limit, value)
    assert not store.available('pkg', descriptor)
    with pytest.raises(ValueError):
        store.restore('pkg', descriptor)
    with pytest.raises(ValueError):
        store.save('new-pkg', frozen)
    assert not marker.exists()
    assert not (tmp_path / 'bundles' / 'new-pkg').exists()


def test_save_rejects_symlink_in_frozen_source(tmp_path):
    source, _, frozen = frozen_fixture(tmp_path)
    path = frozen.execution_scenarios.directory / 'data.txt'
    path.unlink()
    path.symlink_to(source / 'data.txt')
    with pytest.raises(ValueError):
        bundle_store(tmp_path / 'bundles').save('pkg', frozen)


def test_unchanged_availability_avoids_rereading_bytes_but_corruption_invalidates_cache(tmp_path, monkeypatch):
    from farm import package_bundles
    _, marker, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    reads = []
    original = package_bundles._read
    def counted(path, limit):
        reads.append(path)
        return original(path, limit)
    monkeypatch.setattr(package_bundles, '_read', counted)
    assert store.available('pkg', descriptor)
    assert reads
    reads.clear()
    assert store.available('pkg', descriptor)
    assert reads == []
    data = tmp_path / 'bundles' / 'pkg' / 'snapshot' / 'data.txt'
    data.write_text('broken')
    assert not store.available('pkg', descriptor)
    assert reads
    assert not marker.exists()


def test_nested_resource_names_use_original_execution_digest_order(tmp_path):
    source, _, _ = frozen_fixture(tmp_path)
    (source / 'data').mkdir()
    (source / 'data' / 'nested.txt').write_text('nested shared')
    (source / 'main_assets' / 'nested').mkdir(parents=True)
    (source / 'main_assets' / 'nested' / 'value.txt').write_text('nested asset')
    (source / 'main_assets' / 'nested.txt').write_text('flat asset')
    frozen = execution.freeze(scenarios._load_file(source / 'main.py'))
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    restored = store.restore('pkg', descriptor)
    assert restored.execution_revision == frozen.execution_revision
    assert restored.execution_bundle_revision == frozen.execution_bundle_revision
    assert restored.module.run(None) == 'accepted:asset accepted'


def test_full_package_list_second_pass_does_not_reread_archives(tmp_path, monkeypatch):
    from farm import package_bundles
    _, _, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptors = [(f'pkg-{index}', store.save(f'pkg-{index}', frozen)) for index in range(100)]
    for package_id, descriptor in descriptors:
        assert store.available(package_id, descriptor)
    reads = []
    original = package_bundles._read
    def counted(path, limit):
        reads.append(path)
        return original(path, limit)
    monkeypatch.setattr(package_bundles, '_read', counted)
    for package_id, descriptor in descriptors:
        assert store.available(package_id, descriptor)
    assert reads == []


@pytest.mark.parametrize('mode', [0o755, 0o6755])
def test_restored_helper_remains_executable_without_special_permissions(tmp_path, mode):
    import stat
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'main.py').write_text(
        'from pathlib import Path\nimport subprocess\n'
        'def run(ctx):\n'
        '    return subprocess.check_output([str(Path(__file__).with_name("helper.sh"))], text=True).strip()\n')
    helper = source / 'helper.sh'
    helper.write_text('#!/bin/sh\nprintf accepted\n')
    helper.chmod(mode)
    frozen = execution.freeze(scenarios._load_file(source / 'main.py'))
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    restored = store.restore('pkg', descriptor)
    recovered = restored.execution_scenarios.directory / 'helper.sh'
    assert stat.S_IMODE(recovered.stat().st_mode) == 0o755
    assert restored.module.run(None) == 'accepted'


def test_existing_schema1_inventory_without_modes_still_restores(tmp_path):
    import hashlib
    _, _, frozen = frozen_fixture(tmp_path)
    root = tmp_path / 'bundles'
    store = bundle_store(root)
    descriptor = store.save('pkg', frozen)
    path = root / 'pkg' / 'inventory.json'
    inventory = json.loads(path.read_text())
    for info in inventory['files'].values():
        info.pop('mode', None)
    raw = json.dumps(inventory).encode()
    path.write_bytes(raw)
    descriptor['inventory_sha256'] = hashlib.sha256(raw).hexdigest()
    reopened = bundle_store(root)
    assert reopened.available('pkg', descriptor)
    restored = reopened.restore('pkg', descriptor)
    assert restored.module.run(None) == 'accepted:asset accepted'


def test_other_package_creation_does_not_invalidate_verified_archive(tmp_path, monkeypatch):
    from farm import package_bundles
    _, _, frozen = frozen_fixture(tmp_path)
    store = bundle_store(tmp_path / 'bundles')
    descriptor = store.save('pkg', frozen)
    assert store.available('pkg', descriptor)
    store.save('unrelated', frozen)
    reads = []
    original = package_bundles._read
    def counted(path, limit):
        reads.append(path)
        return original(path, limit)
    monkeypatch.setattr(package_bundles, '_read', counted)
    assert store.available('pkg', descriptor)
    assert reads == []


@pytest.mark.parametrize('mode', [0o4755, -1, True, '755'])
def test_invalid_inventory_permissions_rejected_before_import(tmp_path, mode):
    import hashlib
    _, marker, frozen = frozen_fixture(tmp_path)
    root = tmp_path / 'bundles'
    store = bundle_store(root)
    descriptor = store.save('pkg', frozen)
    path = root / 'pkg' / 'inventory.json'
    inventory = json.loads(path.read_text())
    inventory['files']['main.py']['mode'] = mode
    raw = json.dumps(inventory).encode()
    path.write_bytes(raw)
    descriptor['inventory_sha256'] = hashlib.sha256(raw).hexdigest()
    assert not store.available('pkg', descriptor)
    with pytest.raises(ValueError):
        store.restore('pkg', descriptor)
    assert not marker.exists()
