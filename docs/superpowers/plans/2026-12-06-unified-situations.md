# Unified Situations Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans for integration; the authorized schema and frontend agents execute their own non-overlapping tasks. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** Один раз показать решение отсутствующей цели, помехи или новой ветки, сохранить для сюжета/приложения и применять автоматически с проверкой результата.

**Architecture:** Единая SituationRule хранится в recipe или versioned application registry. Frozen execution catalog фиксирует правила и зависимости; SituationRuntime переиспользует codegen обычных шагов и Context. Серверный teaching session связывает последовательные квитанции действий с точным held episode; frontend использует текущие recorder/pult/picker.

**Tech Stack:** Python 3.11/FastAPI, vanilla JS/CSS, pytest + Node fixtures, существующие Golos/tokens/Lucide.

**Spec:** `docs/superpowers/specs/2026-12-06-unified-situations-design.md` — явно одобрен пользователем 6 декабря 2026.

## Global Constraints

- Сохранить существующие shell/sidebar/nav/layout; точечные дополнения recorder/held/popups, без пересборки сайта.

- Работать только в предоставленном worktree `codex/farm-unified-situations`, не менять original checkout и настоящий сервер/телефоны/данные.
- Сохранить одну primary кнопку на фазу, `t()`/ru.json, текущие tokens, пульт и recorder. Без новых библиотек.
- Scope `scenario|application`; app binding не читает ambient параметры caller; показ не воспроизводится повторно ради продолжения.
- 3 попытки правила/эпизод, 10 обходов/запуск, 60 секунд/эпизод; отмена между действиями.
- Не менять accepted bundle при сохранении; queued не означает completed, unknown action не повторять.
- Старые guards/branch совместимы; новые неоднозначные правила останавливаются; без правил нет лишнего device I/O.
- Проверки изолированы; root baseline известен: 169 passed и один старый failure `test_execute_с_остановкой_и_патчем` (fake scenario без key).
- Пользователь явно выбрал агентное исполнение и подтвердил проект; повторный approval плана не требуется по developer. Push/merge не выполнять.

## Review Focus

1. Application rule, вызванное другим сюжетом, не подхватывает его случайно одноимённые параметры: own bindings only.
2. Поздний action/finish/continue и два браузера не управляют новым held episode; queued/unknown не продолжают преждевременно.
3. После показа branch child выполнен один раз; продолжается следующий statement родителя, mandatory шаг не превращается в generic skip.
4. Rule edits, scope moves, nested call и recipe writers сохраняют UID и frozen dependency identity.
5. Same caption in different app/system window, two matching rules, empty observation и failed postcondition не приводят к автонажатию.

---

### Task 1: Schema, storage and frozen recipes (schema agent)

**Files:** create `backend/farm/situations.py` (+ `situation_store.py` if needed), tests `test_situations_schema.py`, `test_situations_storage.py`, `test_situations_execution_snapshot.py`; modify recorder steps/save/codegen, api/recorder and execution.

**Interfaces:** `normalize_rules(raw, steps=None, *, owner='')->list`, `list_rules(scenario='', package='')->dict`, `save_rule(rule,scenario='',expected_revision='',command_id='')->dict`, `delete_rule(id,scope,scenario='',package='',expected_revision='')->dict`, `read_application_rules()->list`. `SituationConflict(ValueError)` signals revision conflicts. Frozen catalog `.situation_rules: dict[str,list]` holds local + applicable app rules and recursively captured call dependencies.

Rule contract: `{id,revision,scope,scenario,trigger,step_uid,package,app_version,when,steps,expected,bindings,enabled,max_attempts}`. `when={any:[{all:[selector],none:[selector]}]}`, expected adds package. Trigger is `step_missing|screen_obstacle|branch_unknown`. Stable UID preserved on normalize; duplicate UID rejects. Bindings are `{name:{source:'literal',value:...}|{source:'account',platform,field}}`.

- [x] Write and observe RED tests for local/app isolation, UID move/duplicate, schema invalid predicates/actions/result, omitted situations preservation, expected_revision conflicts, repeat command receipt and app-binding validation.
- [x] Implement normalized schema, atomic registry and recipe persistence through existing save lock/rollback. Do not silently drop crop/UID/rules. No migration of user files.
- [x] Write and observe RED freeze tests: edited app rule changes new bundle; old accepted catalog unchanged; call dependency included; absent rules leave existing paths compatible.
- [x] Implement rule snapshot and dependency capture, then GREEN new tests plus existing recorder-save/execution-revision tests.
- [x] Record focused results and exact interface in task ledger; local commit optional.

### Task 2: Runtime and Context integration (primary agent)

**Files:** create `backend/farm/situation_runtime.py`, tests `test_situation_runtime.py`, `test_situation_context.py`; modify `context.py`, `devices/runner.py`, `stepflow.py` if required.

**Interfaces:** `SituationRuntime(ctx).recover(event, step_uid='', check_original=None)->bool`, `observe(ctx)->dict`, `matches(predicate,observation)->bool`. Context supplies current owner/UID and frozen catalog rules. Runtime reports failed/ambiguous/limit as typed `SituationBlocked`, not generic retry. `ctx._situation_probe(event,check_original=None)->bool` used at safe missing/expect/branch boundaries and once at recorded step boundary for known obstacles.

- [x] RED tests: no rules/no I/O; one rule/verified result; wrong package; scope priority; ambiguous match; postcondition failure; fresh screen between handlers; nested recovery disabled; 3/10/60 budgets; cancellation; own app params restored after call.
- [x] Implement one observation per candidate check, shared matching and existing codegen execution of validated ordinary steps; require allowed call graph actions and no unknown-side-effect retry.
- [x] RED Context tests for safe-search integration, nested owner restored, branch unknown strict policy and manual branch completion once. Add private `HOLD_HANDLED` only for teaching-verified branch handling; normal public decide cannot skip arbitrary mandatory action with it.
- [x] GREEN runtime/context tests plus guards/branch/hold targeted regressions. Update ledger.

### Task 3: Server teaching sessions and receipts (primary agent)

**Files:** create `backend/farm/situation_teaching.py`, `backend/farm/api/situations.py`, tests `test_situation_teaching.py`, `test_situation_api.py`; modify api router registration, screen action lane and runner held integration as required.

**Interfaces:**

- `GET /api/situations?scenario=KEY&package=PKG` → `{rules,revision}`.
- `PUT /api/situations/rules/{id}` body `{rule,expected_revision,command_id}` → saved rule; `DELETE` with scope/scenario/package/revision query → receipt.
- `POST /api/situations/teaching` body `{job_id,held_at,command_id}` → `{id,job_id,held_at,serial,scenario,step_uid,trigger,package,before,state,actions,receipts}`.
- `GET /teaching/{id}` → session with receipts.
- `POST /teaching/{id}/actions` body `{command_id,action}` → completed/failed/unknown receipt. Action payload reuses screen action shape. No background acknowledgement masquerading as completion.
- `POST /teaching/{id}/finish` body `{command_id,scope,name,when,expected,steps,bindings}` → `{saved,rule,session}`. Steps use recorder payload; predicates may be inferred only from reliable current target/before observation.
- `POST /teaching/{id}/continue` body `{command_id}` → `{continued,session}`. `POST /cancel` → session state. Saving and resume use distinct receipts.

- [x] RED tests for exact episode+lease, duplicate action receipt, serialized execution completion/failure, cancelled/changed hold, no doubled gesture on replay, restart unknown, correct branch continuation and save-success/continue-failure separation.
- [x] Implement durable sessions/receipts under isolated DATA_DIR; use existing ordered phone lane, validate before every mutation, mark action executing before touching phone and fail closed on unknown status.
- [x] Infer reliable before/expected context or require explicit picker; persist future rule separately from resume. Keep accepted run immutable.
- [x] GREEN API/service tests plus screen-action/held generation regressions. Update ledger.

### Task 4: Unified frontend flow and editing (frontend agent)

**Files:** new `frontend/js/situations.js`, `frontend/css/situations.css`, `backend/tests/test_situations_js.py`; minimal hooks in recorder/jobs/popups/repair/index/ru.json. Avoid unrelated restructuring.

**Interfaces:** `situationTeach(jobId,heldAt)` starts exact held session, stashes draft and reuses recorder; `situationAction(action)` routes live gestures through teaching action receipts; `situationRulesHtml/load(scenario,package)` renders applicable rules. Session completion publishes usual recorder payload and selected scope, then explicit resume. Use current action API contracts from Task 3.

- [x] RED JS fixtures for all three entry points, recording swipe/call/wait, scope save, stale response/device switch/modal close, queued gesture gating, saved/not-resumed, and rule edit/delete/toggle.
- [x] Implement one visible main path and existing step/picker components; preserve UID on move/undo, new UID on clone, include recipe situations in all save/draft writers.
- [x] Keep name/conditions/result advanced disclosure; default scope scenario, app name visible, no false verified label from manual show. Responsive 390/1280/1728 and narrow actual recorder column.
- [x] GREEN Node fixtures, syntax and ru.json key validation. Send changed paths/tests; primary integrates without clobbering.

### Task 5: Integration, fresh review and usable preview (primary + root)

**Files:** `docs/scenario-situations.md`, this plan task checkboxes; tests added only for material uncovered regressions.

- [x] Self-review all approved spec requirements against Tasks 1–4; resolve API mismatches with ledgered rulings and add reproducer before fix.
- [x] Run combined isolated targeted suite once after agents finish; record pre-existing baseline failure separately; do not broaden without new evidence.
- [x] Root reviews whole diff for correctness and spec coverage. Primary fixes important findings with focused RED→GREEN; no publication.
- [x] Serve real changed frontend/backend locally from worktree using isolated DATA_DIR and fake device fixtures; browser verify held→record→result→scope→save→resume, reopen and next auto run. Capture visual states and inspect at required sizes. No real device invocation.
- [x] Document precise verified behavior and remaining hardware checks; expose usable local preview URL, committed/dirty worktree state and changed branch. Final result must be implementation, not only prototype/docs.

## Self-review

Spec mapping: requirements/visual/flows→4; areas/storage/UID/versions→1; recognition/result/actions/speed/budgets/branch→2; lease/receipt/persistence/resume→3; coherent frontend and clean proof→5. Cross-cutting params and branch-completion findings are explicitly covered by Tasks 1–3. Existing demonstrated-repair/repair-memory remain separate historical-copy workflows, not duplicated or declared unified accidentally.
