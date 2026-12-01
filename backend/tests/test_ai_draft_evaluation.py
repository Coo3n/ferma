"""Independent golden outcomes: accepted JSON must not imply a completed goal."""
import importlib.util
from pathlib import Path

import pytest


@pytest.fixture(scope="module")
def harness():
    path = Path(__file__).resolve().parents[2] / "work/evaluate_ai_drafts.py"
    assert path.is_file(), "The offline evaluation harness is not implemented"
    spec = importlib.util.spec_from_file_location("ai_draft_evaluation", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def evaluation(harness):
    return harness.run_evaluation()


def test_six_paired_tasks_have_independent_goal_and_clarification_outcomes(evaluation):
    rows = [r for r in evaluation["results"] if r["response_fixture_id"] == "correct"]
    assert len(rows) == 12
    assert {r["case_id"] for r in rows} == {
        "single_block", "ordered_blocks", "required_parameter", "similar_names", "ambiguous", "uncovered"}
    for row in rows:
        assert row["contract_match"], row
        if row["coverage"] == "covered":
            assert row["semantic_status"] == "fixture_pass"
            assert row["goal_met"] is True
        else:
            assert row["draft_status"] == "questions"
            assert row["goal_met"] is False
            assert row["clarification_appropriate"] is True


@pytest.mark.parametrize("fixture_id", [
    "wrong_key", "wrong_order", "wrong_value", "wrong_app", "stale_saved", "no_action", "false_refusal"])
def test_valid_but_wrong_plans_never_count_as_goal_met(evaluation, fixture_id):
    rows = [r for r in evaluation["results"] if r["response_fixture_id"] == fixture_id]
    assert len(rows) == 2
    for row in rows:
        assert row["draft_valid"] is True, row
        assert row["goal_met"] is False, row
        assert row["semantic_status"] == "fixture_fail", row
        assert row["contract_match"], row


@pytest.mark.parametrize("fixture_id", ["invalid_json", "invalid_parameter", "unknown_block"])
def test_invalid_responses_are_separate_from_semantic_failures(evaluation, fixture_id):
    rows = [r for r in evaluation["results"] if r["response_fixture_id"] == fixture_id]
    assert rows
    for row in rows:
        assert row["draft_valid"] is False, row
        assert row["goal_met"] is False
        assert row["semantic_status"] == "not_applicable"
        assert row["contract_match"], row


def test_old_saved_text_cannot_satisfy_fresh_save_contract(evaluation):
    rows = [r for r in evaluation["results"] if r["response_fixture_id"] == "stale_saved"]
    for row in rows:
        assert row["final_state"]["visible_text"] == "Saved"
        assert row["final_state"]["new_saves"] == []
        assert row["goal_met"] is False


def test_report_preserves_unknown_economics_and_reproducibility(evaluation):
    assert evaluation["real_model_calls"] == 0
    assert evaluation["fixture_sha256"] and evaluation["source_sha256"]
    assert evaluation["library_setup"]["evidence"] == "synthetic_only"
    assert all(r["contract_match"] for r in evaluation["results"])
    for row in evaluation["results"]:
        assert row["transport_status"] == "stubbed"
        assert row["stub_calls"] == 1
        assert row["http_attempts"] == 0
        assert row["reported_tokens"] is None and row["cost"] is None
        assert row["prompt_sha256"] and row["response_sha256"]
        assert row["step_count"] <= 30
        assert row["generation_parameters"] == {"max_tokens": 1800}


def test_common_codegen_bound_rejects_long_accepted_block_draft(harness, monkeypatch):
    # A model-accepted block plan can exceed the text baseline's capacity.
    # The evaluator must not execute it or report goal success.
    long_recipe = [{"kind": "key", "args": {"name": "enter"}}] * 31
    monkeypatch.setattr(harness.ai_blocks, "draft", lambda *a: {"status": "steps", "steps": long_recipe})
    row = harness.evaluate_response(
        {"id": "over_limit", "coverage": "covered", "task": "bounded demo"},
        {"id": "over_limit", "responses": {"blocks": {}}, "expected": {}},
        "blocks", "", [], [])
    assert row["draft_valid"] is True
    assert row["error"] == "outside_common_evaluation_scope"
    assert row["goal_met"] is False
    assert row["final_state"]["trace"] == []
    assert "generated_source_sha256" not in row


def test_runtime_isolation_restores_globals_and_never_uses_real_settings(harness, monkeypatch, tmp_path):
    from farm import config, scenarios
    from farm.vlm import client, review

    def forbidden(*args, **kwargs):
        pytest.fail("offline evaluation reached the real model/settings boundary")

    monkeypatch.setattr(client, "chat", forbidden)
    monkeypatch.setattr(review.settings, "get", forbidden)
    monkeypatch.setattr(config, "SCENARIOS_DIR", tmp_path / "production-scenarios")
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "production-data")
    original_cache = scenarios._cache
    report = harness.run_evaluation()
    assert all(r["contract_match"] for r in report["results"])
    assert scenarios._cache is original_cache
    assert config.SCENARIOS_DIR == tmp_path / "production-scenarios"
    assert config.DATA_DIR == tmp_path / "production-data"
    assert not list(tmp_path.iterdir())
    assert client.chat is forbidden and review.settings.get is forbidden
