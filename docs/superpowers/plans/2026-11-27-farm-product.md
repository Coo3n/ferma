# Farm Product Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans, inline. User delegated decisions; proceed without another review gate.

**Goal:** Reliable, simple Android fleet workflows with consistent UI and useful automation improvements.
**Architecture:** Reuse existing runner and frontend. Share UI primitives, freeze accepted execution inputs and surface trustworthy results.
**Tech Stack:** Python/FastAPI, vanilla JS/CSS, local Golos.
**Spec:** docs/superpowers/specs/2026-11-27-farm-product-design.md

## Global Constraints
- Preserve working features and user data; isolated worktree and audit data.
- No new framework/dependency unless necessary. Russian copy through ru.json, existing design tokens.
- Few meaningful tests; MCP verifies user paths. No public broadcasts or real account side effects in checks.
- Source remains based on df55f76. Integrate only verified changes back to user checkout.

## Review Focus
- Edited scenario after queueing or trial must not change accepted execution.
- Cancel before fanout must prevent remaining devices from starting.
- Failed requests and late responses must leave recoverable, truthful UI.
- Narrow screens and long Russian text must preserve primary actions.
- Existing recorded recipes, assets and manual Python scripts must remain usable.

### Task 1: Reliable unavailable-backend response
**Files:** frontend/dev_server.py; backend/tests/test_dev_server_proxy.py.
**Interfaces:** same /api proxy, HTTP 502 with UTF-8 body and ASCII reason.
- [x] Reproduce missing backend using mocked connection and in-memory response; assert 502 and readable explanation, no UnicodeEncodeError.
- [x] Put Russian details in send_error explain body, use standard ASCII reason.
- [x] Run only proxy regression and syntax check; verify failed API path through MCP later.

### Task 2: Accepted execution revision
**Files:** backend/farm/scenarios.py, devices/runner.py, api/ai.py, versions.py; focused runner regression.
**Interfaces:** snapshot of code, recipe, assets captured at submission and reused by queued jobs and trial followers; AI report must refer to same revision.
- [x] One integrated regression: edit source/assets between enqueue/trial and followers; all accepted jobs execute original inputs.
- [x] Implement frozen execution bundle, preserving line map and repair context; handle snapshot failure before enqueue.
- [x] Run targeted runner/trial/version checks, including cancellation; expose revision in run report.

### Task 3: Unified interface and main workflow
**Files:** frontend/index.html, design/tokens.css, css/base.css, section CSS, js/scenarios.js, ai-wizard.js, jobs.js, accounts.js, strings/ru.json.
**Interfaces:** shared header/actions/empty-state styles; current navigation/API remain.
- [ ] Standardize hierarchy and states across all sections; simplify controls and unify terminology.
- [ ] Keep one creation entry and clear next action in wizard; make trial and outcomes legible.
- [ ] MCP desktop/narrow checks of fleet, scenarios/editor, gallery, apps, jobs/problems, schedule/accounts and key dialogs; fix findings. Syntax/translation checks only for affected files.

### Task 4: Useful functional differentiation
**Files:** existing preflight, runner report, repair and UI modules selected from actual need.
**Interfaces:** one flow from readiness -> accepted revision -> result evidence -> scoped repair.
- [x] Reuse existing trial/repair; show readiness reasons, version-bound evidence and concrete recovery actions.
- [ ] Measure operator steps, first-success time, latency and recovery on a representative available task. Distinguish local simulation from real phone/model.

### Task 5: Integration and review
- [x] One independent whole-change review, resolve material defects.
- [ ] MCP end-to-end verification on isolated data; preserve evidence and limitations.
- [x] Apply verified edits to original clean checkout with filesystem permission, verify resulting diff and launch actual app.

Integration note: original-source preview runs with synthetic data and no hardware workers. Real phone/model execution and first-success measurement remain unverified; broad UI work continues. Snapshot covers scenario files/assets, normal local Python imports and adjacent resources; external packages and dynamic importlib imports retain process behavior. See progress ledger for exact evidence and benchmark.
