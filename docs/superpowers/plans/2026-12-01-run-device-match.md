# Подобрать N устройств в черновик — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans for follow-up implementation. Root-reviewed corrections below supersede the initial design. Product code is FROZEN for root MCP review; no stage/commit performed by this worker.

**Goal:** В существующем выборе получателей предложить конкретные N телефонов внутри явного scope, применить exact состав и передать его условия в readiness/таблицу.

**Architecture:** Чистый deterministic matcher + отдельный owner-bound UI/controller. Existing catalog, preflight и bounded readiness дают факты. Нового backend и AI нет; existing package/runner сохраняют собственный контракт binding snapshot.

**Tech Stack:** Plain JavaScript globals, HTML/CSS, pytest → Node VM.

**Spec:** `/tmp/farm-frictionless-new-research.md`, идея 1, плюс root corrections 2026-12-01 в этом задании.

## Global Constraints

- Явный picked/group/tag scope. Никакого fallback на все устройства, активное или sole online. Search не изменяет scope. Hidden исключены, offline/missing сохраняются как известные исключения.
- 1…200 телефонов, scope >200 не обрезается. Existing table limit serials×repeat ≤200 сохраняется.
- Online/preflight ready — доступность, не пригодность задаче. Неизвестная версия/измерение/сессия не становятся matched.
- При **явных API/app-version условиях** «Подобрать» делает один existing readiness request для exact scope, с теми же canonical requirements. В предложение попадают только fresh matched; unknown отдельным списком и не добирает K до N. Fresh mismatch исключается.
- **Без условий** быстрый neutral preflight shortlist; новый matcher не вызывает readiness. Existing ordinary readiness остаётся владельцем своей проверки формы.
- Known account dependencies разрешены: `accounts_complete=true`, known platforms проверяет preflight и текущие device.accounts platform/status summaries. Допустимые статусы new/active/login; account identity не выбирается/не меняется. Подпись «привязка есть, сессия не проверена»; login показан явно. Unknown/incomplete dependencies → manual route.
- Никакого autobind, account/credential list fetch, install, AI, queue ETA или фонового catalogue polling.
- Принятые serials фиксированы. Изменение online/busy/новые телефоны не заменяет и не сокращает состав. Если любой accepted member стал недоступен/unrunnable, ordinary launch блокируется до восстановления или явной ручной правки.
- Accepted API/version условия сохраняются при изменении params/repeat/trial и пока редактируется **ещё не принятое** новое предложение. Параметры инвалидируют proposal/evidence и запускают existing fresh readiness. Явное изменение membership/scenario освобождает provenance; новые условия действуют после принятия нового предложения.
- На «Применить K» повторно читается existing catalog; revision/completeness/dependencies должны совпасть. Drift/error/late response → не применять. До и после этого чтения перепроверяются displayed IDs и freshness, без rerank/replacement.
- Это frontend guard по снимкам фактов. `/api/run` не имеет атомарного revision/environment contract; не обещать freeze сценария или окружения на время выполнения. Account identity freeze начинается в existing preview/accept либо runner submission, не в proposal.
- Runtime устройства/браузер/сеть в ходе этих VM-тестов не использовались. Root владеет отдельной MCP-проверкой.

## Проверенные owning contracts

- `rundialog.js`: `rdTargets` — online/non-hidden subset ручного/group/tag выбора; `rdRunnable` — statuses ready/busy/login. Эти термины не означают matching заданным требованиям.
- Scenario DTO (`backend/farm/scenarios.py`) не содержит environment requirements. API/version вводятся явно как условия подбора, не выводятся из текста/тегов.
- `GET /api/scenarios/blocks`: `needs_accounts`, `accounts_complete`, `bundle_revision`, `error`; requirements включают known child dependencies. Custom/dynamic/incomplete sources остаются manual.
- `POST /api/run/preflight`: current availability + known account dependencies, без revision/binding-ID contract.
- `GET /api/devices`: account platform/status summaries, online/enabled/rest/busy. Нет измеренной сессии, текущей app version, binding ID или надёжного ETA.
- `POST /api/devices/readiness`: `{serials,force,requirements?}`; canonical `{schema:1,min_api?,apps:[{package,version_code}],emulator_policy:'unspecified'}`. TTL 30 секунд, concurrency4, batch20s; exact versionCode строкой до24 цифр. Response requirements/check revision, timestamps и age_ms проверяются, overall matched без соответствующих check facts не принимается.
- Existing package preview/accept фиксирует и валидирует bindings; новый handoff переносит canonical conditions, но не readiness receipt/preview authority.

## Дизайн после review

Один раскрываемый режим внутри existing recipient editor: «Подобрать по количеству и условиям».

1. Scope подпись + N + «Подобрать» — основной путь. Технические поля скрыты в optional «Условия приложения»: min API, одна exact package/versionCode пара.
2. Явный подбор читает catalog, затем preflight и при условиях — один bounded readiness exact scope. Старый owner/scope/count/scenario/params ответ игнорируется.
3. Результат показывает конкретные телефоны с основаниями, K/N, отдельно неизвестные данные и исключённые. Общий disclaimer о незаданных API/version не повторяется в каждой основной строке.
4. Account-sensitive задача с complete known dependencies поддержана: подтверждается существующая platform/status привязка, сессия остаётся непроверенной.
5. «Применить K» сверяет catalog revision ещё раз, проверяет freshness и допустимость отображённых IDs, затем записывает exact RD.picked и who=phones. Результаты новых poll не переранжируют выбор.
6. Existing preflight/readiness после принятия проверяют все accepted IDs, включая ставшие offline. Условия входят в scope.key, request body и сохранённый raw response. UI disabled и `rdGo` независимо проверяют exact composition + conditions; acknowledgement ошибок не обходит mismatch/unknown условий.
7. Params/repeat/trial edits сбрасывают evidence, сохраняя accepted requirements. Explicit manual membership/scenario edit освобождает selection provenance.
8. Таблица получает exact serials, literal values, repeat и canonical requirements. `tpDraftPrepare` копирует requirements в existing UI draft shape; никаких старых ready/preview receipts.

## Рассмотренные варианты

- **Реализован:** deterministic proposal на existing endpoints с честными matched/unknown/account facts.
- «N первых online» отклонён как недостаточно полезный и вводящий в заблуждение.
- Новый scheduler/backend identity freeze/leases/atomic environment guard отложен: это отдельный контракт; текущая реализация не выдаёт его за существующий.

## Files и интерфейсы

Created:
- `frontend/js/run-device-match.js`: `rdMatchScope`, `rdMatchRequirements`, `rdMatchRequirementsKey`, `rdMatchScenarioIssue`, `rdMatchEvidence`, `rdMatchBuild`; no DOM/network/storage.
- `frontend/js/run-device-match-ui.js`: `rdMatchReset(owner)`, `rdMatchHtml()`, `rdMatchChanged(reason)`, `rdMatchInput`, async `rdMatchPropose()`, async `rdMatchApply()`, `rdMatchAccepted()`, `rdMatchAcceptedRequirements()`, `rdMatchAcceptedIssue({data,receivedAt})`.
- `frontend/css/run-device-match.css`: compact controls, optional conditions, wrapping, keyboard-scrollable reasons.
- `backend/tests/test_run_device_match_js.py` — pure facts/scope tests.
- `backend/tests/test_run_device_match_ui_js.py` — async owners, bounded requests, revision-on-apply, stale acceptance, proposal-vs-accepted conditions.
- `backend/tests/test_run_device_match_integration_js.py` — real RD + TP draft integration contracts.

Modified, after root released freeze:
- `frontend/js/rundialog.js`: reset after openModal before scenarioChanged, chooser hook, explicit edit invalidation, accepted exact preflight/readiness scopes, canonical conditions/raw response, launch gates, handoff.
- `frontend/js/task-package-draft.js`: canonical requirements → copied draft shape only.
- `frontend/index.html`: only 1 CSS + 2 script includes for matcher. Concurrent diagnostics hunks preserved, not authored/staged here.

Significant controller contracts:
- `rdMatchChanged('parameters')` invalidates proposal/evidence **without clearing accepted requirements**.
- `rdMatchChanged('proposal')` invalidates an unaccepted proposal without changing accepted picks/conditions.
- Other explicit change reasons clear accepted provenance; polling/render does not call these hooks.
- Async apply captures state/owner/seq/context. If revision mismatches or context changes, existing selections remain unchanged.
- `rdMatchAcceptedIssue` checks current inventory and current exact preflight before environment evidence. With explicit conditions, unknown/mismatch remains blocked despite diagnostics acknowledgement.
- Pure build result: `{status,key,scope,count,serials,rows,unknown,excluded,shortfall,error,requirements,scenarioRevision}`. Neutral rows have evidence `not_configured`; configured proposals contain matched rows only.

## Review Focus

1. Late scope/owner/condition/parameter changes do not overwrite choices — covered by UI deferred-response tests.
2. Malformed/stale/unrelated requirement facts never become matched — pure tests cover missing checks/revision, wrong expected requirements, huge versionCode, clock rollback and receipt-age TTL.
3. Known child account dependencies supported, incomplete dependencies manual; missing/banned/unknown status never proposed — pure and UI tests.
4. Accepted phone disappears or becomes unrunnable: no silent partial run/replacement; manual change releases guard — real integration test.
5. Params/repeat/trial do not strip accepted explicit conditions; ack errors cannot bypass gate; handoff preserves exact rows and conditions — real integration tests.
6. Catalog revision changes before acceptance: one explicit reread rejects drift; pending acceptance cannot win over an edit — UI test.

## Task status and validation

- [x] Task1 pure helper: tests written first; observed ENOENT failure before implementation; 4 pure tests pass.
- [x] Task2 isolated controller/CSS: tests written first; observed missing module failures; async behavior/ownership checked. Regression test caught removal of accepted conditions while editing an unaccepted proposal; RED→GREEN fix preserves previous accepted conditions.
- [x] Task3 integration: tests failed on absent reset/hooks/requirements handoff, then passed after implementation. Extra revision-on-apply test failed on stale revision acceptance, then passed after adding explicit reread and owner checks.
- [x] New suite: **14 passed** using `PYTHONDONTWRITEBYTECODE=1 ./.venv/bin/python -m pytest -p no:cacheprovider -q --tb=short backend/tests/test_run_device_match_js.py backend/tests/test_run_device_match_ui_js.py backend/tests/test_run_device_match_integration_js.py`.
- [x] Existing focused regression: **21 passed** using `PYTHONDONTWRITEBYTECODE=1 ./.venv/bin/python -m pytest -p no:cacheprovider -q --tb=short backend/tests/test_run_recipient_scope_js.py backend/tests/test_run_table_handoff_ui_js.py backend/tests/test_task_package_draft_ui_js.py backend/tests/test_run_readiness_js.py backend/tests/test_run_preflight.py backend/tests/test_run_parameter_sets_js.py`.
- [x] Reviewed targeted integration diff. No full suite, ADB, runtime probe, browser, network or git stage/commit executed by this worker.
- [ ] Root MCP UI verification at local8843; worker code frozen for review.
- [ ] Root final review/integration commit.

## Speed win и границы доказательства

На большой группе N+подбор+принятие заменяет поиск и N отдельных отметок. Default path uses metadata/preflight only; explicit environment constraints pay for one bounded scope probe. Unknown не маскируется как ready ради скорости. Нет AI latency и новой серверной службы.

Catalog reread на принятии имеет реальную стоимость bundle traversal; не обещать нулевую задержку. VM tests доказывают request counts, scope и state contracts, но не измеряют человеческое время или live-device скорость. Research цель −50% времени остаётся гипотезой; root MCP может оценить форму, а controlled synthetic task comparison — клики/время.
