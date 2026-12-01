# Diagnostic follow-ups Implementation Plan

> For agentic workers: use subagent-driven-development or executing-plans, with narrow ownership below.

Goal: persist a measured device discrepancy, recheck only that serial against immutable original requirements, and retain a truthful before/after without dispatch.
Architecture: bounded SQLite follow-up cards copy server-owned receipts or saved package evidence; existing ReadinessChecker does one force read. UI inline actions preserve task-package draft; separate saved-check dialog provides later access.
Tech: existing Python/FastAPI/SQLite and vanilla JS/CSS/modal primitives. No dependencies.
Spec: docs/superpowers/specs/2026-12-01-diagnostic-followups.md. Existing user autonomous implementation authorization applies; no new approval workflow.

## Global constraints
- Main /Users/hlamov.ilya/android-farm_final base c638281; original repo only. No commit/push by agents.
- No calls to real devices, services or model during implementation tests. No protection bypass or stealth.
- No changes to dispatch/admission/preflight scope, no jobs/attempts/commands for diagnostic rechecks.
- Real checker observation_started_at must be >= recheck request start; force may join an older in-flight measurement. Older/missing start => unknown comparison (observation_predates_recheck), no automatic retry and no timestamp rewriting.
- Historical mismatch remains historical; only a new fresh matched check supports a specific measured improvement. Unknown is never fixed. Same immutable requirements/revision.
- Missing/corrupt/expired server source fails, never reconstruct facts from client. A live receipt may be up to1hour old as historical baseline; retain actual observation timestamp/status.
- Bounds:100 cards,20 rechecks/card,256KiB/card and16MiB total; exceed returns409, no silent eviction. Store only requirement comparison+device status/times/error+source, no raw profile/CSV/account/params. 0600 file.

## API contract shared by backend/frontend
Prefix /api/diagnostic-followups
POST '' body EXACT one source: {receipt_id,serial} OR {package_id,command_id,serial}. No client facts/requirements accepted. Deduplicate identical source+serial. Success returns Card.
GET '' -> {items:[CardSummary],limits:{cards:100,rechecks:20}} newest updated first.
GET '/{id}' -> Card.
POST '/{id}/recheck' body {request_id: UUID-like max64 string}; idempotent on samecard+request; force one serial, saved frozen requirements. Returns Card. Busy/concurrent oncard409; failed unknown observation persists; storage failure503 and never says saved. No auto retry on uncertain POST; GET retrieves persisted state.
Card={id,serial,device_name,created_at,updated_at,requirements,requirements_revision,source:{receipt_id? ,package_id?,command_id?},baseline:Observation,rechecks:[{id,request_id,checked_at,observation:Observation,changes:[{id,before,after,status}]}]}.
Observation={serial,status,checked_at,age_ms,requirements_check:{status,requirements_revision,checks:[existing evaluatorcheck fields]},error?}.
changes.before/after are full normalized check objects. Changes status: resolved only baseline mismatch→fresh matched; confirmed for baseline unknown→fresh matched; remaining for newmismatch; unknown for newunknown/stale/missing; unchanged otherwise. This labels a specific condition, not complete device/service success. Baseline/after comparison statuses retained. Summary={id,serial,device_name,created_at,updated_at,requirements_revision,baseline_status,latest_status,recheck_count}.
Errors FastAPI detail Russian helpful; 404 missingcard,409 unavailable historical source/limits/busy,422 invalid input,503 storage.

## Review focus
1. Same request repeated/lost response: no duplicate observation or concurrent device call.
2. Before-first-trial snapshot save must not create/accept package or discard CSV; after-accept source immutable manifest.
3. Stale baseline vs new fresh result; changed requirements in draft cannot reinterpret old card.
4. Closed/replaced modal, stale replies, failure response must not overwrite another card or make historical observations current.
5. Disk/full limits and missing/offline devices show error/unknown, no claimed improvement or automatic command.

## Task1 Backend (agent durable_memory)
Files own: backend/farm/diagnostic_followups.py, backend/farm/api/diagnostic_followups.py, backend/farm/api/__init__.py, backend/farm/readiness_receipts.py as minimal validated source accessor, backend/farm/device_readiness.py observation_started_at only, backend/tests/test_diagnostic_followups.py.
- [ ] Red tests source authenticity/scope/revision/expiry; force onlyB41→42; persistence restart; no dispatch; duplicate/concurrent/lostresponse; errors/limits; unknown neverresolved.
- [ ] Implement service/store+routes with contract above. Use existing checker, receipt validation and saved package evidence; do not broaden exact-scope resolve used bylaunch.
- [ ] Run newtests + targeted receipt/environment tests; freeze/report. Root integrates commit afterMCP.

## Task2 Frontend (agent popup_flow)
Files own: frontend/js/diagnostic-followups.js, frontend/css/diagnostic-followups.css, frontend/js/task-package.js, frontend/index.html; new backend/tests/test_diagnostic_followups_js.py.
- [ ] Read current modal/style conventions; implement contract using network fixtures in tests first.
- [ ] Current readiness mismatch/unknown with configured requirements and saved receipt: inline 'Сохранить для перепроверки'. POST save copies server source; show inline savedcard and 'Перепроверить телефон', before→after concise, methods/times in details. Do NOT replace task-package modal or resetCSV/params/readiness. Independent recheck must not update launch readiness or receipt.
- [ ] Historical package entry mismatch/unknown: same inline flow source package_id+command_id+serial. Existing no live recheck of historical receipt remains; the newcard is distinct with explicit action.
- [ ] Farm-tools menu add single 'Сохранённые проверки' entry; list/detail in existing modal, no duplicate footerclose. Emptystate one explanation no invented data. Detail baseline/latest differences, time, oneprimary recheck, prior rechecks collapsed. No giant paragraphs.
- [ ] All sourceids escaped via data attrs; owner/sequence guards, singleflight, lostresponse GET recovery no repeatPOST, draftpreservation. Keyboard/accessible labels. Use existing tokens, compactcontrols, responsive.
- [ ] Targeted JS tests realhandlers/DOMfixtures; report/freeze.

## Task3 Root integration
- [ ] Review exact source/contract and independent code review.
- [ ] Isolated MCP version41 baseline→42 recheck onlyone, zerojobs, UI reopen/persist; beforeaccept draft unchanged and historysource.
- [ ] Relevant integrated tests, record scope/evidence and metric N→1 only for actual measured fixture.
- [ ] Commit/push main, verifyremote, checkpoint. Goal fullscope remains active.
