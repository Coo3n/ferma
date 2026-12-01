# Scheduled dispatch recovery

A scheduler tick used to enqueue a job and persist `started` at the end of the
tick. A crash or failed save between those operations could enqueue the same
scheduled slot again after restart.

Each due slot now persists an `unknown` dispatch claim before enqueue. Failure
to persist prevents submission. Once handed to the runner, an uncertain outcome
is never automatically retried. A successful response records the accepted job
ID; `started` is acceptance, not proof of completion. The plan links to the job
report, which can read the saved artifact after a process restart.

Unreviewed unknown outcomes remain visible across day/window/target changes.
Further scheduled slots for the same schedule and phone wait for an explicit
operator decision. Other phones are independent. “Разрешить следующие запуски”
requires a second click and records permission for future slots; it does not
rerun the uncertain slot, claim it succeeded, or automatically catch up earlier
slots. A failed save keeps the block. The permission is idempotent for the exact
schedule/date/serial/slot reference.

This is conservative dispatch recovery, not an exactly-once transaction with
Android or a remote publication service. A crash before enqueue may leave an
unknown slot that actually did nothing. Confirm the application/service result
before permitting further activity.

Verification: targeted regression reproduces pre-claim disk failure, post-enqueue
crash/write failure, restart, and pause/edit. Integration uses actual Runner
submission/execution/report creation for passed, failed and cancelled jobs with
hardware boundaries stubbed. Real-device package verification is separately
recorded in `environment-requirements.md` and does not prove scheduler execution
on a physical fleet.

A review dated today retains its cutoff even when the uncertain slot is several
days old. Cleanup considers the review date as well as the scheduled date. The
next-run calculation holds the scheduler RLock, avoiding iteration races with a
concurrent tick that creates another schedule's state.

MCP: a synthetic unknown dispatch from25November remained visible on30November,
with its original date and a blocked phone. Explicit two-click permission removed
the warning and preserved UNKNOWN+reviewed_at in the stored state, without enqueue.
At390px the page's client/scroll widths were390/390; the card was349px and warning
323px. A separate accepted demo slot opened its matching phone's job report.
Evidence: `/tmp/farm-recovery-ui-audit/mcp-schedule-recovery-proof.json`.
