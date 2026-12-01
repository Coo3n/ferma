# Текущий аудит подключения устройств

Проверено 2026-12-01, репозиторий `/Users/hlamov.ilya/android-farm_final`, HEAD `0504df7`. Read-only исследование исходников и официальной документации. Реальные ADB-команды, запросы к телефонам, запуск приложения/сервисов, pairing, изменения настроек и staging не выполнялись. Репозиторий не изменён. При начале был untracked `docs/audits/2026-12-01-product-journey.md`.

## Один приоритет: завершить путь подготовки Wi-Fi до ввода адреса (P1)

Подтверждённый пробел: `frontend/js/device-connect.js:181–200` даёт только USB и сеть, а сетевой режим сразу предлагает адрес с примером `192.168.1.50:5555`. Текст `frontend/strings/ru.json:63` честно ограничивает его уже настроенным сетевым ADB, но не объясняет пользователю первого Android 11+ wireless-подключения, где и на каком компьютере подготовить pairing и какой адрес потом вводить. В коде ADB/API нет специализированного pairing или mDNS discovery. Пользователь с открытым экраном pairing телефона остаётся без следующего шага и может сохранить pairing endpoint как постоянный target. Backend затем будет повторно пробовать его через connect watchdog. Это вывод о доступном UI-пути, а не наблюдённый сбой реального телефона.

### Ограниченная реализация

Добавить в существующий network helper раскрываемый блок «Подключаете по Wi-Fi впервые?» и явные маршруты подготовки без новых backend endpoint и без автоматического изменения телефона:

1. «Android 11+ — беспроводная отладка»: одна сеть с **компьютером, на котором работает сервер фермы**, включить Wireless debugging на телефоне; выполнить первичное сопряжение в Android Studio на этом компьютере (ссылка на официальную инструкцию). Чётко: «Сопряжение здесь пока не выполняется. Код сопряжения в эту форму не вводите». После подготовки — «Проверить обнаруженные устройства» существующим GET `/api/connection/status` и GET `/api/devices`; показывать обнаруженные ADB-устройства без фильтра по пустому адресу, включая mDNS serial. Если устройства нет — оставить неподтверждённое состояние и предложить вернуться к подготовке, а для уже настроенного подключения — форму адреса с явным портом подключения. Не подставлять 5555 для современного wireless guidance.
2. «Сетевой ADB уже настроен»: нынешняя форма и сохранённые targets, с явной пометкой «адрес подключения, не адрес сопряжения». Существующее поведение legacy 5555 можно оставить только в этом явно выбранном режиме.
3. Короткая справка о USB-first legacy подключении без запуска `tcpip`; ссылка на уже существующий отдельный инструмент либо документацию. Эмулятор: «Запустите Android-эмулятор на компьютере фермы и проверьте обнаруженные устройства». Запуск AVD не реализовывать в этом изменении.

UI contract: локальные preparation states `choose_path → prepare_external → observe → observed_ready / observed_not_ready / scan_failed`. `prepare_external` никогда не считается результатом подключения. Scan error отдельно от успешного пустого списка. Кнопка открытия доступна только при текущем `scan_ok`, ADB `state=device` и совпадающем `online=true` в registry (нынешний `dcReady`). Не заявлять, что это уже проверенная готовность сценария или полная загрузка ОС. Открытие справки/выбор ветки не выполняет POST; только существующая явная кнопка сетевого подключения сохраняет target/соединяется. Stale response guard сохраняется при смене веток и закрытии модального окна.

Это закрывает отсутствующий пользовательский шаг, **но не реализует встроенный pairing**. Встроенный pairing — отдельная будущая работа с transient secrets, timeout/error taxonomy, явным consent и аппаратной проверкой; не включать её в небольшой UI-патч.

## Что уже подтверждено кодом

- USB helper: три шага (кабель, USB debugging, подтверждение), ручной scan, состояния unauthorized/offline/registry_wait, ошибки scan отдельно от пустого списка. `frontend/js/device-connect.js:23–28,78–102,142–173`.
- `dcReady` не доверяет только ответу POST «connected»: нужны наблюдение и registry. Есть session/request guards и тесты stale replies. `backend/tests/test_device_connect_js.py` — просмотрен, в этой проверке не запускался.
- Сеть: `backend/farm/api/network.py` добавляет target, пытается соединить, refresh/settle. `backend/farm/devices/network.py:205–229` manual connect сначала disconnect, затем connect; это операция изменения подключения, не диагностика. Фоновый watchdog `:231–272` повторяет подключения с backoff.
- Discovery registry принимает результаты общего `adb.list_devices`, без ограничения только USB: `backend/farm/devices/registry.py:303–355`. Поэтому запускаемый извне Android-эмулятор может быть замечен ADB-путём; само по себе это не доказательство совместимости сценариев с эмулятором.
- `backend/farm/api/devices.py:92–119` содержит отдельный legacy tcpip endpoint. Он не эквивалентен современному wireless pairing.
- `docs/ios-feasibility.md:3` уже прямо указывает, что iOS не реализован и не проверен. Не дублировать отчёт пилота новым обещанием готовой iPhone-интеграции.

## Сверка с официальными источниками

Android: USB требует включения USB debugging и подтверждения ключа на разблокированном устройстве. Современный Wi-Fi для телефонов Android 11+ требует одной сети и предварительного pairing через QR/code; после pairing всё равно проверяется фактическое соединение. Legacy workflow использует начальный USB и tcpip. ADB перечисляет эмуляторы, а `state=device` не гарантирует завершённую загрузку ОС. Источник: [Android Developers, ADB](https://developer.android.com/tools/adb), разделы Enable adb debugging, Connect to a device over Wi-Fi, initial USB, Query for devices. Текущая страница также содержит новые версии Wi-Fi; их не переносить в product requirement без проверки используемого SDK/ОС.

iPhone: подходящий кандидат для отдельного пилота — Appium XCUITest/WebDriverAgent. Требуются совместимые OS/Xcode/driver/WDA, доверие устройства, настройка Developer Mode, подготовка WDA/provisioning; Appium может менять настройки клавиатуры при создании сессии, поэтому такая проверка не read-only. Источники: [Appium requirements](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/system-requirements/), [Appium device setup](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/device-setup/), [Apple Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device.md). Из этих документов не следует готовность существующего Android backend работать с iPhone.

## Проверки ограниченной реализации без устройств

- JS mock API: открытие справки и переключение preparation веток не вызывают POST, pair/tcpip/restart; явный scan выполняет только существующие GET.
- Fixtures: USB serial, emulator-5554 и mDNS `adb-…._adb-tls-connect._tcp` отображаются в prepare scan; никакого ложного сопоставления mDNS serial и IP:port. В открытом legacy network-target режиме существующий фильтр по target сохраняется.
- Fixtures: error vs empty, unauthorized/offline, ADB device без registry, registry offline, ready; Open доступен только в последнем случае.
- Deferred promises: закрытие/смена ветки/адреса игнорируют устаревшие ответы. Нет потерянного фокуса, ввод не очищается при обычном раскрытии справки.
- UI mock через браузер: узкий экран, длинный serial, клавиатура и aria-expanded для disclosure; все переходы и next step видимы без hover.
- Запустить существующие targeted `test_device_connect_js.py` и `test_connection_status.py` после просмотра fixtures, подтверждающего отсутствие реального ADB; расширить первый только семантическими новыми cases. Полный suite не требуется для такого патча.

## Не проверено

Наличие/версии Platform Tools на текущем хосте, доступность USB/Wi-Fi телефона, pairing и порт на устройстве, mDNS в сети, реальные reconnect/background retry, физический Android/эмулятор в текущем запуске, iPhone/Xcode/WDA и действия сценария. В этом аудите не запускались даже mock tests: это исследование исходников и документации, а не отчёт о прохождении реализации.
