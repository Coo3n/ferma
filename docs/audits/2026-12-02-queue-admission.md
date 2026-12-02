# Ограничение очереди — аудит и исправление 2026-12-02

Подтверждённое неограниченное накопление задач заменено атомарным приёмом с защитными пределами. Реализация отдельно согласована после read-only аудита. Коммиты и публикация в рамках этой работы не выполнялись.

## Исходное воспроизведение

`Runner.submit` ограничивал repeat одного запроса до 200, но не сумму запросов. `_queue_for` создавал Queue без maxsize; `_prune` правильно сохранял все ACTIVE задачи сверх JOB_HISTORY. Владельцы: `backend/farm/devices/runner.py` (`normalize_repeat`, `submit`, `_queue_for`, `_prune`), HTTP-вход `backend/farm/api/scenarios.py:run_scenario`.

Воспроизводитель исполнил настоящие submit/queue/worker в памяти. Первый `_execute` заблокирован Event; registry, сценарий, freeze и snapshot аккаунтов подменены; запись завершений/очистка артефактов отключены. Шесть разрешённых `submit('audit', ['phone'], repeat=200)` приняты полностью:

```text
len(jobs): 200 → 400 → 600 → 800 → 1000 → 1200
JOB_HISTORY=1000; queue.maxsize=0; queued=1199; running=1
```

Проверено assert, worker освобождён и завершён. Доказано отсутствие admission bound, а не starvation: FIFO продолжает работу после освобождения исполнителя. RAM, latency и реальные 20–40 телефонов не измерялись.

## Реализованный контракт

- `FARM_QUEUE_ACTIVE_PER_DEVICE=1000`, `FARM_QUEUE_ACTIVE_TOTAL=10000` — настраиваемые защитные ceilings, не измеренная capacity. Считаются queued/running/held/cancelling и обещанный остаток принятой пробы. Число workers и их параллельность не меняются. На пустой ферме сохраняется 40 × 200 задач; состав и repeat не уменьшаются молча.
- Весь запрос готовится до публикации. Под Runner._lock проверяется общая ёмкость и публикуются jobs. Переполнение одного телефона отклоняет весь multi-device запрос до первой регистрации/enqueue; конкурентные запросы не занимают один последний слот. Package durable claim вызывается только после admission.
- Fanout пробы резервируется вместе с первой задачей, готовится целиком и передаётся одним batch. Auto-prune сохраняет root job ожидающей пробы; отмена плана освобождает остаток. Cancelled IDs компактируются из физических очередей, чтобы cancel → submit не копил tombstones. Блокирующий bounded Queue.put под lock не используется.
- Ошибка публикации удаляет зарегистрированные IDs под тем же lock до чтения worker. Durable claims сохраняют консервативный recovery. Ошибка после claim не становится безопасным capacity refusal.
- Доказанный отказ: HTTP 429, detail `{code: queue_capacity_exceeded, submission_state: not_enqueued, message: …}`. Никаких params, аккаунтов или чужих serials. 503/обрыв связи сами по себе не доказывают отсутствие задач и не разрешают новый ID/слепой POST retry.
- Ordinary command store сохраняет terminal rejection с той же категорией: повтор POST/GET не создаёт задачи. Accepted replay возвращает прежний receipt даже после снижения лимитов. Ошибка записи rejection остаётся 503/unknown.
- Single/batch resume уже имеют durable claim до delivery. Capacity отказ закрывает claimed попытки как failed через on_delivery_error. API возвращает 429 с command_consumed=true; повтор возвращает terminal receipt и не запускает действие. Ошибка durable cleanup не выдаётся за безопасный429; восстановленный bundle освобождается и при этой ошибке.
- Startup recovery ранее принятых group claims, которые никогда не начинались, разрешён выше нового ceiling через приватный `_recovering`. Повтор ID не доставляется дважды; восстановленные задачи учитываются в последующих admission checks. Running/unknown и legacy single claims не переигрываются.

## Caller entrypoints

| Путь | Результат при переполнении |
| --- | --- |
| `api/scenarios.py`, `run_commands.py` → `Runner.submit/submit_trial` | Полный отказ запроса; сохраняемый rejected receipt, POST/GET 429. |
| `Runner._trial_launch` | Конвертирует ранее зарезервированный остаток в один batch. |
| `task_packages.py:_enqueue`, `api/task_packages.py` → `submit_rows` | 429 до claim. CID ещё не принят: повтор может быть принят после освобождения места. Accepted CID возвращает receipt без нового admission. |
| `resume.py:accept/accept_batch/recover_delivery`, `api/jobs.py` | Единый handoff, terminal claimed failure, consumed identity и grandfather recovery. |
| `schedule.py:Scheduler.tick` | Только typed capacity refusal переводится в WAIT с текущей паузой RETRY_S. UNKNOWN delivery не повторяется. |
| `api/ai.py`, `ai_trial_commands.py` | Durable rejected_capacity; повтор команды 429, история rejected/not_enqueued. Неудача записи отказа оставляет unknown. |
| `show_once.py:run`, `api/show_once.py` | Intent удаляется после доказанного отказа и успешной записи. При ошибке записи прежний intent остаётся для recovery. |

## UI-обработка

Интеграция выполнена: основной запуск, группы, пульт и конструктор распознают явный `queue_capacity_exceeded / not_enqueued` при 429 и сохраняют форму. Только следующее ручное действие создаёт новый ID; неопределённый ответ продолжает требовать восстановления исходной команды. Проверка не основывается на одном HTTP-статусе. AI показывает отказ как «Не запущено: очередь заполнена» без анализа несуществующего запуска. Пакеты и «Покажи один раз» используют фактический формат ошибки общего `core.api` и сохраняют данные.

Браузерная проверка настоящего frontend с подставленными API: 390 и 1160 px, неизвестные показания питания, отказ запуска, отказ AI (проверка и улучшения), отказ пакета. Ошибок JS и горизонтального переполнения нет; по одному POST на действие, без автоматического повтора. Это не проверка реальных устройств.

Аудит исходного frontend выявил: основной диалог, группы, пульт и конструктор сохраняли pending при новых 429 и считали их unknown. Доработка frontend координируется отдельно с владельцем UI. Initial POST и GET recovery должны одинаково распознавать явный code/state отказа, сохранять поля/выбор и разрешать новый ID только для нового ручного действия. Object detail не следует показывать JSON-строкой.

Package tpSend уже сохраняет draft/package state при 4xx до accepted. Resume должен учитывать command_consumed, а не очищать pending по одному status 429: consumed failure восстанавливается с прежним ID. AI не должен отображать rejected_capacity как неизвестный запуск или предлагать анализ/остановку несуществующей задачи.

Групповой UI отправляет отдельные HTTP-команды: all-or-none действует для одной команды группы. Уже принятые группы не откатываются и не повторяются после ошибки следующей. Атомарный API всего набора групп здесь не вводится.

## Проверки и ограничения

Новые тесты: `backend/tests/test_queue_admission.py` и `test_queue_admission_callers.py`. Проверены границы/конкурентный приём, 40×200, отсутствие частичной публикации при preparation/queue failure, trial reserve/pruning/cancel/fanout, cleanup физических очередей, package pre-claim отказ, ordinary/AI receipt replay, AI rejection-write failure, show-once/scheduler, single/batch resume API consumed receipts, grandfather recovery/dedup и освобождение bundle при ошибке cleanup.

Итог focused regression: **263 passed**. Команда из backend:

```sh
../.venv/bin/python -m pytest -q tests/test_queue_admission.py tests/test_queue_admission_callers.py tests/test_runner_queue.py tests/test_runner_stop_regressions.py tests/test_run_commands.py tests/test_resume_flow.py tests/test_ai_trial_recovery.py tests/test_show_once.py tests/test_schedule.py tests/test_task_packages.py tests/test_task_package_restart.py tests/test_task_package_waves.py
```

Один процесс Runner, mock-устройства, временные хранилища. SQLite command claim не превращает локальные счётчики в межпроцессный лимит. Ceilings не являются доказанным sizing оборудования; grandfather recovery может временно превысить их ради сохранения ранее принятой работы. HTTP/browser, реальные ADB/устройства/сервисы и полный suite этим набором не проверяются.

## Отдельная проверка настоящих очередей и workers

Скрипт: [scripts/2026-12-02-queue-admission-benchmark.py](scripts/2026-12-02-queue-admission-benchmark.py). Для явного ручного запуска из корня репозитория: `.venv/bin/python docs/audits/scripts/2026-12-02-queue-admission-benchmark.py`. Скрипт проверяет текущие defaults 1000/10000; чужие env overrides не заменяет молча.

Один host sample от 2026-12-02, сохранённый без повторного запуска после переноса скрипта в файл:

| Проверка | Assert/counts | Время на хосте |
| --- | --- | --- |
| Пустая ферма, 40 × 200 | 8000 ACTIVE = 40 RUNNING + 7960 QUEUED | submit 85,328 мс |
| Один телефон заполнен до 1000, всего 8800 | Запрос на два телефона отклонён целиком; jobs/order/qsize неизменны, добавлено 0 | 1,006 мс |
| Ферма заполнена до 10 000 | Следующий запрос на два телефона отклонён целиком; тот же snapshot, добавлено 0 | 1,230 мс |
| 10 циклов «200 → cancel», затем 200 | Всего 2200 submitted; qsize после cancel: 199, затем девять раз 200; итоговые 200 IDs точно соответствуют последнему batch | весь churn 537,042 мс |

В churn дополнительно остаётся один CANCELLING worker, намеренно удерживаемый mock: итог ACTIVE=201, не 200. Все 41 worker-поток освобождены и завершены в finally. Настоящие submit, prepare/admission, Queue, worker, cancel и prune использованы; freeze, исполнение/ADB, registry, snapshots аккаунтов, очистка артефактов и запись завершений подменены. Временный DATA_DIR изолирован. Времена — один замер host Python-пути, **не SLA, не end-to-end HTTP/storage benchmark и не ёмкость реального оборудования**. Постоянные тесты дополняют эту проверку, но скрипт автоматически не запускается.
