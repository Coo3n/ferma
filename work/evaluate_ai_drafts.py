"""Bounded offline evaluation contract, NOT a measurement of live model quality.

Run with PYTHONPATH=backend PYTHONDONTWRITEBYTECODE=1 python work/evaluate_ai_drafts.py.
Only fixed synthetic responses are supported. JSON goes to stdout; a mismatch exits 1.
Real draft parsing, block admission/expansion and codegen; synthetic library evidence,
stubbed chat, isolated files and a deterministic demo screen. No devices or network.
"""
from __future__ import annotations

import hashlib
import json
import tempfile
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from farm import ai_blocks, block_verification, config, execution, scenarios
from farm.recorder import codegen, save, steps as schema
from farm.vlm import client, review

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path(__file__).with_name("fixtures") / "ai_draft_eval.json"
DEMO = "com.example.draftdemo"
ARCHIVE = "com.example.draftarchive"
MAX_STEPS = 30
KINDS = {"launch_app", "type", "key", "sleep", "wait"}


def sha(data):
    return hashlib.sha256(data).hexdigest()


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True).encode("utf-8")


class DemoScreen:
    """Independent UI rules; does not inspect a plan, block name or expected answer.

    Only Enter in the editor with a nonempty buffer creates a new save. Existing
    Saved text survives opening the app but never increments new_saves.
    """
    def __init__(self, initial):
        self.package = "com.example.launcher"
        self.saved = initial.get("saved")
        self.visible_text = ""
        self.buffer = ""
        self.new_saves, self.trace, self.violations = [], [], []

    def launch_app(self, package):
        self.trace.append(["launch_app", package])
        self.package, self.buffer = package, ""
        self.visible_text = "Saved" if package == DEMO and self.saved is not None else ""
        if package not in (DEMO, ARCHIVE):
            self.violations.append("unexpected_app")

    def type(self, value, clear=False):
        self.trace.append(["type", value])
        if self.package != DEMO:
            self.violations.append("typing_outside_editor")
            return
        self.buffer, self.visible_text = value, value

    def key(self, name):
        self.trace.append(["key", name])
        if name == "enter" and self.package == DEMO and self.buffer:
            self.saved = self.buffer
            self.new_saves.append(self.buffer)
            self.buffer, self.visible_text = "", "Saved"
        elif name == "back":
            self.buffer, self.visible_text = "", ""
            self.violations.append("cancelled_input")
        else:
            self.violations.append("unexpected_key_or_state")

    def sleep(self, seconds):
        # Virtual time only; pauses cannot create the requested side effect.
        pass

    def wait_for(self, features, timeout=20, on_fail="fail"):
        actual = {"text": self.visible_text, "packageName": self.package}
        if not any(all(k in actual and actual[k] == v for k, v in f.items()) for f in features):
            if on_fail == "fail":
                raise ValueError("demo result absent")

    def state(self):
        return {"package": self.package, "visible_text": self.visible_text,
                "new_saves": self.new_saves, "trace": self.trace, "violations": self.violations}


def build_library(fixture):
    jobs, selected = [], []
    for block in fixture["library"]:
        recipe = schema.normalize_steps(block["steps"])
        if len(recipe) > MAX_STEPS or any(s["kind"] not in KINDS for s in recipe):
            raise ValueError("fixture library exceeds common action/step scope")
        save.save(block["key"], {"name": block["name"], "watch_popups": False}, block["params"], recipe)
        revision = execution.freeze(scenarios.get(block["key"])).execution_bundle_revision
        selected.append({"key": block["key"], "bundle_revision": revision})
        jobs.append({"id": "synthetic_" + block["key"], "scenario_key": block["key"],
                     "status": "passed", "finished_at": 1, "execution_bundle_revision": revision,
                     "operator_actions": [], "review_flags": [], "degraded": False,
                     "start_step": 0, "stop_step": None, "step_total": len(recipe),
                     "timeline": [{"i": i, "status": "ok"} for i in range(len(recipe))]})
    return jobs, selected


def evaluate_response(case, variant, mode, context, jobs, selected):
    response = variant["responses"][mode]
    raw = response if isinstance(response, str) else encoded(response).decode()
    calls = []

    def chat(messages, **kwargs):
        calls.append({"messages": messages, "max_tokens": kwargs.get("max_tokens")})
        return raw

    screen = DemoScreen(variant.get("initial", {}))
    row = {"case_id": case["id"], "coverage": case["coverage"], "mode": mode,
           "attempt_index": 1, "response_fixture_id": variant["id"], "response_sha256": sha(raw.encode()),
           "draft_status": "invalid", "draft_valid": False, "goal_met": False,
           "semantic_status": "not_applicable", "clarification_appropriate": False,
           "clarification_count": 0, "step_count": 0, "error": None,
           "transport_status": "stubbed", "real_model_calls": 0, "http_attempts": 0,
           "reported_tokens": None, "unknown_token_attempts": None, "cost": None,
           "latency_ms": None, "manual_edit_count": None, "configured_model": None,
           "provider_alias": None, "fixture_or_real_outcome": "fixture"}
    task = case["task"] + "\nОбщий публичный контекст demo: " + context
    with patch.object(client, "chat", chat):
        try:
            draft = (ai_blocks.draft(task, [], selected, jobs) if mode == "blocks"
                     else review.draft_text(task, []))
            row.update(draft_status=draft["status"], draft_valid=True)
        except (ai_blocks.BlockError, review.ModelReplyError) as error:
            row["error"] = getattr(error, "code", type(error).__name__)
            draft = None
    if draft and draft["status"] == "questions":
        row["clarification_count"] = len(draft["questions"])
        # Finite goldens only: this is not a general natural-language judge.
        appropriate = (case["coverage"] in ("ambiguous", "uncovered")
                       and draft["questions"] == case.get("allowed_questions"))
        row["clarification_appropriate"] = appropriate
        row["semantic_status"] = "not_applicable" if appropriate else "fixture_fail"
    elif draft:
        recipe = draft["steps"]
        row["step_count"] = len(recipe)
        row["semantic_status"] = "fixture_fail"
        if len(recipe) > MAX_STEPS or any(s["kind"] not in KINDS for s in recipe):
            row["error"] = "outside_common_evaluation_scope"
        else:
            try:
                source = codegen.render({"name": "Offline demo", "watch_popups": False}, {}, recipe)
                row["generated_source_sha256"] = sha(source.encode())
                namespace = {}
                exec(compile(source, "<offline-demo>", "exec"), namespace)
                namespace["run"](screen)
                goal = case.get("goal")
                row["goal_met"] = bool(goal and not screen.violations and all(
                    screen.state()[k] == v for k, v in goal.items()))
                if row["goal_met"]:
                    row["semantic_status"] = "fixture_pass"
            except (ValueError, AttributeError, TypeError, RuntimeError) as error:
                row["error"] = "replay_" + type(error).__name__
    row["final_state"] = screen.state()
    row["stub_calls"] = len(calls)
    row["prompt_sha256"] = sha(encoded([c["messages"] for c in calls]))
    row["generation_parameters"] = {"max_tokens": calls[0]["max_tokens"]} if calls else {}
    row["contract_match"] = all(row[k] == v for k, v in variant["expected"].items())
    if case["coverage"] != "covered" and variant["id"] == "correct":
        row["contract_match"] &= row["clarification_appropriate"]
    return row


def run_evaluation():
    fixture_bytes = FIXTURE.read_bytes()
    fixture = json.loads(fixture_bytes)
    results = []
    with tempfile.TemporaryDirectory(prefix="farm-ai-eval-") as directory, ExitStack() as stack:
        root = Path(directory)
        for field, value in {"SCENARIOS_DIR": root / "scenarios", "DATA_DIR": root / "data",
                             "VLM_FILE": root / "vlm.json", "VLM_USAGE_FILE": root / "usage.json"}.items():
            stack.enter_context(patch.object(config, field, value))
        stack.enter_context(patch.object(block_verification, "_path", lambda: root / "verification.json"))
        # Never read the user's connection or credentials, even through draft_text.
        stack.enter_context(patch.object(review.settings, "get", lambda: SimpleNamespace()))
        for field in ("_cache", "_stamps"):
            stack.enter_context(patch.object(scenarios, field, {}))
        jobs, selected = build_library(fixture)
        for index, case in enumerate(fixture["cases"]):
            modes = ("blocks", "text") if index % 2 == 0 else ("text", "blocks")
            for variant in case["variants"]:
                for mode in modes:
                    if mode in variant["responses"]:
                        results.append(evaluate_response(case, variant, mode, fixture["public_context"], jobs, selected))
    sources = [Path(__file__), ROOT / "backend/tests/test_ai_draft_evaluation.py"]
    sources += [ROOT / "backend/farm" / p for p in (
        "ai_blocks.py", "vlm/review.py", "vlm/client.py", "vlm/usage_ledger.py", "block_catalog.py",
        "block_verification.py", "execution.py", "scenarios.py", "recorder/save.py", "recorder/steps.py", "recorder/codegen.py")]
    source_hashes = {str(p.relative_to(ROOT)): sha(p.read_bytes()) for p in sources}
    return {"eval_id": sha(encoded([sha(fixture_bytes), source_hashes, selected])), "evaluation_mode": "offline_response_goldens",
            "scope": "Evaluator contract only; fixture_pass is not device or live-model success.",
            "fixture_sha256": sha(fixture_bytes), "source_sha256": source_hashes,
            "real_model_calls": 0, "common_step_limit": MAX_STEPS,
            "library_setup": {"block_count": len(selected), "evidence": "synthetic_only",
                              "bundle_revisions": selected, "human_time_ms": None, "cost": None},
            "summary": {"fixture_attempts": len(results),
                        "contract_matches": sum(r["contract_match"] for r in results),
                        "positive_fixture_goals_met": sum(r["goal_met"] for r in results if r["response_fixture_id"] == "correct"),
                        "negative_fixture_goals_met": sum(r["goal_met"] for r in results if r["response_fixture_id"] != "correct"),
                        "appropriate_clarifications": sum(r["clarification_appropriate"] for r in results)},
            "not_measured": ["live model quality", "tokens", "money", "operator time", "device outcome", "amortized savings"],
            "results": results}


if __name__ == "__main__":
    report = run_evaluation()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    raise SystemExit(0 if all(row["contract_match"] for row in report["results"]) else 1)
