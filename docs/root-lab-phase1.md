# Root Lab: автоматическая сверка прав и эталона

Физические телефоны, получение root и сокрытие root через провайдеры описаны
отдельно: [root-lab-automatic-root.md](root-lab-automatic-root.md).

## Запуск и проверка

Запустите ферму обычной командой `./run.sh` либо `run.bat`. В лаборатории
откройте карточку изолированного телефона → **Root Lab: автоматическая сверка
прав и эталона** → **Проверить ADB root**. UID 0 подтверждает права текущего
процесса ADB shell. Он ничего не говорит о правах приложений.

### Автоматическая перепроверка

Каждые три секунды обработчик читает реестр изолированных лабораторных
устройств независимо от расписания телеметрии. История наблюдений, если
она доступна, дополнительно используется для обнаружения смены загрузки.
Первое наблюдение запускает проверку (`initial`). При смене подключения (`reconnect`)
или изменении счётчика загрузок (`boot_change`) диспетчер ставит проверку
в общую очередь. Изменение счётчика видно после очередного замера лаборатории.
Занятый телефон проверяется после освобождения. Автопроверка читает данные,
не меняет права, не снимает карантин и не присваивает готовность к тестам.
Если аренда занята уже после admission, обработчик повторяет только read-only
проверку при следующем обходе; потерянного события reconnect не возникает.

В `POST /root/status` поле `providers` описывает доступные источники:
`adb_uid` читает UID shell, `avd_baseline` сравнивает UID, загрузку и свойства
сборки с локальным эталоном AVD. Доступность провайдера не равна результату
проверки. `baseline_diff` перечисляет отличающиеся поля, `trigger` показывает
причину проверки. В SQLite остаётся событие `evidence` с временем и источником.
После смены подключения предыдущий положительный результат теряет силу.
Поля `app_root` и `masking` имеют `available: false`; переменные
`ROOT_LAB_ENABLE_AUTO_ROOT` и `ROOT_LAB_ENABLE_MASKING` не включают эти возможности.

Для контрольных точек нужен отдельный свободный AVD без личных данных и
привязанных аккаунтов. Дождитесь свежих данных о температуре и памяти.
Остановите запись экрана, scrcpy и задания. В блоке предпросмотра выберите
действие, проверьте имя AVD и ID точки, отметьте согласие и подтвердите
действие за 120 секунд. При потере ответа обновите статус.

**Сначала проверьте восстановление на отдельном тестовом AVD.** Только после
этого для экспериментов с отладочной сборкой AOSP можно запустить сервер с
`ROOT_LAB_ENABLE_ADB_ROOT=true ./run.sh`. Флаг по умолчанию выключен.
Выключение флага не меняет режим уже запущенного adbd. При несовпадении UID
после восстановления с выключенным флагом операция заканчивается ошибкой
и карантином. Не меняйте флаг между экспериментом и проверкой возврата.

## Что хранится

`FARM_DATA_DIR/root-lab/` (обычно `data/root-lab/`):

- `audit.sqlite3` — журнал SQLite, включая аргументы команд, время, код
  возврата, признак неопределённости и ограниченные stdout/stderr;
- `lab-id` — идентификатор локальной лаборатории, `dispatcher.lock` —
  блокировка одного процесса;
- `fences/` — блокировки незавершённых записей и карантина.

Миграция [schema.sql](../backend/farm/root_lab/schema.sql) запускается при
инициализации пустой базы. [Миграция 002](../backend/farm/root_lab/migration_002.sql)
обновляет v1 до v2, добавляет индекс событий и признаки `stdout_truncated`,
`stderr_truncated` (у прежних квитанций `NULL`). Лимит каждого потока в базе —
16 КиБ. В `root_commands` до запуска фиксируется `intent`, затем — `argv_json`,
таймаут в мс, начало/конец в Unix-секундах, известный код выхода, результат
и `ambiguity_flag`. Повтор чтения получает новую квитанцию. При перезапуске
незавершённая команда становится `interrupted`, запись считается неоднозначной.
Таблицы `root_jobs`, `root_devices`, `root_events`,
`root_commands`. Записи `snapshot_verified` содержат метаданные подтверждённых
точек. Журнал локальный, может содержать идентификатор телефона и сборку ОС.
Пример чтения из корня проекта с обычным каталогом данных:

```sh
sqlite3 -readonly data/root-lab/audit.sqlite3 \
  'SELECT serial,action,state,error_code,datetime(updated_at,"unixepoch") FROM root_jobs ORDER BY updated_at DESC LIMIT 20;'
```

Файлы контрольных точек хранит сам Android Emulator. База фермы их не
содержит. Снимки не являются полным резервным копированием. Обновление
образа или Emulator может сделать снимок несовместимым. Старые точки
`/lab-snapshots` имеют другой формат и не считаются эталонами Phase‑1.
База привязана к локальному экземпляру фермы; многопользовательской модели
владения аккаунтами нет. Автоматического удаления снимков и журнала нет.
Обычное сохранение ограничено 14 подтверждёнными точками одной конфигурации,
возврат перед обычной загрузкой — 15. Для аварийного отката из карантина
лимит числа записей не применяется; на диске должно быть свободное место.

## REST

`GET /api/devices` — реестр. Базовый путь ниже:
`/api/devices/{serial}/root`. При настроенной авторизации передавайте
`X-Farm-Token`. В браузере используется существующая сессия фермы.

| Метод | Путь | Результат |
|---|---|---|
| POST | `/status` | `{}` для последнего состояния или ровно один ключ `job_id` / `request_id` (UUID); не запускает ADB |
| POST | `/preview` | Общая диагностика, только `dry_run:true, confirm:false`. Не выдаёт разрешения на запись |
| POST | `/verify` | Свежие свойства сборки, идентификатор загрузки и `id -u` |
| POST | `/snapshot` | Точка `baseline` после проверки каталога и идентичности |
| POST | `/restore` | Новая точка `return`, затем загрузка выбранной; проверенный возврат может снять карантин |
| POST | `/rollback` | Проверенный возврат к принадлежащей лаборатории точке |
| POST | `/auto-root` | Экспериментальный режим ADB для отладочного AVD |
| POST | `/mask`, `/unmask` | 409 `provider_absent_root_hiding`, без обращения к телефону |
| GET | `/logs?after=0` | До 100 событий и квитанции команд. Следующая страница — `after=event_cursor` |

Пример проверки для локального сервера:

```sh
base=http://localhost:8777/api/devices/emulator-5554/root
curl -sS -H 'Content-Type: application/json' -H "X-Farm-Token: ${FARM_TOKEN:-}" \
  -d "{\"request_id\":\"$(uuidgen)\",\"profile\":\"avd_adb\",\"dry_run\":false,\"confirm\":false}" \
  "$base/verify"
```

Для изменения состояния отправьте сначала `dry_run:true, confirm:false`,
с тем же путём и целью; для восстановления укажите `snapshot_id`. Дождитесь
`terminal:true, state:preview`. Запись требует **новый** `request_id`,
`dry_run:false, confirm:true`, полученные `preview_id` и `identity_digest`
и неизменный `snapshot_id`, если применимо. При потере HTTP-ответа используйте
`POST /status {"request_id":"UUID"}`. Панель хранит ключ в текущей вкладке,
не повторяет запись, опрашивает открытый видимый блок с интервалом 2 с до
завершения или 3 минут. Далее нажмите «Обновить». Тот же `request_id` на
том же serial с тем же действием и телом возвращает исходную задачу; изменение
тела даёт `409 request_id_conflict`. Новый запрос с уже
использованным предпросмотром будет отклонён.

`recovery_id` принимается как альтернативное имя `snapshot_id`; передавайте
ровно одно из этих полей. После нормализации оба имени обозначают один и тот
же UUID и дают одинаковый digest запроса.

`202` — задание принято, проверяйте `/status` по UUID; `200` — результат.
`409` — конфликт или несовместимость, `422` — неверный формат, `503` —
недоступность журнала или диспетчера. Ошибки после `202` смотрите в
`state`, `reason_code`, `quarantine`. Опрос статуса не повторяет команд.
Два исполнителя, до 32 ожидающих, одна активная операция на serial.
Неизвестный ключ задания — `404 job_not_found`. Лишние поля запрещены.

### Контракт результата

`request_id` — UUID клиента, профиль `avd_adb` по умолчанию. В `POST /verify`
по умолчанию `dry_run:true`; даже при `false` выполняются только чтения.
`job_id` может быть `null` при отказе до постановки в очередь. Ответ содержит
`serial`, `identity_digest`, `state`, `terminal`, `method_used`, `reason_code`,
`reason_codes`, `warnings`, `snapshot_ids`, `event_cursor`, `feature_flags`,
`telemetry_paused`, `quarantine`, `device_state`, `readiness`, `capability`,
`adb_root_status`, `app_root_status`, `mask_status` и `baseline_status`.
`root_status` и `providers` остаются для совместимости. У каждого элемента
`capability` есть `available`, `scope`, `reason_code`, `status` (`available`,
`unavailable`, `not_applicable`, `provider_absent`). Возможность не доказывает успех.

- `adb_root_status=verified_adb_scope` требует свежего `id -u` со значением 0.
  `app_root_status=not_checked_provider_absent`, `mask_status=provider_absent`.
- `identity_digest` включает serial, имя AVD, fingerprint, build ID, тип сборки,
  ro.debuggable и boot ID. `identity_summary` содержит хеши fingerprint и boot ID.
  UID сравнивается отдельно. Смена загрузки влияет на эталон, но сама по себе
  не означает замену телефона. `trusted_identity` фиксирует успешный замер;
  `reconnect_recheck` содержит старую и новую сводки, UID и причину.
- Эталон AVD: `missing`, `matching`, `mismatch`, при недостатке свидетельств
  `unknown_due_to_missing_evidence`, при подмене `unknown_due_to_identity_mismatch`.
  Для физического телефона нет эталона-снимка Root Lab.
- `device_state`: `normal`, `recovering`, `quarantined`, `error`. Готовность
  `ready_for_adb_scope_tests` возможна только при явной проверке без dry-run
  или подтверждённой операции ADB с UID 0, полной идентичностью, исправной
  телеметрией и без расхождения или карантина. Другие результаты: `not_ready`,
  `blocked_quarantine`, `blocked_identity_mismatch`, `blocked_missing_evidence`.
  Исторический результат не разрешает запуск тестов.

### Недоступные действия

| Запрос или профиль | Причина отказа (409) |
|---|---|
| `/auto-root` на телефоне | `physical_device_root_not_supported`; в `reason_codes` также `provider_absent_root_acquisition` |
| `/auto-root` на AVD с выключенным флагом | `device_root_provider_disabled` |
| `/mask`, `/unmask` | `provider_absent_root_hiding` |
| `profile=app_root` | `app_root_provider_absent` |
| `profile=exploit`, `fastboot`, `bootloader` | `exploit_provider_absent`, `fastboot_provider_absent`, `bootloader_provider_absent` соответственно |
| Снимки и восстановление телефона | `adb_root_unavailable_on_profile` |

## Совместимость и ошибки

| Условие | Код / поведение |
|---|---|
| Локальный Android Emulator, чётный порт 5554–5682, `userdebug`/`eng`, `ro.debuggable=1` | Эксперимент с ADB при включённом флаге. Критерий успеха — свежий UID 0 |
| Физический телефон, флаг выключен или профиль несовместим | Только чтение прав либо `adb_root_unavailable_on_profile` |
| Сборка `user`, отладка выключена | `build_type_not_debuggable`, `not_debuggable` |
| Нет соединения или разрешения | `offline_device`, `disconnected_device`, `unauthorized_device` |
| Новый AVD, сборка или загрузка | `avd_metadata_mismatch`, `fingerprint_mismatch`, `identity_mismatch` |
| Эталона нет | `baseline_status: missing` |
| Не найдена или несовместима точка | `snapshot_unavailable`, `snapshot_ownership_mismatch`, `snapshot_incompatible_metadata` |
| Нет свежей телеметрии, нагрев, мало памяти | `telemetry_unavailable`, `temperature_anomaly`, `memory_anomaly` |
| Конфликт | `device_busy`, `queue_full`, `request_id_conflict`, `preview_stale` |
| Неизвестен результат записи | `ambiguous_command_result` и карантин; автоматического повтора нет |
| Нет журнала или запрещено изменение | `audit_storage_unavailable`, `quarantine_active` |
| Область и эталон | `adb_scope_only`, `baseline_missing`, `baseline_mismatch` |
| Нужен замер / неполные данные | `reconnect_recheck_required`, `identity_incomplete`, `invalid_uid`, `adb_read_failed` |
| Ограничения лаборатории | `profile_not_lab_configurable`, `lab_isolation_required`, `lab_safety_check_failed`, `command_denied` |
| Неверный запрос | `invalid_action`, `invalid_preview`, `invalid_profile`, `confirmation_required` |
| Восстановление и связь | `snapshot_capacity`, `restore_verification_failed`, `reconnect_failed_after_root` |
| Сбой выполнения | `deadline_exceeded`, `interrupted`, `dispatcher_unavailable`, `internal_error` |

Таймауты задаются переменными `ROOT_LAB_<ИМЯ>_TIMEOUT_S`. Стандартные значения
в секундах: `READ=6`, `WRITE=15`, `WAIT=30`, `SAVE=60`, `LOAD=90`,
`VERIFY=20`, `ROLLBACK=120`, `JOB=180`. Время на подключение и проверку
резервируется до отправки загрузки. Уменьшение сроков может остановить
операцию до загрузки точки. Фактический результат всегда проверяйте по журналу.

## Возврат после ошибки

1. Откройте статус и журнал. Сверьте имя AVD и последнюю подтверждённую
   операцию. Не повторяйте запись с неопределённым исходом.
2. Дождитесь связи с тем же AVD. Проверка UID разрешена и не снимает карантин.
3. Выберите связанную с инцидентом защитную точку или эталон, выполните
   предпросмотр отката и подтвердите. Будет создана точка возврата.
4. Результат — `restored_adb_rooted` или `restored_adb_unrooted` после
   проверки идентичности и исходного UID. Изоляция лаборатории сохраняется.
5. Без подходящей точки автоматического снятия карантина нет. Не удаляйте
   вручную блокировки или базу: это нарушает связь с журналом инцидента.

В карантине `restore` и `rollback` допускают только точки `baseline`/`recovery`,
связанные с инцидентом и принадлежащие этой лаборатории. Обе операции сохраняют
точку возврата перед загрузкой; снятие блокировки требует совпадения identity,
ожидаемого UID и успешно записанного события `fence_released`. Проверка без
восстановления карантин не снимает. Потеря ранее подтверждённых данных identity
или ошибка свежей проверки UID также устанавливает карантин.

## Что не гарантируется

Повышение прав физических телефонов, app root, Magisk, сокрытие root,
Play Integrity, SafetyNet, аттестация, прошивка и полный бэкап телефона вне
границ релиза. Локальные снимки зависят от образа и версии Emulator. Без
собственной совместимой точки, в том числе на физическом телефоне, штатного
снятия карантина через этот API нет.

## Контракты будущих провайдеров

В [providers.py](../backend/farm/root_lab/providers.py) `PermissionCheckProvider`
получает транспорт с закреплённой арендой serial. `CapabilityProviderRegistry`
вычисляет доступность из профиля, измерений и ограничений. `PhysicalDeviceRootProvider`
описывает `capability(summary)`, `MagiskRootHidingProvider` дополнительно требует
независимое `evidence(summary) -> RootHidingProbeResult`. По умолчанию это
`provider_absent`. Интерфейсы не регистрируют исполнителя и не разрешают команд.

Будущий исполнитель должен отдельно реализовать admission, подтверждение,
audited dispatch и свежую проверку результата. `RootHidingProbeResult` описывает
результат независимой проверки маскировки, а не факт успешного выполнения
команды установки. Его исходные значения — `status=provider_absent` и
`reason_code=provider_absent_root_hiding`. Один лишь новый флаг конфигурации
не должен включать исполнителя или менять результат probe на подтверждённый.

## Тесты

Из `backend/`, с установленными зависимостями проекта:

```sh
../.venv/bin/python -m pytest -q tests/test_root_lab*.py -rs \
  tests/test_lab_snapshots.py tests/test_lab_isolation.py tests/test_lab_watch.py \
  tests/test_lab_watch_js.py tests/test_lab_baseline_js.py tests/test_strings.py
node --check ../frontend/js/root-lab.js
node --check ../frontend/js/shift-workspace.js
../.venv/bin/python -m pytest -q --tb=line
```

Транспорт ADB в этих тестах имитируется. UI проверяется в отдельном временном
профиле headless Chrome/Chromium с имитацией REST. Проверка ниже **реальная**:
запустите локальную ферму по HTTP, подключите пустой AVD и включите его
лабораторную изоляцию. Укажите его имя и serial явно. Тест создаёт уникальную
метку A, сохраняет эталон, меняет её на B, загружает A и возвращает B.
Он создаёт три локальные точки, меняет текущий эталон и не запускает `adb root`.

```sh
ROOT_LAB_TEST_SERIAL=emulator-5554 ROOT_LAB_TEST_AVD=Farm_Test \
ROOT_LAB_TEST_CONFIRM=DISPOSABLE_AVD \
../.venv/bin/python -m pytest -q -rs -s tests/test_root_lab_avd_integration.py
```

## Допущения и совместимость контракта

- Работа выполняется существующими Python/FastAPI, SQLite и обычным JavaScript.
  `/api/devices` остаётся источником подключений, изоляции и аренды.
- Автоматическая проверка ограничена включёнными изолированными устройствами.
  Ручная проверка физического телефона — только чтение; эталон-снимок и
  восстановление реализованы для AVD.
- Необязательный поиск `su` не включён. `su` не выполняется; app root и маскировка
  не выводятся из UID shell.
- Общий `/preview` показывает возможности. Для разрешения записи сохранён
  существующий целевой предпросмотр: тот же endpoint действия с `dry_run:true`.
  Он закрепляет действие, снимок, подключение и identity на 120 секунд.
- SQL v2 остаётся совместимой: новых таблиц/колонок для этой доработки не нужно.
  Канонические поля статуса сохраняются в `result_json` и `root_devices`;
  `root_status` оставлен как прежний совместимый alias.
- Если executor отказывает после admission, задание становится терминальным
  с `dispatcher_unavailable`, HTTP 503; активного задания-сироты нет.
- Таймаут сохраняет доступные частичные stdout/stderr с теми же лимитами и
  признаками обрезки; запись остаётся неоднозначной и не повторяется.

## Карта реализации

| Файл | Назначение |
|---|---|
| `backend/farm/root_lab/models.py` | Строгие тела запросов, исходные статусы |
| `backend/farm/root_lab/providers.py` | Read-only провайдеры, capability registry, автоматическая сверка |
| `backend/farm/root_lab/identity.py` | Составная идентичность, отдельный UID, сравнение |
| `backend/farm/root_lab/store.py`, `schema.sql`, `migration_002.sql` | Журнал, идемпотентность, очередь, восстановление после рестарта |
| `backend/farm/root_lab/transport.py` | Allowlist, intent-before-dispatch, квитанции команд |
| `backend/farm/root_lab/safety.py`, `snapshots.py` | Durable quarantine, владение и проверка снимков |
| `backend/farm/root_lab/service.py` | Жизненный цикл задания и readiness gate |
| `backend/farm/api/root_lab.py` | REST router, 200/202/409/422/503 |
| `backend/farm/api/__init__.py`, `backend/farm/server.py` | Подключение router и фонового наблюдения |
| `frontend/js/root-lab.js`, `frontend/strings/ru.json` | Панель, причины недоступности, ограниченный опрос |
| `frontend/css/root-lab.css`, `frontend/js/shift-workspace.js` | Существующая стилизация и интеграция панели |
| `backend/tests/test_root_lab*.py` | Store, transport, identity, providers, lifecycle, API, UI, opt-in AVD |

## Приёмка Phase‑1

1. Dry-run не отправляет изменяющих команд и не присваивает готовность.
2. Verify не выполняет `adb root`.
3. Переподключение запускает свежую read-only сверку UID и identity.
4. Сравнение эталона сохраняет события в SQLite.
5. Неподдерживаемый auto-root возвращает явную причину без ADB write.
6. Неподдерживаемый mask/unmask возвращает явную причину без ADB write.
7. Без провайдера нет успешного app-root, Magisk или маскировки.
8. Журнал содержит argv, timeout, timestamps, bounded stdout/stderr, exit code
   (если известен), признаки обрезки и ambiguity.
9. Карантин переживает рестарт и блокирует обычные изменения.
10. Restore/rollback снимает карантин только после проверки owned snapshot,
    identity, ожидаемого UID и durable audit event.
11. UI не заявляет работающий auto-root/mask, если API сообщает недоступность.
12. Регрессии мониторинга, изоляции и прежних снимков проверяются общей pytest-suite.
