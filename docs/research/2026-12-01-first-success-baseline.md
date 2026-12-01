# Первый подтверждённый результат: протокол сравнения

Дата аудита: 2026-12-01. Только чтение исходников, без браузера, ADB, сети и запусков. Время/действия пользователей НЕ измерены; утверждать «вдвое быстрее» пока нельзя.

## Версии и условия

A = чистый commit `3d814071f1309a0a0a38a3a3d448b3ab253e23c3`.
B = тот же HEAD + текущие незакоммиченные изменения; среди них новый `frontend/js/start.js`, трёхшаговый RD в `frontend/js/rundialog.js`, изменения AI wizard и durable AI draft. B нельзя обозначать одним HEAD: перед опытом сохранить локальный manifest SHA-256 исходников (tracked + untracked source, без data/env/logs) и diff; остановить дальнейшие правки либо повторно зафиксировать manifest. Не подменять A текущей версией с выключенной стартовой страницей.

Исходный RD уже имел preflight/trial/recovery. B добавляет шаги интерфейса; это наблюдение кода, не доказанное сокращение действий. Operations ledger совпадает в A/B (SHA-256 `ac461a933b762ad2f7d0c6c1ae9cc63ea06d85cc48a66e9abaf34b0a3296750a`).

Перед опытом: одинаковые два тестовых телефона, одинаковые ОС/экран/тестовая авторизация, версия приложения, набор сценариев, AI модель/настройки, сеть, viewport; ферма запущена и страница доступна, устройства ещё не подключены к ферме, разрешения отладки одинаково сброшены. Не включать установку приложения/провайдера в одну версию и исключать из другой. Никаких живых аккаунтов. Отдельная чистая тестовая история для каждой сессии, при сохранении журнала операций внутри сессии и повторов.

## Фиксированная задача

Текст задания: «Подключите два тестовых телефона, опишите задачу создания одного тестового черновика “Проверка” на каждом, проверьте на первом, выполните на остальных, убедитесь в сохранении обоих черновиков. При сбое повторите только неподтверждённое действие».

Предпосылка: один и тот же доступный обеим версиям тестовый сценарий/адаптер своей платформы с независимым чтением результата. `OwnTestPlatform` — клиент; тестового сервера в ферме нет. Доступность генерации такого сценария из описания также здесь не подтверждена. Пока стенд и путь describe→review→save не воспроизводятся в обеих версиях, этот benchmark **не готов**, заменять результат зелёным PASSED запрещено. Не устранять возникший разрыв руками молча: засчитать вмешательство/неуспех.

Две фиксированные сессии на версию: (1) без сбоя; (2) у второго телефона одна заранее заданная ошибка ДО submit второго черновика, после чего снять причину и повторить. Для восстановления uncertain провести отдельный тест: POST записан сервером, ответ потерян; повтор должен только reconcile, без второго submit. Не смешивать его время с основным безошибочным временем.

Для малого пилота: минимум 3 новых участника на каждую версию, одинаковое краткое задание без обучения конкретному UI; случайное распределение A/B. Один оператор, уже знающий A, не считается новичком для B. Это пилотная оценка, не статистическое доказательство для всех пользователей. Заранее фиксировать лимит 15 минут; незавершённые попытки показывать как неуспех/цензурирование, не исключать из отчёта.

## События и имеющиеся источники

| Событие | Достоверный источник / предел |
|---|---|
| session_start | Наблюдатель запускает монотонный таймер при выдаче задания на стартовой странице. В backend отсутствует. |
| connected | Первое наблюдение двух нужных online/enabled устройств через `/api/devices`; время обнаружения/poll, а не физического подключения. Ручные разрешения на телефоне считает наблюдатель. |
| description_submit, draft_ready, review_done, scenario_saved | Нужны клиентские метки/наблюдение. `/api/ai/draft`, draft status и review подтверждают обработку запроса, но не чтение пользователем и не корректность намерения. В B draft commands имеют inflight/result и время; в A нет того же полного контракта, поэтому основа сравнения — одинаковые внешние метки. |
| preflight_done | `/api/run/preflight` подтверждает проверку условий, не выполнение. |
| run_accepted | `/api/run` + `/api/run/commands/{cid}` подтверждают принятую команду и jobs; RunCommands хранит command/batch/job identities, но без timestamp. Это не бизнес-квитанция. |
| queued/started/terminal | `runner.Job.created_at`, `started_at`, `finished_at`, `status`; `/api/jobs/{job_id}`. |
| trial_verified, farm_released | Поле `trial` в job, отдельная пробная job; `/api/run/trial/{batch}/release`. PASSED/full_clean — качество выполнения, не подтверждение черновика. |
| intervention | `held_at`, `operator_actions`, `review_flags`, timeline + наблюдение. held_at сбрасывается, поэтому не восстанавливает все интервалы постфактум. |
| business_confirmed | `ctx.operation` → Ledger confirmed после независимого reconcile. Scope account/payload/revision/operation должен совпасть; adapter читает сохранённый результат. `operations.sqlite3.updated_at` — момент локального подтверждения, не время удалённой записи. Job.operations содержит state/external_id, без timestamp. |
| result_seen | Наблюдатель отмечает, что участник увидел подтверждение всех ожидаемых операций и верно объяснил итог. Backend receipt не доказывает, что пользователь увидел результат. |
| retry_requested/recovery_done | Наблюдение + новый job/command + сравнение множества logical operations/submit counters на тестовом сервере. |

Owning source: `backend/farm/devices/runner.py:68–198`, `backend/farm/api/scenarios.py:124–250`, `backend/farm/run_commands.py`, `backend/farm/operations.py:266–365`, `backend/farm/platform_receipts.py`; описание границ `docs/operation-receipts.md`, `docs/device-run-evidence.md`.

`device_run_evidence` хранит последний исход по device+bundle, не весь путь/клики и не бизнес-результат. Не экспортировать его целиком: внутри serial. Стандартные jobs/CSV/HTML также нельзя считать безопасным экспортом метрик: могут включать params/accounts/serial/logs.

## Подсчёт

- Основной elapsed = result_seen − session_start; включает думание, ошибки, очередь, AI и устройство. Отдельно first_receipt и all_expected_receipts; один успешный телефон не завершает задачу двух телефонов.
- Active = elapsed − сумма ОБЪЕДИНЕНИЯ наблюдаемых интервалов вынужденного ожидания. Раздельно waiting_ai, waiting_device/queue, waiting_network и human_decision. Не суммировать длительности параллельных jobs как wall time. `time_by_reason` (settle/wait_target/sleep/resolve/other) полезен только для внутреннего выполнения, не заменяет весь путь и время оператора. Backend wall timestamps не смешивать напрямую с browser performance.now.
- Manual actions: одна активация контрола click/tap/Enter; одна завершённая сессия ввода в поле (не каждый символ); один значимый scroll; одна внешняя операция телефона/кабеля. Повторные и ошибочные действия считаются. Навигация Tab отдельно как physical keystrokes, чтобы не объявлять клавиатурный маршрут бесплатным. Все критерии одинаковы A/B.
- Записывать total actions, navigation, input, recovery, phone/setup; отдельно число errors, help requests, operator interventions, skips/degraded и abandoned. Нельзя брать число обработчиков/кнопок из кода за фактическое число действий.
- Цель достигнута в пилоте, только если median elapsed_B ≤ 0.5×median elapsed_A И median manual_B ≤ 0.5×median manual_A при неизменных success criteria и без ухудшения completion rate/ошибок/дубликатов. Время recovery оценивать отдельно той же парой отношений. Публиковать n и каждый исход, не только медиану успешных.

## Повтор: существенное ограничение

`frontend/js/jobs.js:483–515 rerunFailedPlan` выбирает failed-телефоны и повторяет сценарий с теми же params. Это НЕ «только неуспешные действия». Для защищённых ctx.operation confirmed возвращается без повторной отправки, uncertain допускает только reconcile. Если сценарий содержит обычные side effects вне ledger, безопасности такого повтора нет. Task packages retry_eligible ограничено failed до scenario_entered; это другой контракт (`backend/farm/task_packages.py:493,620`). Измерять реальное число новых submit на тестовом сервере; завершённые действия не должны повторяться. Нажатие «повторить упавшие» само по себе критерий не выполняет.

## Минимальная инструментализация — предложение, не внедрено

Без нового экрана: opt-in локальный JSONL или наблюдательская таблица. Для начального baseline достаточно наблюдателя и существующих job/ledger данных. Если добавить события, только: session_start, connected_seen, description_submit, draft_ready, scenario_saved, preflight_done, run_accepted, trial_terminal, farm_released, job_terminal, business_confirmed_seen, result_seen, retry_requested + wait_start/end и action.

Allowlist строки: session_random_id, variant(A/B), source_manifest_digest, monotonic_ms, event enum, stage enum, action_kind enum, sequence, status enum, counts, duration_ms. Correlation — только локальные случайные порядковые aliases session/job/operation (например job_1), временная карта в памяти. Не выгружать prompt, source text, account, params, operation_id, external_id, command id, serial/device name/IP, URL, DOM text, screenshots, logs/errors, payload hash либо стабильный device hash. Backend export выдаёт только агрегаты/booleans/длительности, а не сырые dict. Запретить общий event payload и auto-capture.

Следующий шаг: зафиксировать manifest B и готовность одинакового тестового стенда/адаптера; затем провести наблюдаемый baseline A по этому заданию. До этого показывать «базовый замер не выполнен», а не проценты улучшения.
