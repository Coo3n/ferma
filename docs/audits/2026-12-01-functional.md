# Исправления по функциональному аудиту — 2026-12-01

## Проверенный результат

Исправлены привязка проверки/сохранения/запуска к редактору и телефону, завершение обучения окна в чужой сессии, устаревшие ответы списка и планов расписаний. Сохранение правил при конкурирующих изменениях и ошибке записи исправлено отдельно в commit 9cb59dd; ограничения описаны в `2026-12-01-detour-persistence.md`.

В review дополнительно воспроизведены и исправлены два случая запуска:
- Закрытие панели или изменение выбранного шага во время проверки отменяет отправку, а не превращает проверку одного шага в запуск всего сценария.
- После отправки задачи правка шагов в той же сессии сохраняет отслеживание принятого job и блокировку повторного запуска. Результат отмечается устаревшим и хранит исходную подпись шагов. Другой редактор не получает чужой статус; задача остаётся в общем журнале.

Root проверил итоговый diff и выполнил 5 адресных файлов: **63 passed in 4.43s**:

```sh
.venv/bin/python -B /tmp/farm-pool-tests.py backend/tests/test_functional_async_ownership_js.py backend/tests/test_steptools_js.py backend/tests/test_recorder_mode_fixes_js.py backend/tests/test_run_schedule_ux_js.py backend/tests/test_review_run_contracts_js.py
```

До последних двух уточнений интеграционная проверка 15 файлов дала 183 passed (включая backend detours). Это не full suite и не проверка на реальном Android. Новые случаи исполняют настоящие frontend функции с управляемыми задержками транспорта. Ниже — исходный аудит; строки кода и формулировки findings относятся к версии до исправлений.

---

# Функциональный баг-аудит: подтверждённые дефекты

Проверка 2026-12-01, read-only: исходники репозитория не изменялись. Новая diagnostic-followups и observation_started_at исключены. Ни браузер, ни ADB, ни модели, ни рабочие данные не использовались. Репродукции: `/tmp/test_farm_functional_audit.py`, запуск `.venv/bin/python /tmp/farm-pool-tests.py /tmp/test_farm_functional_audit.py`: 5 failed за 0.61s, все на проверяемом invariant, а не инфраструктуре.

## Findings

1. **P1 — проверка конструктора может запустить другой сценарий на другом устройстве.** `frontend/js/steptools.js:1019-1034`. `recRunStart()` ожидает `recValidate()`, затем читает текущие `REC.edit.key` и `S.active`. Между этими этапами можно перейти на другой телефон / другой сценарий. Deferred Node reproduction: начать `recRunGo()` с first/phone-a, пока validation pending заменить selection на second/phone-b, завершить validation => отправлен `/api/run` с second/phone-b. Запрос относится к старому нажатию, новая цель пользователем не запускалась. Дополнительный участок `stEnsureSaved():922-948` пишет savedSig/base и удаляет черновик текущего редактора после await без owner guard. Owner fix: functional agent, steptools.js + dedicated test.

2. **P1 — завершение старого обучения изменяет новое обучение и может возобновить чужой job.** `frontend/js/recorder.js:4392-4421`. После `await post('/api/detours', body)` функция закрывает любой текущий modal, читает resume из текущего `REC.teach`, обнуляет его и вызывает recUnstash. Deferred Node reproduction: начать save обучения first, переключить REC.teach на second с resume job-second, разрешить save => REC.teach=null (старое обучение уничтожило новое). При просто выходе `REC.teach=null` возникает TypeError на `.resume` после фактического сохранения. Owner fix: functional agent, recorder.js + dedicated test.

3. **P2 — старый опрос расписаний откатывает визуальное состояние включения.** `frontend/js/schedule.js:12-15`, также plan load `:218-224`. У списков нет seq/revision проверки. Deferred Node reproduction: два loadSchedules; второй возвращает enabled:false, затем первый enabled:true => SCH.items показывает true. Реальный триггер: фоновый 15s poll в полёте, оператор выключает смену, mutation-refresh завершается раньше старого poll. На сервере выключено, UI сообщает включено. Owner fix: отдельный frontend agent или root, schedule.js + test.

4. **P2 — параллельные добавления автозакрытий теряют одно правило при двух успешных ответах.** `backend/farm/api/detours.py:117-143`; аналогичная последовательность create_detour `:79-92`. `_read_rules` и `_write_rules` без shared lock. Два реальных add_rule вызова в ThreadPoolExecutor, barrier только после чтения общего snapshot: оба ok=true, итоговый global.json содержит лишь second. FastAPI sync endpoints выполняются параллельно, фронтенд может вызвать такой сценарий из двух сессий или повторных кликов. Owner fix: backend persistence agent, detours.py shared transaction + tests.

5. **P2 — перенос автозакрытия теряет его при ошибке записи назначения.** `backend/farm/api/detours.py:201-209`. edit_rule сначала пишет src без правила, затем пишет dst. Тест: создать rule в global.json, OSError только при записи app.target.json, вызвать edit_rule to_package app.target => source теперь [], destination отсутствует, ошибка возвращена. Owner fix: тот же backend persistence agent, вместе с finding 4.

## Coverage и ограничения

| Зона | Проверено | Не проверено |
|---|---|---|
| Навигация app.js | source-inspected: 9 view routes, polling lifecycle | Browser history / keyboard runtime |
| Jobs | source-inspected: list polling seq/batch owner guards, replay owner guards, rerun, API lifecycle/export/report | Runner/ADB integration, все виды запусков |
| Task packages | source-inspected: commands/recovery/owner guards UI; accept/start/retry/cancel/reconcile, SQLite transactions, durable attempt claim | No new dynamic tests; readiness diagnostics excluded |
| Accounts | source-inspected: load seq/revision, draft/save/bind/import owner patterns, CRUD/bulk persistence and binding identity | No new dynamic tests; proxy/network actual use |
| Schedule | source-inspected API + scheduler persistence/tick/unknown review + form/poll; tested stale list response | Actual time-based loop / devices |
| Recorder | source-inspected edit/save/dump/teach + steptools validation/autosave/run; tested wrong-target run and stale teach | Browser modal interaction and actual actions |
| AI wizard | source-inspected load/save/snapshot/draft/review/run token checks | Provider/model calls, full backend AI execution |
| Detours | source-inspected CRUD/read-modify-write/move + teaching; tested concurrent add and failed move | Device guard execution / filesystem crash recovery |
| Остальной продукт | route/handler inventory only below | Behavior notchecked: APK/files, VLM/local management, backup, bulk operations, notifications, phrases, gallery, device tools/network/screen, failure clusters/replay, show-once, repair rollout, compatibility matrix, queue forecast, scenario comparison |

Список inventory — это перечень статически обнаруженных точек входа, НЕ утверждение, что все они были прочитаны или проверены. Здесь нет fullsuite и нет доказательства отсутствия иных дефектов.

## Backend endpoint inventory (static)

- `GET /api/accounts` → `backend/farm/api/accounts.py:22` `list_accounts`
- `GET /api/accounts/{account_id}/password` → `backend/farm/api/accounts.py:27` `account_password`
- `POST /api/accounts` → `backend/farm/api/accounts.py:37` `create_account`
- `POST /api/accounts/import` → `backend/farm/api/accounts.py:47` `import_accounts`
- `POST /api/accounts/delete` → `backend/farm/api/accounts.py:65` `delete_accounts`
- `POST /api/accounts/unbind` → `backend/farm/api/accounts.py:71` `unbind_accounts`
- `POST /api/accounts/autobind` → `backend/farm/api/accounts.py:77` `autobind`
- `PATCH /api/accounts/{account_id}` → `backend/farm/api/accounts.py:85` `update_account`
- `DELETE /api/accounts/{account_id}` → `backend/farm/api/accounts.py:96` `delete_account`
- `POST /api/ai/models` → `backend/farm/api/ai.py:61` `models`
- `POST /api/ai/probe` → `backend/farm/api/ai.py:74` `probe_route`
- `GET /api/ai/blocks` → `backend/farm/api/ai.py:96` `composition_blocks`
- `POST /api/ai/draft` → `backend/farm/api/ai.py:101` `draft`
- `POST /api/ai/review` → `backend/farm/api/ai.py:145` `review_route`
- `POST /api/ai/versions` → `backend/farm/api/ai.py:163` `post_version`
- `GET /api/ai/versions/{key}` → `backend/farm/api/ai.py:173` `get_versions`
- `GET /api/ai/versions/{key}/{version}` → `backend/farm/api/ai.py:181` `get_version`
- `POST /api/ai/run` → `backend/farm/api/ai.py:256` `run_route`
- `GET /api/ai/runs` → `backend/farm/api/ai.py:310` `runs`
- `GET /api/ai/runs/{run_id}` → `backend/farm/api/ai.py:336` `run_detail`
- `POST /api/ai/runs/{run_id}/stop` → `backend/farm/api/ai.py:341` `run_stop`
- `POST /api/ai/analyze` → `backend/farm/api/ai.py:349` `analyze_route`
- `GET /api/ai/providers` → `backend/farm/api/ai.py:419` `providers_route`
- `GET /api/ai/hardware` → `backend/farm/api/ai_local.py:16` `get_hardware`
- `GET /api/ai/local/status` → `backend/farm/api/ai_local.py:29` `local_status`
- `POST /api/ai/local/pull` → `backend/farm/api/ai_local.py:50` `local_pull`
- `GET /api/ai/local/tasks/{tid}` → `backend/farm/api/ai_local.py:64` `local_task`
- `POST /api/ai/local/tasks/{tid}/cancel` → `backend/farm/api/ai_local.py:72` `local_cancel`
- `POST /api/ai/local/connect` → `backend/farm/api/ai_local.py:94` `local_connect`
- `GET /api/apks` → `backend/farm/api/apks.py:16` `list_apks`
- `POST /api/apks` → `backend/farm/api/apks.py:22` `upload`
- `PATCH /api/apks/{package}` → `backend/farm/api/apks.py:36` `rename_apk`
- `DELETE /api/apks/{package}` → `backend/farm/api/apks.py:47` `delete_apk`
- `POST /api/backup/export` → `backend/farm/api/backup.py:26` `export_backup`
- `POST /api/backup/inspect` → `backend/farm/api/backup.py:39` `inspect_backup`
- `POST /api/backup/restore` → `backend/farm/api/backup.py:47` `restore_backup`
- `GET /api/budget` → `backend/farm/api/budget.py:16` `counters`
- `POST /api/budget/reset` → `backend/farm/api/budget.py:21` `reset`
- `POST /api/bulk/action` → `backend/farm/api/bulk.py:241` `bulk_action`
- `POST /api/bulk/warm` → `backend/farm/api/bulk.py:273` `bulk_warm`
- `POST /api/bulk/display` → `backend/farm/api/bulk.py:304` `bulk_display`
- `POST /api/bulk/text_lines` → `backend/farm/api/bulk.py:311` `text_lines`
- `GET /api/bulk/packages` → `backend/farm/api/bulk.py:365` `bulk_packages`
- `POST /api/bulk/reboot` → `backend/farm/api/bulk.py:381` `bulk_reboot`
- `POST /api/bulk/group` → `backend/farm/api/bulk.py:386` `bulk_group`
- `POST /api/bulk/tags` → `backend/farm/api/bulk.py:393` `bulk_tags`
- `POST /api/bulk/install` → `backend/farm/api/bulk.py:445` `bulk_install`
- `POST /api/bulk/push` → `backend/farm/api/bulk.py:463` `bulk_push`
- `GET /api/scenarios/{key}/compatibility` → `backend/farm/api/compatibility_matrix.py:13` `scenario_compatibility`
- `POST /api/scenarios/{key}/compatibility/environment` → `backend/farm/api/compatibility_matrix.py:50` `measure_environment`
- `POST /api/detours` → `backend/farm/api/detours.py:43` `create_detour`
- `POST /api/detours/rules` → `backend/farm/api/detours.py:114` `add_rule`
- `DELETE /api/detours/rules` → `backend/farm/api/detours.py:148` `delete_rule`
- `GET /api/detours/scenario/{key}` → `backend/farm/api/detours.py:159` `scenario_rules`
- `POST /api/detours/scenario/{key}` → `backend/farm/api/detours.py:180` `scenario_rules_toggle`
- `PUT /api/detours/rules` → `backend/farm/api/detours.py:188` `edit_rule`
- `POST /api/detours/obstacles/ignore` → `backend/farm/api/detours.py:276` `ignore_obstacle`
- `GET /api/detours` → `backend/farm/api/detours.py:295` `detour_map`
- `GET /api/deviations` → `backend/farm/api/deviations.py:24` `list_deviations`
- `POST /api/deviations/seen` → `backend/farm/api/deviations.py:30` `mark_all_seen`
- `POST /api/deviations/clear` → `backend/farm/api/deviations.py:35` `clear_deviations`
- `POST /api/deviations/{item_id}/seen` → `backend/farm/api/deviations.py:40` `mark_seen`
- `DELETE /api/deviations/{item_id}` → `backend/farm/api/deviations.py:45` `delete_deviation`
- `GET /api/deviations/{item_id}/shot` → `backend/farm/api/deviations.py:72` `deviation_shot`
- `GET /api/deviations/{item_id}/dump` → `backend/farm/api/deviations.py:99` `deviation_dump`
- `POST /api/devices/readiness` → `backend/farm/api/device_capabilities.py:33` `device_readiness`
- `GET /api/devices/{serial}/capabilities` → `backend/farm/api/device_capabilities.py:57` `capabilities`
- `GET /api/devices/{serial}/capabilities/history` → `backend/farm/api/device_capabilities.py:74` `capabilities_history`
- `GET /api/devices` → `backend/farm/api/devices.py:32` `list_devices`
- `GET /api/devices/{serial}` → `backend/farm/api/devices.py:37` `get_device`
- `POST /api/devices/{serial}/label` → `backend/farm/api/devices.py:49` `set_label`
- `POST /api/devices/{serial}/group` → `backend/farm/api/devices.py:55` `set_group`
- `POST /api/devices/{serial}/tags` → `backend/farm/api/devices.py:61` `set_tags`
- `GET /api/tags` → `backend/farm/api/devices.py:66` `all_tags`
- `POST /api/devices/{serial}/enabled` → `backend/farm/api/devices.py:71` `set_enabled`
- `POST /api/devices/{serial}/recover` → `backend/farm/api/devices.py:77` `recover`
- `POST /api/devices/{serial}/prepare` → `backend/farm/api/devices.py:84` `prepare`
- `POST /api/devices/{serial}/tcpip` → `backend/farm/api/devices.py:93` `switch_to_tcpip`
- `POST /api/devices/{serial}/power/ack` → `backend/farm/api/devices.py:131` `power_ack`
- `GET /api/devices/{serial}/packages` → `backend/farm/api/devices.py:138` `packages`
- `GET /api/devices/{serial}/apps` → `backend/farm/api/devices.py:166` `apps`
- `GET /api/devices/{serial}/recents` → `backend/farm/api/devices.py:189` `recents`
- `GET /api/devices/{serial}/hierarchy` → `backend/farm/api/devices.py:197` `hierarchy`
- `GET /api/devices/{serial}/inspect` → `backend/farm/api/devices.py:205` `inspect_screen`
- `GET /api/devices/{serial}/logcat` → `backend/farm/api/devices.py:229` `logcat`
- `POST /api/devices/{serial}/scrcpy` → `backend/farm/api/devices.py:234` `open_scrcpy`
- `GET /api/failure-clusters` → `backend/farm/api/failure_clusters.py:11` `list_failure_clusters`
- `GET /api/devices/{serial}/fs/places` → `backend/farm/api/files.py:124` `places`
- `GET /api/devices/{serial}/fs` → `backend/farm/api/files.py:142` `listing`
- `GET /api/devices/{serial}/fs/download` → `backend/farm/api/files.py:178` `download`
- `GET /api/devices/{serial}/fs/preview` → `backend/farm/api/files.py:216` `preview`
- `POST /api/devices/{serial}/fs/upload` → `backend/farm/api/files.py:270` `upload`
- `POST /api/devices/{serial}/fs/mkdir` → `backend/farm/api/files.py:291` `mkdir`
- `POST /api/devices/{serial}/fs/delete` → `backend/farm/api/files.py:304` `delete`
- `GET /api/gallery` → `backend/farm/api/gallery.py:14` `list_gallery`
- `POST /api/gallery/{key}/add` → `backend/farm/api/gallery.py:24` `add_to_mine`
- `GET /api/jobs` → `backend/farm/api/jobs.py:23` `list_jobs`
- `POST /api/jobs/cancel_all` → `backend/farm/api/jobs.py:28` `cancel_all`
- `POST /api/jobs/clear` → `backend/farm/api/jobs.py:44` `clear_finished`
- `GET /api/jobs/steps.csv` → `backend/farm/api/jobs.py:125` `export_steps_csv`
- `GET /api/jobs/export.csv` → `backend/farm/api/jobs.py:136` `export_csv`
- `GET /api/jobs/{job_id}` → `backend/farm/api/jobs.py:145` `get_job`
- `POST /api/jobs/{job_id}/cancel` → `backend/farm/api/jobs.py:153` `cancel_job`
- `POST /api/jobs/{job_id}/decide` → `backend/farm/api/jobs.py:158` `decide_job`
- `DELETE /api/jobs/{job_id}` → `backend/farm/api/jobs.py:180` `delete_job`
- `GET /api/jobs/{job_id}/report.html` → `backend/farm/api/jobs.py:218` `job_report`
- `GET /api/jobs/{job_id}/artifacts/{name}` → `backend/farm/api/jobs.py:236` `artifact`
- `GET /api/jobs/{job_id}/failure-analysis` → `backend/farm/api/jobs.py:261` `failure_analysis`
- `GET /api/jobs/{job_id}/obstacle` → `backend/farm/api/jobs.py:274` `job_obstacle`
- `GET /api/batches/{batch}/report.html` → `backend/farm/api/jobs.py:308` `batch_report`
- `GET /api/network` → `backend/farm/api/network.py:20` `list_targets`
- `POST /api/network` → `backend/farm/api/network.py:29` `add_target`
- `DELETE /api/network/{address}` → `backend/farm/api/network.py:46` `remove_target`
- `POST /api/network/{address}/connect` → `backend/farm/api/network.py:55` `connect_target`
- `POST /api/network/{address}/enabled` → `backend/farm/api/network.py:64` `set_target_enabled`
- `GET /api/notifications/watch` → `backend/farm/api/notifications.py:16` `get_watch`
- `PUT /api/notifications/watch` → `backend/farm/api/notifications.py:21` `put_watch`
- `GET /api/notifications` → `backend/farm/api/notifications.py:26` `scan`
- `GET /api/phrases` → `backend/farm/api/phrases.py:15` `get_phrases`
- `PUT /api/phrases` → `backend/farm/api/phrases.py:20` `put_phrases`
- `POST /api/phrases/import` → `backend/farm/api/phrases.py:27` `import_phrases`
- `GET /api/phrases/export` → `backend/farm/api/phrases.py:44` `export_phrases`
- `GET /api/queue-forecast` → `backend/farm/api/queue_forecast.py:13` `queue_forecast`
- `GET /api/recorder/presets` → `backend/farm/api/recorder.py:14` `preset_list`
- `GET /api/recorder/schema` → `backend/farm/api/recorder.py:20` `recipe_schema`
- `GET /api/recorder/recipe/{key}` → `backend/farm/api/recorder.py:26` `recipe`
- `POST /api/recorder/preview` → `backend/farm/api/recorder.py:90` `preview`
- `POST /api/recorder/validate` → `backend/farm/api/recorder.py:96` `validate`
- `POST /api/recorder/save` → `backend/farm/api/recorder.py:116` `save_scenario`
- `GET /api/repair-rollouts/demonstrations/source/{job_id}` → `backend/farm/api/repair_rollout.py:34` `demonstration_source`
- `POST /api/repair-rollouts/demonstrations` → `backend/farm/api/repair_rollout.py:39` `demonstration_create`
- `GET /api/repair-rollouts/demonstrations/{identity}` → `backend/farm/api/repair_rollout.py:44` `demonstration_get`
- `POST /api/repair-rollouts/demonstrations/{identity}/stage` → `backend/farm/api/repair_rollout.py:49` `demonstration_stage`
- `POST /api/repair-rollouts/demonstrations/{identity}/launch` → `backend/farm/api/repair_rollout.py:54` `demonstration_launch`
- `POST /api/repair-rollouts/demonstrations/{identity}/trial` → `backend/farm/api/repair_rollout.py:59` `demonstration_trial`
- `GET /api/repair-rollouts/demonstrations/{identity}/trial-options` → `backend/farm/api/repair_rollout.py:64` `demonstration_trials`
- `GET /api/repair-rollouts/snapshot/{job_id}` → `backend/farm/api/repair_rollout.py:76` `snapshot`
- `POST /api/repair-rollouts` → `backend/farm/api/repair_rollout.py:94` `create`
- `GET /api/repair-rollouts/suggestions/{job_id}` → `backend/farm/api/repair_rollout.py:99` `memory_suggestions`
- `POST /api/repair-rollouts/{identity}/reuse` → `backend/farm/api/repair_rollout.py:104` `reuse`
- `GET /api/repair-rollouts/{identity}` → `backend/farm/api/repair_rollout.py:110` `get`
- `POST /api/repair-rollouts/{identity}/probe` → `backend/farm/api/repair_rollout.py:115` `probe`
- `POST /api/repair-rollouts/{identity}/stage` → `backend/farm/api/repair_rollout.py:120` `stage`
- `POST /api/repair-rollouts/{identity}/trial` → `backend/farm/api/repair_rollout.py:125` `trial`
- `POST /api/repair-rollouts/{identity}/apply` → `backend/farm/api/repair_rollout.py:130` `apply`
- `POST /api/repair-rollouts/{identity}/cancel` → `backend/farm/api/repair_rollout.py:135` `cancel`
- `GET /api/repair-rollouts/{identity}/trial-options` → `backend/farm/api/repair_rollout.py:140` `trial_options`
- `GET /api/repair-rollouts/{identity}/launch` → `backend/farm/api/repair_rollout.py:153` `launch`
- `GET /api/scenario-comparison/{key}` → `backend/farm/api/scenario_comparison.py:19` `catalog`
- `GET /api/scenario-comparison/{key}/compare` → `backend/farm/api/scenario_comparison.py:27` `compare`
- `GET /api/scenarios` → `backend/farm/api/scenarios.py:74` `list_scenarios`
- `GET /api/scenarios/blocks` → `backend/farm/api/scenarios.py:96` `scenario_blocks`
- `GET /api/scenarios/{key}/source` → `backend/farm/api/scenarios.py:105` `scenario_source`
- `POST /api/run` → `backend/farm/api/scenarios.py:113` `run_scenario`
- `POST /api/run/trial/{batch}/release` → `backend/farm/api/scenarios.py:162` `trial_release`
- `POST /api/run/trial/{batch}/cancel` → `backend/farm/api/scenarios.py:171` `trial_cancel`
- `POST /api/run/preflight` → `backend/farm/api/scenarios.py:180` `run_preflight`
- `DELETE /api/scenarios/{key}` → `backend/farm/api/scenarios.py:197` `delete_scenario`
- `GET /api/schedules` → `backend/farm/api/schedule.py:29` `list_schedules`
- `POST /api/schedules` → `backend/farm/api/schedule.py:34` `create_schedule`
- `GET /api/schedules/{sid}` → `backend/farm/api/schedule.py:43` `get_schedule`
- `PUT /api/schedules/{sid}` → `backend/farm/api/schedule.py:51` `update_schedule`
- `DELETE /api/schedules/{sid}` → `backend/farm/api/schedule.py:62` `delete_schedule`
- `POST /api/schedules/{sid}/toggle` → `backend/farm/api/schedule.py:71` `toggle_schedule`
- `GET /api/schedules/{sid}/plan` → `backend/farm/api/schedule.py:79` `schedule_plan`
- `POST /api/schedules/{sid}/unknown/review` → `backend/farm/api/schedule.py:87` `review_unknown`
- `GET /api/devices/{serial}/stream` → `backend/farm/api/screen.py:43` `stream`
- `GET /api/devices/{serial}/frame` → `backend/farm/api/screen.py:53` `frame`
- `GET /api/devices/{serial}/thumb` → `backend/farm/api/screen.py:62` `thumb`
- `POST /api/devices/{serial}/action` → `backend/farm/api/screen.py:249` `action`
- `GET /api/devices/{serial}/screenshot` → `backend/farm/api/screen.py:291` `screenshot`
- `GET /api/devices/{serial}/record` → `backend/farm/api/screen.py:320` `record_state`
- `POST /api/devices/{serial}/record` → `backend/farm/api/screen.py:330` `record_start`
- `POST /api/devices/{serial}/record/stop` → `backend/farm/api/screen.py:347` `record_stop`
- `GET /api/recordings/{name}` → `backend/farm/api/screen.py:380` `recording`
- `POST /api/show-once` → `backend/farm/api/show_once.py:22` `create`
- `GET /api/show-once/{identifier}` → `backend/farm/api/show_once.py:27` `get`
- `PUT /api/show-once/{identifier}` → `backend/farm/api/show_once.py:32` `update`
- `POST /api/show-once/{identifier}/run` → `backend/farm/api/show_once.py:37` `run`
- `GET /api/connection/status` → `backend/farm/api/system.py:20` `connection_status`
- `GET /api/status` → `backend/farm/api/system.py:42` `status`
- `POST /api/adb/restart` → `backend/farm/api/system.py:67` `restart_adb`
- `GET /api/task-assets` → `backend/farm/api/task_assets.py:11` `assets`
- `POST /api/task-assets` → `backend/farm/api/task_assets.py:18` `upload`
- `GET /api/task-packages` → `backend/farm/api/task_packages.py:39` `packages`
- `POST /api/task-packages/preview` → `backend/farm/api/task_packages.py:43` `preview`
- `POST /api/task-packages/plan` → `backend/farm/api/task_packages.py:47` `plan`
- `POST /api/task-packages` → `backend/farm/api/task_packages.py:51` `accept`
- `GET /api/task-packages/{package_id}` → `backend/farm/api/task_packages.py:55` `package`
- `GET /api/task-packages/{package_id}/results.csv` → `backend/farm/api/task_packages.py:59` `package_results`
- `POST /api/task-packages/{package_id}/start` → `backend/farm/api/task_packages.py:70` `start`
- `POST /api/task-packages/{package_id}/retry-failed` → `backend/farm/api/task_packages.py:74` `retry`
- `POST /api/task-packages/{package_id}/cancel` → `backend/farm/api/task_packages.py:78` `cancel`
- `POST /api/task-packages/{package_id}/reconcile` → `backend/farm/api/task_packages.py:82` `reconcile`
- `GET /api/vlm` → `backend/farm/api/vlm.py:27` `get_settings`
- `GET /api/vlm/usage` → `backend/farm/api/vlm.py:32` `get_usage`
- `PUT /api/vlm` → `backend/farm/api/vlm.py:71` `put_settings`
- `POST /api/vlm/test` → `backend/farm/api/vlm.py:83` `test_connection`
- `POST /api/vlm/plan` → `backend/farm/api/vlm.py:111` `make_plan`
- `POST /api/vlm/agent/step` → `backend/farm/api/vlm.py:124` `agent_step`
- `POST /api/vlm/agent/do` → `backend/farm/api/vlm.py:136` `agent_do`
- `POST /api/vlm/agent/recipe` → `backend/farm/api/vlm.py:145` `agent_recipe`

## Frontend function inventory (static; source-inspected subset above)

- `frontend/js/accounts.js`: `accPlatformOptions`, `accProxySecret`, `accProxyHost`, `accSyncPane`, `accLoadFeedback`, `loadAccounts`, `accDevice`, `accDeviceName`, `accBaseRows`, `accShownRows`, `renderAccFilters`, `renderAccounts`, `accSocialIcon`, `accRowHtml`, `accDraftLabel`, `accRefreshDraftMarks`, `accOpen`, `accCloseDetail`, `accDraftSet`, `accEditorFeedback`, `renderAccDetail`, `accExtraToggle`, `accResetDetail`, `accShowProxy`, `accSaveDetail`, `accAddMenuToggle`, `accSetStatus`, `accResetFilters`, `accFilter`, `accSelAll`, `accSelClear`, `renderAccSelBar`, `accDeleteSel`, `accUnbindSel`, `accCsv`, `accShowPw`, `accPickPhone`, `accFilterPhones`, `accPickGo`, `accBind`, `accToggleSel`, `accDelete`, `accParseLine`, `accImportPlan`, `accImportPreview`, `accImport`, `accImportGo`, `accAdd`, `accRememberNew`, `accNewPayload`, `accNewFeedback`, `accAddGo`, `accAutobind`
- `frontend/js/addstep.js`: `addStepPlan`, `addStepGroupName`, `addStepSubName`, `addStepItemText`, `addStepOffText`, `addStepCard`, `addStepOwn`, `addStepMineCard`, `addStepMineHtml`, `addStepSectionName`, `addStepNorm`, `addStepSearch`, `addStepRecentKeys`, `addStepRecentPush`, `addStepBuildCards`, `addStepFrequent`, `addStepActionPane`, `addStepChip`, `addStepChipKey`, `addStepCondPane`, `addStepHtml`, `addStepTab`, `addStepTabKey`, `addStepFind`, `addStepSearchReset`, `addStepSearchKey`
- `frontend/js/ai-providers.js`: `apDialogOwner`, `apDialogReset`, `apLocalBlocked`, `apApplySettings`, `apReadEdits`, `apEdited`, `apPreset`, `apProvOf`, `apHuman`, `apProbeStatus`, `apLoad`, `apUrl`, `apModelsInvalidate`, `apFetchModels`, `apPick`, `apBody`, `apConnect`, `apTest`, `apConnection`, `apHelper`, `apUsageHTML`, `apUsagePaint`, `apUsageLoad`, `apLockedSummary`, `apActions`, `apActionsRefresh`, `apTiles`, `apModelsHTML`, `apModelsBind`, `apModelsPaint`, `apPanel`, `apClick`
- `frontend/js/ai-wizard.js`: `aiIsActive`, `aiStepLabel`, `aiTextArg`, `aiExpectedRead`, `aiExpectedForm`, `aiExpectedError`, `aiExpectedInput`, `aiExpectedStatus`, `aiApplyFix`, `aiFindingValid`, `aiShiftFindings`, `aiAccept`, `aiRunBadge`, `aiGroupObs`, `aiProgress`, `aiVisionText`, `aiRiskyText`, `aiKeyFromName`, `aiTitleFromTask`, `aiBegin`, `aiCurrent`, `aiInvalidate`, `aiSelectPhone`, `aiCall`, `aiDraftConnectionError`, `aiDraftInputSnapshot`, `aiRecoveryCurrent`, `aiRecoveryReset`, `aiRecoveryInvalidate`, `aiRecoveryOpen`, `aiRecoveryOwned`, `aiRecoveryConfirm`, `aiRecoveryReady`, `aiRecoveryContinue`, `aiPendingTrials`, `aiRememberTrial`, `aiTrialRecoveryPanel`, `aiApplyTrialReply`, `aiRecoverTrial`, `aiTouch`, `aiLive`, `aiOpen`, `aiClose`, `aiIc`, `aiRender`, `aiHeader`, `aiStepper`, `aiErr`, `aiBlocksForm`, `aiLoadBlocks`, `aiStage0`, `aiScenarioActions`, `aiStage1`, `aiExpectedEditor`, `aiExpectedSummary`, `aiFindingsBlock`, `aiFindingHtml`, `aiPhoneMatches`, `aiStage2`, `aiSideSteps`, `aiRunPanel`, `aiWhen`, `aiHistory`, `aiStage3`, `aiInput`, `aiRefreshHead`, `aiChange`, `aiClick`, `aiDefaultPhone`, `aiOpenBuilder`, `aiMove`, `aiDraft`, `aiLoad`, `aiSnapshot`, `aiSave`, `aiReview`, `aiFindingList`, `aiMarkFinding`, `aiAcceptFinding`, `aiRefreshRuns`, `aiRun`, `aiPollStop`, `aiPollStart`, `aiPollTick`, `aiStop`, `aiOpenRun`, `aiAnalyze`, `aiSettings`, `aiSettingsClose`, `aiSetLoad`, `aiSetPaint`, `aiServerCard`, `aiLocalCard`, `aiLocalLoad`, `aiSetBody`, `aiSetClick`, `aiTaskPoll`
- `frontend/js/apklib.js`: `apkList`, `apkShow`, `apkSize`, `apkHowHtml`, `apkHelpOpen`, `apkStatusHtml`, `apkRetryUpload`, `apkRender`, `apkPick`, `apkDrop`, `apkUpload`, `apkRename`, `apkRemove`
- `frontend/js/app.js`: `showView`, `applyHash`, `pollStatus`, `startPolling`, `stopPolling`
- `frontend/js/apppick.js`: `appTail`, `appDistinct`, `appKnownLabel`, `appLabel`, `appChoices`, `mergeApps`, `appLabelOf`, `appPickHtml`, `appPickFill`, `appPickValue`, `appPickChanged`
- `frontend/js/blocks.js`: `phoneCheckName`, `phoneCheckText`, `untilFeatName`, `untilOnFailName`, `blockAddedHint`, `blockIsHead`, `blockById`, `blockChain`, `blockDepth`, `blockInside`, `blockOf`, `recBlocksFix`, `blockEmptyCheck`, `blockEmptyRow`, `recBlockRecordInto`, `blockSnap`, `blockUndoIfTooDeep`, `recBlocksFromSpan`, `blockPayloadArgs`, `blockLoopMeasure`, `blockTargetName`, `blockTarget`, `blockLabel`, `blockCode`, `blockRowClass`, `recBlockEditor`, `blockLoopEditor`, `blockChanceEditor`, `blockFeatsEditor`, `recBlockPickToggle`, `blockNodeFeatures`, `recBlockPickTap`, `blockUntilEditor`, `blockIfSeenEditor`, `blockIfPhoneEditor`, `recPhoneCheck`, `blockFirstClick`, `recIfSeenElse`, `blockNextClick`, `blockClickFeatures`, `recUntilFromStep`, `recUntilAdd`, `recUntilDrop`, `recBlockSet`, `recBlockWrap`, `recSelBlock`, `recBlockUnwrap`, `blockPlace`, `grBlockFrames`
- `frontend/js/bulk.js`: `bulkJitter`, `setJitter`, `jitterSelectHtml`, `bulkTargets`, `bulkBusyCount`, `bulkTel`, `bulkReason`, `bulkFailed`, `bulkRetryable`, `bulkReceipts`, `bulkReport`, `bulkRun`, `bulkResultModal`, `bulkElapsed`, `bulkTick`, `bulkLock`, `bulkBox`, `bulkPaint`, `bulkRetry`, `bulkAction`, `syncFollowers`, `startSync`, `stopSync`, `renderSyncBar`, `syncRoute`, `bulkResSummary`, `bulkResFit`, `bulkResLoad`, `bulkResWidthChanged`, `bulkResApply`, `bulkResReset`, `bulkLinesRows`, `bulkLinesPlan`, `bulkLinesLoad`, `bulkLinesPreview`, `bulkSendLines`, `bulkContactsGenerate`, `bulkContactsFile`, `bulkContactsAddFromFile`, `bulkContactsParse`, `bulkContactsClear`, `bulkMenu`, `bulkFind`, `bulkSearchKey`, `bulkShots`, `bulkOtherActions`, `bulkPanel`, `bulkSendText`, `bulkTextChanged`, `bulkOpen`, `bulkLoadApps`, `bulkAppDo`, `allTags`, `bulkTagsHtml`, `bulkTags`, `renderTagFilter`, `setTagFilter`, `bulkSetGroup`, `bulkReboot`, `bulkFilePick`, `bulkUpload`, `uploadFiles`, `phraseForHotkey`, `phrClone`, `phrGroup`, `phrCountItems`, `phrAddItem`, `phrRemoveItem`, `phrInsertItem`, `phrAddGroup`, `phrRenameGroup`, `phrDeleteGroup`, `phrSetActive`, `phrNeighbor`, `phrFreeName`, `phrMigrate`, `phrasesActiveItems`, `phrasesLoad`, `phrasesChange`, `phrasesFlush`, `phrasesHtml`, `phrasesRender`, `phrasesToggleEditing`, `phrasesAddHint`, `phrasesFocusAdd`, `phrasesAdd`, `phraseSave`, `phrasesSwitch`, `phrasesNewGroup`, `phrasesRenameStart`, `phrasesRenameDone`, `phrasesDeleteGroup`, `phrasesExport`, `phrasesImport`, `renderGroupFilter`, `setGroupFilter`
- `frontend/js/coach.js`: `coachSession`, `coachAutoUsed`, `coachOff`, `coachScreen`, `coachVisible`, `coachFind`, `coachStart`, `coachShow`, `coachPlace`, `coachGo`, `coachClose`, `coachHelp`, `coachToWelcome`, `coachReflow`
- `frontend/js/compatibility-matrix.js`: `compatibilityMatrixHtml`, `compatibilityMatrixToggle`, `compatibilityDate`, `compatibilityDisplayState`, `compatibilityFilterRows`, `compatibilityValue`, `compatibilityRowHtml`, `compatibilityCurrent`, `compatibilityRememberDetails`, `compatibilityRenderRows`, `compatibilitySetFilter`, `compatibilitySetQuery`, `compatibilityRun`, `compatibilityDevice`, `compatibilityRefresh`, `loadCompatibilityMatrix`, `compatibilityDimensionFilters`, `compatibilitySnapshotHtml`, `compatibilityEnvironmentHtml`, `compatibilityMeasure`, `compatibilityVersionReviewHtml`
- `frontend/js/core.js`: `$`, `esc`, `emptyArtSvg`, `emptyBig`, `startPanel`, `setHTML`, `setText`, `jobStatusWord`, `saveHidden`, `armConfirm`, `toast`, `api`, `post`, `modalFocusables`, `modalSheet`, `modalDismissDuplicates`, `openModal`, `disableWithReason`, `initRipples`
- `frontend/js/demonstrated-repair.js`: `demonstratedRepairPayload`, `demonstratedRepairRemember`, `demonstratedRepairEntry`, `demonstratedRepairAlive`, `demonstratedRepairError`, `demonstratedRepairOpen`, `demonstratedRepairResume`, `demonstratedRepairJobStatus`, `demonstratedRepairTrialMessage`, `demonstratedRepairOpenTrial`, `demonstratedRepairPaint`, `demonstratedRepairTrackingMatches`, `demonstratedRepairTrackingStatus`, `demonstratedRepairStopTracking`, `demonstratedRepairTrack`, `demonstratedRepairSameParams`, `demonstratedRepairAccepted`, `demonstratedRepairRecord`, `demonstratedRepairCancelRecording`, `demonstratedRepairFinish`, `demonstratedRepairSave`, `demonstratedRepairAction`, `demonstratedRepairTrials`, `demonstratedRepairCheckTrial`, `demonstratedRepairLaunch`
- `frontend/js/deviations.js`: `setDeviationFilter`, `toggleDeviationUnseen`, `resetDeviationFilters`, `renderDeviationKinds`, `deviationAge`, `deviationActions`, `stillHeld`, `deviationDisplayKind`, `deviationRepairMode`, `callRepair`, `deviationRepairFail`, `deviationRepairHold`, `deviationRepairButton`, `holdActions`, `deviationToDevice`, `deviationShotUrl`, `parseMiss`, `missPoint`, `deviationThumb`, `deviationShotBody`, `openDeviationShot`, `deviationGroupKey`, `groupDeviations`, `deviationGroupToggle`, `deviationGroupCard`, `deviationCard`, `dvnMeta`, `refreshDeviationAges`, `pollDeviations`, `renderDeviations`, `repointModalReturn`, `findDeviation`, `teachDeviation`, `deviationToJob`, `deviationToScenario`, `deviationSeen`, `deviationsSeenAll`, `deviationDelete`, `deviationsClear`
- `frontend/js/device-connect.js`: `dcCurrent`, `dcAddress`, `dcMatchTarget`, `dcReady`, `deviceConnectOpen`, `deviceConnectMode`, `dcInput`, `dcReadTargets`, `dcLoadNetwork`, `dcObserve`, `dcScan`, `dcIsRetry`, `dcSubmit`, `dcOpenDevice`, `dcDeviceHtml`, `dcResultHtml`, `dcRender`
- `frontend/js/device-modal.js`: `closeModal`, `formatTime`, `currentAppName`, `deviceRows`, `modalActions`, `deviceBody`, `deviceInfo`, `confirmModal`, `promptModal`
- `frontend/js/device-tools.js`: `devToolsOpen`, `devToolsMode`, `devToolsTabKey`, `packageField`, `devToolsPackageChanged`, `devToolsControls`, `devToolsFeedback`, `devOut`, `devOutOwner`, `loadPackages`, `launchPkg`, `stopPkg`, `openUrl`, `devToolsAction`, `devToolsDiagnosticChanged`, `devToolsDiagnostic`, `devToolsRecover`, `runShell`, `clearDevOut`, `devSignalValue`, `devCapabilityTime`, `devCapabilityChangesHtml`, `devCapabilitySignalsHtml`, `devCapabilityExport`, `devCapabilityDownload`, `devCapabilitiesHtml`, `devCapabilityHistoryHtml`, `showCapabilityHistory`, `showCapabilities`, `dumpUi`, `showLogcat`
- `frontend/js/devices.js`: `pollDevices`, `matchesQuery`, `deviceSignature`, `deviceHeld`, `statusClass`, `autoSelectFirst`, `filterDevices`, `toggleHidden`, `hideDevice`, `unhideDevice`, `selectable`, `toggleSel`, `selectAll`, `markActive`, `syncDeviceNav`, `pickPhone`, `pickPhoneGo`, `switchPhone`, `setActive`, `renameDevice`, `deviceLabel`, `prepareSelected`, `recoverDevice`, `restartAdb`, `closeDevice`
- `frontend/js/draft.js`: `draftPlan`, `draftAgo`
- `frontend/js/failure-clusters.js`: `failureClustersMount`, `failureClustersOpen`, `failureClustersInvalidate`, `failureClustersPoll`, `failureClustersFilter`, `failureClusterSelect`, `failureClustersPaint`, `failureClusterOpen`
- `frontend/js/files.js`: `filesPlaceName`, `filesUrl`, `filesSize`, `filesOpen`, `filesGo`, `filesCrumbs`, `filesRender`, `filesRows`, `filesMore`, `filesClick`, `filesToggle`, `filesAll`, `filesSelSync`, `filesSelectedPaths`, `filesSelectionKey`, `filesDeleteDisarm`, `filesConfirmDelete`, `filesPreview`, `filesDownload`, `filesUpload`, `filesMkdir`, `filesOpenAgain`, `filesDelete`, `filesDrop`
- `frontend/js/findhow.js`: `howIsTap`, `recHowHtml`, `howListHtml`, `howPointHtml`, `howManual`, `howMode`, `howPick`, `howApply`
- `frontend/js/fleet.js`: `thumbPeriod`, `setDensity`, `applyDensity`, `thumbAllowed`, `thumbSchedule`, `thumbTick`, `thumbLoad`, `thumbArm`, `thumbStop`, `tileAccountFlag`, `tileCreate`, `tileEdit`, `tileName`, `tileUpdate`, `tileScreenState`, `setHref`, `statusWord`, `tileMetrics`, `fleetMeta`, `passesFilter`, `setFleetFilter`, `renderFleet`, `powerReason`, `powerAck`, `attentionReason`, `fleetStats`, `renderFleetStats`, `fleetJump`, `renderFleetEmpty`, `emptyArt`, `emptyNoDevices`, `refreshFleetDevices`, `emptyFiltered`, `resetFleetFilters`, `renderHiddenBar`, `renderRunbar`, `shownTiles`, `selectRange`, `fleetDeselect`, `marqueeRect`, `fleetRove`, `fleetCols`, `fleetStep`, `openDevice`, `fleetShowTag`
- `frontend/js/gallery.js`: `galleryPending`, `galleryCommand`, `galleryCommandDone`, `galleryFilter`, `galleryPlatforms`, `galleryTone`, `galleryIcon`, `galleryStepIcon`, `galleryStepsHtml`, `galleryCard`, `galleryPreviewHtml`, `galleryPreviewActions`, `galleryPreviewUpdate`, `galleryShow`, `galleryLoad`, `galleryRetry`, `gallerySkeleton`, `galleryChipsHtml`, `galleryRender`, `gallerySearch`, `galleryPick`, `galleryReset`, `galleryHtmlSync`, `galleryToggle`, `galleryRemoveMine`, `galleryCardClick`, `galleryAdd`, `galleryOpenMine`, `galleryCards`, `galleryFocusCard`, `galleryColumns`, `galleryKey`, `galleryInit`
- `frontend/js/i18n.js`: `t`, `applyStrings`
- `frontend/js/inbox.js`: `inboxItems`, `inboxCount`, `inboxJobTitle`, `inboxHtml`, `inboxOpen`, `inboxRender`, `inboxOpenPhone`, `inboxRerun`, `inboxOpenRun`, `inboxSeen`
- `frontend/js/jobs.js`: `jobReplayReset`, `jobReplayHtml`, `jobReplayPaint`, `jobReplaySync`, `jobReplayAnalyze`, `runsMenuPlace`, `runsMenuClose`, `runsMenuPointer`, `runsMenuKey`, `runsMenuAction`, `runMoreHtml`, `filteredJobs`, `jobFiltersEnsure`, `setJobFilter`, `resetJobFilters`, `jobLogEmptyHtml`, `isActive`, `isCancelling`, `jobDecisions`, `jobDegradedBadge`, `jobCardAction`, `jobCard`, `refreshJobDurations`, `jobWhereStopped`, `jobWhyHtml`, `jobFailureInfo`, `jobErrorDetails`, `rerunFailedPlan`, `rerunFailedButton`, `rerunFailed`, `pollJobs`, `renderJobs`, `runGroupsHtml`, `runGroupHtml`, `toggleRunGroup`, `showRuns`, `renderBatchBar`, `jobRepairHtml`, `pickJob`, `cancelLink`, `cancellingNote`, `jobHeldShotName`, `jobHeldShotHtml`, `heldChoiceHtml`, `jobCanRepair`, `jobRepairHold`, `decisionBar`, `teachLink`, `reportLinks`, `renderArtifacts`, `jobStepStatus`, `jobStepIcon`, `jobAccountChecksHtml`, `jobStepEvidenceHtml`, `jobOperationsHtml`, `jobVisualStepsHtml`, `jobStepSelect`, `paintJobSteps`, `jobLiveHtml`, `syncJobLive`, `refreshJobLog`, `resetJobView`, `decideJob`, `jobPendingControls`, `cancelJob`, `cancelAll`, `deleteJob`, `clearJobs`
- `frontend/js/livekeys.js`: `liveKeyOp`, `liveKeyMerge`, `liveKeyActions`, `liveInputOp`
- `frontend/js/notify.js`: `notifyHeld`, `notifyPower`, `notifyBeep`
- `frontend/js/onboarding.js`: `onbSession`, `onbOff`, `onbBusy`, `onbTile`, `onbArtFleet`, `onbArtPult`, `onbArtFiles`, `onbArtScen`, `onbArtRuns`, `onbArtAccounts`, `onbSlides`, `onbOpen`, `onbRender`, `onbJump`, `onbGo`, `onbClose`
- `frontend/js/phrases.js`: `phrParseSeq`, `phrParseGroup`, `phrParse`, `phrCountOf`, `phrCount`, `phrBuild`, `phrPick`
- `frontend/js/popups.js`: `popSelArgs`, `popKnownId`, `popWhat`, `popWhenText`, `popActionText`, `popWhere`, `popActKind`, `popRunnable`, `popRuleRow`, `popEditHtml`, `popActSeg`, `popScopeSeg`, `popEditToggle`, `popRerender`, `popEditSave`, `popDelete`, `popSuggest`, `popQuickRule`, `popSideHtml`, `popScenarioLoad`, `popScenarioToggle`, `popNew`, `popChoiceHtml`, `popSave`, `popGapShot`, `popTeachGap`, `popIgnoreGap`
- `frontend/js/pult.js`: `pultOn`, `pultSync`, `pultPlace`, `recBegin`, `pultBack`, `pultSkelChips`, `pultRender`, `pultTagsRender`, `pultTagsSave`, `pultTagAdd`, `pultTagRemove`, `pultLoadApps`, `pultAppLabels`, `pultAppName`, `pultAppsRender`, `pultAvatar`, `pultAppsTab`, `pultRecents`, `pultCommands`, `pultRotate`, `pultPaste`, `pultDownload`, `pultShot`, `pultFiles`, `pultRecord`, `pultRecRestore`, `pultRecTick`, `pultRecReset`, `pultDropZone`, `pultMoreFit`
- `frontend/js/queue-forecast.js`: `queueForecastEnsure`, `queueForecastToggle`, `queueForecastDismiss`, `queueForecastDuration`, `queueForecastEta`, `queueForecastHtml`, `queueForecastRefresh`
- `frontend/js/recorder.js`: `recFirstHint`, `recOpen`, `recDone`, `recStepControlsSync`, `recSync`, `recBanner`, `recStart`, `recPause`, `recLoadDump`, `recRefreshDump`, `recHit`, `recNodeLabel`, `recAppWord`, `ensureAppLabel`, `recApp`, `recScreenName`, `recWhere`, `recHumanNote`, `recLabel`, `recRecordAfter`, `recInsertDepth`, `recPush`, `recAutoPause`, `recSelMark`, `recSelWarn`, `recBuildClickStep`, `recPointRel`, `recParseArgs`, `recSelFind`, `recChain`, `recInside`, `recCommonDepth`, `recCenter`, `recClosest`, `recScopePick`, `recCount`, `recIdName`, `recAnchorArgs`, `recContainerArgs`, `recOurs`, `recScopeSuggest`, `recScopeCount`, `recSelScopeMark`, `recScopeLabel`, `recScopeName`, `recScopeBase`, `recPickScope`, `recScopeOnScreen`, `recScopeTap`, `recScopeHtml`, `recScrollSuggest`, `recScrollBadge`, `recScrollEditor`, `recSetScroll`, `recScrollNo`, `recNoteTap`, `recScreenSig`, `recScreenChanged`, `recAnchorFeatures`, `recAutoAnchorOn`, `recAutoAnchorSet`, `recMaybeAnchor`, `recBranchArm`, `recBranchName`, `recBranchHere`, `recBranchAdd`, `recBranchDrop`, `recBranchEdit`, `recBranchRename`, `recBranchReport`, `recBranchBlocks`, `recBranchEditor`, `grNodeW`, `grLayout`, `grIcon`, `recIcon`, `grNode`, `grArmNode`, `grEdgePath`, `grEdges`, `recEmptySteps`, `grRender`, `grDragStart`, `schIcon`, `schLabel`, `schOpenStep`, `schOpenBlock`, `schJunkText`, `schObstacleLabel`, `recSetView`, `grZoom`, `grZoomSet`, `grZoomBy`, `grContentBox`, `grZoomFit`, `grAutoLayout`, `grRevealContent`, `grZoomSync`, `recSchemeSpine`, `grWheel`, `grPanStart`, `recMarquee`, `grMarquee`, `recListMarquee`, `recSchemeRefresh`, `recSideOpen`, `recSchemeSideLoad`, `recGuessPackage`, `teachDetour`, `recStash`, `recUnstash`, `recAnchorHere`, `recTexts`, `recPoint`, `recCropStep`, `recCropData`, `recFieldKind`, `recNoteType`, `recArgs`, `recNote`, `recPackages`, `recLibOpen`, `recAddCtx`, `recAccountTarget`, `recAccountNew`, `recAccountCommit`, `recAccountSet`, `recAccountEditor`, `recAddPick`, `recBlockNew`, `recScenName`, `recLogicPick`, `recLogicFinish`, `recBlockAlive`, `recBlockOpen`, `recBlockBadge`, `recBlockList`, `recBlockFilter`, `recLogicCall`, `recBlockRead`, `recBlockError`, `recBlockBack`, `recBlockApply`, `recCallEditor`, `recBlockPyValue`, `recBreakInLoop`, `recLibPick`, `recLibField`, `recLibSubmit`, `recFill`, `recLibAdd`, `recFind`, `recNum`, `recFallbacks`, `recLayers`, `recCode`, `recMark`, `recFeatText`, `recOrKindName`, `recAlts`, `recOrToggle`, `recOrAdd`, `recAnchorEditor`, `recEditAnchor`, `recTypeSource`, `recSetTypeSource`, `recValueEditor`, `recSpinHint`, `recSpinSample`, `recEnsureEditor`, `recBudgetEditor`, `recBudgetSet`, `recEnsureSet`, `recValueEditorPlain`, `recThumb`, `recRowVis`, `recCat`, `recStepSub`, `recStepsCount`, `recFolded`, `recFoldToggle`, `recRowHead`, `recRow`, `recStepBody`, `recRowMenuClose`, `recRowMenuKey`, `recRowMenu`, `recRowMenuShow`, `recRender`, `recToggle`, `recDelete`, `recMove`, `recDragOn`, `recDragArm`, `recDragBlock`, `recDragStart`, `recDragAutoScroll`, `recDragEnd`, `recDragOver`, `recDragLeave`, `recDrop`, `recMovePack`, `recEditValue`, `recPickSelector`, `recParam`, `recParamSubmit`, `recUnparam`, `recPrune`, `recSave`, `recDraftSnoozed`, `recDraftOffer`, `recRestore`, `recOverlaySync`, `recOverlayOff`, `recOverlayRender`, `recAssetName`, `recPayload`, `recMeta`, `recPreview`, `recSlug`, `recSaveForm`, `recTeachForm`, `recTeachSubmit`, `recSubmit`, `recModeOff`, `editScenario`, `recRecipeName`, `recAdopt`, `recDraftKey`, `recEditRestore`
- `frontend/js/repair-rollout.js`: `repairRolloutResumeButton`, `repairRolloutResume`, `repairRolloutGroupContext`, `repairRolloutMemoryAlive`, `repairRolloutMemoryReady`, `repairRolloutStart`, `repairRolloutMemoryPaint`, `repairRolloutManual`, `repairRolloutReuse`, `repairRolloutCandidate`, `repairRolloutOpen`, `repairRolloutPaint`, `repairRolloutSelect`, `repairRolloutAction`, `repairRolloutApply`, `repairRolloutTrials`, `repairRolloutLaunch`, `repairRolloutAlive`
- `frontend/js/repair.js`: `repairRendersClickTarget`, `repairPlan`, `repairSelKey`, `repairSelKeys`, `repairStale`, `repairExpected`, `repairParseSel`, `repairPatchFromStep`, `repairDecideBody`, `repairCropName`, `repairBuildStep`, `repairApply`, `repairSaveBody`, `repairRecipeUrl`, `repairNodes`, `repairUsable`, `repairHookClose`, `repairSession`, `repairShell`, `repairFocus`, `repairMessage`, `repairSkeleton`, `repairOpen`, `repairLoad`, `repairPicker`, `repairPointer`, `repairHover`, `repairKey`, `repairPick`, `repairStatus`, `repairSide`, `repairRefresh`, `repairBusy`, `repairCrop`, `repairRequest`, `repairPost`, `repairSubmit`, `repairDone`
- `frontend/js/rundialog.js`: `rdGroups`, `rdTags`, `rdOnline`, `rdTargets`, `rdScenario`, `rdPresetHash`, `rdPresetSecretText`, `rdPresetFields`, `rdPresetSchema`, `rdPresetValue`, `rdPresetCapture`, `rdPresetCompatibility`, `rdPresetKey`, `rdPresetList`, `rdPresetWrite`, `rdPresetsRender`, `rdPresetEditor`, `rdPresetChoose`, `rdPresetApply`, `rdPresetSave`, `rdPresetDelete`, `rdPresetReady`, `openRunDialog`, `rdScenarioChanged`, `rdOpenTable`, `rdCancelTable`, `rdToggleRecipients`, `rdRenderWho`, `rdPickerHtml`, `rdPick`, `rdPickQuery`, `rdPickShown`, `rdSetWho`, `rdRefresh`, `rdSelectionKey`, `rdPreflight`, `rdRunnable`, `rdRenderCheck`, `rdReadinessScope`, `rdReadinessFor`, `rdReadinessInvalidate`, `rdReadinessUpdate`, `rdReadinessChanged`, `rdReadinessQueue`, `rdCheckReadiness`, `rdReadinessAcknowledge`, `rdReadinessRender`, `rdTrialOn`, `rdRenderTrial`, `rdTrialPlan`, `rdName`, `rdTrialPending`, `rdTrialView`, `rdTrialBarHtml`, `rdTrialAct`, `rdTrialNotice`, `rdAutobindKey`, `rdAutobind`, `rdParams`, `rdGo`, `rdGroupsOpen`, `rdGroupSelectionKey`, `rdGroupCheck`, `rdGroupsGo`
- `frontend/js/scenario-comparison.js`: `scenarioComparisonLabel`, `scenarioComparisonValue`, `scenarioComparisonStepCount`, `scenarioComparisonEmptyField`, `scenarioComparisonResult`, `scenarioComparisonPaint`, `scenarioComparisonClose`, `scenarioComparisonOpen`, `scenarioComparisonRun`
- `frontend/js/scenarios.js`: `scenarioCreateOpen`, `scenarioCreateChoose`, `scRenderTrialRecovery`, `loadScenarios`, `scVisible`, `scRenderList`, `scResetFilters`, `scSetKind`, `scOrdered`, `scListHtml`, `scenarioStructure`, `scenarioHealth`, `declOfNum`, `scenarioCard`, `deleteScenario`, `pickScenario`, `paramField`, `paramSpecs`, `paramsFormHtml`, `paramsRead`, `scDescription`, `scMeta`, `scRunBarHtml`, `renderParams`, `scSetDetailTab`, `scStepsListHtml`, `scWhatHtml`, `scWhatToggle`, `scTemplateInfo`, `renderScenarioSteps`, `scRetrySteps`, `scStepDepths`, `scStepVisual`
- `frontend/js/schedule.js`: `loadSchedules`, `schEnsurePolling`, `schShow`, `schWhen`, `schTargetText`, `schDaysText`, `renderSchedules`, `schOverviewHtml`, `schViewPlan`, `schCalendarIcon`, `schRefreshWhen`, `schCardHtml`, `schToggle`, `schDelete`, `schTogglePlan`, `schLoadPlan`, `schReviewButton`, `schReviewUnknown`, `schUnresolvedHtml`, `schPlanHtml`, `schDeviceTags`, `schDeviceGroups`, `schTimezoneLabel`, `schEdit`, `schParamsRender`, `schKind`, `schDay`, `schScopeRender`, `schSave`
- `frontend/js/screen.js`: `heldHere`, `canInteract`, `pultLive`, `toggleLiveControl`, `liveControlOff`, `heldJobHere`, `syncDeviceHeldBar`, `syncInteractive`, `offerScrcpy`, `streamUrl`, `activeOffline`, `startStream`, `syncStreamBtn`, `toggleStream`, `openScrcpy`, `act`, `actSend`, `sendKey`, `doUnlock`, `syncTextControls`, `sendText`, `gestureTrailStart`, `gestureTrailMove`, `gestureTrailEnd`, `tapRipple`, `liveKeysOn`, `liveKeysPush`, `liveKeysFlush`, `liveKeysSink`, `liveKeysSyncState`, `liveKeysFocus`, `typingInField`, `syncScreenSleep`
- `frontend/js/show-once.js`: `showOnceLocked`, `showOnceSource`, `showOnceRemember`, `showOnceLocal`, `showOncePhone`, `showOnceError`, `showOnceStart`, `showOnceOpen`, `showOnceInput`, `showOnceAppearanceAvailable`, `showOnceBoundary`, `showOnceRender`, `showOnceRefreshPhones`, `showOnceRun`, `showOncePoll`, `showOnceFinish`
- `frontend/js/stepfail.js`: `stFailGet`, `stFailSet`, `stFailTriesOptions`
- `frontend/js/steptools.js`: `stClone`, `stSnap`, `stSig`, `stHistReset`, `stHistNote`, `stApply`, `recUndo`, `recRedo`, `stSyncButtons`, `stAfterExit`, `recNew`, `recBadges`, `recFlexEditor`, `recSetFail`, `stCopyOf`, `recDup`, `recSelToggle`, `recSelClear`, `recSelAll`, `recSelBar`, `stSelected`, `recSelOptional`, `recSelRetries`, `recSelPause`, `recSelDup`, `recSelDelete`, `stGestureSvg`, `stGestureShow`, `stGestureHide`, `stDiffKey`, `stLcs`, `stFieldChanges`, `stDiffSteps`, `stDiffParams`, `recDiff`, `stCurSig`, `recRunAfterPending`, `stStepLabel`, `recRunOpen`, `recRunQuick`, `recRunClose`, `stRunBuild`, `stSetSpeed`, `stRunNote`, `stRunSyncOptions`, `recValidate`, `stRenderIssues`, `recRunShow`, `stEnsureSaved`, `recStayAfterSave`, `recRunFrom`, `recRunStep`, `recRunGo`, `recRunStart`, `stRunPoll`, `stRunReset`, `stRunPaint`, `stRunRenderStatus`, `stRunChips`, `stRunResult`, `stReportLink`, `jobProgressHtml`, `jobStepsHtml`, `jobLabelWords`, `jobStepListHtml`, `recSleepEditor`, `recSleepMax`, `recWaitNew`, `recNewSet`, `recNewKindEditor`
- `frontend/js/task-package.js`: `tpPendingRead`, `tpPendingSave`, `tpPendingClear`, `tpCurrent`, `tpOpen`, `tpAutoVisible`, `tpAutoPause`, `tpAutoStop`, `tpAutoScope`, `tpViewKey`, `tpAutoRender`, `tpAutoSync`, `tpAutoRefresh`, `tpErrorText`, `tpStatus`, `tpRender`, `tpFileParams`, `tpAssetSize`, `tpAssetValid`, `tpInvalidateAssets`, `tpLoadAssets`, `tpAssetsToggle`, `tpAssetsHtml`, `tpAssetsContent`, `tpSelectAsset`, `tpRemoveAsset`, `tpUploadAssets`, `tpPreviewPayload`, `tpRowFiles`, `tpPreviewHtml`, `tpRollout`, `tpTrial`, `tpWaveSelection`, `tpWaveScope`, `tpWavePlanFor`, `tpWaveBlocked`, `tpLoadWavePlan`, `tpWavePlanHtml`, `tpSourceToggle`, `tpCsvSource`, `tpChange`, `tpMap`, `tpFile`, `tpPreview`, `tpHydratePackage`, `tpRequirements`, `tpAcceptedRequirementsHtml`, `tpRequirementsHtml`, `tpRequirementsEdit`, `tpRequirementsInvalidate`, `tpRequirementsAdd`, `tpRequirementsRemove`, `tpRequirementsStatus`, `tpRequirementsReason`, `tpRequirementsResult`, `tpRequirementsOverview`, `tpReadinessScope`, `tpReadinessFor`, `tpLaunchButton`, `tpReadinessAcknowledge`, `tpPrepareCommand`, `tpCheckReadiness`, `tpObservationAge`, `tpReadinessTime`, `tpReadinessEvidenceLabel`, `tpReadinessEvidenceIntegration`, `tpReadinessEvidenceValue`, `tpReadinessEvidenceSignals`, `tpReadinessEvidenceChanges`, `tpReadinessEvidenceStatus`, `tpReadinessEvidenceUnknowns`, `tpReadinessEvidencePriority`, `tpReadinessFacts`, `tpReadinessEvidenceTechnical`, `tpReadinessEvidenceDevice`, `tpReadinessHtml`, `tpCommand`, `tpReviewOpen`, `tpReviewClose`, `tpReviewChange`, `tpReviewHtml`, `tpReconcile`, `tpRecoveryRender`, `tpResume`, `tpSend`, `tpHistoryReason`, `tpHistoryAssessment`, `tpHistorySummary`, `tpHistoryDeviceHtml`, `tpReadinessHistoryHtml`, `tpNeedsAttention`, `tpResultFilter`, `tpExecutionSummary`, `tpMeasuredDuration`, `tpExecutionInsightsHtml`, `tpResultDetailsToggle`, `tpRenderPackage`, `tpOpenJob`, `tpInspectRow`, `tpRefresh`, `tpShow`, `tpList`
- `frontend/js/tips.js`: `tipsRender`, `tipsGo`, `tipsDone`, `recTipsOpen`
- `frontend/js/tool-agent.js`: `agentClampLimit`, `agentInit`, `agentCap`, `agentPush`, `agentAfterStep`, `agentNext`, `agentReplyEvent`, `agentHistoryForApi`, `agentExecutedCount`, `agentCanSave`, `agentRunning`, `agentProgress`, `agentBanner`, `agentSwipeDir`, `agentHost`, `agentActionText`, `agentStepWords`, `agentFrac`, `agentReticle`, `agentArrow`, `agentJson`, `agentAlive`, `agentPhones`, `agentIcon`, `agentOpen`, `agentActs`, `agentBuild`, `agentSetMode`, `agentSetupChanged`, `agentPlanCurrent`, `agentFieldKey`, `agentChip`, `agentLeave`, `agentToggleAuto`, `agentSetAuto`, `agentLimitChanged`, `agentStart`, `agentReset`, `agentSend`, `agentSleep`, `agentFetchStep`, `agentExecute`, `agentUsageRefresh`, `agentUsagePaint`, `agentFrame`, `agentOverlay`, `agentCardHtml`, `agentTimelineHtml`, `agentBannerHtml`, `agentPaint`, `agentPlanHtml`, `agentPlan`, `agentPlanSave`, `agentPlanEdit`, `agentSave`, `agentSaveRecipe`
- `frontend/js/tool-api.js`: `apiToolOpen`
- `frontend/js/tool-backup.js`: `backupDownload`, `backupPick`, `backupRestore`, `backupOpen`
- `frontend/js/tool-health.js`: `healthRows`, `healthOpen`
- `frontend/js/tool-notify.js`: `notifSummary`, `notifOpen`, `notifScan`
- `frontend/js/tools.js`: `toolsRegister`, `toolsTilesHtml`, `toolsBackButton`, `toolsOpen`, `toolsRun`
- `frontend/js/tooltip.js`: 
- `frontend/js/uikeep.js`: `uiFocusKey`, `uiDetailsKey`, `uiOpenKeys`, `keepUi`
- `frontend/js/vlm.js`: `vlmPresets`, `vlmPresetOf`, `vlmChipRefresh`, `vlmChipSet`, `vlmChipPaint`, `vlmOpen`
- `frontend/js/vpick.js`: `vpParse`, `vpMatches`, `vpShaky`, `vpFriendly`, `vpOptions`, `vpOpen`, `vpRender`, `vpMark`, `vpPointer`, `vpPick`, `vpCrop`, `vpChoiceHtml`
- `frontend/js/workspace.js`: `workEl`, `mirrorLimit`, `mirrorWidth`, `mirrorResize`, `workSplitStart`, `workSplitKey`, `mirrorApply`, `mirrorToggle`, `mirrorShow`, `mirrorRestore`
