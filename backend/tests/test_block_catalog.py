"""Reuse current frozen code; stale/assisted evidence must never verify a block."""
from types import SimpleNamespace

import pytest

from farm import block_catalog, config, execution, scenarios
from farm.recorder import codegen, save, steps


@pytest.fixture
def library(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path)
    scenarios._cache.clear()
    meta = {"name": "Shared", "description": "Reusable", "watch_popups": False}
    child = [steps.normalize_step({"kind": "type", "args": {"value": "", "account": "vk", "field": "login"}})]
    save.save("child", meta, {"greeting": {"label": "Greeting", "default": "hello"}}, child)
    save.save("parent", dict(meta, name="Parent"), {}, [steps.normalize_step({"kind": "call", "args": {"scenario": "child"}})])
    yield tmp_path
    scenarios._cache.clear()


def clean_job(key, frozen):
    return {"id": "job-clean", "scenario_key": key, "status": "passed", "error": "", "finished_at": 10,
            "execution_bundle_revision": frozen.execution_bundle_revision, "operator_actions": [],
            "review_flags": [], "degraded": False, "start_step": 0, "stop_step": None,
            "step_total": 1, "timeline": [{"i": 0, "status": "ok"}], "serial": "synthetic"}


def test_dependency_edit_invalidates_current_bundle_evidence(library):
    frozen = execution.freeze(scenarios.get("parent"))
    job = clean_job("parent", frozen)
    item = next(b for b in block_catalog.catalog([job]) if b["key"] == "parent")
    assert item["bundle_revision"] == frozen.execution_bundle_revision
    assert item["verification"]["state"] == "verified"
    assert item["needs_accounts"] == ["vk"]
    assert "child" in item["dependencies"]
    resource = library / "child_assets" / "example.txt"
    resource.write_text("new dependency asset")
    changed = next(b for b in block_catalog.catalog([job]) if b["key"] == "parent")
    assert changed["bundle_revision"] != frozen.execution_bundle_revision
    assert changed["verification"]["state"] == "unverified"


def test_missing_evidence_and_erroring_block_remain_visible_unverified(library, monkeypatch):
    from farm.api import scenarios as api
    from farm.devices.runner import runner
    monkeypatch.setattr(runner, 'jobs', {})
    (library / "broken.py").write_text("not valid python !")
    response = api.scenario_blocks()
    assert all(b['verification']['state'] == 'unverified' for b in response['blocks'])
    assert next(b for b in response['blocks'] if b['key'] == 'broken')['error']


@pytest.mark.parametrize("change", [
    {"status": "held"}, {"review_flags": ["skipped"]}, {"degraded": True},
    {"operator_actions": [{"action": "retry"}]}, {"start_step": 1}, {"stop_step": 1},
    {"execution_bundle_revision": "old-version"}, {"timeline": [{"i": 0, "status": "blind"}]},
])
def test_partial_or_assisted_run_does_not_verify_current_block(library, change):
    frozen = execution.freeze(scenarios.get("parent"))
    job = clean_job("parent", frozen) | change
    item = next(b for b in block_catalog.catalog([job]) if b["key"] == "parent")
    assert item["verification"]["state"] == "unverified"


def test_readonly_fingerprint_matches_manual_bundle_without_importing_again(library, monkeypatch):
    path = library / "manual.py"
    path.write_text("NAME='Manual'\nPARAMS={}\ndef run(ctx):\n    pass\n")
    (library / "assets").mkdir()
    (library / "assets" / "data.txt").write_text("v1")
    live = scenarios.get("manual")
    frozen = execution.freeze(live)
    def cannot_import(*args, **kwargs):
        pytest.fail("fingerprinting must not execute scenario modules")
    monkeypatch.setattr(scenarios, "_load_file", cannot_import)
    assert execution.bundle_info(live)["revision"] == frozen.execution_bundle_revision
    (library / "assets" / "data.txt").write_text("v2")
    assert execution.bundle_info(live)["revision"] != frozen.execution_bundle_revision


def test_call_parameters_roundtrip_into_existing_ctx_run():
    values = {"name": "a\"\nline", "count": 3, "enabled": False}
    step = steps.normalize_step({"kind": "call", "args": {"scenario": "child", "params": values}})
    assert step["args"]["params"] == values
    source = codegen._call(step)
    calls = []
    exec(source, {"ctx": SimpleNamespace(run=lambda key, **params: calls.append((key, params)))})
    assert calls == [("child", values)]
    with pytest.raises(steps.StepError):
        steps.normalize_step({"kind": "call", "args": {"scenario": "child", "params": {"count": float("nan")}}})
    with pytest.raises(steps.StepError, match='key'):
        steps.normalize_step({"kind": "call", "args": {"scenario": "child", "params": {"key": "reserved"}}})
