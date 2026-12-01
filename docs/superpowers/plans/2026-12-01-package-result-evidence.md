# Подтверждённые факты в результатах пакета — Implementation Plan

## Реализованный срез — 01.12.2026

В существующий `results.csv` добавлены восемь полей выполнения, ручной проверки и доставки. Они вычисляются только из последней сохранённой попытки и неизменяемых назначений файлов. Доставка не означает достижения цели приложения; ручное подтверждение не превращается в чистое автоматическое выполнение. GET, интерфейс результатов, правила повторов и старые колонки сохранены.

Независимый review четырёх Python-файлов: замечаний P1/P2 нет. Root: 91 целевой тест прошёл (новый модуль и существующий insights); implementer: 123 теста, включая restart/retry/reconciliation. Проверки изолированы от пользовательских данных и устройств. Остальные части исходного предложения ниже не внедрены и не входят в этот срез.

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Это предложение на рассмотрение, не разрешение на внедрение.

**Goal:** В существующей таблице и её CSV показать проверенные факты доставки материалов и проверки человеком рядом с исходом исполнения, сохранив неопределённость и запрет опасных повторов.

**Architecture:** Чистая проекция уже сохранённых manifest/attempts в версионированный `result_facts`. Нового сбора экранов, БД, endpoint или настроек нет. Таблица, счётчик доставки и CSV используют один серверный контракт; запуск и продолжение сохраняют существующие правила.

**Tech Stack:** Python, существующие SQLite JSON attempts, FastAPI, vanilla JS, pytest + имеющиеся Node VM fixtures.

**Spec:** Дизайн и решение ниже; исходные исследования: `/Users/hlamov.ilya/android-farm_final/docs/research/2026-12-01-named-task-results.md` и `2026-12-01-materials-and-results.md`.

## Результат проверки product-fit

**Не начинать generic output capture сейчас.** В доступном tracked-коде не найдено существующей повторяемой задачи, которой нужен один новый текстовый результат из разрешённого собственного приложения. Пример «номер тестового заказа» в исследовании — гипотеза, такого готового сценария здесь нет. Приватный backend не нужен и не запрашивается. Полезнее довести имеющийся результат до переносимого отчёта, но это ограниченное улучшение уже сильного пути, а не новая большая продуктовая возможность.

Важное ограничение: предлагаемая сводка подтверждает доставку байтов и сообщает сохранённые факты исполнения/ручной проверки. Она не позволяет обещать подтверждение публикации, прослушивания, лайка либо достижение бизнес-цели. Получить такие подтверждения без соответствующего источника нельзя ни переименованием статуса, ни capture текста.

### Что реально прочитано и найдено

Read-only проверка 01.12.2026 в `/Users/hlamov.ilya/android-farm_final`; устройства, браузер, работающий backend, пользовательские БД, env и аккаунтные данные не использовались. Незакоммиченные diagnostics/verification файлы не читались и не менялись. Код не исполнялся; ниже ссылки на проверенные owning sources, не утверждение о live-поведении.

- Tracked галерея содержит 8 карточек: TikTok feed, Telegram channel/list, Spotify one/listener, VK feed, YouTube Shorts, autoscroll. У всех `verified: false` (`backend/scenarios/gallery/*`). Это примеры исполнения, не подтверждённые production jobs.
- `spotify_listener.py:69–83`: реально читает `track_info_view_title`, сравнивает заголовок через две секунды. Потенциальный результат «какой трек наблюдался / сменился ли заголовок» существует как техническое наблюдение. Но код обходит список и циклы; один root scalar теряет историю, а изменение заголовка не доказывает зачтённое прослушивание. Нет основания ради этого расширять capture до массивов.
- `backend/scenarios/smoke.py:12–35`: реальная задача связи, читает заряд через `dumpsys battery`, пишет его в log. Это известное системное измерение, а не text-node extraction. Возвращать заряд следует в device-health/readiness слой, если выяснится реальная потребность; придумывать отдельный сборщик экранов для него не нужно.
- Telegram сценарии скроллят каналы, не извлекают записи. TikTok/VK/YouTube/Spotify сценарии не возвращают подтверждённые платформой исходы. Счётчик вызванных тапов не будет счётчиком принятых действий.
- `backend/farm/task_assets.py:168–216`: существующая полезная операция — материал доставлен на назначенный телефон, SHA-256 финального файла совпадает; media scan только requested/unavailable. Это конкретное доступное доказательство без backend пользователя.
- `backend/farm/task_packages.py:648–680`: file_delivery сохраняется отдельно до входа в сценарий; terminal callback сохраняет только execution evidence, clean_trial и measurement. Доставка может быть подтверждена, а исполнение остаться unknown: факты независимы.
- `frontend/js/task-package.js:303–312`: уже показывает доставку по каждому материалу; `:932–1017` — общую сводку, фильтр внимания, CSV и детали. Новую таблицу строить не надо.
- `backend/farm/package_insights.py:12–15,105–120`: CSV содержит только status/attempts/clean/duration/operator_actions. Теряются сведения о доставке и факт ручного разрешения unknown. Это проверенный разрыв между сохранённым результатом на экране и выгрузкой.
- `backend/farm/task_packages.py:441–503,555–592`: продолжение выбирает только pending; retry допускает failed до scenario_entered; unknown не повторяется. `backend/tests/test_task_package_reconciliation.py:20–44` уже описывает ручную проверку и продолжение только остальных строк после restart.
- `backend/farm/operations.py:321–367`, `devices/runner.py:859`, `frontend/js/jobs.js:964–975`: отдельные operation receipts существуют для собственной интеграции, но не используются найденными сценариями галереи. Наличие класса Receipt не доказывает доступность подтверждений сторонних платформ. Перенос этих receipts в package сейчас тоже не лучший первый шаг: нет подтверждённого доступного job.

### Три варианта

| Вариант | Реальная добавленная ценность | Цена и ограничения | Решение |
|---|---|---|---|
| Generic output capture | Неназванная пока потребность в новой таблице текстовых полей | Schema/codegen/picker/runtime/durable observation/retention/privacy; один scalar не соответствует найденному Spotify loop; чужой UI не подтверждает действие | Отложить до конкретной повторяемой задачи с несекретным источником. Не выпускать игрушку с TEST-001 и не выдавать её за продукт |
| Более полезная сводка имеющихся результатов | Один отчёт показывает исход исполнения, подтверждённые доставки и ручную проверку; CSV больше не теряет уже имеющиеся факты | Небольшой сквозной read-only слой; внешние результаты по-прежнему неизвестны | Рекомендуется ограниченный план ниже. Если выгрузкой не пользуются и достаточно текущей таблицы — не расширять ради фичи |
| Продолжить только оставшиеся строки | Ценная задача после остановки/перезапуска | Уже реализовано, включая exact archive, unknown barrier, manual reconcile; повторная реализация создаёт риск | Сохранить; проверять регрессию. Новые кнопки/автоповтор не нужны |

## Конкретная боль и полный пользовательский путь

Боль, подтверждённая кодом: оператор видит, что файлы доставлены, и может вручную разрешить неизвестную попытку, но скачанный отчёт не передаёт эти факты. После передачи CSV другому человеку `unknown` не различает непроверенный исход и уже проверенный человеком; `passed` не сообщает, что именно проверяла ферма. Частота этой боли и экономия времени не измерены.

Путь: назначить материалы существующим способом → обычная проба → остальные строки существующей кнопкой → в том же результате видны «Сценарий завершён», «Доставка: 2 из 2 проверены», «Проверено человеком» там, где это есть → существующий CSV содержит те же типы фактов. Новых обязательных решений ноль. Частичные данные остаются видимы после перезапуска, неизвестные не превращаются в ноль или успех. Это законченная возможность передачи результатов, а не макет. Но результат всегда назван точно: **доставка файлов**, **завершение сценария**, **проверка человеком**.

## Global Constraints

- Не менять правила `can_start`, `can_retry`, `retry_eligible`, `scenario_entered`, reconcile, clean_trial или выбор pending.
- Не добавлять API к сторонним платформам, не просить приватный backend, не читать аккаунтные поля, logs, XML или credentials ради сводки.
- Только последняя попытка строки даёт текущие факты; история остаётся в attempts.
- Не обещать external success. `operator_confirmed_complete` — утверждение оператора, не подтверждение фермы.
- Старые/неполные/неизвестные данные выдаются как unknown, не verified и не 0 наблюдений.
- Ни изменения схемы БД, ни реконструкции старых событий, ни нового срока хранения. Read-only projection не создаёт новый класс сырых данных.
- Для CSV оставить старые колонки в том же порядке и дописать фиксированные scalar поля; `_csv_cell` применяется ко всему.
- Не менять чужие незакоммиченные diagnostics/verification изменения, не коммитить их.

## Контракт

Новый `backend/farm/package_result_facts.py`:

`row_result_facts(row: dict) -> dict` возвращает:

```text
version: 1
execution_evidence: "execution_completed" | "needs_review" | "not_observed" | "unknown"
review_state: "operator_confirmed_complete" | "not_recorded" | "unknown"
reviewed_at: finite nonnegative number | null
files_expected: int
files_verified: int
files_failed: int
files_unknown: int
file_delivery_state: "not_required" | "verified" | "failed" | "partial" | "unknown"
```

`package_result_facts(rows: list[dict]) -> dict` возвращает `{version: 1, files_expected, files_verified, files_failed, files_unknown, operator_reviewed_rows}`. Использует `row_result_facts`, а не клиентские счётчики.

Правила:

1. `files` берутся из frozen manifest/public row; expected — число назначений (один файл двум параметрам = два назначения), не число уникальных asset IDs.
2. Для каждого назначения искать evidence последней попытки с тем же `id` и `parameter`. При ровно одном кандидате дополнительно сопоставить `sha256`, `size`, `remote_path`; status verified даёт verified только при полном совпадении. failed при совпадающем identity и status failed. Отсутствие, дубли/противоречия и некорректные поля → unknown; не выбирать первую запись. Метод опирается на существующий trusted stage writer, не делает новый ADB запрос.
3. `files_expected == 0`: not_required, счётчики 0. Все verified → verified. Есть failed → failed. Verified > 0 и unknown > 0 → partial. Иначе unknown. Всегда verified + failed + unknown == expected.
4. Execution evidence только по allowlist последней попытки; отсутствие → not_observed; незнакомое значение → unknown. Не выводить из доставки или имени сценария.
5. Review только из resolution последней попытки и только для status unknown; валидное kind + finite reviewed_at даёт operator_confirmed_complete. Отсутствие → not_recorded; malformed → unknown. Не экспортировать `resolution.evidence` (свободный текст).
6. В API row добавить `result_facts`, package добавить `result_facts_summary`. Не сохранять вычисленную проекцию в БД.
7. CSV добавить: `execution_evidence,review_state,reviewed_at,files_expected,files_verified,files_failed,files_unknown,file_delivery_state`. Старая попытка, free-text evidence, file paths/names, params, account identities и receipts не попадают в новые поля. Имеющаяся колонка serial не расширяется.
8. Нет новых observed_at для доставки: текущий evidence не содержит времени проверки. Не подставлять время экспорта. К строке уже привязаны `latest_job_id`/attempts и immutable manifest_revision.

## Review Focus

1. Crash после доставки до job_done: bytes verified остаётся фактом; execution unknown, повтор запрещён. Task 2 regression.
2. Предыдущая попытка verified, последняя без доставки: текущая доставка unknown. Task 1.
3. Дубликат id с разными parameter либо противоречивые evidence/hash: не завысить confirmed count. Task 1.
4. Ручная проверка unknown: не увеличить clean_rows и не выдать подтверждение фермы, CSV сохранить review_state отдельно. Tasks 1–3.
5. Старый сервер/пакет без фактов и вредоносные строки: UI не рисует успех; CSV не включает raw payload и защищён от формул. Tasks 2–3.

## Task 1: Единая модель уже подтверждённых фактов

**Files:** Create `backend/farm/package_result_facts.py`; create `backend/tests/test_package_result_facts.py`.

**Interfaces:** Produces `row_result_facts(row: dict) -> dict`, `package_result_facts(rows: list[dict]) -> dict` по контракту выше. Consumes только public row + persisted latest attempt; не обращается к store/devices.

- [ ] Написать pure parameterized tests: 2 verified назначения → 2/2; одно verified + отсутствующее → partial 1/2; failed → failed; no files → not_required; previous-only evidence → unknown; wrong sha/size/path → unknown; duplicate matching evidence → unknown; один asset в двух параметрах → 2 назначения; corrupted enum/metadata не повышает confidence.
- [ ] Добавить assertions: input unchanged; каждый count целое неотрицательное; сумма counts=expected; execution_completed не возникает из verified; resolution не изменяет clean; reviewed_at bool/NaN/string не принимается.
- [ ] Запустить новые тесты до реализации: `cd backend && python -m pytest tests/test_package_result_facts.py -q` — ожидается failure из-за отсутствующей функции/модуля. Использовать текущий проектный Python/venv, не устанавливать зависимости автоматически.
- [ ] Реализовать функции и повторить тот же файл; ожидается PASS.

## Task 2: Durable API и существующий CSV

**Files:** Modify `backend/farm/task_packages.py:get`; modify `backend/farm/package_insights.py:CSV_COLUMNS/results_csv`; modify `backend/tests/test_package_insights.py`; create `backend/tests/test_package_result_facts_integration.py`.

**Interfaces:** Consumes функции Task 1. Produces additive row `result_facts` + package `result_facts_summary`; существующий `GET /api/task-packages/{id}` и `GET .../results.csv` сохраняют endpoint и content/cache headers.

- [ ] Добавить интеграционный тест на временной SQLite: manifest with two materials → verified delivery saved → restart before terminal callback → GET/CSV сохраняют files_verified, execution remains needs_review/unknown, no runner jobs created, can_retry false.
- [ ] Добавить тест: две попытки, последняя без delivery; API/CSV не берут старый verified; сравнить launch gates и store snapshot до/после GET/export.
- [ ] Добавить тест: unknown + recorded operator review → CSV unknown status, review_state operator_confirmed_complete, clean false, no free-text review, no imported param; полный строгий фиксированный header с appended columns.
- [ ] Включить projections после построения rows, перед return get; CSV считать чистой функцией по тем же rows. Не делать наблюдения устройств и не сохранять вычисленный результат.
- [ ] Запустить `python -m pytest tests/test_package_result_facts.py tests/test_package_result_facts_integration.py tests/test_package_insights.py tests/test_task_package_restart.py tests/test_task_package_reconciliation.py -q`. Ожидается PASS, только временные БД/fixtures, без устройств. Это также регрессия уже реализованного remaining-only пути.

## Task 3: Доказательства в текущем результате без нового экрана

**Files:** Modify `frontend/js/task-package.js:tpRowFiles/tpRenderPackage`; modify `frontend/css/task-package.css` только если нужно для существующих labels; create `backend/tests/test_task_package_result_facts_ui_js.py`; update `backend/tests/test_task_package_insights_ui_js.py` только при изменившихся ожиданиях.

**Interfaces:** Consumes row result_facts и package result_facts_summary Task 2. Add `tpResultFactsValid(value) -> boolean`, `tpResultFactsHtml(row) -> string`. Не дублировать определение verified в JS; валидировать shape/версию/counts, потом отображать серверные факты.

- [ ] Node VM test: mixed 5-row package, verified delivery + unknown execution, partial delivery, reviewed unknown, no files, legacy no projection; текущие кнопки и readiness scopes неизменны после render/filter.
- [ ] Вывести под основной сводкой только при files_expected > 0: «Доставка файлов подтверждена: N из M назначений». Дать рядом «Подтверждена проверкой SHA-256; это не подтверждает действие в приложении». Не заменять текущую сводку исполнения и не добавлять второй dashboard.
- [ ] Для строк сохранить существующую колонку «Доставка файлов» с именами; результат исполнения назвать «Проверка результата», существующее ручное подтверждение оставить отдельно. Для legacy без проекции не рисовать новый общий счётчик, существующие детали доступны.
- [ ] Не добавлять mandatory confirmations, новый export selector, field builder или кнопку «Собрать». Существующий CSV — конечный артефакт.
- [ ] Тесты должны проверить escaping, invalid version/count shape, отсутствие fabricated 0/0/undefined, review ≠ clean и accessibility labels. Запустить `python -m pytest tests/test_task_package_result_facts_ui_js.py tests/test_task_package_insights_ui_js.py tests/test_task_package_result_hierarchy_ui_js.py tests/test_task_package_reconciliation_ui_js.py -q`.
- [ ] После разрешения UI-проверки основной задачей проверить один mixed fixture в узком/широком окне. Сейчас браузер/устройства не открывать. Результат fixtures не выдавать за live end-to-end прохождение.

## Assumptions: Value / Usability / Viability / Feasibility

| Предположение | Что может не сработать | Уверенность | Дешёвая проверка и stop condition |
|---|---|---|---|
| Value: оператору нужен переносимый отчёт доставки/проверки | CSV используют редко; существующей таблицы достаточно | Низкая–средняя; gap реальный, частота неизвестна | Показать один mixed package report и спросить, какую конкретную работу он заменяет. Если никакую — не расширять reports далее |
| Usability: SHA-256 доставку отличают от публикации | Человек прочитает verified как «опубликовано» | Средняя | Интерпретация verified+unknown, reviewed unknown и passed no external evidence; при путанице править название, не повышать confidence |
| Viability: не возникает нового процесса настройки | Добавление конструкторов/политик сведёт пользу на нет | Высокая для выбранного scope | Ноль новых обязательных настроек/решений; не появилось privacy-heavy capture |
| Feasibility: сохранённые file_delivery достаточно строго связаны с manifest | Старые данные неполны или duplicates конфликтуют | Высокая для текущего writer, средняя для legacy | Fixtures на mismatch/legacy; unknown вместо восстановленного задним числом доказательства |

## Что измерять, а чего не обещать

Мера корректности: UI/API/CSV на одном snapshot дают одинаковые counts и semantics; 0 старых попыток, ошибочно выданных за текущие; 0 отправок/повторов от просмотра; 0 экспортированных свободных текстов/секретов. Мера пользы пока не измерена: сколько переходов к журналам/строкам нужно, чтобы ответить «какие назначения файлов подтверждены, какие исходы проверил человек» до/после. Не обещать проценты экономии или сроки в днях без использования и проверки окружения.

## Условия возврата к named capture

Это отдельное будущее решение, не Task 4 данного плана. Нужна названная существующая работа с конкретным не-секретным полем и downstream действием: кто использует значение после получения и зачем ему мало pass/fail. Проверяемый собственный источник можно создать локально, но созданный нами demo не докажет востребованность. До этого не реализовывать schema/picker/parser/retention ради «номера заказа». Если такая задача появится, использовать ограничения исходного исследования (immutable schema, exact selector, one value per attempt, no fallback, durable commit, bounded storage/privacy), отдельно согласовать реальный output contract и retention, не переносить слепо предложенные «7 дней».

## Граница готовности и scope

Готово после сквозного API/CSV/UI contract + restart/invariants tests; это полноценное улучшение существующего пути «задача → подтверждённые факты → выгрузка». Нельзя объявить «ферма подтверждает бизнес-результат» без существующего наблюдателя такого результата. Не входят: generic capture, OCR/LLM, анализ аккаунтов/постов, receipts adapters, новый backend, автоматические публикации/повторы, новые схемы устройства, массовый UX redesign, политика удаления данных, diagnostics изменения. Оценку в днях не даю. Реализация ещё не начата, тесты сейчас не запускались.

## Уточнение для параллельного исполнения root

Root запросил немедленный независимый backend slice: **обогащение существующего CSV**, без изменений `frontend/js/task-package.js`, который занят другой реализацией. Для этого Task 1 + CSV часть Task 2 дают завершённую полезную функцию уже имеющейся кнопке скачивания; новые поля в GET и весь Task 3 не обязательны и не входят в немедленный scope. Достаточно `package_result_facts.row_result_facts(row)` (package aggregate не нужен без UI), вызванного из `package_insights.results_csv`. Не изменять task_packages.get для одного CSV. Это уточнение приоритетнее более широкого UI-предложения выше. Доставки и ручная проверка уже видны в UI, поэтому CSV slice устраняет реальное расхождение без новой поверхности.

Дополнение по fail-closed: `execution_completed` выводить только при исходном evidence execution_completed и текущем статусе passed; противоречивое сочетание → unknown. Неполные identity/hash/size/path не считать совпадением через `None == None`; для verified требуются валидные непустые значения и integer size >= 0 (bool недопустим). `_public_row` сохраняет весь frozen files (`task_packages.py:265–269`), поэтому экспорт имеет нужную привязку без дополнительного чтения или доступа к приватному backend.


## Implementation scope selected by root

The immediately authorized parallel change is the appended fixed CSV evidence columns only. Existing per-file and manual-review UI remains available. No generic capture implementation or new aggregate UI is claimed. Preserve current endpoints, launch gates and durable facts.
