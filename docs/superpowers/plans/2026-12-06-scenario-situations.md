# Scenario Situations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Сохранять составные решения знакомых ситуаций внутри сюжета и переиспользовать их в следующих запусках.

**Architecture:** Не добавлять отдельный исполнитель. Versioned recipe хранит постоянные UID шагов и правила; codegen исполняет их через штатный Context и фиксированные зависимости. Серверный сеанс обучения связывает живую запись с точной остановкой; сохранение новой версии не меняет текущий accepted bundle.

**Tech Stack:** Python/FastAPI, существующий recorder/codegen/Context, vanilla JS, pytest + Node fixtures, graphite/Golos и `frontend/strings/ru.json`.

**Spec:** `docs/superpowers/specs/2026-12-06-scenario-situations-design.md`

## Global Constraints

- Только текущий сюжет; application/global guards не расширяются и не удаляются.
- Никаких действий на реальных телефонах и изменений пользовательских данных при разработке.
- Accepted jobs неизменяемы; включать правила и их call-зависимости в bundle revision.
- Новые пользовательские строки через `t()`/ru.json; существующие recorder/pult/modal компоненты переиспользовать.
- Не запускать публикацию/отправку заново при неизвестном исходе. Не выдавать ручное обучение за clean trial.
- Никаких новых зависимостей, автоматических commit/push или массового рефакторинга.

## Review Focus

1. Перемещение/дублирование/Undo и сторонние writers рецептов не теряют правила и постоянные UID.
2. Вложенный call знает leaf-сюжет и UID, а после выхода восстанавливает родительский контекст.
3. Сохранение во время исполнения и поздний ответ обучения не изменяют принятый запуск.
4. Queued-жест, отмена и повтор запроса не приводят к повторному действию или преждевременной проверке.
5. Системное окно, одинаковые кнопки, обновление приложения, пустой/защищённый dump не разрешают ошибочное автоисполнение.

---

### Task 1: Versioned recipe и постоянные UID

**Files:** modify `backend/farm/recorder/{steps,save,codegen}.py`, `backend/farm/api/recorder.py`, `frontend/js/{recorder,repair}.js`; create `backend/farm/situations.py`, `backend/tests/test_situation_schema.py`, `backend/tests/test_situation_recipe_js.py`.

**Interfaces:**
- `situations.normalize_rules(raw: object, steps: list[dict]) -> list[dict]`.
- Recipe optional field `situations`; step optional field `uid` (UUID hex).
- Rule: `id`, `name`, `enabled`, `scope: step_missing|screen_obstacle`, `step_uid` for step scope, `package`, `app_version`, `when`, `steps`, `expected`, `max_attempts`.
- Predicate: `any` (1..4 alternatives), each alternative `all` (1..4 selectors), optional `none` (0..4 selectors). Existing selector allowlist reused; no executable selector strings from arbitrary eval.
- At most 32 rules, 12 action steps/rule, 3 attempts/rule/episode. Validation rejects missing result, unknown UID, duplicated IDs, recursive situations and unsupported action kinds.
- `save(..., situations=None)` and `render_mapped(..., situations=None)` additive optional arguments; absence preserves legacy rendering. Recipe save/preview/validate/edit round trip retains rules.

- [ ] RED: tests `test_rule_roundtrip`, `test_legacy_without_uid`, `test_duplicate_and_unknown_uid_rejected`, `test_predicate_limits_and_unsafe_actions`, `test_repair_preserves_rules`, `test_move_clone_undo_uid` with exact validation bounds above.
- [ ] Run new pytest/Node fixtures; confirm failures refer to absent feature.
- [ ] Implement schema, optional storage and frontend roundtrip. Generate IDs on explicit save/new step; server validates uniqueness. Audit all recipe-copy/normalization writers; refuse silently stripping rules.
- [ ] GREEN: new tests plus existing recipe/save/codegen/repair tests.

### Task 2: Safe runtime and frozen dependencies

**Files:** create `backend/farm/situation_runtime.py`, `backend/tests/test_situation_runtime.py`, `backend/tests/test_situation_execution.py`; modify `backend/farm/{context,execution}.py`, `backend/farm/recorder/codegen.py`, `backend/farm/devices/runner.py`.

**Interfaces:**
- `SituationRuntime.recover(event: str, step_uid: str, check_original: Callable[[], bool]) -> bool`.
- Context frame owns scenario key, stable step UID, active rule IDs and rule counters; restores on return from `ctx.run`.
- Codegen emits private rule handlers using existing action generation and explicit literal `ctx.run` calls, visible to `_blocks()` dependency capture.
- Invoke only from typed safe search/expect/off-track boundaries, not generic exception retry. Successful result permits fresh target resolution, never unconditional skip.
- 3 attempts/rule/episode; 10 automatic recovery attempts/job; 60 seconds/episode; nested recovery disabled. Stop on ambiguous matches or failed postcondition.
- Rule events include ID/revision, owner, step UID, attempt, outcome; manual intervention and autonomous verified recovery remain distinguishable.

- [ ] RED: `test_no_match_no_action`, `test_scope_isolated`, `test_nested_owner_restored`, `test_ambiguous_match_holds`, `test_wrong_package_or_version_rejected`, `test_empty_secure_dump_rejected`.
- [ ] RED: `test_postcondition_required`, `test_limit_and_cancel`, `test_no_recursive_recovery`, `test_no_duplicate_side_effect`, `test_rule_call_is_frozen`, `test_old_bundle_unmodified`, `test_legacy_guards_cannot_mask_failed_recovery`.
- [ ] Run new tests and confirm feature failures.
- [ ] Implement matching from one fresh bounded observation, sequential handler execution and result verification. Re-read after successful handling; never run multiple matching rules on a stale dump. No per-rule background polling.
- [ ] GREEN: new tests plus guards/context/branch/execution-revision/block-catalog regressions.

### Task 3: Server-owned held teaching session

**Files:** create `backend/farm/situation_teaching.py`, `backend/farm/api/situations.py`, `backend/tests/test_situation_teaching.py`; modify router registration, `backend/farm/api/screen.py`, `backend/farm/devices/runner.py` and report event serialization.

**Interfaces:**
- `POST /api/jobs/{job_id}/situation-teaching`: `{held_at}` → session ID, accepted owner/revision/UID, before-screen candidates.
- `GET /api/situation-teaching/{id}` → current state and confirmed action receipts.
- `POST /api/situation-teaching/{id}/actions`: existing action payload + unique request ID; same input retry returns same receipt, altered input conflicts.
- `POST /api/situation-teaching/{id}/complete`: predicates/result/scope + remember flag → checked current outcome and optional saved revision.
- `POST /api/situation-teaching/{id}/resume`: explicit exact-episode continuation with no replay of taught actions.
- `POST /api/situation-teaching/{id}/cancel`: releases teaching ownership, never cancels unrelated job or deletes recorder draft.
- States: recording → checking → saved|once → resumed; cancelled/expired are terminal. Durable action intent marked before I/O; uncertain dispatch is never retried automatically.
- Save uses expected revision. Failed save cannot be reported as saved; saved-but-not-resumed is an explicit recoverable state. Session owns phone only while the matching job still holds it.

- [ ] RED: `test_exact_episode_only`, `test_two_browsers_conflict`, `test_before_capture_precedes_action`, `test_waits_for_queued_action_completion`, `test_same_request_no_replay`, `test_uncertain_action_not_retried`.
- [ ] RED: `test_save_conflict_preserves_source`, `test_once_does_not_save`, `test_saved_resume_failure_separate_receipts`, `test_late_cancel_or_new_hold_rejected`, `test_resume_checks_original_target_without_replaying`, `test_secret_fields_not_persisted`.
- [ ] Run failing tests; implement sessions using existing per-phone ordered action lane and runner decisions under episode validation. Do not start a second runner job to teach.
- [ ] GREEN: new tests plus job-decision/screen-action/recording regressions; no live hardware.

### Task 4: One teaching flow and rule editing

**Files:** create `frontend/js/situations.js`, `frontend/css/situations.css`, `backend/tests/test_situations_js.py`; modify `frontend/index.html`, `frontend/js/{jobs,recorder,popups,screen}.js`, `frontend/strings/ru.json`.

**Interfaces:**
- `situationTeach(jobId, heldAt)` opens server-owned session, stashes current recorder draft and uses existing phone screen.
- Recorder action routing sends session gestures through teaching endpoint; existing screen/pult gestures remain otherwise unchanged.
- Completion offers `Только сейчас` / `Запомнить в этом сюжете`, human-readable condition/result, and explicit continuation. Failed capture/match still permits one-time repair without false saved-rule claim.
- Existing scenario sidebar displays rule name, scope, condition, actions/result, enabled state and last known outcome. Edit sequence uses current recorder step editor.

- [ ] RED: JS fixtures for draft restore/save/reopen, stale response, device switch, modal close, failed save, saved/not-resumed, no duplicate execution, rule toggle/delete and UID retention.
- [ ] Run fixtures to confirm RED; implement UI with translated copy and existing modal/container patterns. No duplicate phone viewer or new navigation section.
- [ ] GREEN: Node syntax checks, new fixtures and recorder/held/popup UI regressions.
- [ ] Browser verification once at 1280 and 1728: held → live swipe/back/click → result → remember → return; keyboard focus and no overflow. Use isolated fake phones, never clear localStorage.

### Task 5: Branch integration and release verification

**Files:** modify `backend/farm/{context,steps_text}.py`, `backend/farm/recorder/{steps,codegen}.py`, `frontend/js/recorder.js`, `frontend/strings/ru.json`, `docs/recipe-format.md`; create `backend/tests/test_situation_branch.py`, `docs/scenario-situations.md`.

**Interfaces:**
- Branch optional `args.on_unknown: ask|continue|fail`; missing field preserves old continue/report behavior.
- Unknown branch can enter the same teaching mechanism; its saved sequence becomes an explicitly named recorded child scenario and branch arm, not an unbounded goto.
- If branch matched more than one contradictory alternative in the new strict mode, ask rather than select by incidental order.
- Child scenario creation and parent publication need staged ownership/receipts: parent conflict never overwrites existing child and leaves any orphan candidate clearly labelled.

- [ ] RED: tests for legacy branch compatibility, new unknown policies, add-arm persistence, conflicting matches, nested return, frozen child dependencies and concurrent parent edit.
- [ ] Implement through existing branch/call, not another executor; GREEN targeted tests.
- [ ] Run one isolated combined regression suite for touched subsystems; validate backend import and JS syntax.
- [ ] Record real results in docs: automated cases, browser checks, remaining hardware checks; no clean/on-device claim from mocks.

## Self-review

Each spec section has an owning task: storage/UID→1, runtime/matching/limits/version→2, live teaching/idempotency→3, editing/UX→4, branches→5. Review-focus conditions appear in their owning RED steps. No implementation code or user data changes are included in this planning change.
