# Android Farm: simple, reliable operations

User chose shared interface components and stronger automation reliability, then explicitly delegated further decisions and asked for fast execution, MCP verification and few tests. No further design approval gate applies.

Keep Python/FastAPI, vanilla JS, local assets, graphite/Golos and existing features. Primary workflow: choose/create task, inspect steps, verify on a phone, launch on selected phones, see actual outcomes and resolve exceptions. First release serves existing operators; market superiority is a hypothesis, not a completion claim.

Approaches considered: shared shell and end-to-end workflow (chosen), versus separate section redesigns (slower convergence). Reuse the current execution engine, trial launch, AI wizard and repair mechanisms.

Execution must bind code, recipe and assets to the accepted revision; changing a saved scenario must not silently change queued jobs or trial followers. Report tested revision and distinguish completed actions from verified business outcome. A proposed repair must be scoped and reviewed before reusing it.

UI: consistent section headers, actions, filters, list/detail structure, empty/loading/error states, terms and spacing. Hide advanced controls progressively. Retain fast direct control and bulk actions. Improve creation -> trial -> batch -> result without another parallel editor.

Verification: targeted regressions for data/execution invariants; MCP for real UI behavior, navigation, responsive layout, cancellation and errors. Existing baseline: 2433 passed, 7 skipped, one sandbox socket-bind failure. No repeated full suite without integration evidence requiring it. Real hardware/model claims require real hardware/model evidence.

Delivery includes actual implementation, concise factual ledger and a verified local app. No commit/push/publish required. Do not modify user data during testing.


## Full audit scope, explicitly expanded by the user on 2026-11-30

Cover every section, subpage, dialog, popup and disclosure, not just primary routes. Build a source-derived inventory and track each surface as pending / code-reviewed / MCP-verified / fixed, with viewport and state evidence. A source inventory is not a completed audit.

Audit product utility, understandable action sequences, design consistency, responsive layout, element positioning, wrapping and expanded/collapsed states. Empty, loading, unavailable and error states must be distinct: hide irrelevant controls/empty metadata, offer a useful next action for empty content, and explain unavailable capabilities. Do not present absent measurements or failed loading as healthy/zero.

Compare current official competitor capabilities and clearly separate vendor claims, direct observations and our hypotheses. Prioritize simpler first success, truthful outcomes and recoverable automation. The goal remains the whole usable product; do not substitute a report or claim world leadership without evidence. Real device and gesture coverage remain separate from emulated layout checks.
