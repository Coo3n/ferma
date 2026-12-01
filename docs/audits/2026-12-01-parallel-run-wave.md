# Parallel run reliability and responsive remainder

## Implemented
- Group runs reserve one durable command ID per POST using the shared Web Lock. Unknown outcomes stop the chain; accepted groups are removed from the current selection. Recovery uses GET and remains accessible with no scenarios or selected groups. The whole group plan is not persisted; after interruption, the operator explicitly selects remaining groups.
- Builder uses the same reservation and recovery contract. Step ranges, speed and screenshot options remain frozen; unknown sends never become a fresh whole-scenario run. Late responses cannot attach status to another editor/device.
- Fresh IDs are released when ownership changes before POST. Previously sent retry IDs are retained. Group scope is revalidated after waiting for the lock.
- Remaining-task editor stacks fixed recipients and editable parameters into cards at <=600px. Full-width table is retained on desktop. List/result filters share quieter styling and CSV is secondary. Ordinary new-task tables retain column controls and horizontal scrolling.

## Verification
- Root integration: 127 scoped tests passed before two independent-review race findings; final command subset after fixes: 110 passed. The unchanged visual subset had 19 passing tests. Node syntax and git diff checks passed.
- Independent review found two P2 races (retry identity cleanup; group selection drift during Web Lock); both fixed and confirmed with two targeted regressions.
- CUA full-app synthetic fixture: preparation from a source with one completed and one pending row; only pending row prepared. At 390px document client/scroll width 390/390, editor 325/325. Screenshot inspected. Edited scalar parameter and explicitly validated: read-only readiness completed, no trial launched. At 768px document 768/768, editor 662/662. Desktop 1280px table inspected.
- Viewport overrides reset; private review tabs closed. No physical device or external service actions. No full-product audit or full-suite claim.
