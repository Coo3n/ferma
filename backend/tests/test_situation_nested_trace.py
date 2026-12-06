"""A child scenario must not disable later parent step attribution."""
import hashlib
import types

from farm.context import DeviceContext
from farm.recorder import codegen, steps
from farm.scenarios import Scenario
from farm.stepflow import StepTracer


def _recorded(tmp_path, key, actions):
    meta = {"name": key, "watch_popups": False, "human": False}
    items = steps.normalize_steps(actions)
    source, line_map = codegen.render_mapped(meta, {}, items)
    path = tmp_path / (key + ".py")
    path.write_text(source, encoding="utf-8")
    module = types.ModuleType(key)
    exec(compile(source, str(path), "exec"), module.__dict__)
    digest = hashlib.sha256(source.encode()).hexdigest()
    scenario = Scenario(key, key, "", {}, str(path), 0,
                        recorded=True, module=module, sha256=digest)
    scenario.execution_recipe = {
        "meta": meta, "params": {}, "steps": items,
        "code_sha256": digest, "line_map": line_map,
    }
    return scenario, line_map


def test_parent_and_child_steps_remain_attributed_after_nested_calls(tmp_path, monkeypatch):
    grandchild, _ = _recorded(tmp_path, "grandchild", [
        {"uid": "a" * 32, "kind": "key", "args": {"name": "home"}},
    ])
    child, _ = _recorded(tmp_path, "child", [
        {"uid": "b" * 32, "kind": "key", "args": {"name": "enter"}},
        {"uid": "c" * 32, "kind": "call", "args": {"scenario": "grandchild"}},
        {"uid": "d" * 32, "kind": "key", "args": {"name": "menu"}},
    ])
    parent, line_map = _recorded(tmp_path, "parent", [
        {"uid": "e" * 32, "kind": "key", "args": {"name": "home"}},
        {"uid": "f" * 32, "kind": "call", "args": {"scenario": "child"}},
        {"uid": "1" * 32, "kind": "key", "args": {"name": "back"}},
    ])
    ctx = DeviceContext("isolated-trace-phone", logger=lambda message: None,
                        scenario_key="parent")
    ctx._execution_scenarios = {"child": child, "grandchild": grandchild}
    actions, parent_steps = [], []

    # Replace only device input: real Context.run, codegen and tracing execute.
    monkeypatch.setattr(ctx, "key", lambda name: actions.append(
        (name, ctx._situation_owner, ctx._situation_step_uid)))

    def parent_step(index):
        parent_steps.append(index)
        ctx._situation_enter(parent, index)

    with StepTracer(parent.module.run.__code__, line_map, parent_step):
        parent.module.run(ctx)

    assert parent_steps == [0, 1, 2]
    assert actions == [
        ("home", "parent", "e" * 32),
        ("enter", "child", "b" * 32),
        ("home", "grandchild", "a" * 32),
        ("menu", "child", "d" * 32),
        ("back", "parent", "1" * 32),
    ]
