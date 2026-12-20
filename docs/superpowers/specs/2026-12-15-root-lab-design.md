# Root Lab: emulator-first root lifecycle

Status: approved for Phase-1 only, with the amendments below.

## Binding Phase-1 amendments

Name: **Root Lab Phase-1: ADB privilege lifecycle for AVD (experimental)**.
The operator approved Python/FastAPI, plain JavaScript and SQLite. Acquisition
is experimental behind `ROOT_LAB_ENABLE_ADB_ROOT`, default false. All writes
require explicit confirmation, dry_run=false and a fresh composite identity.
Physical phones are read-only. App-root and masking providers are absent.
Use `verified_root_adb_scope`, never an unqualified root-success claim.
Expose `/root/status`, `/root/verify`, `/root/auto-root`, `/root/rollback`,
`/root/mask`, `/root/unmask`, `/root/logs`; add `/root/snapshot` and
`/root/restore` for identity-bound Phase-1 snapshots. Existing lab-snapshots
remain separate, preserving their receipt format and behaviour.
Full user amendment in the implementation task takes precedence over the
earlier draft below, including explicit reason codes and required SQL fields.

## Intent and agreed choices

The operator wants automatic root, independently verified root/masking status,
an audit trail, and recoverable lab operations. Start with Android Emulator;
physical Android phones follow later. Extend the existing Python/FastAPI backend.
The existing frontend is plain JavaScript, not React.

## Approaches

1. Extend the current backend, reusing device ownership, monitoring and AVD
   snapshots. Selected by the operator. This avoids two independent schedulers
   issuing conflicting commands.
2. A separate TypeScript/SQLite service. Rejected because it needs a second
   device-lease protocol and duplicates existing infrastructure.

## Initial implementation boundary

Deliver the executable AOSP AVD lifecycle, durable jobs and command receipts,
REST endpoints, laboratory controls, and simulated-transport acceptance tests.
Real-AVD checks run only if a suitable dedicated AVD is present and the operator
confirms it is disposable test data. Report simulated and real checks separately.

ADB root and application root are separate capabilities. `adb root` must never
be reported as Magisk installation, application root, or masking.

The user has not supplied a Magisk-enabled AVD, Magisk version, hiding component,
or an application-side probe. In this initial implementation, those profiles are
explicitly unavailable, with machine-readable reasons. Mask/unmask endpoints
return a compatibility error without changing the device. They never synthesize
successful masking evidence. Physical-device flashing and exploit execution
also have no executable provider in this initial version.

This boundary is a proposed staged delivery, not completion of the full
Automatic Root + Root Masking requirement. Approval must cover this distinction.

## Compatibility matrix

| Profile | Acquisition | Verification | Restore |
|---|---|---|---|
| Local AOSP AVD, userdebug/eng, debuggable=1 | `adb root` | new connection, UID 0 | AVD snapshot plus explicit adbd-mode reconciliation |
| AVD already exposing UID 0 | no acquisition | fresh UID check | same |
| Play/production user image | root_unsupported | read-only evidence | existing AVD snapshots where available |
| Magisk-enabled image | provider unavailable initially | no masking claim | AVD snapshot only |
| Physical pre-rooted phone | read-only existing diagnostics | no provisioning initially | no AVD snapshot |
| Unlocked phone + patched boot/custom ROM | future exact-build profile | future | original image + independent data backup |
| Root exploit | no provider | root_unsupported | no action |

Compatibility depends on build identity and actual command results, not Android
version alone. No bootloader unlock, wipe, generic patched-image selection,
automatic fastboot retry or claim that a settings baseline is a device backup.

## Architecture

- `farm/root_lab.py`: typed requests, compatibility decision, root controller.
- `farm/root_lab_store.py`: SQLite jobs, events, command receipts, device state.
- `farm/api/root_lab.py`: REST API under existing `/api/devices`.
- Background executor: bounded queue, at most two workers, one job per serial.
- Use the existing registry's exclusive idle-action lease for each full job;
  ordinary runner jobs and laboratory monitoring must yield while it is held.
- Reuse existing snapshot checks and receipts through extracted shared helpers;
  do not call HTTP handlers recursively or nest the same device lease.
- ADB root restarts adbd. Explicitly allow that expected transport transition,
  then revalidate registry ownership, AVD name, build fingerprint, and boot
  identity before further actions. Serial alone is not device identity.
- Existing temperature/memory/reboot monitoring remains the source of telemetry.
  Root status adds current evidence and comparison with the saved root baseline.
- Initial UI uses bounded polling for job/event progress, matching the existing
  frontend. A new WebSocket infrastructure is unnecessary for this delivery.

## Persistence

SQLite tables:

- `root_jobs`: UUID, serial, AVD identity, action, state, request key, requested
  profile, request payload digest, dry_run, created/updated timestamps, deadline,
  baseline/snapshot IDs, error code and explanation.
- `root_devices`: serial + AVD identity, last job, root_status, mask_status,
  method, adb UID, app-root result, baseline, quarantine, updated timestamp.
- `root_events`: increasing sequence, job ID, timestamp, type, JSON payload.
- `root_commands`: command ID, job ID, argv JSON, start/end timestamps, timeout,
  result state, bounded stdout/stderr. Persist intent before dispatch.

A partial unique index prevents concurrent active jobs for a serial. Same
idempotency key and payload returns the existing job; mismatching payload is 409.
After process restart, unfinished jobs become interrupted/quarantined, not
silently retried. An interrupted write command has unknown outcome.
If command intent cannot be persisted, do not issue the command.

## State machine

```text
pending -> connected
connected -> rooted_already | root_attempt | root_unsupported
rooted_already -> rooted_unmasked
root_attempt -> rooted_unmasked | root_failed
rooted_unmasked -> verified_root              [fresh ADB UID=0; scope=adb]
rooted_unmasked -> masking_required           [masking requested]
masking_required -> root_unsupported          [no compatible provider]
root_failed -> restoring | error
restoring -> restored_clean | restored_masked | error
any active state -> error                    [identity loss / ambiguous result]
```

`masked_root` and `restored_masked` are reserved for a future provider with
fresh application-probe evidence. `verified_root` always carries a scope and
does not imply masking. Ready policy is explicit: require verified ADB root
for an ADB-root test; require successful masking evidence for a masked-app test.
Isolation is established before modification; readiness is a separate gate.

## Execution and rollback

Dry-run is the default. It records an intended plan and performs only bounded
read-only compatibility checks. A dry-run never marks a device ready.

Actual execution requires confirmation and a dedicated, idle laboratory AVD,
using the existing account checks. Save and verify a recovery snapshot before
`adb root`. Record original ADB UID and baseline identity.

Typical commands (all as argv with explicit serial, never shell interpolation):

```text
adb devices -l
adb -s SERIAL emu avd name
adb -s SERIAL shell id -u
adb -s SERIAL shell getprop ro.build.type
adb -s SERIAL shell getprop ro.debuggable
adb -s SERIAL shell getprop ro.build.fingerprint
adb -s SERIAL emu avd snapshot save GENERATED_NAME
adb -s SERIAL emu avd snapshot list
adb -s SERIAL root
adb -s SERIAL wait-for-device
adb -s SERIAL shell id -u
adb -s SERIAL emu avd snapshot load GENERATED_NAME
adb -s SERIAL unroot
```

Last command applies only when reconciling an originally non-root ADB mode.
Restoring an originally rooted baseline uses `adb root` and verifies UID 0.
Snapshot restore alone is insufficient proof of adbd-mode restoration.

ADB read timeout 6 seconds, root/unroot 15 seconds, transport wait 30 seconds,
snapshot command 60 seconds; whole job deadline 180 seconds. Read-only probes
may retry once within the deadline. No automatic replay of ambiguous writes.
Rollback gets a separate 120-second deadline.

Before any user-requested restore, save a new return snapshot using the existing
snapshot safety contract. If a protective snapshot fails, do not restore.
Automatic rollback occurs only with confirmed same AVD identity and a verified
owned snapshot. Otherwise persist quarantine and retain lab isolation. Restore
failure never becomes `restored_clean`.

Quarantine release is a builder-proposed policy: only successful rollback to
the job's owned, verified baseline snapshot, followed by identity and original
ADB-UID verification, clears persistent quarantine. Read-only verification
alone does not clear it. During quarantine allow status/log reads, read-only
verification and rollback; reject acquisition and ordinary lab mutations.
Rollback may take its exclusive recovery lease despite the quarantine flag,
but must still enforce identity, account, health and concurrent-work checks.
Clearing quarantine does not exit lab isolation or start ordinary jobs.
If the baseline is missing or recovery remains ambiguous, retain quarantine;
manual reprovisioning and administrative clearance are outside this first
delivery. Test both successful release and refusal without a valid baseline.

## API

Existing `GET /api/devices` remains authoritative.

- `POST /api/devices/{serial}/auto-root`
- `POST /api/devices/{serial}/root/verify`
- `POST /api/devices/{serial}/root/rollback`
- `POST /api/devices/{serial}/root/mask`
- `POST /api/devices/{serial}/root/unmask`
- `GET /api/devices/{serial}/root-status`
- `GET /api/devices/{serial}/root/logs?after=SEQUENCE`

Mutations accept `request_id`, `dry_run=true`, `confirm=false` and a typed profile.
Job submission returns 202 with job ID; validation 422, unavailable device/lease
409, unavailable profile 409 with `root_unsupported`, storage unavailable 503.
Retain existing `/lab-snapshots` save/restore API and reuse it in the UI;
avoid aliases with different ownership semantics.

## UI

New Root Lab section: ADB root status, application-root status, masking status,
profile compatibility reason, baseline mismatch, last job and bounded command
log. Buttons: Preview, Auto Root, Verify Root, Snapshot, Restore, Rollback.
Mask/Unmask show an unavailable profile reason until a real provider exists.
Show stage progress rather than invented completion percentages.

Copy: "Root ADB: не проверен / отсутствует / подтверждён / ошибка";
"Root приложения: не проверен"; "Маскировка: не проверена";
"Восстановление"; "Эталон восстановлен"; "Устройство изолировано после ошибки".
Replace the old broad missing-feature note with measured capabilities.

## Acceptance tests

1. Dry-run never sends root, unroot, snapshot-save/load, or reboot.
2. Compatible unrooted AVD: verified protective snapshot precedes root;
   fresh UID 0 is required for verified_root.
3. Already-rooted AVD is verified without unnecessary acquisition.
4. Production image rejects acquisition with an explicit compatibility reason.
5. Different AVD appearing at the same serial aborts without restore or root.
6. Timeout/ambiguous command outcome does not replay a state-changing command;
   persistent quarantine blocks ordinary work.
7. Duplicate request is idempotent; competing jobs on one serial are rejected;
   different devices can progress within the global worker limit.
8. Restore saves a return point and verifies original ADB UID after restore;
   failed verification never reports restored_clean.
9. Restart during acquisition preserves command intent and marks interrupted;
   unavailable audit storage prevents dispatch.
10. Temperature/memory threshold breach blocks mutation; lost connection,
    unexpected reboot and root-baseline mismatch appear as distinct results.

Also retain existing snapshot, monitoring and isolation regression tests.

## Risks and builder discretion

AVD snapshots are local to the emulator and may become incompatible after image
or emulator updates. They are not exported disaster-recovery backups.
Root detection by applications and remote attestation are separate from ADB UID.
No guarantee of universal masking, Play Integrity, or arbitrary-app acceptance.
The first release is not advertised as production-ready on real phones.

Builder may choose internal class names and migration mechanics. Preserve the
existing working-tree modifications in monitoring and frontend baseline files.
Any needed shared-helper extraction must preserve existing API behaviour.
