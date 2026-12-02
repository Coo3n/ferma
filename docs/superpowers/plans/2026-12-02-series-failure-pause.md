# Series failure pause implementation plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Implementation is already assigned by the coordinator; no commits from individual workers.

**Goal:** Для новых явно подключённых пакетов останавливать ещё не начатый остаток после трёх одинаковых подтверждённых сбоев, сохранять его после рестарта и продолжать только явной командой.

**Architecture:** Состояние ограничителя и attempts находятся в одной SQLite БД. Отдельный `package_series_store.py` владеет атомарными переходами, а service/runner — проверками допуска, публикацией и проекцией в память. Восстановление при старте читает только данные; импорт frozen-сценария разрешён после durable барьера конкретного задания.

**Tech Stack:** Python, существующие SQLite/pytest/FastAPI и JavaScript; новых зависимостей нет.

**Spec:** `docs/research/2026-12-02-series-failure-pause.md`.

## Global Constraints

- Только opt-in новых task packages: manifest `failure_pause={version:1,same_failure_limit:3}`; существующие записи не повышаются до безопасных.
- Scope: `(package_id,batch,serial,bundle_revision)`. Подтверждённая ошибка не доказывает причину или отказ сервиса.
- Никогда не повторять failed/unknown автоматически; Continue сохраняет исходные job IDs, attempt, batch и порядок.
- `parked` занимает admission, сохраняется при prune и отменяется без worker. Другие batch того же телефона продолжаются.
- Никаких ADB/импорта Python в GET, startup hydration или transaction Continue. Не менять аккаунты, прокси или телефоны автоматически.
- Не хранить сырой текст ошибки, параметры или секреты в guard; existing manifest privacy сохраняется.
- Полная фича включает API/UI/continue/cancel/restart/admission; отдельно готовый store не объявляется пользовательским завершением.

## Review Focus

- Потеря terminal commit должна блокировать следующий старт именно этого scope; соседний batch остаётся доступен (Task 3).
- Cancel never-started может прийти не по порядку и не должен сбрасывать streak реально исполнявшихся заданий (Task 2).
- Полная startup inventory включает пакеты за пределами `ids()` LIMIT 100 и учитывается до HTTP admission (Task 3).
- Frozen Python может иметь побочный эффект при импорте: restore только после `begin_attempt` для конкретного job (Task 3).
- Старый duplicate terminal callback после нового завершения не меняет счётчик; доказательство — CAS terminal, не last ID (Task 2).

## Контракты и ownership

`TaskPackageStore.series` — экземпляр `PackageSeriesStore`, использующий `store.connect`; отдельной БД нет. `TaskPackageStore.claim` вызывает его внутреннюю регистрацию на том же соединении. Constructor создаёт таблицу guards и восстанавливает состояния в той же startup-транзакции.

Каждый новый opt-in attempt сохраняет `series_protocol=1`, `serial`, `bundle_revision`, `queue_ordinal` (порядок принятия внутри batch) помимо существующих полей. Guard содержит scope, `state: armed|paused`, `reason`, `generation`, `signature`, `count`, `step_index`, `error_kind`, `last_job_id`. Для new claim scope выводится из принятого manifest, не из клиентского свободного текста.

Источник версии в реальном manifest — `execution_bundle_revision`; `bundle_revision` существует в scope/attempt. Это проверено отдельным тестом с настоящим результатом `TaskPackages.accept`. Начало для прерывания streak — durable `preparing`: неподтверждённый результат уже начатой подготовки сбрасывает последовательность; отмена queued/parked не является началом и её не сбрасывает.

Публичные сигнатуры store (dict — сериализуемые структуры с указанными полями):

```python
series.begin_attempt(job_id: str) -> dict
# {decision: 'start'|'parked'|'closed', attempt: dict, guard: dict|None}
# queued -> preparing/running и проверка gate в одной transaction; legacy также сохраняет барьер.

series.finish_attempt(job_id: str, transform: Callable[[dict], None],
                      failure: dict|None = None) -> dict
# {changed: bool, parked_job_ids: list[str], guard: dict|None}
# terminal CAS + transform + count + queued->parked атомарно.
# failure = {signature: str, step_index: int, error_kind: str} из classifier.

series.continue_scope(scope: dict, revision: str, expected_generation: int,
                      command_id: str, fingerprint: str, response: dict) -> dict
# {replayed: bool, response: dict, job_ids: list[str], guard: dict}
# Проверить receipt СНАЧАЛА; только paused/current generation/never-started.
# Атомарно armed, reset count, parked->queued, command receipt; никакого import.
# На replay job_ids=[]: квитанция не является повторной публикацией.

series.park_scope(scope: dict, reason: str) -> dict
# {parked_job_ids: list[str], guard: dict}; безопасный сбой публикации/блокировка.

series.guards(package_id: str) -> list[dict]
series.receipt(package_id: str, command_id: str) -> dict|None
# Только Continue: отдельный series_commands marker в той же transaction.
# generation в response равен принятому expected_generation.
series.inventory() -> list[dict]
# Все parked, без LIMIT100: {package_id, manifest_revision, attempt}.
```

Внутренние `initialize(db)`, `register(db,manifest,attempts)`, `recover(db)`, `cancel_pending(db,package_id)` работают в caller transaction. Существующий `claim(cancel=True)` атомарно отменяет persisted queued/parked даже без live Job. Обычные legacy terminal/update вызовы остаются совместимыми.

`confirmed_failure(job, artifacts_root) -> {signature,step_index,error_kind}|None` — отдельный helper владельца classifier. Он требует exact report/job/serial/time/revision/bundle и один failed root; вмешательство или неполные данные дают None. Вызывать до `_release_if_terminal`, который снимает `_scenario`.

## Task 1: Подтверждённая сигнатура (classifier owner)

**Files:** create `backend/farm/package_failure_signature.py`; focused classifier tests; минимальное расширение `failure_clusters._evidence` для binding в одном чтении.

- [x] RED: чужие job/serial/time/bundle, два failed roots, вмешательство → None; один точный сохранённый сбой → три allowlisted поля.
- [x] Реализовать `confirmed_failure` без side effects и хранения текста исключения.
- [x] Проверить focused tests, не запускать устройство/модель. Владелец classifier сообщил 62 PASS; строгая привязка serial/time дополнительно проверена.

## Task 2: Durable transitions (store owner)

**Files:** create `backend/farm/package_series_store.py`, `backend/tests/test_package_series_store.py`; modify `backend/farm/task_package_store.py`.

- [x] RED `test_three_failures_park_remaining_exact_ids`: 200 attempts, три begin/finish с одинаковой signature → 3 failed + 197 parked; другой batch/serial не изменён.
- [x] RED terminal dedup после более поздней попытки; None/успех/другая ошибка reset; отмена never-started не reset; transaction rollback при исключении transform.
- [x] Реализовать схему и API выше; register opt-in только с валидной policy, serial из manifest и bundle; terminal CAS обязателен.
- [x] RED restart: new queued→parked, preparing/staging/executing→unknown; старый queued→unknown; parked IDs/order сохранены. Повторный restart не меняет уже paused generation.
- [x] RED Continue: duplicate receipt не повторяет IDs; stale generation/cancel reject; success те же IDs по ordinal; повторная серия снова паузит. Concurrent Continue имеет ровно одну публикацию.
- [x] RED cancel persisted parked без live runner, inventory >100 packages, legacy store suite.
- [x] Run focused store/restart/packages: 61 PASS; затем добавлены реальные manifest и same-package scope isolation — store suite 20 PASS. Это результат store layer, не полной фичи.

## Task 3: Runner/service/startup (root owner)

**Files:** `task_packages.py`, `devices/runner.py`, `server.py`, `queue_forecast.py`, package API/models; integration tests.

- [x] RED worker N3of200, другой batch на том же serial, terminal DB failure latch, prune/admission/cancel_all/clear_finished. API flow: 200 CSV включает пробу, поэтому 1 passed + 3 failed + 196 parked; 3/200→197 — отдельный тест слоя store.
- [x] При принятии opt-in persist policy. `before_job` вызывает begin; parked проходит отдельной веткой вне terminal finally. После start разрешить lazy snapshot restore/import и обычные актуальные проверки/staging. New opt-in wave после рестарта также не импортирует до claim/begin; legacy unchanged.
- [x] `job_done` capture classifier до release, затем finish; live projection parked IDs под runner lock. При сбое чтения/commit latch scope failclosed, не убивать общий serial worker.
- [x] Continue под runner lock: capability/integrity read-only + текущие bindings/files/readiness; подготовить lightweight Jobs, same-ID handoff с atomic continue callback. Parked уже занимает capacity; не считать дважды. При ошибке публикации удалить queue visibility и park durable остаток.
- [x] Startup eagerly создаёт service и лёгкие parked Jobs/reservations из полной inventory, до admission; без bundle restore. Previously accepted backlog допускается выше новых caps, но новые запросы учитывают его. Общий startup gate проверяет координатор.
- [x] Cancel persisted parked выполняется независимо от наличия Job; package release только когда остатка нет. Missing bundle сохраняет видимый parked остаток. Отдельная отмена parked сохраняется до изменения RAM; DB failure не снимает reservation.
- [x] Crash tests до/после terminal/Continue/begin/import: unknown никогда не ставится в очередь; crash после Continue commit до publish → parked для новой явной команды. Реальный accepted Python marker проверен координатором после durable preparing.

## Task 4: Полная пользовательская доставка и проверка

### Согласованный frontend/service контракт

- Новый пакет: accept принимает opt-in `failure_pause={version:1,same_failure_limit:3}`; отсутствие поля оставляет legacy-поведение. UI checkbox по умолчанию выключен, значение сохраняется только в существующем черновике до обновления страницы.
- Detail: `failure_pause:null|policy`, `series:[{scope:{package_id,batch,serial,bundle_revision},generation,state:'armed'|'paused',reason,confirmed_failure_count,parked_count,last_job_id,device_name,can_continue,blocked_reason}]`. `parked_count` — текущий остаток от service; `repeat_failure` означает подтверждённые три ошибки; `restart`, `storage_error`, `delivery_failed` не изображаются повторением ошибки. `pkg.cancelled` закрывает Continue независимо от устаревшей проекции guard.
- POST `/api/task-packages/{pid}/series-continue`: `{manifest_revision,scope:{package_id,batch,serial,bundle_revision},expected_generation,command_id}`. Ответ `{package_id,manifest_revision,scope,generation,job_ids}`: generation относится к принятой паузе (`expected_generation`). Service сохраняет receipt до публикации.
- GET `/api/task-packages/{pid}/series-commands/{cid}`: `{status:'accepted',response:POST_response}` либо `{status:'not_found'}`. Ни GET, ни открытие/reload UI не повторяют POST. `not_found` не доказывает непринятие. После exact receipt UI отдельно получает текущий package: новая пауза после рестарта остаётся видимой.
- Только definitive отказ с `command_consumed:false` снимает pending после POST; обычные HTTP ошибки сохраняют неопределённость. Старые `tpSend` actions не меняют протокол.
- Одна primary-кнопка относится к выбранному scope; несколько серий выбираются одним select. Вторичная отмена подписана «Остановить весь пакет» и использует существующее подтверждение отмены всего пакета, не выдаётся за scope cancel.
- UI владение: task-package.js/task-package-draft.js/task-package.css; focused Node/browser mocks. Backend/runner/store delivery и реальное аппаратное исполнение этим frontend-проходом не подтверждаются.

**Files:** существующие package API/UI, jobs/forecast projection, focused JS/browser tests, spec/docs.

- [x] Opt-in при создании; в паузе один основной Continue с generation+command_id, точный остаток и ссылка на ошибку; cancel secondary.
- [x] Lost response → GET receipt, не новый POST; stale generation/unknown/import failure видимы, GET ничего не запускает.
- [x] Проверить 390/1160, отображение parked отдельно от held/queued, явное продолжение и отмену без потери остатка.
- [x] Integrated focused suite: 376 PASS, отдельно runs deep UX 1 PASS. Независимый review выявил два случая зависания отмены; оба исправлены, последующий targeted gate 39 PASS. Actual API/worker: 1 успешная проба + 3 сбоя + 196 сохранённых; 197 — только отдельный store test. Реальное hardware не проверялось.

Текущий локальный gate service: `tests/test_package_series_service.py` + `tests/test_package_series_execution.py` + прежние `test_task_packages.py`/`test_task_package_restart.py` — **58 PASS**. Включает настоящие ASGI endpoints без HTTP-сервера: known rejection `command_consumed:false`, storage failure без такого обещания, marker-only GET receipt. Store отдельно **20 PASS**. Полный интеграционный gate и браузерные результаты фиксирует координатор; до него Task 4 не объявляется завершённой.

## Ограничения crash/restart

Нельзя обещать exactly-once внешнего Android-действия. Если процесс остановился после durable preparing, попытка unknown даже если действие фактически не произошло. После успешного Continue и crash до begin остаток снова parked; старая квитанция подтверждает принятие команды, а текущая проекция показывает паузу после рестарта. Ошибка БД закрывает live gate; после рестарта сохранённые new queued требуют Continue. Legacy и ordinary очереди не становятся lossless от этой фичи.
