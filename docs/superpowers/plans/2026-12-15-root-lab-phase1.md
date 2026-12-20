# Root Lab Phase-1 Implementation Plan

> **Статус:** исходный план Phase‑1 в `feat/root-lab-phase1`. Релизный контракт, 10 маршрутов, миграция v2 и коды отказов — в [руководстве](../../root-lab-phase1.md). Реальная приёмка AVD ожидает подключения выделенного эмулятора.

### Приёмка расширенного контракта

- [x] 1–2. Dry-run без записи, verify без adb root: `test_preview_and_fresh_verify`.
- [x] 3–4. Свежий UID, сравнение и аудит: `test_reconnect_verifies_once_and_never_mutates`, `test_boot_change_compares_baseline_and_respects_isolation`.
- [x] 5–7. Отказы без ADB, отсутствие ложных статусов: `test_no_provider_contract`, `test_capabilities_are_not_claimed_by_configuration`.
- [x] 8. Квитанции и страницы: `test_async_and_intent_persist_before_dispatch`, `test_api_storage_failure_and_cursor`, `test_http_owned_snapshot_roundtrip_and_paging`.
- [x] 9–10. Карантин, рестарт и откат: `test_restart_after_lost_audit_result`, `test_guarded_rollbacks_require_incident_target`, `test_failed_writes_and_restore`.
- [x] 11. Панель, потеря ответа, остановка опроса: `test_root_lab_preview_confirm_and_no_replay`.
- [x] 12. Патч применён к чистой копии `0a346dd` через временный индекс:
  Root Lab, мониторинг, изоляция, снимки, эталон и строки — 144 passed,
  1 skipped (реальный AVD). Оба JS-файла прошли `node --check`.
  Полный запуск из `backend/` в рабочей ветке после расширения контракта:
  `../.venv/bin/python -m pytest -q --tb=line` — 5788 passed, 16 skipped за 227,94 с.

**Goal:** Implement **Root Lab Phase-1: ADB privilege lifecycle for AVD (experimental)** with fresh evidence, baseline comparison, durable audit and verified recovery.

**Architecture:** Extend the existing Python backend. A SQLite-backed dispatcher owns jobs, command receipts and snapshot metadata. It uses existing registry leases, laboratory isolation and monitoring. The existing JavaScript laboratory modal shows measured results through REST and bounded polling.

**Tech Stack:** Python/FastAPI, standard-library SQLite, existing ADB CLI adapter, plain JavaScript.

**Spec:** `docs/superpowers/specs/2026-12-15-root-lab-design.md`, amended by the operator's approved Phase-1 requirements. This plan resolves the draft's older state names, API paths and timeout values.

## План выпуска и критерии приёмки

Первый результат — оператор видит свежий UID ADB, время замера, причину
недоступности и историю проверок. Следующий — проверяемое восстановление AVD.
Экспериментальное изменение прав допускается только после проверки восстановления.

| Этап | Что сделать | Как принять результат |
|---|---|---|
| 0. Исходное состояние | Зафиксировать `git status`, запустить существующие тесты лаборатории до изменений | Исходные ошибки и пользовательские правки перечислены отдельно |
| 1. Журнал и диагностика | Задачи 1–2, затем части задач 4–6 для `status`, `verify`, `logs` | Повтор запроса не запускает ADB второй раз; UID 0 подтверждается свежим замером; при потере связи старый замер остаётся историческим |
| 2. Изоляция | Задача 3 и запуск диспетчера из задачи 5 | После остановки процесса карантин сохраняется; обычный запуск, выход из лаборатории и старый путь восстановления заблокированы; журнал доступен |
| 3. Снимки и возврат | Части задач 4–6 для `snapshot`, `restore`, `rollback`; флаг получения прав выключен | На имитации доказан порядок `save → проверка точки возврата → load → проверка идентичности и UID`. На отдельном разрешённом AVD восстановлено контрольное содержимое |
| 4. Экспериментальный профиль | Остаток задач 4–6: совместимость, флаг, повторное подключение, сверка UID | При выключенном флаге нет команд изменения прав. При включённом проверены успешный цикл, отказ, потеря связи и откат |
| 5. Приёмка | Задача 7, матрица из 20 проверок ниже | Для каждой проверки есть результат, среда и ссылка на тест или журнал. Пропущенный реальный тест не засчитывается как успешный |

Номера задач ниже задают состав работ по модулям. Таблица задаёт порядок
интеграции: API и UI подключаются по мере готовности конкретных операций.
До прохождения этапа 3 изменение прав на реальном AVD остаётся заблокированным.

### Решения для реализации

1. **Эталон и точка возврата различаются.** Явный `snapshot` назначает эталон
   только после успешной проверки. Защитная копия операции и копия перед
   восстановлением не меняют указатель на эталон. В журнале фиксировать роли
   `baseline`, `recovery`, `return`, исходный UID и ID создавшей операции.
2. **Привязка подтверждения.** Для записи требуется одноразовый `preview_id`
   от сухого запуска того же действия. Сервер хранит привязку к лаборатории,
   профилю, цели, ID снимка, составной идентичности и поколению соединения.
   Срок действия — 120 секунд. Перед исполнением повторить проверку под
   блокировкой. Повтор с исходным `request_id` сначала проходит проверку
   идемпотентности; он не расходует подтверждение повторно.
3. **Статус и свежий замер — разные запросы.** `status` только читает БД и
   состояние реестра, `verify` выполняет новый замер. При смене соединения,
   перезапуске сервера или восстановлении сбросить готовность до нового
   подтверждения. Показывать время последнего удачного замера.
4. **Выход из карантина.** Для `rollback` допустим только снимок, связанный
   с инцидентом: проверенная защитная точка либо зафиксированный до отказа
   эталон той же лаборатории и AVD. При отсутствии точки карантин сохраняется.
5. **Бюджет времени.** Перед `load` зарезервировать 30 с на подключение и
   20 с на проверку. Лимит `load` — меньшее из 90 с и оставшегося времени
   за вычетом резерва. При исчерпанном бюджете не отправлять `load`, сохранить
   точку возврата и указать, на какой стадии закончился срок.

### Решения при отказе

| Что произошло | Следующее действие | Что показать оператору |
|---|---|---|
| Оборвалось чтение до первой записи | Допустим один повтор чтения в пределах срока; отменить подтверждение при смене соединения | Последний успешный замер с датой, готовность снята |
| БД недоступна до сохранения намерения | Не отправлять команду | `503 audit_storage_unavailable` |
| Снимок не подтверждён каталогом | Остановить цепочку, не переходить к следующей записи | `snapshot_unavailable`, карантин |
| Таймаут записи или потерян результат | Не повторять команду и не начинать автоматическое восстановление | `ambiguous_command_result`, ID команды и карантин |
| Команда завершилась, ADB не вернулся | Проверить доступность без новых записей; без доказательства личности не загружать снимок | `reconnect_failed_after_root` или `restore_failed`, карантин |
| Изменились имя AVD, сборка или ожидаемый boot ID | Прекратить операции; не отправлять запись новому адресату | `identity_mismatch_quarantine` и конкретное поле несовпадения |
| После загрузки не совпал ожидаемый UID | Применить только разрешённую политикой сверку режима и повторно измерить | При отсутствии подтверждения — `restore_failed`, карантин |
| Результат отката записан, но процесс завершился до снятия блокировки | При старте проверить конечную запись, ID владельца и состояние блокировки; не повторять загрузку | При противоречии оставить карантин и указать ID инцидента |

### Сценарий реальной приёмки восстановления

- [ ] Выделить пустой AVD без привязанных аккаунтов. Получить явное согласие
  на изменение тестовых данных. Записать версию Emulator, Platform-Tools,
  сборку и имя AVD. На обычном телефоне сценарий не запускать.
- [ ] Только в интеграционной фикстуре создать уникальную тестовую метку A,
  сохранить эталон, затем заменить метку на B. Не использовать личные файлы.
- [ ] Восстановить эталон через API. Проверить метку A, исходный UID и
  идентичность. Убедиться, что точка возврата B зарегистрирована.
- [ ] Через тот же защищённый путь восстановить точку B и проверить её метку.
  Это доказывает восстановление содержимого в обе стороны, а не только
  успешный ответ консоли и совпадение UID.
- [ ] Удалить только созданную фикстурой метку, сохранить ID снимков и
  командных квитанций. Не удалять точки автоматически. Если тестовый AVD
  отсутствует, указать `SKIPPED` и причину в отчёте о реальной проверке.

## Global Constraints

- `ROOT_LAB_ENABLE_ADB_ROOT=false` by default; actual `root`/`unroot` requires it to be enabled.
- No Magisk, app-root, hiding, exploit, unlock or physical-device flashing provider.
- Physical phones: read-only privilege checks and evidence journal.
- Every mutation requires `dry_run=false`, `confirm=true`, fresh composite identity and an exclusive lease.
- Save and verify an owned protective snapshot before changing privileges.
- Dry-run never issues root/unroot, save/load, reboot or fastboot and never marks readiness.
- Every ADB command is an argv array with explicit `-s SERIAL`.
- Audit intent must be durable before command dispatch.
- Ambiguous writes are never automatically repeated, including rollback load.
- Successful snapshot load is not proof of restored identity or ADB privileges.
- Preserve existing modifications in monitoring and frontend baseline files.
- Ordinary tests use simulated transport; real-AVD checks are separately labelled.

## Review Focus

1. A different AVD on the same serial must not receive the next write.
2. Audit failure after a write must preserve quarantine across process restart.
3. Quarantine must block leaving isolation and competing legacy mutations.
4. Snapshot ownership, metadata and original UID must survive backend restart.
5. Closing/reopening a modal must never resubmit a mutation.

## Current integration points

| Existing file | Responsibility / integration |
|---|---|
| `backend/farm/adb.py` | ADB executable resolution and argv execution |
| `backend/farm/devices/registry.py` | `idle_action`, busy ownership, isolation, connection tokens |
| `backend/farm/api/lab_snapshots.py` | AVD account checks, console parsing, save-before-restore |
| `backend/farm/device_capabilities.py` | Read-only diagnostics; keep app-root distinct from ADB UID |
| `backend/farm/lab_watch.py` | Temperature/memory/reboot monitoring; preserve working edits |
| `backend/farm/api/__init__.py` | Register new router |
| `backend/farm/server.py` | Dispatcher startup/shutdown |
| `frontend/js/shift-workspace.js` | Root Lab device detail |
| `frontend/js/lab-snapshots.js` | Existing snapshot controls; preserve receipt semantics |
| `frontend/strings/ru.json` | All new Russian UI copy |

## Proposed file structure

```text
backend/farm/root_lab/
  __init__.py             lazy service accessor; no device I/O at import time
  models.py               requests, states, reason codes, response contracts
  schema.sql              version-1 migration
  store.py                transactions, idempotency, job and command receipts
  transport.py            audited argv execution, deadlines, bounded output
  identity.py             identity collection and comparison
  safety.py               durable quarantine fence and registry policy
  snapshots.py            owned Phase-1 snapshot metadata and validation
  service.py              dispatcher, transitions, acquisition/restore workflow
backend/farm/lab_avd.py   shared pure console parsing and account checks
backend/farm/api/root_lab.py
backend/tests/test_root_lab_store.py
backend/tests/test_root_lab_transport.py
backend/tests/test_root_lab_identity.py
backend/tests/test_root_lab_lifecycle.py
backend/tests/test_root_lab_api.py
backend/tests/test_root_lab_ui_js.py
backend/tests/test_root_lab_avd_integration.py
frontend/js/root-lab.js
frontend/css/root-lab.css
docs/root-lab-phase1.md
```

## Contract decisions

### Identity

`DeviceIdentity` contains:

- serial;
- AVD name from a strictly parsed `emu avd name` response, if available;
- `ro.build.fingerprint`, `ro.build.id`, `ro.build.type`, `ro.debuggable`;
- `/proc/sys/kernel/random/boot_id`;
- schema version.

Use SHA-256 over canonical JSON. UID is evidence, not part of identity: acquiring
root must not itself change the identity digest. Snapshot metadata stores the
complete identity, original UID, owning job and lab instance, snapshot name,
timestamp, verified flag and metadata schema version.

AVD name or required build/boot fields missing: allow partial read-only status,
block mutation. A physical phone does not become an AVD merely through an
emulator-like property or serial.

Keep stable identity and boot identity separately in the model. Compare both
before acquisition. Restore preflight requires matching stable identity and
an explicitly approved current boot identity; post-load boot identity must
match the target snapshot. This permits restoring across a known reboot while
rejecting an unobserved device change.

After adbd restarts, a changed connection token is expected only inside the
bounded reconnect stage. Revalidate registry object ownership, AVD name,
fingerprint/build identity and boot identity before the next write.

### Request model

`RootRequest`, strict and `extra="forbid"`:

```text
request_id: UUID
profile: str = "avd_adb"
dry_run: bool = true
confirm: bool = false
identity_digest: optional 64-hex digest
preview_id: optional UUID, required for confirmed writes
snapshot_id: optional UUID
```

An actual mutation requires a digest and preview ID from a preceding dry-run
of the same action. Reject stale or mismatched previews with 409 `preview_stale`.
Consume the preview atomically with job admission, after idempotency lookup.
`snapshot_id` is mandatory for restore/rollback. The endpoint supplies the
action; an unknown `action` body field is rejected with 422.

Read-only verify may run without confirm. `dry_run=true` suppresses readiness
even if UID 0 is observed.

### Persistence

Four SQL tables, with `PRAGMA foreign_keys=ON`, WAL, busy timeout and
`synchronous=FULL`. Migrations use `PRAGMA user_version`, run transactionally
and reject a newer schema version.

| Table | Required fields |
|---|---|
| `root_jobs` | `id_uuid`, `serial`, `avd_name`, `identity_digest`, `action`, `state`, `requested_profile`, `dry_run`, `confirm`, `request_id`, `payload_digest`, `created_at`, `updated_at`, `deadline_at`, `baseline_snapshot_id`, `recovery_snapshot_id`, `error_code`, `error_message` |
| `root_devices` | `serial`, `avd_name`, `identity_digest`, `last_action`, `adb_root_status`, `app_root_status`, `mask_status`, `adb_uid_at_check`, `method_used`, `compatibility_reason_code`, `quarantine`, `quarantined_at`, `baseline_snapshot_id`, `updated_at` |
| `root_events` | `id_sequence`, `job_id`, `serial`, `event_type`, `timestamp`, `json_payload` |
| `root_commands` | `command_id`, `job_id`, `argv_json`, `started_at`, `finished_at`, `timeout_ms`, `exit_code_if_known`, `result_state`, `stdout_bounded`, `stderr_bounded`, `ambiguity_flag` |

Additional job fields: canonical request JSON, result JSON, `active`, timing
configuration JSON. Additional device fields: identity JSON, baseline status,
device state. Snapshot receipts are immutable, versioned `snapshot_verified`
events; resolve them by snapshot UUID, never by a client-supplied console name.
Index snapshot IDs with a SQLite JSON expression only if the deployed SQLite
has JSON support; otherwise include `snapshot_id` as an indexed event column.

Constraints:

- unique `(serial, request_id)`;
- partial unique index on `root_jobs(serial) WHERE active=1`;
- `(job_id, command_id)` ownership via foreign key;
- event index `(serial, id_sequence)`;
- valid booleans and state enums constrained at application and SQL boundaries.

Same request ID/action/payload returns the original job. A different payload
is 409, including after completion or reconnect.

The current deployment is a single local lab, not a multi-tenant account
system. Persist a lab-instance UUID locally; ownership combines this UUID,
the job and snapshot metadata. Existing checks require no bound accounts.
Do not invent an authenticated account ID that the project does not have.

### Quarantine and crash recovery

Before the first mutation, persist and fsync an operation fence under
`DATA_DIR/root-lab/fences/`, keyed by a hash of serial and containing job and
identity metadata. It blocks other mutators while the owner holds its lease.

The fence survives an audit DB failure or process crash. On restart, pending
unissued read jobs become interrupted; jobs with possible writes become
quarantined. Never resume command dispatch automatically.

Successful ordinary completion removes its own fence only after durable final
audit commit. Failure retains it and sets persistent quarantine. Corrupt
fences fail closed. Fence paths are server-generated and symlinks are rejected.

Quarantine permits status, logs, read-only verify and owned rollback. It blocks
acquisition, ordinary snapshots/restores and leaving lab isolation. Clearing it
requires verified rollback, matching composite identity and exact expected UID.
Clearing quarantine does not exit lab isolation.

Registry integration must provide an explicit internal recovery lease rather
than a global bypass. Legacy `idle_action` users remain blocked by a fence.
The existing lab-release endpoint uses the same durable quarantine check.

### Deadlines and concurrency

| Operation | Default timeout |
|---|---:|
| ADB read | 6 s |
| root/unroot | 15 s |
| wait-for-device | 30 s |
| snapshot save | 60 s |
| snapshot load | 90 s |
| verify stage | 20 s |
| rollback stage | 120 s |
| whole job | 180 s |

Expose validated settings through `ROOT_LAB_*_TIMEOUT_S`. Record effective
settings on job creation. The actual command timeout is the minimum of its
configured timeout and remaining stage/job time. Use monotonic time for live
deadlines and UTC wall timestamps for persisted evidence.

Maximum two workers and 32 pending jobs, one active job per serial. Reject a
full queue without creating an orphan active job. Shutdown stops admissions,
does not replay commands and lets bounded in-flight operations finish.
Use a process ownership lock for the dispatcher; a second backend process
cannot mark a live worker's jobs interrupted or start another root dispatcher.

Read-only retries: at most one, within the original deadline, logged separately.
No retry for a malformed identity or unexpected transport generation.

### Command audit

`CommandRunner.run(argv, timeout_s, mutating=False) -> CommandResult`:

1. Validate argv against action-specific allowed templates.
2. Persist `intent` with exact argv and timeout.
3. Confirm the job still owns its lease/fence and deadline.
4. Execute without host-shell interpolation.
5. Persist exit code when known, bounded stdout/stderr, timestamps and result.
6. On write timeout or outcome-recording failure: mark ambiguity and retain fence.

Bound each persisted output stream to 16 KiB, recording truncation. Transport
must also bound in-memory capture; a noisy process cannot exhaust memory.
Console responses require final `OK` and no `KO/error/failed` line; process exit
code alone does not establish emulator-command success.

## State and evidence model

```text
pending -> connected
connected -> rooted_already | root_attempt | adb_root_unsupported
connected -> identity_mismatch_quarantine
rooted_already -> rooted_unmasked -> verified_root_adb_scope
root_attempt -> rooted_unmasked | root_failed | reconnect_failed_after_root
rooted_unmasked -> verified_root_adb_scope | root_failed
rooted_unmasked -> reconnect_failed_after_root | identity_mismatch_quarantine
verify_root -> verified_root_adb_scope | root_unconfirmed | disconnected
verify_root -> identity_mismatch_quarantine
verified_root_adb_scope -> ready_for_adb_tests [derived readiness, not app-root]
root_failed -> restoring | quarantine | error
restoring -> restored_adb_unrooted | restored_adb_rooted
restoring -> restore_failed | quarantine
quarantine -> cleared [owned verified rollback + identity + expected UID]
```

Dry-run terminal state is `preview`. Snapshot-only success is `snapshot_saved`.
Use `restored_clean` only as a backwards-compatible alias, never to claim an
Android image is free of root artifacts. Prefer the explicit ADB-mode states.

Implement the operator's exact `adb_root_status`, `app_root_status`,
`mask_status`, `baseline_status` and `device_state` enums. Keep state-machine
stage separate from current measured evidence. A failed operation must not
silently preserve stale `ready_for_adb_tests=true`.

Fresh UID 0 is sufficient only for ADB-scope evidence. Baseline matching
requires matching identity plus expected measured UID; missing/partial
evidence yields unknown, not matching.

## Workflows

### Verify / preview

1. Persist request/idempotency receipt.
2. Handle missing/offline/unauthorized registry state without issuing ADB.
3. Take a short compatible read lease.
4. Collect identity and fresh `id -u`; no `su` execution.
5. Compare against pinned identity/baseline, persist all evidence.
6. Return scoped status; dry-run always has readiness false.

### Experimental auto-root

1. Validate profile, feature flag, confirm, identity and lab isolation.
2. Acquire exclusive lease; check no pending ordinary jobs/account bindings.
3. Collect fresh identity and telemetry; reject missing/stale required health
   or temperature/memory anomaly. Record telemetry pause explicitly.
4. If UID 0: verify without sending `adb root`; no privilege mutation needed.
5. Otherwise require `userdebug/eng` and `ro.debuggable=1`.
6. Persist operation fence and save a uniquely named protective snapshot.
7. Verify snapshot catalogue entry and persist owned metadata before root.
8. Revalidate identity, run `adb root`, wait for reconnect within deadline.
9. Collect fresh identity and UID. UID must be exactly zero.
10. Commit result and remove fence only after successful audit.

On known failure, attempt automatic rollback only when the transport has
returned, composite identity matches and a verified same-job snapshot exists.
After an ambiguous write, stop and quarantine; automatic rollback is also a
write and must not be used to guess the outcome.
If reconnect never returns, no restore is dispatched to an unverified target.

### Snapshot / restore / rollback

Phase-1 snapshot endpoints maintain richer metadata than legacy snapshots.
Legacy points are not silently imported as owned Phase-1 baselines.

For save: collect identity and UID; record intent; save; confirm catalogue
presence and stable identity; persist verified snapshot receipt and baseline.

For user restore and explicit rollback:

1. Resolve snapshot receipt in the same lab and verify identity compatibility.
2. Require explicit current identity digest and confirmation.
3. Acquire normal or dedicated quarantine-recovery lease.
4. Verify catalogue entry; save and verify a new return snapshot first.
5. Load target; wait for device; collect fresh identity and UID.
6. If UID differs, reconcile with root/unroot only when the feature flag is
   enabled; reconnect and verify again. Otherwise fail without claiming restore.
7. Clear quarantine only for rollback with all postconditions proven.

If return snapshot fails, do not load. Preserve its ambiguous receipt and
quarantine. Rollback across a different fingerprint/build is rejected.

## API contract

Existing `GET /api/devices` remains authoritative.

| Endpoint under `/api/devices/{serial}` | Meaning |
|---|---|
| `POST /root/status` | Read persisted status and current registry availability; no ADB dispatch |
| `POST /root/verify` | Fresh identity and ADB UID evidence |
| `POST /root/auto-root` | Feature-flagged experimental AVD acquisition |
| `POST /root/snapshot` | Owned Phase-1 snapshot and baseline |
| `POST /root/restore` | Restore owned point with a return snapshot |
| `POST /root/rollback` | Verified recovery; only route that clears quarantine |
| `POST /root/mask`, `/root/unmask` | 409 `provider_absent_root_hiding`, no device command |
| `GET /root/logs?after=N` | At most 100 events and associated bounded command receipts |

Status polling must read persisted state and never submit another verify job.
Use a separate status body with optional `job_id`; do not overload it with
mutation fields. Mutation/verify requests use `RootRequest`.

Every job response includes:

```text
job_id, serial, identity_digest, preview_id, preview_expires_at, state,
root_status, app_root_status, mask_status,
method_used, reason_code, snapshot_ids, event_cursor, warnings,
baseline_status, device_state, quarantine, ready_for_adb_tests,
feature_flags, telemetry_paused, terminal
```

Known admission errors use 409, strict-body errors 422, audit failure 503.
Accepted asynchronous jobs return 202; completed idempotent jobs return 200.
An identity mismatch discovered by the worker is a terminal job error with
the same reason code; it cannot retroactively change the admission HTTP status.
Document this distinction in the API guide.

## Compatibility and reason codes

| Condition | Code / result |
|---|---|
| AOSP AVD userdebug/eng + debuggable=1 | `avd_adb`, experimental root when flag enabled |
| `ro.debuggable != 1` | `not_debuggable` |
| Other build type | `build_type_not_debuggable` |
| Acquisition flag disabled / incompatible transport | `adb_root_unavailable_on_profile` |
| Unauthorized / offline / missing registry device | `unauthorized_device`, `offline_device`, `disconnected_device` |
| Changed identity / AVD / fingerprint | `identity_mismatch`, `avd_metadata_mismatch`, `fingerprint_mismatch` |
| Missing / wrong-owner / incompatible snapshot | `snapshot_unavailable`, `snapshot_ownership_mismatch`, `snapshot_incompatible_metadata` |
| No baseline | `baseline_missing` |
| Quarantined | `quarantine_active` |
| Write outcome uncertain | `ambiguous_command_result` |
| Audit persistence failure | `audit_storage_unavailable` |
| No application-root provider | `provider_absent_app_root` |
| No hiding provider | `provider_absent_root_hiding` |
| No exploit/fastboot/unlock provider | `exploit_provider_absent`, `fastboot_provider_absent`, `bootloader_provider_absent` |

Additional operational codes: `request_id_conflict`, `device_busy`,
`queue_full`, `temperature_anomaly`, `memory_anomaly`, `telemetry_unavailable`,
`reconnect_failed_after_root`, `restore_verification_failed`,
`dispatcher_unavailable`, `invalid_profile`.

## Task 1: Store, models and migration

**Files:** `root_lab/models.py`, `root_lab/schema.sql`, `root_lab/store.py`,
`root_lab/__init__.py`, `tests/test_root_lab_store.py`.

**Produces:**
`Store(path)`, `Store.admit(serial, action, request) -> (Job, created)`,
`Store.get_job(id)`, `Store.append_event(...)`,
`Store.begin_command(...)`, `Store.finish_command(...)`,
`Store.finish_job(...)`, `LabError(code, status, message)`.

- [ ] Write failing tests for same-ID replay, payload conflict, concurrent serial
  claims, transaction rollback, immutable snapshot ownership and unavailable DB.
- [ ] Run `../.venv/bin/python -m pytest tests/test_root_lab_store.py -q` from
  `backend`; confirm failures are missing behaviour.
- [ ] Implement schema and atomic admissions. Never treat a corrupt DB as empty.
- [ ] Add restart tests for interrupted jobs and retained snapshot metadata.
- [ ] Run the store suite to green.

## Task 2: Audited transport and identity

**Files:** `root_lab/transport.py`, `root_lab/identity.py`,
`tests/test_root_lab_transport.py`, `tests/test_root_lab_identity.py`.

**Consumes:** Store command/event receipt methods.
**Produces:** `CommandRunner.run(argv, timeout_s, mutating=False)`,
`collect_identity(runner, serial) -> DeviceIdentity`,
`compare_identity(expected, observed, mode) -> reason_code | None`.

- [ ] Write failing tests: intent precedes dispatch, DB failure blocks dispatch,
  exact serial-bound argv, bounded output, write timeout ambiguity, invalid
  console OK/KO, absent fingerprint and same-serial AVD replacement.
- [ ] Run both test files and inspect failures.
- [ ] Implement strict parsers, command allowlists and bounded deadlines.
- [ ] Test boot identity rules for adbd reconnect versus snapshot restoration.
- [ ] Run both suites to green.

## Task 3: Shared AVD safety and durable quarantine

**Files:** `farm/lab_avd.py`, `root_lab/safety.py`,
`farm/api/lab_snapshots.py`, `farm/devices/registry.py`,
`tests/test_root_lab_lifecycle.py`.

**Consumes:** Store job ownership and DeviceIdentity.
**Produces:** shared account/console helpers, durable fence operations,
registry policy and an internal recovery lease.

- [ ] Add failing tests that quarantine blocks legacy mutation leases and
  `set_lab_only(False)`; verify missing/corrupt fences fail closed.
- [ ] Extract only account validation and console-response parsing into
  `lab_avd.py`. Keep legacy function wrappers and signatures for compatibility.
- [ ] Avoid moving legacy HTTP orchestration or calling a route from service code.
- [ ] Implement fsynced fence creation/removal bound to owning job and digest.
- [ ] Test crash after write but before result persistence, and removal only
  after durable success.
- [ ] Run existing `test_lab_snapshots.py` and `test_lab_isolation.py` alongside
  new tests; preserve their behaviour outside quarantine.

## Task 4: Snapshot ownership and lifecycle dispatcher

**Files:** `root_lab/snapshots.py`, `root_lab/service.py`,
`tests/test_root_lab_lifecycle.py`.

**Consumes:** Store, CommandRunner, DeviceIdentity, leases/fences, AVD helpers.
**Produces:** `Service.submit(serial, action, request) -> JobView`,
`Service.status(serial, job_id=None)`, `Service.logs(serial, after)`,
`Service.start()`, `Service.stop()`.

- [ ] Write failing simulated-transport tests for each lifecycle below.
- [ ] Implement bounded queue/two workers, one active job per serial and
  process ownership; record effective timeout configuration.
- [ ] Implement dry-run/read-only verify and experimental root workflow.
- [ ] Implement uniquely named owned snapshots, return-before-restore,
  post-load identity/UID checks and guarded reconciliation.
- [ ] Implement known-failure recovery; retain quarantine on ambiguous writes
  or uncertain identity. No reconnect alone clears quarantine.
- [ ] Test queue saturation, two independent devices, process interruption,
  stale telemetry and failed health checks.
- [ ] Run store, transport, identity and lifecycle suites to green.

## Task 5: REST integration and error semantics

**Files:** `farm/api/root_lab.py`, `farm/api/__init__.py`,
`farm/server.py`, `tests/test_root_lab_api.py`.

**Consumes:** Service and typed request/result models.
**Produces:** documented endpoints with existing security middleware.

- [ ] Write failing HTTP tests for all endpoint contracts, absent providers,
  unknown fields, idempotency, 409/422/503 and paginated logs.
- [ ] Reject expired, reused and wrong-target previews; a duplicate request
  with identical payload must still return its original job after expiry.
- [ ] Register router and lifecycle startup/shutdown without device I/O at import.
- [ ] Ensure dispatcher startup failure blocks its mutations without disabling
  unrelated farm functionality.
- [ ] Test no replay from status polling and no duplicate mutation after lost
  HTTP response with the same request ID.
- [ ] Run API tests and server-startup regression tests.

## Task 6: Plain JavaScript laboratory panel

**Files:** `frontend/js/root-lab.js`, `frontend/css/root-lab.css`,
`frontend/js/shift-workspace.js`, `frontend/index.html`,
`frontend/strings/ru.json`, `tests/test_root_lab_ui_js.py`.

**Consumes:** JobView, status and logs endpoints.
**Produces:** `rootLab.mount(host, device)` within existing lab detail.

- [ ] Write behavioural JS tests for scoped status display, dry-run payload,
  identity-bound submission, pending controls and no replay after reopening.
- [ ] Add collapsible panel using existing tokens and modal patterns.
- [ ] Poll persisted status at most every two seconds, only while the panel is
  open and visible, stop at terminal state/close, cap automatic polling at
  three minutes with manual Refresh thereafter. Never overlap polls.
- [ ] Preserve event cursor; append at most 100 visible command entries and
  render all external strings via textContent or existing escaping.
- [ ] Buttons: Preview, Verify ADB root, Snapshot, Restore, Rollback; experimental
  Auto ADB root only when enabled. Mask/Unmask disabled with reason.
- [ ] Explicit confirmation for writes; keep submitted request ID on transport
  uncertainty and refresh existing status instead of inventing a new request.
- [ ] Show telemetry pause, snapshot IDs, measured UID timestamp, baseline and
  quarantine. Use stages, not completion percentages.
- [ ] Run JS syntax/tests; inspect 1280/1728 widths and keyboard focus.

Required Russian strings in `ru.json`:

```text
Root Lab: Phase-1 AVD ADB-root lifecycle
ADB root: не проверен / не поддержан / недоступен / отсутствует /
получается / подтверждён (ADB) / ошибка
Root приложения: не проверяется (provider absent)
Маскировка: не реализована (provider absent)
Эталон: отсутствует / совпадает / расхождение / неизвестно
Восстановление: доступно / недоступно / в процессе / ошибка
Устройство изолировано после ошибки
Quarantine: активен
Quarantine: снят только после проверенного rollback
```

Replace the broad old capability note with:

> В текущем MVP проверяются только фактические ADB-права, сверка с эталоном,
> журнал и восстановление AVD на эмуляторе. Автоматическое получение root на
> реальных телефонах, Magisk/masking/проверки приложений и exploit-методы в этом
> MVP не реализованы.

## Task 7: Acceptance and operator run guide

**Files:** `tests/test_root_lab_avd_integration.py`,
`docs/root-lab-phase1.md`.

- [ ] Document migration, feature flags, profiles/reason codes, API examples,
  quarantine recovery and scope limitations.
- [ ] Provide opt-in real integration tests requiring explicit AVD serial/name,
  disposable-lab confirmation and, separately, acquisition feature flag.
- [ ] Discover devices read-only before real testing. Never select the first
  connected device implicitly. If no approved AVD exists, record real tests
  as skipped and publish simulated results separately.
- [ ] Run relevant regression tests once implementation is stable.
- [ ] Perform fresh engineering review focused on identity loss, storage failure,
  quarantine bypass, metadata persistence and accidental UI replay.
- [ ] Fix important findings with reproducing tests and record final evidence.

### Acceptance coverage

| # | Test behaviour | Owner |
|---:|---|---|
| 1 | Dry-run has zero state-changing commands/readiness | lifecycle |
| 2 | Already-rooted verify never issues root | lifecycle |
| 3 | UID 0 status requires fresh evidence | identity/lifecycle |
| 4 | Non-debuggable profile rejected before mutation | lifecycle |
| 5 | Replaced AVD at same serial quarantined before write | identity/lifecycle |
| 6 | Same ID + payload returns original job | store/API |
| 7 | Same ID + changed payload returns 409 | store/API |
| 8 | One active serial owner | store/lifecycle |
| 9 | Two devices progress within worker limit | lifecycle |
| 10 | Audit unavailable prevents dispatch / returns 503 | transport/API |
| 11 | root/unroot/load timeout is ambiguous, not success | transport/lifecycle |
| 12 | Failed reconnect cannot report success; recovery only after identity proof | lifecycle |
| 13 | Return snapshot is verified before restore load | lifecycle |
| 14 | Post-restore identity/fingerprint/UID failure cannot be restored | lifecycle |
| 15 | Snapshots never labelled full backup | UI/integration result metadata |
| 16 | Mask/unmask unavailable and issue no commands | API |
| 17 | Monitoring/snapshot/isolation regressions remain green | regression |
| 18 | No app-root/Magisk success without provider | UI/API |
| 19 | Exact argv/timeouts/timestamps/bounded stderr are logged | transport |
| 20 | Only owned verified rollback clears quarantine | lifecycle/registry |

Commands from `backend/`:

```sh
../.venv/bin/python -m pytest tests/test_root_lab_store.py tests/test_root_lab_transport.py tests/test_root_lab_identity.py tests/test_root_lab_lifecycle.py tests/test_root_lab_api.py tests/test_root_lab_ui_js.py -q
../.venv/bin/python -m pytest tests/test_lab_snapshots.py tests/test_lab_isolation.py tests/test_lab_watch.py tests/test_lab_watch_js.py tests/test_lab_baseline_js.py -q
node --check ../frontend/js/root-lab.js
node --check ../frontend/js/shift-workspace.js
```

The real-AVD guide will specify separate read-only and mutating invocations.
No real mutation is part of the default pytest run.

## Explicitly outside Phase-1

- Application root, Magisk installation, masking and app-side root detection.
- Root exploits, bootloader unlock, fastboot and patched boot images.
- Root provisioning or full backup/restore on physical phones.
- Universal compatibility, Play Integrity guarantees or arbitrary-app acceptance.
- Automatic administrative quarantine clearance when no valid recovery point exists.
- Importing legacy snapshots as verified Phase-1 recovery points without metadata.

## Execution ledger

- The operator resumed implementation after the planning pause.
- New branch created: `feat/root-lab-phase1`; existing working modifications retained.
- [x] Tasks 1–2: migration, store, identity and audited command runner.
- [x] Tasks 3–4: registry and account checks, durable barriers, recovery and dispatcher.
- [x] Tasks 5–6: nine REST routes and the laboratory modal. Chrome tests ran at 1280 and 1728 pixels.
- [x] Task 7: operator guide and opt-in real AVD test delivered. Backend tests
  for storage, transport, lifecycle and HTTP are consolidated in `backend/tests/test_root_lab.py`.
- [ ] Run the real AVD acceptance test on a named disposable emulator. `adb devices -l`
  returned no devices. No real device writes were issued.
- Verification: `../.venv/bin/python -m pytest -q --tb=line` from `backend/`:
  **5765 passed, 16 skipped**. Both changed JavaScript files passed `node --check`.
- Review fixes: revalidate after waiting for the account lock, guard manual and
  queued actions, reconcile filesystem and audit barriers on restart, invalidate
  replayed readiness, reserve load time, and allow return points in quarantine.
- Ruling: inline work in the existing checkout preserves the user's current
  integration context; no relocation or commits of user files.
- Ruling: ambiguity stops automatic recovery writes; known failures may recover
  only after identity and snapshot ownership are re-proven.
- Ruling: snapshot metadata remains in the four requested SQL tables as versioned
  events; legacy receipts keep their format and separate ownership.
- Pre-flight: Tasks 2–5 consume explicitly defined store/identity/lease APIs;
  Task 6 consumes JobView, never directly issues ADB.
