# Android Farm — продуктовый путь, 01.12.2026

Источник: текущий рабочий каталог `/Users/hlamov.ilya/android-farm_final`, HEAD `c638281`, плюс незакоммиченная интеграция diagnostic followups. Только чтение исходников и документов; браузер/MCP, телефоны, модель, тесты и внешние операции не запускались. Репозиторий не изменён. Skills: ux (принципы покрытия, связей, сохранения и обратной связи), identify-assumptions-existing. Запрошенный компактный artifact заменяет стандартный JSON/HTML workflow skill; устаревшие `.ux` не перезаписывались.

## Результат

Главный резерв продукта — сохранить контекст операционной задачи между уже сильными механизмами. Не нужен ещё один отдельный AI-мастер. Сначала устранить потерю черновика и повторный ввод, показать текущее состояние пакета в списке. Следующий крупный slice: **редактируемая таблица заданий из выбранных телефонов, с восстановлением черновика**, поверх существующего package preview/accept.

Уже реализовано, заново не предлагать: «Покажи один раз» с проверкой на другом телефоне и условием результата; AI-композиция проверенных блоков; библиотека/память проверенных исправлений; группировка сбоев; ручные волны 1→5→остаток и подбор разных измеренных окружений; CSV+файлы+привязки; account_check; frozen bundle; prelaunch readiness; unknown-result reconciliation; квитанции собственной платформы в job detail; матрица совместимости; прогноз очереди; сравнение сохранённых AI-версий. Новые diagnostic followups уже интегрируются главным агентом — не пробел.

## Пять наиболее сильных пробелов

### 1. BUG/UX · непринятый пакет теряет подготовку при закрытии

**Подтверждённый код:** `frontend/js/task-package.js:25–36` при каждом `tpOpen()` создаёт пустые csv/mapping/assets/requirements; `:7–17` сохраняет только уже подготовленную команду accept/start/retry/cancel/reconcile. `frontend/js/device-modal.js:8–17` закрывает окно без сохранения/предупреждения о package draft. Нет переносимого идентификатора черновика.

**Путь:** Сценарий → разные данные → импорт CSV → сопоставить колонки → выбрать материалы/условия → закрыть окно, чтобы исправить привязку аккаунта → вернуться в новый пакет. Подготовка снова пустая. Это вывод по коду, а не новый браузерный воспроизводящий прогон.

**Лишняя работа:** повторный выбор CSV, mapping, материалов и условий, повторная проверка. Нельзя считать точное время без измерения; число повторных действий зависит от таблицы.

**Улучшение:** один явно восстанавливаемый черновик с именем сценария и датой; для первого безопасного slice — сохранение в памяти при закрытии и явное «Продолжить подготовку». Долговременное хранение должно учитывать пользовательский CSV: не бесконтрольно складывать секреты в localStorage. Принятые команды и immutable manifest не смешивать с редактируемым черновиком. Восстановление не запускает ничего.

**Проверка пользы:** подготовить 20 строк, выйти в аккаунты, вернуться; 0 повторно введённых ячеек/повторно выбранных материалов, прежний состав и mapping. После reload — либо восстановленный черновик по выбранной политике, либо ясное предупреждение до потери, не молчаливый сброс. Измерить task time и число повторных действий.

### 2. UX · выбранные телефоны и параметры исчезают на переходе «разные данные»

**Подтверждённый код:** `frontend/js/rundialog.js:284–290` прямо сообщает, что параметры и телефоны не перенесутся; `:330–340` передаёт `tpOpen()` только ключ сценария. `frontend/js/task-package.js:174–183` требует CSV, serial, опциональный account ID и mapping; подсказка содержит только первые 20 устройств. Это осознанное текущим UI ограничение, не нарушение текущего backend-контракта.

**Путь:** ферма → выбрать N телефонов → Запустить → заполнить общие параметры → Разные данные для каждого телефона → подтвердить переход → заново собрать внешнюю таблицу с serial → импорт → mapping → проба.

**Лишняя работа:** потеря уже сделанного выбора, переключение в таблицу вне продукта, перенос N serial и общих параметров, дополнительное подтверждение потери. «Каждому своё» в bulk.js уже умеет массовый текст/ссылки; оно не является таблицей сценария с frozen package, файлами и волнами.

**Улучшение:** сразу построить draft-таблицу из точного выбранного состава. Общие параметры заполнить во всех строках, редактируемые поля задавать по схеме сценария, телефон показывать по имени с раскрываемым serial, файлы выбирать из существующего каталога. CSV оставить импортом/экспортом для опытных пользователей. Не автодобавлять появившиеся телефоны; явный пустой состав не заменять всеми онлайн.

**Проверка пользы:** одинаковая задача на 20 устройствах со своими параметрами: число копирований serial = 0; выбор N телефонов не повторяется; до preview не нужен внешний редактор. Сравнить время и ошибки строк с текущим CSV-путём; успешный preview ≠ отправка.

### 3. UX · список пакетов не сообщает, где требуется действие сейчас

**Подтверждённый код:** `frontend/js/task-package.js:1042–1051` карточка показывает только имя сценария, число заданий и **статус пробы**. `backend/farm/task_packages.py:492–508` уже возвращает created_at, cancelled, can_start, next_wave_count, wave_block_reason, execution_summary. `backend/farm/package_insights.py:72–85` вычисляет clean/attention/pending/active/unknown. Два пакета одного сценария одинакового размера с успешной пробой выглядят одинаково, хотя один завершён, а у другого ошибка или ждёт волна.

**Путь:** Запуски → Пакеты заданий → по очереди открывать похожие карточки → сверять детали → искать пакет для продолжения.

**Лишняя работа:** по одному открытию на кандидат до нахождения нужного; пользователь должен помнить состояние по контексту. Прямой возврат «Результаты строк» из группы jobs уже есть (`frontend/js/jobs.js:344–346`), его не требуется изобретать.

**Улучшение:** в существующих карточках дата/время + короткий ID, смысловое состояние всего пакета, «В работе N / Требуют внимания N / Осталось N», следующее действие «Готова следующая волна». Отдельно различать «Сценарии завершены» и «Внешний результат подтверждён». Фильтр «Нужно действие» полезнее ещё одной панели управления.

**Проверка пользы:** 6 пакетов одного сценария: completed, running, pending-wave, failed, unknown, cancelled. Оператор находит требующий продолжения и проблемный без открытия всех 6. Ни один статус нельзя вывести только из trial_status; unknown/held не зелёные. Быстрый slice в основном frontend, без новой API.

### 4. NEW FEATURE · после исправления сценария оставшиеся строки приходится вручную пересобирать

**Подтверждённый код:** `backend/farm/task_packages.py:465–501` разрешает retry лишь failed ДО входа в сценарий и продолжение лишь после чистого/проверенного этапа. `frontend/js/task-package.js:987` предлагает проверить сценарий и создать новый пакет, если проба потребовала помощи. `frontend/js/repair-rollout.js:198–212` переносит проверенную исправленную копию в обычный run dialog; package row/asset lineage не передаётся. API `backend/farm/api/task_packages.py:38–82` содержит preview/plan/accept/get/start/retry/cancel/reconcile, но не создание производного пакета оставшихся строк.

**Путь:** CSV → проба/волна упала после начала → исправить и проверить копию → вернуться → вручную выделить никогда не запускавшиеся строки в исходном CSV → создать новый пакет, заново привязать файлы/параметры.

**Лишняя работа:** ручная фильтрация остатка и повторная подготовка; риск ошибочно включить уже выполненные или unknown строки. Запрет повторов здесь правильный — не предлагать его снять.

**Улучшение:** «Подготовить оставшиеся с исправленной версией»: производный редактируемый draft только из строк без попыток, со ссылкой на исходный пакет и исключёнными строками, переносом параметров/asset IDs, проверкой новой схемы. Новая версия → новая проба и отдельное принятие; источник не меняется. Старые failed/unknown не включать автоматически.

**Проверка пользы:** пакет 20 строк: 6 уже пытались, 14 pending. Производный draft содержит ровно 14, сохраняет соответствие файл/телефон/параметры; показывает 6 исключённых с причинами. Смена схемы блокирует несовместимые значения до preview. Автоматических запусков нет. Метрики — время восстановления после исправления, число перенесённых вручную ячеек, ошибочно повторённых строк.

### 5. UX / integration · подтверждения внешних операций доступны в job detail, но не сводятся на уровне пакета

**Подтверждённый код:** `frontend/js/jobs.js:821–836` уже показывает `job.operations`, confirmed/uncertain и external_id. `backend/farm/task_packages.py:667–679` durable attempt записывает только общий outcome_evidence execution_completed/needs_review/not_observed и measurement; `frontend/js/task-package.js:979–984` выводит этот общий исход. Пакет сохраняется после рестартов, журнал job может быть недоступен (`:999–1018`). Не утверждается, что сам durable operation ledger теряет квитанции: он существует отдельно.

**Путь:** пакет завершён → каждый job → «Результат на платформе» → сверить квитанции → вручную понять, сколько задач действительно подтверждены. Для обычных Android-сценариев такого подтверждения вообще может не быть — это должно оставаться unknown/not configured.

**Лишняя работа:** до N отдельных открытий для N строк; человек собирает бизнес-результат по деталям. «Все задания завершены» у пакета относится к исполнению, не к публикации.

**Улучшение:** перенести ограниченную, привязанную к exact attempt сводку уже существующих operation receipts в durable результаты строк и CSV: «Исполнение / Внешнее подтверждение». Сохранять отдельные состояния «не настроено», «неизвестно», «подтверждено N из M», показывать детали по требованию. Не пытаться выводить серверный результат из скриншота и не объявлять всю задачу подтверждённой от одной частичной операции без заданного контракта результата.

**Проверка пользы:** смешанный пакет из confirmed, uncertain и UI-only строк; видно покрытие и причины без открытия каждого job, оно сохраняется после очистки transient job history. Неполные receipts не дают зелёного общего результата. Метрика — время ответить «какие результаты подтверждены независимо», число ошибочных выводов.

## Один следующий крупный slice

**Таблица заданий из выбранных телефонов + сохраняемый черновик.** Реализовать пункты 1–2 вместе как сквозной сценарий; пункт 3 — небольшой сопутствующий fix. Работать через существующий manifest/preview/accept, не создавать второй механизм запуска и не автоматизировать обязательные подтверждения.

Проверяемый результат: оператор выбирает 20 телефонов, задаёт общие параметры, меняет индивидуальные поля/файлы, отвлекается на аккаунты и возвращается к той же таблице; получает валидный preview без ручного переноса serial и без внешнего CSV-редактора. Состав ровно тот же, потерянных значений 0, dispatch до явного принятия 0. Проба и волны используют нынешнюю неизменяемую версию и ограничения unknown outcome.

Короткая проверка предположений:
- Value: не все пользователи готовят разные данные в интерфейсе; опытный CSV-оператор может быть быстрее. Сравнить 3–5 реальных типовых задач, CSV сохранить. Польза — меньше подготовки/ошибок, не обещанные проценты скорости.
- Usability: таблица 200×20 полей может быть хуже CSV. Сначала телефон + обязательные/изменённые поля, общие параметры отдельно; проверить 20 и 200 строк в MCP с клавиатурой и узким экраном.
- Feasibility: локальные файлы не переживают reload без загрузки; сохранять immutable upload IDs и их валидность, не фиктивный путь к локальному файлу. Новая schema invalidates review; frozen manifest неизменяем.
- Viability: новый способ ввода должен использовать существующий backend, чтобы не удвоить поддержку/валидацию. Pilot stop criterion: время подготовки не лучше текущего пути и ошибок больше — доработать таблицу, не расширять orchestration.

## Сквозной путь: что проверено кодом

| Этап | Существующий путь | Проверено / граница |
|---|---|---|
| Подключить | Ферма → deviceConnectOpen → USB scan / сохранённая network target → наблюдённое устройство → открыть | Прочитана логика dcReady/scan/open; connection request не равен ready. Нужен MCP и настоящий транспорт для полного поведения. |
| Аккаунты | #accounts → импорт/добавить → привязать → открыть телефон | Прочитан редактор/граница локальной привязки; strict account_check есть в recorder, не подменять им автоматический вход. Все ошибки импорта/сохранения в этом проходе не прогонялись. |
| Файлы | Пульт → filesOpen или package asset library → mapping file:param | Прочитан modal ownership, переход к файлам и package mapping; реальный media scan/доступ Android-приложения не проверен. |
| Создать | #scen → show-once / AI / advanced recorder / gallery | Прочитаны точки входа, состояния проверки; физическая переносимость и качество модели не проверены. |
| Проба | show-once на другом телефоне; ordinary trial; первая строка package | Проверена связь состояния/явного запуска, docs и реализация package. Никаких новых проб. |
| Массовый запуск | openRunDialog → readiness → explicit launch; package waves | Проверены контекст выбора, handoff, preview, принятие и условия продолжения. Реальная надёжность не измерена. |
| Исправление | jobs/deviations → clusters/repair/show demonstration → проверенная копия → отдельный run | Прочитаны входы, memory guard и launch bridge. Не найден готовый successor package; не предлагать автоматический replay unknown. |
| Подтверждение | job steps/account evidence/operation receipts; package rows/manual reconciliation | Прочитаны обе модели результата и разрыв агрегации. Ручная проверка не превращается в clean execution. |

## Покрытие разделов — честный реестр

`C` = указанная логика/путь прочитаны по коду; `I` = найден вход/структура, не все состояния разобраны. Ни одна запись не означает MCP-verified. Для **всех** разделов остаются MCP: wide/narrow layout, overflow, keyboard/focus, open/close/back, empty/loading/error/stale. Для кнопок действий — отдельно нужное разрешённое тестовое окружение.

| Route / surface | Вход | Статус этого прохода |
|---|---|---|
| #fleet | app.js:14, index.html:196; fleet/devices/bulk | C: navigation/selection→run/connection; I: весь набор bulk и фильтров |
| #device/<serial> | index.html:297; pult/screen/workspace | C: связь подключения/файлов; I: realtime screen, keys, sync, все действия |
| Вложенный builder | recorder.js, addstep/findhow/stepfail/steptools/blocks | C: entry/show-once/account_check/repair bridge; I: все pickers/типы шагов |
| #scen | index.html:800; scenarios.js | C: create/detail/actions/checks |
| Вложенный AI wizard | ai-wizard.js | C: create/dirty guards/result integration по выбранным участкам; I: весь цикл model error/retry |
| #apps | index.html:834; apklib.js | I: list/upload/help/rename/delete entrypoints |
| #gallery | index.html:859; gallery.js | I: filter/card/preview/add/remove entrypoints |
| #jobs | index.html:886; jobs.js | C: package bridge, retry exclusions, step/operation evidence; I: остальные фильтры/состояния |
| #deviations | index.html:955; deviations/repair | C: исправления/группы; I: все детали списка и снимков |
| #schedule | index.html:993; schedule.js | I: editor, calendar/plan, unknown recovery; сквозной запуск расписания не проверен |
| #accounts | index.html:1014; accounts.js | C: editor/binding/phone handoff; I: полный импорт, multi-select, все save failures |
| Общие tools | tools.js:26 | C: registry/entry/back; I: внутренние возможности каждого инструмента |
| Пакеты | task-package.js:25/1042 | C: подготовка/handoff/assets/preview/continuation/list/result/receipts; не все race branches |
| Диагностика followups | diagnostic-followups.js | I: новый вход обнаружен; функциональную проверку выполняет основной агент |

Ниже — автоматически составленный по текущему исходнику реестр вызовов общего modal и отдельного dialog, дополненный inline/overlay поверхностями. Это **inventory**, не утверждение полного аудита каждой кнопки.

| Modal/dialog entry | Source | Coverage |
|---|---|---|
| `accPickPhone()` | `frontend/js/accounts.js:653` | I · нужен MCP всех состояний |
| `accImport()` | `frontend/js/accounts.js:853` | I · нужен MCP всех состояний |
| `accAdd()` | `frontend/js/accounts.js:940` | I · нужен MCP всех состояний |
| `aiSettings()` | `frontend/js/ai-wizard.js:1377` | I · нужен MCP всех состояний |
| `apkHelpOpen()` | `frontend/js/apklib.js:45` | I · нужен MCP всех состояний |
| `bulkResultModal()` | `frontend/js/bulk.js:180` | I · нужен MCP всех состояний |
| `bulkMenu()` | `frontend/js/bulk.js:532` | I · нужен MCP всех состояний |
| `bulkShots()` | `frontend/js/bulk.js:648` | I · нужен MCP всех состояний |
| `demonstratedRepairPaint()` | `frontend/js/demonstrated-repair.js:98` | I · нужен MCP всех состояний |
| `openDeviationShot()` | `frontend/js/deviations.js:293` | I · нужен MCP всех состояний |
| `deviceConnectOpen()` | `frontend/js/device-connect.js:28` | I · нужен MCP всех состояний |
| `deviceInfo()` | `frontend/js/device-modal.js:106` | I · нужен MCP всех состояний |
| `confirmModal()` | `frontend/js/device-modal.js:143` | I · нужен MCP всех состояний |
| `promptModal()` | `frontend/js/device-modal.js:159` | I · нужен MCP всех состояний |
| `devToolsOpen()` | `frontend/js/device-tools.js:8` | I · нужен MCP всех состояний |
| `pickPhone()` | `frontend/js/devices.js:217` | I · нужен MCP всех состояний |
| `dfOpen()` | `frontend/js/diagnostic-followups.js:112` | I · нужен MCP всех состояний |
| `failureClustersOpen()` | `frontend/js/failure-clusters.js:18` | I · нужен MCP всех состояний |
| `filesOpen()` | `frontend/js/files.js:28` | I · нужен MCP всех состояний |
| `galleryToggle()` | `frontend/js/gallery.js:306` | I · нужен MCP всех состояний |
| `inboxOpen()` | `frontend/js/inbox.js:62` | I · нужен MCP всех состояний |
| `popTeachGap()` | `frontend/js/popups.js:353` | I · нужен MCP всех состояний |
| `recLibOpen()` | `frontend/js/recorder.js:2495` | I · нужен MCP всех состояний |
| `recBlockOpen()` | `frontend/js/recorder.js:2728` | I · нужен MCP всех состояний |
| `recParam()` | `frontend/js/recorder.js:3936` | I · нужен MCP всех состояний |
| `recDraftOffer()` | `frontend/js/recorder.js:4029` | I · нужен MCP всех состояний |
| `recPreview()` | `frontend/js/recorder.js:4261` | I · нужен MCP всех состояний |
| `recSaveForm()` | `frontend/js/recorder.js:4297` | I · нужен MCP всех состояний |
| `recTeachForm()` | `frontend/js/recorder.js:4359` | I · нужен MCP всех состояний |
| `repairRolloutMemoryPaint()` | `frontend/js/repair-rollout.js:59` | I · нужен MCP всех состояний |
| `repairRolloutPaint()` | `frontend/js/repair-rollout.js:141` | I · нужен MCP всех состояний |
| `repairShell()` | `frontend/js/repair.js:321` | I · нужен MCP всех состояний |
| `openRunDialog()` | `frontend/js/rundialog.js:246` | I · нужен MCP всех состояний |
| `rdGroupsOpen()` | `frontend/js/rundialog.js:971` | I · нужен MCP всех состояний |
| `scenarioComparisonOpen()` | `frontend/js/scenario-comparison.js:71` | I · нужен MCP всех состояний |
| `scenarioCreateOpen()` | `frontend/js/scenarios.js:3` | I · нужен MCP всех состояний |
| `schEdit()` | `frontend/js/schedule.js:302` | I · нужен MCP всех состояний |
| `offerScrcpy()` | `frontend/js/screen.js:101` | I · нужен MCP всех состояний |
| `showOnceOpen()` | `frontend/js/show-once.js:42` | I · нужен MCP всех состояний |
| `recDiff()` | `frontend/js/steptools.js:714` | I · нужен MCP всех состояний |
| `tpOpen()` | `frontend/js/task-package.js:25` | I · нужен MCP всех состояний |
| `recTipsOpen()` | `frontend/js/tips.js:103` | I · нужен MCP всех состояний |
| `agentOpen()` | `frontend/js/tool-agent.js:267` | I · нужен MCP всех состояний |
| `apiToolOpen()` | `frontend/js/tool-api.js:6` | I · нужен MCP всех состояний |
| `backupOpen()` | `frontend/js/tool-backup.js:86` | I · нужен MCP всех состояний |
| `healthOpen()` | `frontend/js/tool-health.js:22` | I · нужен MCP всех состояний |
| `notifOpen()` | `frontend/js/tool-notify.js:23` | I · нужен MCP всех состояний |
| `toolsOpen()` | `frontend/js/tools.js:26` | I · нужен MCP всех состояний |
| `vpOpen()` | `frontend/js/vpick.js:85` | I · нужен MCP всех состояний |

Дополнительные не-модальные поверхности: onboarding (onbOpen), contextual coach (coach.js), AI wizard (aiOpen), account detail, scenario detail/content/parameters/checks, compatibility matrix, queue forecast, show-once proof, recorder sidepanel/popups rules, step selector modes/conditions/retries/blocks, file preview, bulk panels (text/link/app/tags/group/files/permissions/contacts/each-own), quick phrases, job report/step evidence/platform receipts, repair inline controls, schedule plan/recovery, gallery card preview, AI settings/provider selection, account phone picker. Их входы найдены; полный переходный граф и все responsive/error состояния не проверены.

Вложенные раскрытия `<details>` найдены в следующих модулях (число source templates, **не** число runtime-состояний):

- `frontend/js/accounts.js`: 1.
- `frontend/js/ai-providers.js`: 3.
- `frontend/js/ai-wizard.js`: 2.
- `frontend/js/apklib.js`: 1.
- `frontend/js/bulk.js`: 3.
- `frontend/js/compatibility-matrix.js`: 5.
- `frontend/js/core.js`: 1.
- `frontend/js/demonstrated-repair.js`: 3.
- `frontend/js/deviations.js`: 1.
- `frontend/js/device-modal.js`: 1.
- `frontend/js/device-tools.js`: 6.
- `frontend/js/diagnostic-followups.js`: 3.
- `frontend/js/failure-clusters.js`: 4.
- `frontend/js/gallery.js`: 2.
- `frontend/js/jobs.js`: 5.
- `frontend/js/queue-forecast.js`: 4.
- `frontend/js/recorder.js`: 6.
- `frontend/js/repair-rollout.js`: 2.
- `frontend/js/repair.js`: 1.
- `frontend/js/rundialog.js`: 2.
- `frontend/js/scenario-comparison.js`: 3.
- `frontend/js/scenarios.js`: 2.
- `frontend/js/schedule.js`: 2.
- `frontend/js/show-once.js`: 1.
- `frontend/js/steptools.js`: 5.
- `frontend/js/task-package.js`: 21.
- `frontend/js/tool-backup.js`: 1.
- `frontend/js/tool-notify.js`: 1.
- `frontend/js/uikeep.js`: 2.
- `frontend/js/vpick.js`: 1.

## Ограничения и следующий MCP-проход

Первым воспроизвести 1) потерю draft при закрытии и возврате, 2) transfer выбранного состава, 3) шесть одинаково именованных пакетов с разными состояниями. Затем 20-строчный сквозной учебный путь и узкий экран. Остальные surfaces идут по реестру, без заявления «проверено всё». Existing `.ux/audit.json` датирован 08.11 и описывает прошлые fixed issues; его historical counts не используются как актуальная оценка. Competitor browsing не требовался: рекомендации следуют из конкретных разрывов текущего кода, не из рекламных сравнений.
