# Saved-run comparison verification — 2026-12-01

Implemented an automatic, read-only comparison inside an existing failed-job card. It selects a prior clean retained run only when accepted execution inputs match. Known environment mismatches exclude candidates; unmeasured environment is explicitly labelled. It does not infer a cause or a service-side outcome.

## Verification

- Root combined targeted suite: 138 passed (comparison, artifact safety, HTML reports, replay, visual steps, failure clusters).
- Independent review found a report-publication race: a partial JSON file could permanently disable comparison. Two regressions were demonstrated before the fix. Final root comparison UI suite: 11 passed. Reviewer confirmed the fix, 2 focused tests passed.
- Actual frontend and actual read-only backend routes on an isolated synthetic localhost fixture: trusted pair with two loaded images, incomplete-environment reference, missing current screenshot/details, legacy report without execution snapshot.
- Report link opened the saved HTML report at the correct numeric step anchor.
- Desktop comparison width equalled its scroll width (886px); heading chevron was corrected and visually checked.
- Mobile viewport command did not alter this browser surface: requested 390px remained 1280px. Responsive CSS exists, but mobile visual validation is NOT claimed.
- No real devices, scenario executions, model calls, or outbound requests in the fixture. The images are synthetic and labelled accordingly.

## Limits

The reference catalogue uses retained in-memory jobs. Pruning or process restart can remove comparison candidates; legacy reports alone are insufficient. Complex control flow and uncertain/private input snapshots are excluded. Success images are post-step, failure images are captured at failure; these phases are labelled. Successful UI execution does not prove a platform-side transaction or current account session. Real-device coverage and time saved remain unmeasured.


## Additional narrow-layout verification

Comparison was additionally checked in an actual 390px and 760px iframe browsing context (same production frontend and synthetic backend). At 390px the comparison was 357px wide with scrollWidth357 and one image column331px; at760px it was727px wide with two344.5px columns. Both saved images loaded. This proves responsive layout in the browser engine, not physical touch or whole-application mobile coverage.
