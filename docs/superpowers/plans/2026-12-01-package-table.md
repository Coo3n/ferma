# Таблица заданий и черновик — Implementation Plan

> For agentic workers: implement with `executing-plans` after root approval. No repository edits before that approval.

**Goal:** Перенести точный состав телефонов и общие значения из окна запуска в редактируемую таблицу; сохранить незавершённую подготовку при закрытии и возврате в пределах текущей страницы.

**Architecture:** Новый небольшой `task-package-draft.js` владеет моделью таблицы, сериализацией в существующие csv/mapping и единственным черновиком в памяти. `task-package.js` сохраняет весь нынешний preview → readiness → explicit accept → waves, добавляет UI и точки capture/resume. `rundialog.js` создаёт точный handoff до замены DOM. Никакого backend runner или нового API.

**Tech Stack:** Текущие vanilla JavaScript, HTML template strings, CSS variables; pytest tests with Node vm harness.

**Spec:** `docs/audits/2026-12-01-product-journey.md`, gaps 1–2, plus root task constraints in this chat.

## Global Constraints

- Не browser/MCP, реальные телефоны, модель, network, full suite, commit/push. MCP выполняет root.
- Draft хранится только в памяти. Не писать CSV, параметры и account values в localStorage/sessionStorage. Существующий pending command sessionStorage оставить без изменения контракта.
- Возврат не принимает пакет и не запускает ничего. Preview, readiness, wavePlan и generated commands не восстанавливать.
- Pending accept/start/retry/cancel/reconcile имеет приоритет; same command_id и immutable payload при recovery сохраняются.
- Explicit empty остаётся пустым; обновление S.devices не добавляет строки.
- До 200 строк и 64 колонок согласно backend. CSV импорт остаётся рабочим отдельным режимом; никаких обязательных ручных serial.
- Общие параметры читаются из DOM как строки; не использовать `paramsRead` без коррекции: он превращает текст true/false в boolean, а number округляет и clamp-ит. Backend остаётся авторитетом типов/limits.
- Не менять recorder, steptools, schedule, accounts, shared overlays CSS.

## Approaches and decisions

1. Рекомендуется: отдельный grid mode, генерирующий штатный csv/mapping, плюс текущий CSV import mode. Минимальный риск, одна серверная валидация, возможность использовать файлы/аккаунты/волны.
2. Универсальный CSV editor с парсером и двусторонней синхронизацией: больше scope и неоднозначность unsupported columns; отложить. Импорт CSV не обязан превращаться в grid в этом slice.
3. Новый JSON manifest/backend runner: отвергнут, дублирует нынешний контракт.

Одобрено root: repeat > 1 разворачивается в отдельные строки в порядке каждого телефона, максимум 200 строк. Показать «N телефонов · M заданий» и «Повторы представлены отдельными строками». При превышении лимита сохранить исходное окно и данные. Текущие проба и волны, без автозапуска.

## Ownership

- Modify: `frontend/js/rundialog.js` — только rdOpenTable/confirm copy и видимость table entry при отсутствии params.
- Modify: `frontend/js/task-package.js` — создание/возврат draft, grid integration, invalidation, list resume CTA, asset interactions.
- Create: `frontend/js/task-package-draft.js` — plain draft/schema/CSV helpers, no network/dispatch/storage.
- Create: `frontend/css/task-package-draft.css` — только `.tp-draft-*` scoped UI.
- Modify: `frontend/index.html` — одна script include перед task-package.js и одна CSS include, согласовать с root перед правкой.
- Create: `backend/tests/test_task_package_draft_ui_js.py`, `backend/tests/test_run_table_handoff_ui_js.py`.
- Existing focused tests can be adjusted only for intentional changed entry semantics. No broad test rewrites.

## Contract

`tpOpen(scenario, options = {})` accepts `{handoff?, entry?: 'create'|'list'|'detail', resume?: boolean, fresh?: boolean}`. Existing calls remain valid. `tpShow`/`tpList` use entry to avoid presenting a creation chooser while observing saved packages. Pending command always wins all entry options.

`handoff = {scenario, serials: string[], devices: {serial,name}[], values: {[param]: string}, schema: object, repeat: number}`.
- Phone mode serials are an exact snapshot of `RD.picked`, including chosen devices that just went offline or disappeared; backend preview diagnoses them. Empty picked never falls back to all.
- Group/tag/all mode snapshot current `rdTargets()` once at click (same eligibility as visible recipient count), then freeze array. No later group/tag evaluation.
- Raw form values are captured before closing DOM. Missing schema input is reported rather than silently defaulted away.

`tpDraftBuild(handoff) -> {schema, rows, columns, phoneCount, repeat, accounts}`. Each row has immutable serial/name, plain-string param values and optional account_id. Column mode is `param` or `file`, chosen per column because backend disallows mixing text/file mapping for one parameter. Supported schema: inferred scalar defaults; string/str/text, bool/boolean, number/int/integer/float and scalar options. Sensitive/secret/unsupported compound types produce explicit blocking messages; no secret values copied into a grid. Account ID remains optional and does not change login; selector may use existing bindings only, blank preserves backend behavior. No invented account binding.

`tpDraftPayload(grid) -> {csv, delimiter:',', mapping}` quotes commas/quotes/newlines (RFC CSV), uses generated unique headers instead of assuming param names do not collide with serial/account_id. Never convert numeric text to JS Number. File mode serializes exact selected asset filename, existing `assets` payload uses immutable upload ID.

`tpDraftCapture(state) -> snapshot|null`, `tpDraftRestore(snapshot) -> state fields`: editable mode/data/csv/mapping/source filename metadata, scenario, requirements, selected assets metadata+IDs, rollout preferences, open sections. Exclude root/package/pending/commands/readiness/preview/trial/wavePlan/busy/errors/transient upload/file-read state. Store one module-level snapshot. Capture active unaccepted state before replacing TP; model values already update on every input, so normal close requires no device-modal edit. Preserve original draft through list/detail/recovery. Clear only when that draft's accept positively succeeds or user explicitly discards/replaces it; unrelated package hydrate must not erase it.

`tpDraftInvalidate(state)` invalidates validation artefacts on grid edits, mode/schema changes and resume. Async responses must pass existing owner+seq checks. Capture on reopening must not accidentally consider hidden obsolete TP a new draft after its successful acceptance.

## UX

- Handoff opens «Данные для N телефонов», short text «Выбор и общие значения перенесены. Измените нужные ячейки».
- Actual semantic table with native inputs/selects: fixed device identity column (name, serial in disclosure/title), parameter columns, optional account column. Bool/options selects, numeric text input with inputmode decimal, multiline text fields only where needed. Each input accessible name includes phone+column. Error text near affected cell when preview gives row/column error; summary remains.
- Preserve current product tokens and typography. Horizontal scroll belongs only to labelled table region; surrounding dialog fits narrow viewport. Native Tab order, visible focus, sticky header/device column if compatible with current CSS. No role=grid custom keyboard contract.
- «Файлы для заданий» remains current upload/catalog. Eligible parameter column can explicitly switch to file mode, selects chosen immutable assets for each row. Switching mode retains prior text in model, makes replacement visible; deleting asset leaves an identifiable missing value and invalidates preview rather than picking another.
- Show compact common-values summary, material/account controls only when useful. No bulk-fill textarea masquerading as table.
- CSV mode retains original UI. Transition to import is explicit; retain grid in the draft until import selection confirms replacement, never on file-picker cancellation. CSV text export from grid optional only if cheap and safe; not a dependency for completion.
- If a draft exists, show scenario/time/count and «Продолжить подготовку» / «Начать заново». New handoff never silently overwrites it; incoming handoff may stay in transient chooser until explicit replacement. List also offers Continue, including empty package list.
- On resume: «Подготовка восстановлена. Перед запуском проверьте данные заново». Revalidate assets from server with existing asset catalog; never claim stale uploads ready. Missing/changed scenario schema is displayed, values preserved, preview blocked until explicit resolution or same-schema rebuild; no silent drop.
- Explain «Черновик хранится до обновления этой страницы». Add beforeunload guard only while meaningful unaccepted draft exists; remove guard after discard/accepted success. Reload persistence is out of scope.

## Review Focus

1. Two simultaneous entry contexts (existing draft plus new handoff) must not overwrite one another silently.
2. Group/picked change between render and click: snapshot only once at handoff; afterwards no auto-expansion, offline picked values survive.
3. Boolean-looking string, decimal precision, CSV quoting and field name collisions must survive exact serialization.
4. Schema change, uploaded-file deletion, optional account IDs and unsupported/sensitive types must be visible, blocking where necessary.
5. Close during preview/upload/uncertain accept: ignore stale diagnostics; preserve completed materials and exact pending command recovery, never create new command ID.

## Tasks

### 1. Pure model + exact handoff

- [x] Add failing Node vm tests for explicit empty, group/tag snapshot, offline selected, unchanged raw true/false strings and large decimal text, CSV quoting, header collisions, 200-row limit, unsupported/sensitive schema blocking.
- [x] Run only new tests; verify missing-function/behavior failures.
- [x] Implement draft schema/serialization helpers and rdOpenTable capture. Validate repeat and total rows before transition, keep current dialog on failure. Remove obsolete loss confirmation; make entry available for parameterless scenarios.
- [x] Run new tests and JS syntax checks. No dispatch/API calls from helpers or handoff.

### 2. Editable table and existing preview integration

- [x] Extend tests with real generated native-cell handlers: edit one cell, unchanged other rows, input values escaped, file column switch/selection and account empty semantics, invalidation before preview, no preview/accept on mere render.
- [x] Implement grid renderer + small scoped CSS, wire generated payload into existing tpPreviewPayload, leave CSV import path unchanged. Add script/CSS includes only after root ownership confirmation.
- [x] Show preview per-cell messages, retain existing summary/trial/readiness/rollout controls; all existing server conditions remain enforced.
- [x] Run new tests plus import/assets/waves focused regression tests.

### 3. Resume lifecycle and stale-state rejection

- [x] Add failing lifecycle tests: edit→close→accounts→reopen retains all cells, csv/mapping/assets/requirements; list/detail visits keep draft; explicit fresh/discard; draft/new handoff choice; schema drift/missing scenario; no browser storage writes; beforeunload guard semantics.
- [x] Implement capture/restore/chooser using one in-memory snapshot, original draft identity and existing owner+seq protection. Pending recovery remains first check and never resumes editing while unresolved.
- [x] Test close during deferred preview/catalog/upload and pending accept. Confirm diagnostics empty after resume, no late hydration of new owner, same pending ID retry, draft clears only on its own successful accept.
- [x] Run new tests, recovery/readiness/selection regression tests and JS syntax check once. If failures, repair only related behavior and rerun affected files.

## Verification commands (no execution during plan review)

Use project's available Python/pytest environment; no install:

`python3 -m pytest -q backend/tests/test_task_package_draft_ui_js.py backend/tests/test_run_table_handoff_ui_js.py backend/tests/test_task_package_import_ui_js.py backend/tests/test_task_package_assets_ui_js.py backend/tests/test_task_package_recovery_ui_js.py backend/tests/test_task_package_readiness_ui_js.py backend/tests/test_task_package_selection_ui_js.py backend/tests/test_task_package_waves_ui_js.py`

`node --check frontend/js/task-package-draft.js`
`node --check frontend/js/task-package.js`
`node --check frontend/js/rundialog.js`

Root MCP acceptance: 20 selected phones/common values→edit cells/materials→close→accounts→return; same rows/values, recheck required, no dispatch; 200 rows and narrow viewport; keyboard; empty selection; pending recovery. Real device execution not needed for this UI slice.

## Plan self-review

The plan covers both gaps; no repository edits or runtime/device actions performed. Intentional limitation: unsupported schema blocks handoff with explanation; no silent approximation. File mapping is per column per backend contract. Memory-only duration is explicit. Root must approve this contract and ownership before implementation.


## Implementation ledger — 2026-12-01

Tasks 1–3 complete in the working tree; no commit, network, device run or browser action.

- Ruling (root-approved): repeats expanded per phone up to 200 rows, with visible phone/task counts. No reduction to one execution.
- Ruling: preserve scalar custom types accepted by backend; account ID is an optional native text cell, checked by the existing server binding validator. No new account lookup or binding action.
- Ruling: existing empty package list still opens CSV creation when no draft exists. With a saved draft, list offers explicit resume/new preparation so editing a new CSV cannot silently replace the saved grid.
- Ruling: legacy recipient-scope test changed only its old destructive table-confirm assertions and new-module fixture; other recipient checks retained (root approved).
- RED→GREEN: model absent; handoff did not transfer; grid missing; deferred handoff mutation; recovery hidden on list entry. The current async test requires DONE to ensure every await completed.
- Extra ownership checks: typing does not replace the input DOM; background asset catalog repaint preserves a focused cell/caret and data scroll; accepted command clears only its associated draft.
- Verified: `.venv/bin/python -m pytest -q` for new draft/handoff, recipient scope, import, assets, recovery, readiness, selection and waves tests: **14 passed**. `node --check` all three changed JS modules and `git diff --check`: exit 0.
- Remaining root validation: review and MCP wide/narrow/keyboard/20+200 row experience. No claim of browser verification or actual device execution.
