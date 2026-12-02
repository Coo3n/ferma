# Следующие возможности фермы после автопаузы

Проверено read-only 02.12.2026 на `63cb86f`. Это ранжированные предложения, не реализованные возможности и не измеренная экономия. Устройства, аккаунты, модели и серверы не запускались. Изменён только этот документ. Последующий пользовательский feedback о Telegram имеет приоритет над этим roadmap.

## Что уже есть и не предлагается заново

Есть opt-in автопауза пакета после трёх подтверждённых одинаковых ошибок, сохранение never-started остатка, явный Continue с теми же IDs; bounded attempt ledger и точная связь service outcome с job; диагностические карточки с перепроверкой; readiness с пулом 4, дедлайном 20 с, кешем 30 с и connection epoch; account binding, power guard, APK library/ensure_app, восстановление uiautomator и receipt recovery. Проверены owning modules и документы `package-series-pause.md`, `ordinary-run-readiness.md`, `diagnostic-followups.md`, `environment-requirements.md`.

## 1. Подготовить приложения прямо из задачи

**Рекомендация для следующей самостоятельной продуктовой фичи:** сохранить выбранные строки и параметры, показать «на двух телефонах нужна сборка 42», выполнить разрешённую подготовку и вернуть к той же пробе. Это развитие уже описанного, но по-прежнему не реализованного кандидата `2026-12-01-apk-preparation-current.md`, а не новая идея с нуля.

**Первичный аналог:** AWS Device Farm связывает run с конкретной сборкой и выбранными устройствами; auxiliary apps устанавливаются до теста. Custom test spec разделяет install/pre_test/test/post_test. Это пример разделения подготовки и выполнения, не подтверждение предлагаемой нами crash semantics. [Runs](https://docs.aws.amazon.com/devicefarm/latest/developerguide/test-runs.html), [Test spec](https://docs.aws.amazon.com/devicefarm/latest/developerguide/custom-test-environment-test-spec.html).

**Точный gap:** `apklib.py` хранит один изменяемый `<package>.apk`; `add` заменяет его, `install` читает актуальный путь после ожидания semaphore. `api/apks.py` не связывает APK с task manifest. `environment_requirements.evaluate_requirements` лишь советует выбрать нужную versionCode. `control/apps.py::install` по умолчанию выдаёт permissions через `-g`. Existing `ensure_app` внутри сценария не является immutable preflight планом.

**Минимальный законченный scope:** один собственный тестовый APK, существующие selected rows; immutable SHA256 copy + plan fingerprint, serials/account bindings/requirements revision, явный diff и apply. Только отсутствующее приложение или совместимое обновление; никакого uninstall/clear-data/downgrade/неявной выдачи разрешений. Durable applying до ADB install; после timeout/restart только bounded read-only reconcile, не повтор установки. Не называть versionCode доказательством exact APK: при недоступном digest сохранять unknown. Не запускать бизнес-сценарий автоматически.

**Owning files:** `apklib.py`, `apkinfo.py`, `task_packages.py`, `task_assets.py` как образец immutable bytes, новый preparation store/service, package API и существующая readiness карточка. Сложность средняя–высокая: главное — immutable artifact lifetime, signature/update compatibility и честный unknown.

**Приёмка (цели, не результаты):** fixture 6 телефонов (3 готовы, 2 требуют установки, 1 offline): ровно 2 install, ноль вне плана и ноль при replay; crash после install до receipt не повторяет install. Ноль повторного выбора устройств/ввода параметров. Измерить операторские действия против текущего пути; целевой выигрыш ≥50%, wall time установки оценивать отдельно.

## 2. Сначала подтвердить готовность Android после подключения

**Первичный аналог:** Tradefed различает ADB ONLINE, checking_availability и доступность для allocation. ONLINE сам по себе недостаточен. [Device detection](https://source.android.com/docs/core/tests/tradefed/architecture/device-manager/device-detection).

**Точный gap:** `devices/registry.py::refresh_once` обновляет online/token и опрашивает power/resources; `Device.available/start_block_reason/acquire` учитывают offline, enabled, power, rest, busy. Проверки boot completed/package-manager availability нет. `run_recommend.py` предпочитает свободный ready без истории технических сбоев. Connection epoch уже реализован; повторно предлагать его нельзя. `control/diagnostics.py::dump_robust` уже лечит uiautomator, поэтому ещё одна автоматическая перезагрузка сервиса не нужна.

**Scope:** bounded read-only gate на новом connection token: завершение загрузки и доступность Android package service; `checking / ready / unavailable / unknown`, наблюдение привязано к token. Не сканировать весь парк каждые N секунд; ограниченный общий пул, не более одного inflight на token, явная перепроверка после исчерпания бюджета. Не делать reboot/clear/adb-server restart автоматически. App-step failure не означает неисправность телефона.

**Owning files:** registry, device_readiness, run_recommend, package preflight и карточка телефона. Сложность средняя: надо отличить временное ожидание до начала от terminal failure, сохранить pending IDs и не блокировать соседние serial.

**Приёмка:** в synthetic connect→ADB online→boot incomplete→ready последовательности ноль scenario starts до ready; старый probe после смены token не допускает устройство; 40 устройств не превышают установленный пул/очередь; неисправное одно не тормозит 39. На hardware отдельно измерить время от физического подключения до первого успешного старта и ложные блокировки. Это техническая готовность, не Play Integrity/авторизация/допуск сервиса.

## 3. Явный серверный допуск по условиям задачи

**Первичный аналог:** Tradefed выбирает устройство по требуемым свойствам, AWS DeviceFilter участвует в ScheduleRun и допускает OS_VERSION/AVAILABILITY. Это аналог декларативного выбора, не доказательство exact app version у этих продуктов. [Tradefed allocation](https://source.android.com/docs/core/tests/tradefed/architecture/device-manager/device-allocation), [AWS DeviceFilter](https://docs.aws.amazon.com/devicefarm/latest/APIReference/API_DeviceFilter.html).

**Точный gap:** `environment_requirements.py` прямо advisory; `ordinary-run-readiness.md` прямо исключает server-enforced authorization. Package manifest сохраняет requirements, но `package_series_preflight.py::check_row` проверяет registry/account contracts, а не требования API/versionCode. `compatibility_environment.capture_run_environment` снимает факты с ограниченным бюджетом и не блокирует исполнение при mismatch/unknown. Очередь может стартовать позже предпускового измерения.

**Scope:** отдельный opt-in «Запускать только при подтверждённых условиях», сначала пакет и только min_api/явные package+versionCode. Fresh bounded observation под владением устройства непосредственно перед staging/module.run; mismatch/unknown сохраняет не начатый остаток с причиной и явной перепроверкой. Нельзя автоматически считать отсутствие emulator hints физическим устройством, повышать receipt до authorization или брать matched из другой версии/epoch. Нужен отдельный read-only preparation phase: нельзя переименовать уже начатое действие в never-started.

**Owning files:** environment_requirements, device_readiness/compatibility_environment, runner pre-action boundary, task_packages/series store и существующий requirements UI. Сложность средняя; без новых зависимостей, но lifecycle migration обязательна.

**Приёмка:** version42 на preview→41 перед start не вызывает staging/run; timeout и changed connection тоже не дают старт. Unchanged matched не дублирует измерения в одном guard pass. Сохранены IDs, параметры, отмена и admission после рестарта. Измерить предотвращённые несовместимые старты, число ручных повторов и дополнительный p95 preflight, а не обещать нулевую задержку.

## 4. Видимый бюджет выполнения и зависания

**Первичные аналоги:** Marathon показывает отдельный `testOutputTimeoutMillis` в официальном Gradle plugin; Temporal различает activity deadline/heartbeat и прямо предупреждает: timeout сам по себе не останавливает выполняющийся код, поэтому новый retry может идти одновременно со старым. [Marathon plugin](https://github.com/MarathonLabs/marathon-gradle-plugin), [Temporal failure detection](https://docs.temporal.io/encyclopedia/detecting-activity-failures).

**Точный gap:** `runner._execute` ограничивает ожидание устройства 120 с, есть HOLD_TIMEOUT и локальные ADB/selector timeouts. `DeviceContext.check_cancel` кооперативный; `ctx.budget` считает дневные действия, а не время. Общего deadline/progress heartbeat вокруг произвольного `sc.module.run` нет. Текущие retry/recovery в `control/diagnostics.py` имеют delays/счётчики внутри функции, но это не единый пользовательский контракт «попытка i/N, осталось T, что сейчас проверяется».

**Scope:** сначала recorded flows и поддерживаемые bounded operations: общий deadline, structured progress (phase/attempt/max_attempts/next_check_at/deadline_at) без сырых selector/credentials. Один бюджет на действие и его read-only recovery, показ в текущем job/hold UI. Задержка не объявляется ошибкой по отсутствию текста логов. После deadline просить cooperative cancellation и сохранять неизвестность внешнего результата; не освобождать device lease до фактического завершения исполнителя и не запускать дубликат.

**Owning files:** runner, context, control/diagnostics, stepflow, Job.to_dict и текущая карточка выполнения. Сложность средняя для recorded flows; высокая для гарантированного hard-stop arbitrary Python: потоки безопасно убить нельзя, потребуется отдельная процессная архитектура. Не обещать hard timeout текущему thread runner.

**Приёмка:** каждый retry отображает номер/лимит/остаток общего бюджета; fake monotonic clock доказывает суммарный предел, cancel не начинает новый retry, unknown external action не повторяется. Hung arbitrary Python остаётся явно неостановленным и не отдаёт lease второму job. Метрика — время до понятного статуса и число ручных открытий логов/повторных нажатий, не количество добавленных таймеров.

## Выбор

Для самостоятельного следующего product increment рекомендую №1: он убирает доказанно разорванный путь «увидел несовпадение → нашёл APK → выбрал устройства заново → установил → вернулся к задаче». Это оценка по коду и структуре действий; частоту проблемы и фактическую экономию ещё надо измерить. №2 — более узкий reliability increment; №3 дополняет preparation, но не заменяет её; №4 особенно актуален для нового пользовательского feedback о непрозрачных повторах Telegram и может получить приоритет как конкретное исправление текущего пути.

Не предлагаются автоматическое повторение неизвестных публикаций, произвольные reset/clear-data, ротация аккаунтов/прокси, spoofing или перенос внешних test-runner dependencies в продукт. Источники используются как архитектурные примеры; их маркетинговые обещания производительности на нашу ферму не перенесены.
