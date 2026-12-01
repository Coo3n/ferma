# iPhone: осуществимость интеграции в ферму

Дата проверки: 30.11.2026. Статус: исследование и проект пилота; **поддержка iOS в продукте не реализована и на устройствах не проверена**. Код продукта не изменён. Установки, pairing, настройка устройств, запуск Appium/WDA/Simulator и обращения к аккаунтам не выполнялись.

## Решение

**Go для ограниченного пилота Appium + XCUITest + WebDriverAgent на одном физическом iPhone; no-go для объявления готовой поддержки iPhone или переноса всей Android-фермы без адаптации.** Это инженерная рекомендация по документации, не результат тестирования. Для первой проверки не требуется приватное приложение или backend пользователя: достаточно локального учебного приложения с кнопкой, текстовым полем, списком и экраном результата.

Maestro пригоден для отдельного пилота на iOS Simulator, но не выбран транспортом реального iPhone: официальная документация указывает поддержку iOS-симуляторов, а релиз 2.11.0 прямо сообщает, что физические iPhone не поддерживаются. [Maestro: платформы](https://docs.maestro.dev/get-started/supported-platform), [релиз 2.11.0](https://maestro.dev/blog/maestro-cli-2-11-0).

Учтены существующие `.ux/execution-research-2026-11-30.md` и `.ux/automation-product-research-2026-11-30.md`: не дублируем запись, очередь, проверки результата и разбор ошибок. Эти исследования не подтверждают поддержку iOS; их выводы о неизмеренной пропускной способности оборудования сохраняют силу.

## Что проверено локально

| Проверка без изменения конфигурации | Наблюдение | Что этим не установлено |
|---|---|---|
| `xcode-select -p` | `/Applications/Xcode.app/Contents/Developer` | Готовность подписывания и доверие телефона |
| `xcrun --find xcodebuild`, `simctl`, `devicectl` | Все три инструмента найдены внутри выбранного Xcode | Наличие подключённого iPhone или запущенного симулятора |
| `xcrun xcodebuild -version` | Xcode 27.2, build 27B52 | Совместимость с неизвестной версией iOS телефона |
| `xcrun xcodebuild -showsdks` | iOS SDK 27.2 и iOS Simulator SDK 27.2 перечислены | Наличие установленного Simulator runtime: SDK и runtime — разные зависимости |
| `command -v appium`, `command -v maestro` | Путь не найден в текущем shell | Отсутствие пакетов во всех окружениях компьютера |

`-showsdks` завершился с кодом 0, но сообщил предупреждения о FSEvents и чтении cache directory. Они не доказывают поломку Xcode и не проверялись запуском сборки. Сертификаты, Apple Account, provisioning profiles, pairing records и содержимое пользовательских приложений не читались. Список устройств не запрашивался, чтобы не инициировать сервисы обнаружения; статус физического iPhone и simulator runtime — **не проверено**, а не «нет».

## Документированные условия и ограничения

### Реальное устройство, USB и Wi-Fi

Для WDA на реальном устройстве нужны pairing/trust, разрешённый Developer Mode (iOS 16+), UI Automation и подписанное приложение WDA с действительным provisioning profile. Developer Mode требует подтверждений на устройстве и перезапуска; это отдельная подготовка оператора. Appium также документирует автоматические изменения параметров клавиатуры при создании сессии, поэтому сессия не является чистым чтением устройства. [Appium: подготовка](https://appium.github.io/appium-xcuitest-driver/latest/device-preparation/), [Apple: Developer Mode](https://developer.apple.com/documentation/xcode/enabling-developer-mode-on-a-device).

Бесплатный Apple Account может использоваться для ручного подписывания WDA; описанная Appium автоматическая настройка provisioning предназначена для платного Developer Account. Наличие Xcode не означает наличие подходящей подписи. Истёкший/отозванный профиль должен давать понятное состояние «Нужно обновить подпись», а не бесконечную переподготовку. [Appium: provisioning](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/provisioning-profile/).

USB — первый транспорт пилота. Сетевой доступ — отдельный проверяемый режим. В текущей документации Apple беспроводное первичное pairing через Device Hub требует iOS/iPadOS 27+ и общей Wi-Fi сети; для более старых версий указан кабель. Это не равнозначно утверждению, что все старые paired устройства вообще не могут работать по сети. [Apple: pairing](https://developer.apple.com/documentation/xcode/managing-your-simulated-and-physical-devices-in-device-hub).

Appium документирует wired/wireless устройства через `usbmuxd` и рекомендует Remote XPC tunnel для iOS 18+. Выбор tunnel/fallback фиксируется при старте сессии; изменение подключения требует проверки и зачастую новой сессии. Для iOS 27+ запуск предустановленного WDA требует tunnel. Не переносить Android-кнопку `adb tcpip` на iPhone. [Appium: Remote XPC](https://appium.github.io/appium-xcuitest-driver/latest/guides/remotexpc-tunnels-real-devices/).

Версии необходимо закрепить совместным набором macOS/Xcode/iOS/Appium/driver/WDA. Например, текущая таблица указывает для iOS 27 минимум XCUITest driver 11.1.2 / WDA 14.1.1, но это не универсальный рецепт установки: driver 10–12.22.8 соответствует Appium 3, driver 13+ — Appium 4; нужно проверить пересечение всех диапазонов для выбранного телефона. В документации есть ограниченная поддержка немаковых хостов; для первого пилота выбирается уже установленный Mac/Xcode. [Appium: матрица требований](https://appium.github.io/appium-xcuitest-driver/latest/getting-started/system-requirements/).

### Simulator не заменяет физический iPhone

Apple прямо предупреждает, что симулятор не воспроизводит все аппаратные возможности и производительность устройства. Успешный сценарий на симуляторе подтверждает только этот сценарий на соответствующей simulator-сборке. Он не доказывает работоспособность App Store-приложения, камеры, мобильной сети, аккаунта, серверного допуска или двадцати реальных телефонов. Для учебного приложения нужны отдельные сборки под simulator и device; наличие iOS SDK не подтверждает установленный runtime. [Apple: запуск на simulated/physical devices](https://developer.apple.com/documentation/xcode/running-your-app-on-simulated-or-physical-devices).

### Экран, жесты, приложения, аккаунты и файлы

| Функция | Документированная возможность | Граница первой реализации |
|---|---|---|
| Tap, double tap, long press, swipe/drag | XCUITest driver предоставляет mobile gesture commands и W3C Actions | Пересчитывать координаты из нормализованных 0..1 в систему координат iOS; учитывать orientation, размеры screenshot и viewport. Не копировать Android keycodes. [Жесты](https://appium.github.io/appium-xcuitest-driver/latest/guides/gestures/) |
| Скриншот, дерево UI | Команды screenshot, source, element lookup доступны в driver | Дерево iOS требует собственного преобразования. Label/value/accessibility identifier не являются Android resourceId/text/package. Изображение не гарантирует доступность элемента в дереве. [Команды](https://appium.github.io/appium-xcuitest-driver/latest/reference/commands/) |
| Live preview | WDA предоставляет MJPEG с настройкой частоты/качества и forwarding для real device | Начать с одного зрителя; измерить задержку. Финальное evidence брать свежим запросом, а не произвольным последним кадром preview. [MJPEG](https://appium.github.io/appium-xcuitest-driver/latest/guides/mjpeg/) |
| Launch, activate, terminate, state | XCUIApplication поддерживает жизненный цикл приложения; activate не завершает уже запущенный экземпляр | Использовать bundle ID, отдельно определить семантику stop-first; не обещать Android activity, force-stop или очистку recents. [XCUIApplication](https://developer.apple.com/documentation/xcuiautomation/xcuiapplication), [activate](https://developer.apple.com/documentation/xcuiautomation/xcuiapplication/activate()) |
| Аккаунты | Существующая ферма хранит реквизиты и привязку к serial; это свойство её кода | Переносима привязка аккаунта к device ID. Успешная привязка не доказывает вход в приложение. Не обещать клонирование приложений, изолированные «пространства», перенос cookies/Keychain или обход 2FA. Пилот использует вымышленные данные учебного приложения |
| Передача файлов | Appium документирует app containers; на real device базовый разрешённый путь — Documents приложения с `UIFileSharingEnabled` | Не переносить `/sdcard`, DCIM и произвольный файловый браузер. Сначала только разрешённый Documents учебного приложения, с upload/download и сравнением хеша. Отсутствие доступного контейнера — unsupported, не пустой каталог. [File Transfer](https://appium.github.io/appium-xcuitest-driver/latest/guides/file-transfer/) |

В официальном troubleshooting описаны overlay автоматизации и возможный запрос passcode/Touch ID при новой сессии на real device. Это эксплуатационные условия, не основание отключать защиту или скрывать автоматизацию. Полностью автономное восстановление после блокировки/перезапуска не заявляется. [Appium: ограничения](https://github.com/appium/appium-xcuitest-driver/blob/master/docs/troubleshooting/index.md).

## Минимальная архитектура: сохранить продуктовые API, разделить транспорт

Ниже проект, а не внедрённый слой. Проверены актуальные файлы worktree: `backend/farm/api/{devices,screen,files,accounts,scenarios}.py`, `devices/{registry,runner}.py`, `control/{__init__,input}.py`, `streaming/frames.py`, `context.py`.

| Точка фермы сегодня | Нужное изменение для пилота |
|---|---|
| `Registry.refresh_once`, `Device.online/network/to_dict`: ADB state, serial, u2 health | Ввести platform (`android`/`ios`), device kind (`physical`/`simulator`), transport и непрозрачный стабильный ID. Discovery iOS отдельно от ADB. Сохранить прежние Android serial без миграции; iOS ID выделить отдельным namespace. Не выводить USB из отсутствия двоеточия в ID |
| `GET /api/devices`, `/{serial}` | Возвращать capability map со статусами supported/unsupported/unknown и причиной. Разделить discovered/paired/automation-ready; подключённый кабель сам по себе не означает готовность WDA |
| `POST /api/devices/{serial}/action`, `screen.ACTIONS`, `control.*` | Небольшой `DeviceAdapter`: geometry, tap/hold/swipe/text, capture, hierarchy, app-state/activate/terminate. Android adapter вызывает существующий код; iOS adapter — локальный Appium session manager. Не запускать ADB fallback для iOS |
| `GET .../frame`, `/stream`, `/screenshot`, `/inspect`, `/hierarchy` | Отдельный iOS capture/tree provider за текущими endpoint. Сохранить `FrameSource` lifecycle, кеш и отмену; добавить timestamps/epoch наблюдений. `/inspect` сейчас последовательно снимает дерево и кадр: не называть это строгой атомарностью, измерять временной разрыв |
| `DeviceContext`, runner, recorder, preflight | Пилотный набор шагов только через adapter. `ctx.d`, shell, Android selectors, `grant`, APK, activities блокировать preflight до enqueue; Android-сценарии не помечать кроссплатформенными. Runner также вызывает capture/logcat напрямую — одного adapter в ручном управлении недостаточно |
| `GET/POST .../fs/*`, `files.ROOT=/sdcard` | В первом пилоте выключить существующий файловый интерфейс на iOS. Позже добавить контейнерный API с bundle ID и относительным путём, отдельной валидацией и лимитами |
| `/api/accounts`, `ctx.account`, account binding guards | Переиспользовать модель учётных записей и проверки актуальности привязки. Поле `platform` здесь означает сервис (`vk`, `tiktok` и т. п.), поэтому не переименовывать его в ОС; ОС хранить у устройства |
| `/tcpip`, `/prepare`, `/scrcpy`, `/logcat`, capabilities/readiness | Android-операции явно unsupported для iOS. Отдельный iOS readiness: trust/developer mode/WDA/session/driver compatibility. Не подставлять Android Play Integrity, root, SELinux и battery temperature фиктивными значениями |

Session manager: один владелец управления на устройство, bounded startup timeout, отмена, очистка завершённой сессии и инвалидация кадров при разрыве. Appium/WDA endpoint остаются локальными, браузер работает через авторизацию фермы. Для нескольких устройств нужны раздельные UDID, WDA/MJPEG ports и derivedDataPath; это документированная возможность параллельности, не доказательство ёмкости хоста. [Appium: параллельные сессии](https://appium.github.io/appium-xcuitest-driver/latest/guides/parallel-tests/).

## Конкретная проверка go/no-go

Все результаты ниже **ещё не получены**. Числа — предложенные критерии пилота, а не обещанная производительность. Сначала один USB iPhone, затем отдельно Wi-Fi и simulator. Никаких публикаций, реальных аккаунтов или внешних бизнес-операций.

1. **Готовность:** зафиксировать версии, transport, время старта WDA и срок/статус подписи без выгрузки ключей. Оператор проходит стандартные pairing/Developer Mode/signing. Три новых сессии должны успешно открыться; отдельно записать все ручные действия. Если совместимого набора или подписи нет — `blocked_setup`, не «iPhone не поддерживается вообще».
2. **Управление:** учебный flow «открыть приложение → ввести `Тест 123` → нажать → прокрутить → подтвердить точный текст → terminate/activate». 20 повторов, 20 правильных результатов, ни одного ошибочно зелёного итога. Отдельно portrait/landscape, длинное нажатие и очистка поля. Предложенный бюджет p95 обычного действия с проверкой — 2 с; превышение требует разбора, а не скрытого снижения проверок.
3. **Evidence:** для каждого повтора сохранить безопасный результат, свежий screenshot, нормализованное дерево, версию flow, timestamps и фактический app state. Отрицательный случай с отсутствующим ожидаемым текстом обязан завершиться неуспехом. Несопоставимые дерево/кадр или неопределённый app state не считать успехом.
4. **Разрыв и отмена:** на учебном flow проверить отсоединение кабеля и отмену в середине ожидания. Неизвестный исход действия отображать явно; после reconnect новый session, старые команды не воспроизводить автоматически. Предложенный бюджет перехода в понятную ошибку/остановку — 10 с. Потеря связи не должна превратиться в выполненную задачу.
5. **Файлы:** только если capability подтверждена — передать небольшой тестовый файл в Documents учебного приложения и получить тот же хеш обратно. Отказ контейнера должен быть явным. Неуспех этого теста блокирует только обещание file transfer, а не доказанные tap/capture.
6. **Wi-Fi:** после USB повторить те же проверки без кабеля в разрешённой конфигурации pairing, отдельно зафиксировать разрыв сети. USB pass не выдаёт Wi-Fi pass. Simulator имеет собственный отчёт и не повышает статус real device.
7. **Два устройства:** только после одиночного прохода выполнить параллельно разные тексты/счётчики на двух iPhone. Ни одной команды, кадра или account binding от соседнего устройства; сравнить p95 с одиночным запуском. До этого не обещать массовое управление и тем более 20 iPhone.

**Go для ограниченного выпуска**: пройдены пункты 1–4 на физическом устройстве, корректны capability/preflight и все отрицательные случаи; разрешены только проверенные функции/версии/транспорт. **No-go**: ложный успех, команда не тому устройству, утечка реквизитов в артефакты, неограниченное зависание или требование неподдерживаемой Android-функции. Экранная проверка учебного приложения не подтверждает допуск сторонним сервисом; без его независимых данных `server_acceptance` остаётся unknown.

## Следующие действия

1. Подготовить отдельный локальный harness и учебное приложение, закрепить версии зависимостей по выбранной iOS; ничего не добавлять в Android startup path.
2. Выполнить USB-пилот с журналом измерений. До него оставить продуктовую надпись «iOS: исследование», без активной кнопки подключения и выдуманного списка устройств.
3. При проходе — adapter и capability preflight узким изменением; затем Wi-Fi, файлы и масштабирование как независимые этапы. Учебного приложения достаточно для инженерной проверки; приватный backend пользователя не является предварительным условием.
