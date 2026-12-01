# Account preparation and cancellation verification

Date: 2026-12-01. Scope: selected accounts → scenario → exact table; package cancellation; notification retry routing.

## Implemented
- Preserve all selected account IDs including hidden/missing records. Carry only account ID, bound serial and platform. Preparation does not execute or switch sessions.
- Reject known unsaved/binding drift before acceptance. Keep pending-command recovery ahead of local checks.
- Inline cancellation consequence, safe default focus, owner/revision-bound confirmation, one dispatch, stopping status.
- Package attempts in notifications open their owning result instead of ordinary rerun.

## Verification
- Root: 16 targeted tests passed (account handoff, ordinary table handoff, cancellation, notification package retry).
- Earlier integration: 104 targeted JS tests passed before the final no-parameter account-section hide; the affected handoff was retested above.
- MCP isolated fixtures used current production modules, extracted actual modal/parameter helpers and synthetic API responses. No physical device commands or external account operations.
- Desktop: three selected accounts including one hidden by filter became exactly three rows; preview payload preserved each account/phone pair. Readiness followed preview; no accept/run call.
- Cancellation: opening and declining sent zero commands; confirming sent exactly one cancellation. The UI showed stopping and removed the stop action.
- 390 px iframe: table overflow remained inside table, modal/body widths fit. Confirmation copy and two buttons fit.

## Remaining limits
A fresh iframe fixture reported MutationObserver.observe Node type error during modal interaction. The same fresh direct page completed scenario → table with no console errors. This isolates an iframe-specific issue, but its source is not established; narrow UI verification is not considered fully clean. Do not infer physical execution or whole-app audit completion from these fixtures.

## Product follow-up
The technical term “package” confused the user. Redesign the visible flow around “Запустить с разными данными” and account/phone/action rows, without changing frozen execution or retry rules. CSV is an optional input method.
