# Batch file assignment verification — 2026-12-01

The existing editable task table now offers “Fill empty” within an explicitly selected file column. It previews exact file-to-row pairs before one atomic application. One selected file can fill every empty row; otherwise file count must equal empty-row count. Existing cells remain unchanged.

## Evidence

- Implementer: 11 targeted tests passed; independent reviewer: 12 passed including import regression checks; no P1/P2 findings.
- Root observed two new tests during their RED stage (condition-edit invalidation and keyboard focus restoration). After the fixes, both passed in a focused rerun.
- Root MCP on the final production JS/CSS in a synthetic standalone fixture: 12-to-12 proposal left cells empty until acceptance, then assigned exact lexical filename order; 1-to-12 filled the shared file; partial grid retained both previously assigned values; 5-to-12 mismatch left every cell unchanged and explained the count mismatch.
- Long Russian filenames wrapped in the inline row proposals. Keyboard focus returned to the table after application. Captured browser error log was empty.
- No backend uploads, real device delivery or scenario execution were performed. The fixture blocks network calls. Mobile visual validation is not claimed; browser viewport override was unavailable in this session.

## Contract

Proposal acceptance is bound to the exact dialog owner, grid, generation, schema, ordered rows and selected file metadata. Editing or a relevant async response invalidates the proposal. Application clears prior preview/readiness/trial/command receipts. Server-side file verification and the existing trial workflow remain required. No new page, modal or endpoint was introduced.


## Additional narrow-layout verification

Final batch-assignment UI was additionally checked inside a390px iframe browsing context. Available document width381px after the scrollbar; body381px, root349px/scrollWidth349px, proposal347px/scrollWidth347px. The existing table scrolls horizontally within its338px viewport (content706px), while the proposal text and actions wrap. This is browser layout evidence, not physical-device gesture verification.
