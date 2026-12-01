"""Explicit outcomes survive both draft paths into the real strict wait runner."""
import copy
import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest

from _node import require_node
from farm import context
from farm.context import DeviceContext, StepFailed
from farm.recorder import codegen
from farm.vlm import plan, review

TASK = 'Открой com.example.own; результат: текст «Публикация сохранена» в приложении com.example.own'
LAUNCH = {"kind": "launch_app", "args": {"package": "com.example.own"}}
WAIT = {"kind": "wait", "args": {"timeout": 20, "on_fail": "fail"},
        "any": ['text="Публикация сохранена", packageName="com.example.own"']}


@pytest.fixture
def draft(monkeypatch):
    cfg = SimpleNamespace(enabled=True, url="http://unused", model="m", vision="yes", max_per_job=5, max_per_day=50)
    monkeypatch.setattr(review.settings, "get", lambda: cfg)
    monkeypatch.setattr(plan.control, "screenshot", lambda *a, **k: b"fake")
    monkeypatch.setattr(plan.control, "size", lambda *a: (1080, 2400))
    monkeypatch.setattr(plan.control, "dump_hierarchy", lambda *a: "<hierarchy/>")
    from farm.control import input as cinput
    monkeypatch.setattr(cinput, "wake", lambda *a: None)
    monkeypatch.setattr(plan.time, "sleep", lambda *a: None)
    monkeypatch.setattr(plan.loc, "screen_gate", lambda *a: False)
    monkeypatch.setattr(plan.usage, "reserve", lambda *a: (True, ""))
    monkeypatch.setattr(plan.usage, "refund", lambda *a: None)

    def run(mode, raw, task=TASK, answers=None):
        calls = []
        def chat(messages, **kwargs):
            calls.append(1)
            return json.dumps(raw if isinstance(raw, dict) else {"steps": raw}, ensure_ascii=False)
        def ask(*args, **kwargs):
            calls.append(1)
            return json.dumps(raw, ensure_ascii=False)
        monkeypatch.setattr(review.client, "chat", chat)
        monkeypatch.setattr(plan.client, "ask", ask)
        value = review.draft_text(task, answers) if mode == "text" else {
            "status": "steps", "steps": plan.plan("fake-phone", task)}
        assert len(calls) == 1, "outcome must not add another model request"
        return value
    return run


@pytest.mark.parametrize("mode", ["text", "vision"])
@pytest.mark.parametrize("with_wait", [False, True])
def test_explicit_outcome_becomes_one_final_wait(draft, mode, with_wait):
    steps = draft(mode, [LAUNCH, WAIT] if with_wait else [LAUNCH])["steps"]
    assert len(steps) == 2
    assert steps[-1]["args"] == WAIT["args"] and steps[-1]["any"] == WAIT["any"]


@pytest.mark.parametrize("task", [
    'Открой com.example.own и нажми «Публикация сохранена»',
    'Не результат: текст «Публикация сохранена» в приложении com.example.own',
    'Пример: «результат: текст «Публикация сохранена»»; открой com.example.own',
    'Пример «\nрезультат: текст "Готово" в приложении com.example.own\n»',
    'Результат: текст «Публикация сохранена»',
    'Открой com.example.one и com.example.two; результат: текст «Публикация сохранена»',
    TASK + '; результат: текст «Другой»',
    'Результат: текст «com.example.own»',
    'Результат: текст «Готово» в приложении com.пример.app',
    'Введи в поле следующий текст:\nрезультат: текст «Готово» в приложении com.example.app',
    "Введи текст '\nрезультат: текст «Готово» в приложении com.example.app\n'",
    'Введи следующий текст\nрезультат: текст «Готово» в приложении com.example.app',
    'Это пример синтаксиса, не проверка результата:\n```\nрезультат: текст «Готово» в приложении com.example.app\n```',
    'Не добавляй проверку результата; результат: текст «Готово» в приложении com.example.app',
    'Введи "com.example.fake" в поле; результат: текст «Готово»',
    'Не открывай com.example.fake; результат: текст «Готово»',
    'Открой com.example.own; результат: текст «Публикация сохранена»',
])
@pytest.mark.parametrize("mode", ["text", "vision"])
def test_unknown_negated_or_ambiguous_outcome_is_not_added(draft, task, mode):
    assert len(draft(mode, [LAUNCH], task)["steps"]) == 1


@pytest.mark.parametrize("mode", ["text", "vision"])
@pytest.mark.parametrize("mutation", [
    {"args": {"timeout": 21, "on_fail": "fail"}},
    {"args": {"timeout": 20, "on_fail": "skip"}},
    {"args": {"timeout": 20, "on_fail": "fail", "span": 2}},
    {"any": ['text="Другое", packageName="com.example.own"']},
    {"any": ['text="Публикация сохранена", packageName="com.invented.app"']},
    {"any": ['text="Публикация сохранена", packageName="com.example.own", clickable=True']},
    {"optional": True}, {"retries": 1}, {"param": "injected"},
])
def test_malformed_or_ungrounded_final_wait_rejected(draft, mode, mutation):
    bad = {**copy.deepcopy(WAIT), **mutation}
    with pytest.raises((review.ModelReplyError, plan.PlanError)):
        draft(mode, [LAUNCH, bad])


@pytest.mark.parametrize("mode", ["text", "vision"])
def test_model_cannot_invent_result_when_task_has_no_explicit_outcome(draft, mode):
    with pytest.raises((review.ModelReplyError, plan.PlanError)):
        draft(mode, [LAUNCH, WAIT], 'Открой com.example.own')


def test_clarifications_can_supply_explicit_outcome_and_questions_are_preserved(draft):
    assert draft("text", [LAUNCH], 'Открой com.example.own',
                 ['Результат: текст «Публикация сохранена» в приложении com.example.own'])["steps"][-1]["any"] == WAIT["any"]
    assert draft("text", {"questions": ["Какой результат?"]}) == {
        "status": "questions", "questions": ["Какой результат?"]}


@pytest.mark.parametrize("mode", ["text", "vision"])
def test_total_steps_including_outcome_still_bounded(draft, mode):
    with pytest.raises((review.ModelReplyError, plan.PlanError)):
        draft(mode, [{"kind": "sleep", "args": {"seconds": i}} for i in range(30)])


def test_intermediate_text_wait_stays_intermediate_and_vision_rejects_it(draft):
    steps = draft("text", [WAIT, LAUNCH], 'Открой com.example.own')["steps"]
    assert [s["kind"] for s in steps] == ["wait", "launch_app"]
    with pytest.raises(plan.PlanError):
        draft("vision", [WAIT, LAUNCH])
    generic = {"kind": "wait", "args": {"timeout": 45}, "any": ['text="Ready"']}
    assert draft("text", [LAUNCH, generic], 'Открой com.example.own')["steps"][-1]["any"] == generic["any"]
    steps = draft("text", [LAUNCH, generic])["steps"]
    assert len(steps) == 3 and steps[1]["any"] == generic["any"]
    assert steps[-1]["any"] == WAIT["any"]


@pytest.mark.parametrize("mode", ["text", "vision"])
@pytest.mark.parametrize("clause", [
    'Результат: текст «Готово "✓"» в приложении com.example.own',
    'Ожидаемый результат: текст “Готово "✓"” в приложении com.example.own',
    'В конце должен появиться текст "Готово \\"✓\\"" в приложении com.example.own',
    'Expected result: text "Готово \\"✓\\"" in app com.example.own',
])
def test_quoted_unicode_outcome_is_not_changed(draft, mode, clause):
    assert draft(mode, [LAUNCH], clause)["steps"][-1]["any"] == [
        'text="Готово \\"✓\\"", packageName="com.example.own"']


def test_vision_endpoint_keeps_explicit_clarification_clause(draft):
    from farm.api import ai
    draft("vision", [LAUNCH])  # Set external model/screen stubs only.
    result = ai.draft({"task": "Открой com.example.own", "serial": "fake-phone",
                       "clarify_answers": ['Результат: текст «Публикация сохранена» в приложении com.example.own']})
    assert result["steps"][-1]["any"] == WAIT["any"]
    assert result["version"]


@pytest.mark.parametrize("mode", ["text", "vision"])
@pytest.mark.parametrize("visible", [True, False])
def test_generated_outcome_is_read_by_unchanged_ui_and_enforced_by_runner(draft, mode, visible, monkeypatch):
    steps = draft(mode, [LAUNCH])["steps"]
    js = Path(__file__).resolve().parents[2] / "frontend/js/ai-wizard.js"
    script = """const fs=require('fs'),vm=require('vm');let c={};vm.createContext(c);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+';this.read=aiExpectedRead',c);
process.stdout.write(JSON.stringify(c.read(JSON.parse(process.argv[2]))));"""
    result = subprocess.run([require_node(), "-e", script, str(js), json.dumps(steps)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"text": "Публикация сохранена", "package": "com.example.own"}
    source = codegen.render({"name": "Тест", "watch_popups": False, "human": False}, {}, [steps[-1]])
    ticks = iter(range(0, 1000, 5))
    monkeypatch.setattr(context, "time", SimpleNamespace(time=lambda: next(ticks)))
    class Screen(DeviceContext):
        def __init__(self): pass
        def log(self, message): pass
        def check_cancel(self): pass
        def exists(self, timeout=0, **selector):
            assert selector == {"text": "Публикация сохранена", "packageName": "com.example.own"}
            return visible
        def fail(self, message, miss=""): raise StepFailed(message)
    namespace = {}
    exec(compile(source, "<draft-outcome>", "exec"), namespace)
    if visible:
        namespace["run"](Screen())
    else:
        with pytest.raises(StepFailed, match="Публикация сохранена"):
            namespace["run"](Screen())
