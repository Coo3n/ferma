"""Accepted jobs and trial followers must not run subsequently edited code/assets."""
from pathlib import Path
from types import SimpleNamespace

import pytest
from farm import config, scenarios
from farm.devices import runner as R


@pytest.mark.parametrize("trial", [False, True])
def test_accepted_execution_survives_source_and_asset_edits(monkeypatch, tmp_path, trial):
    source = tmp_path / "scenarios"
    source.mkdir()
    assets = source / "demo_assets"
    assets.mkdir()
    output = tmp_path / "result.txt"
    monkeypatch.setattr(config, "SCENARIOS_DIR", source)
    monkeypatch.setattr(config, "ARTIFACTS_DIR", tmp_path / "artifacts")
    monkeypatch.setattr(R.registry, "get", lambda s: SimpleNamespace(name=s, online=True, rest=""))
    monkeypatch.setattr(R.registry, "acquire", lambda *a: True)
    monkeypatch.setattr(R.registry, "release", lambda *a: None)
    monkeypatch.setattr(R.control, "clear_logcat", lambda *a: None)
    monkeypatch.setattr(R, "_finish_timeline", lambda *a: None)
    r = R.Runner()
    monkeypatch.setattr(r, "_queue_for", lambda s: SimpleNamespace(put=lambda jid: None))

    def save(value):
        (source / "demo.py").write_text(
            'from pathlib import Path\nPARAMS={"out":{"default":""}}\n'
            'def run(ctx):\n'
            '    asset=Path(__file__).with_name("demo_assets")/"value.txt"\n'
            f'    Path(ctx.params["out"]).write_text({value!r}+asset.read_text())\n')
        (assets / "value.txt").write_text(value)
        scenarios.invalidate("demo")

    save("old")
    if trial:
        jobs, plan = r.submit_trial("demo", ["A", "B"], {"out": str(output)})
        R._execute(jobs[0])
        assert jobs[0].status == R.PASSED
        save("new")
        r._trial_settle(jobs[0])
        job = next(j for j in r.jobs.values() if j.serial == "B")
    else:
        job = r.submit("demo", ["A"], {"out": str(output)})[0]
        save("new")
    R._execute(job)
    assert job.status == R.PASSED, job.error
    assert output.read_text() == "oldold"


def test_report_before_first_step_keeps_execution_identity(tmp_path, monkeypatch):
    import json
    from farm import report
    monkeypatch.setattr(R, '_app_version', lambda job: None)
    job = R.Job('j', 'demo', 'Demo', 'A', 'Phone', {})
    job._scenario = SimpleNamespace(execution_revision='a' * 64)
    job.status = R.FAILED
    job.error = 'failed before first step'
    R._finish_timeline(job, tmp_path)
    saved = json.loads((tmp_path / 'report.json').read_text())
    assert saved['execution_revision'] == 'a' * 64
    assert saved['steps'] == []
    assert saved['error'] == job.error
    assert 'a' * 64 in report.render_html(saved, {})


def test_repair_rejects_changed_bundle_and_preserves_new_files(tmp_path, monkeypatch):
    from farm.recorder import save, steps
    from farm.api.recorder import recipe
    from fastapi import HTTPException
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path)
    meta = {'name': 'Demo', 'description': '', 'watch_popups': False}
    items = [steps.normalize_step({'kind': 'unlock', 'args': {}})]
    path = save.save('demo', meta, {}, items)
    frozen = __import__('farm.execution', fromlist=['freeze']).freeze(scenarios._load_file(path))
    job = SimpleNamespace(_scenario=frozen, scenario_key='demo')
    monkeypatch.setattr(R.runner, 'get', lambda jid: job)
    original = recipe('demo', 'aabbccdd')['revision']
    assert original == frozen.execution_revision
    save.save('demo', dict(meta, name='Changed'), {}, items, overwrite=True)
    newer = path.read_bytes()
    with pytest.raises(HTTPException) as err:
        recipe('demo', 'aabbccdd')
    assert err.value.status_code == 409
    with pytest.raises(save.Conflict):
        save.save('demo', meta, {}, items, overwrite=True, expected_revision=original)
    assert path.read_bytes() == newer


def test_nested_block_uses_accepted_code_and_assets(monkeypatch, tmp_path):
    from farm import execution
    from farm.context import DeviceContext
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path)
    (tmp_path / 'main.py').write_text('def run(ctx):\n    ctx.run("child")\n')
    (tmp_path / 'child.py').write_text('def run(ctx):\n    ctx.log((ctx.scenario_assets / "value.txt").read_text())\n')
    assets = tmp_path / 'child_assets'
    assets.mkdir()
    (assets / 'value.txt').write_text('accepted')
    sc = execution.freeze(scenarios._load_file(tmp_path / 'main.py'))
    (tmp_path / 'child.py').write_text('def run(ctx):\n    ctx.log("changed")\n')
    (assets / 'value.txt').write_text('changed')
    scenarios.invalidate('child')
    lines = []
    ctx = DeviceContext('test', logger=lines.append)
    ctx._execution_scenarios = getattr(sc, 'execution_scenarios', None)
    sc.module.run(ctx)
    assert 'accepted' in [line.strip() for line in lines]
    assert 'changed' not in [line.strip() for line in lines]


def test_snapshots_keep_separate_python_module_names_and_release_them(tmp_path):
    import gc
    import sys
    from farm import execution
    path = tmp_path / 'identity.py'
    def source(value):
        path.write_text('import sys\nVALUE=' + repr(value) + '\ndef run(ctx):\n    return sys.modules[__name__].VALUE\n')
        return scenarios._load_file(path)
    first = execution.freeze(source('first'))
    second = execution.freeze(source('second'))
    assert first.module.run(None) == 'first'
    assert second.module.run(None) == 'second'
    name = first.module.__name__
    assert name != second.module.__name__
    del first
    gc.collect()
    assert name not in sys.modules


def test_dynamic_block_does_not_load_unused_broken_scenario(tmp_path, monkeypatch):
    from farm import execution
    from farm.context import DeviceContext
    monkeypatch.setattr(config, 'SCENARIOS_DIR', tmp_path)
    (tmp_path / 'main.py').write_text('def run(ctx):\n    ctx.run(ctx.params["block"])\n')
    (tmp_path / 'child.py').write_text('def run(ctx):\n    ctx.log("ok")\n')
    (tmp_path / 'broken.py').write_text('this is not valid python!!!')
    (tmp_path / 'unused.py').write_text('raise RuntimeError("must not load unused module")\n')
    frozen = execution.freeze(scenarios._load_file(tmp_path / 'main.py'))
    lines = []
    ctx = DeviceContext('test', params={'block': 'child'}, logger=lines.append)
    ctx._execution_scenarios = frozen.execution_scenarios
    frozen.module.run(ctx)
    assert 'ok' in [line.strip() for line in lines]


def test_manual_helpers_and_neighbour_files_are_frozen(tmp_path, monkeypatch):
    from farm import execution
    from farm.context import DeviceContext
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    (tmp_path / "main.py").write_text('from pathlib import Path\ndef helper(device):\n    device.run("child")\ndef run(ctx):\n    helper(ctx)\n    ctx.log(Path(__file__).with_name("data.txt").read_text())\n')
    (tmp_path / "child.py").write_text('def run(ctx):\n    ctx.log("child accepted")\n')
    (tmp_path / "data.txt").write_text("accepted")
    frozen = execution.freeze(scenarios._load_file(tmp_path / "main.py"))
    (tmp_path / "data.txt").write_text("changed")
    (tmp_path / "child.py").write_text('def run(ctx):\n    ctx.log("child changed")\n')
    newer = execution.freeze(scenarios._load_file(tmp_path / "main.py"))
    assert frozen.execution_revision == newer.execution_revision
    assert frozen.execution_bundle_revision != newer.execution_bundle_revision
    lines = []
    ctx = DeviceContext("test", logger=lines.append)
    ctx._execution_scenarios = frozen.execution_scenarios
    frozen.module.run(ctx)
    assert {line.strip() for line in lines} >= {"accepted", "child accepted"}
    assert "changed" not in lines


def test_local_imports_are_private_and_survive_other_snapshot_cleanup(tmp_path, monkeypatch):
    import gc
    import sys
    from farm import execution
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    monkeypatch.setattr(sys, "path", list(sys.path))
    (tmp_path / "main.py").write_text('from pathlib import Path\nimport sys\ndef run(ctx):\n    sys.path.insert(0, str(Path(__file__).parent))\n    import helper\n    import support.child\n    from support import child\n    import time\n    assert callable(time.monotonic)\n    assert support.saved is support.child\n    return helper.read() + child.VALUE\n')
    (tmp_path / "time.py").write_text('def run(ctx): pass\n')
    (tmp_path / "helper.py").write_text('from pathlib import Path\ndef read():\n    return Path(__file__).with_name("data.txt").read_text()\n')
    package = tmp_path / "support"
    package.mkdir()
    (package / "__init__.py").write_text('from . import child\nsaved = child\n')
    (package / "child.py").write_text('VALUE="one"\n')
    (tmp_path / "data.txt").write_text("first")
    first = execution.freeze(scenarios._load_file(tmp_path / "main.py"))
    assert first.module.run(None) == "firstone"
    (package / "child.py").write_text('VALUE="two"\n')
    (tmp_path / "data.txt").write_text("second")
    second = execution.freeze(scenarios._load_file(tmp_path / "main.py"))
    assert second.module.run(None) == "secondtwo"
    assert first.module.run(None) == "firstone"
    prefix = first.execution_scenarios.prefix
    del first
    gc.collect()
    assert not any(name.startswith(prefix) for name in sys.modules)
    assert second.module.run(None) == "secondtwo"
