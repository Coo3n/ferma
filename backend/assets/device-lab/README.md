# Device Lab 0.2 · session verification v2

Диагностическое Android-приложение, Android 8.0+ (min SDK 26, target 35). Отладочная сборка для явных тестов пользователя. Не скрывает root, не внедряет касания, не запускает accessibility service. Наблюдения не определяют «человек или бот».

## Режимы и формат

Обычный запуск — локальный отчёт v1. Действие `dev.farmlab.probe.SESSION` открывает **новую** серверную сессию и удаляет предыдущие измерения и `files/report.json`:

- `session_id`: `[A-Za-z0-9_-]{1,128}`;
- `challenge`: 43 символа base64url без padding, декодируются в 32 байта;
- `request_hash`: 43 символа base64url SHA-256, вычислены сервером;
- необязательно `cloud_project` — положительный номер Google Cloud;
- необязательно `network_url` — настроенный HTTPS URL и `network_token` — временный токен.

Вызов осуществляется существующим инструментом фермы. Действие `dev.farmlab.probe.EXPORT` либо кнопка сохранения пишет `files/report.json` атомарно после завершения Keystore, Integrity и сетевой пробы. Пока подготовка не закончена, файла может не быть. Если Activity/процесс уничтожены, прежние измерения не восстанавливаются. Каждая новая SESSION сбрасывает данные, даже если передан тот же ID.

Формат v2: `schema_version`, `session_id`, `challenge`, `payload` (точная JSON-строка), `signature` (base64 DER ECDSA), `certificate_chain` (полная цепочка base64 DER, leaf первым). В payload повторяются ID, challenge и request_hash. Подпись SHA256withECDSA над UTF-8 строкой:

```
session_id + "\n" + challenge + "\n" + lowercase_hex(SHA256(payload_utf8))
```

EC P-256 ключ генерируется в Android Keystore с декодированным challenge сервера. Если аттестация недоступна, приложение может создать ключ без attestation extension: `keystore.attestation_status=unavailable`. Такой отчёт подписан, но **не доказывает аппаратное доверие**. Сервер обязан независимо проверить цепочку, challenge, подпись, пакет, сертификат APK, boot state и уровень защиты. Ключ удаляется при сбросе/завершении Activity; оставшиеся после аварийного завершения тестовые ключи удаляются при следующем запуске. Приватный ключ устройства не экспортируется.

## Измерения и ограничения

До 240 последних MotionEvent и 600 последних сэмплов: акселерометр, гироскоп, магнитометр и optional rotation vector. `touch_event_count`/`sensor_sample_count` — полные счётчики; массивы — ограниченные последние наблюдения. MotionEvent `event_time_ms` использует uptime. Для сопоставления с `SensorEvent.timestamp` записывается `event_elapsed_ns` через приблизительное преобразование uptime → elapsed realtime; отмечены миллисекундная квантованность и погрешность последовательного чтения часов. Сохраняются `capture_start_elapsed_ns`, `capture_end_elapsed_ns`, `session_elapsed_ms`.

Снимок окружения — доступные локальные признаки, без утверждения об отсутствии вмешательства. Геолокация запрашивается только после нажатия кнопки и разрешения Android; ожидание не более 20 секунд. Координаты остаются в отчёте на устройстве до явного чтения/копирования пользователем или инструментом фермы. Сетевая проба их не получает.

Play Integrity Standard использует настоящий SDK **1.6.0**, `prepareIntegrityToken(cloudProjectNumber)` и `request(requestHash)`. Ожидание ограничено 65 секундами. Токен хранится только в локальном отчёте для передачи серверному декодеру; приложение его не трактует. Без номера проекта — `not_configured`; ошибки/тайм-аут — `unavailable`. На sideload/debug APK успешный вердикт Google не гарантирован: нужен настроенный проект и политика сервера. [Официальный протокол Standard](https://developer.android.com/google/play/integrity/standard).

Сетевая проба отправляет исключительно `POST {"token":"..."}` на **переданный HTTPS URL**, ждёт `{"receipt":"opaque signed string"}`. Системная TLS-проверка включена; доверенные сертификаты/HostnameVerifier не подменяются. HTTP и переходы по редиректам запрещены. Connect/read timeout — по 10 секунд, дополнительный бюджет чтения тела — 15 секунд. Ответ ≤32 KiB, receipt ≤16K символов. Receipt лишь сохраняется для серверной проверки. Без конфигурации — `not_configured`, недоступность — `unavailable`.

Межсессионные async callbacks отсекаются по generation. Envelope ограничен 512 KiB, исходный payload — 384 KiB, Integrity token — 64 KiB, цепочка — 16 сертификатов до 32 KiB каждый (дополнительно действует общий предел envelope). При ошибке подписи серверный режим не выдаёт v1 как будто это проверенный v2.

## Сборка

Требуются установленный JDK (использован Android Studio JBR), SDK platform 36, build-tools 36.0.0, Gradle 9.7.0 и кеш Maven-зависимостей, включая AGP 9.4.1. По умолчанию сборка полностью офлайн:

```
DEVICE_LAB_KEYSTORE=/absolute/path/to/existing/debug.keystore python3 backend/assets/device-lab/src/build.py
```

Alias `lab`, пароль тестового ключа `android`. Это исключительно локальный тестовый ключ. Скрипт **не создаёт и не копирует ключ**, путь обязателен. Для обновления установленного APK нужен тот же signing key. Переопределения: `ANDROID_SDK_ROOT`, `JAVA_HOME`, `GRADLE_BIN`. Служебные файлы — `work/device-lab-build`; локальный Maven repository в нём содержит только symlinks в существующий кеш. Полные кеши не входят в комплект приложения.

`build-dependencies.json` содержит точные версии, официальные Maven URL и SHA-256 всех 23 runtime AAR/JAR. При повторной сборке проверяется совпадение lock до замены APK. Первичное заполнение отсутствующего кеша выполняется отдельно; сборщик сам ничего не скачивает. AGP выполняет объединение ресурсов/манифестов транзитивных AndroidX и Google библиотек. `build-info.json` содержит параметры и хеши готового APK. После пересборки владелец backend обновляет `APK_SHA256` в `diagnostic_lab.py`.

Текущая проверенная сборка: APK SHA-256 `40ede42dc6f26c6da05b6184a8d154e3e6670b6f16100778e11e05b64cc01a48`, сертификат SHA-256 `3d1741547fc1f87e334bb08d7e03fab27a3323adbc58b93a0ccf56d81461dc28`, размер 1 627 476 байт. `apksigner verify --verbose --print-certs`: подписи APK v2/v3 корректны.

Сборка и криптографическая подпись APK проверены. Успешный Google verdict, аттестация физического устройства и рабочий внешний HTTPS probe этой проверкой не подтверждены.
