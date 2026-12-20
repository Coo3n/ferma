# Root Lab Phase‑1 — отчёт о выполненных изменениях

## Результат

Доработана существующая реализация Root Lab на Python/FastAPI, SQLite и
обычном JavaScript. Изменения находятся в рабочем дереве проекта.

- [Полная спецификация и инструкция](root-lab-phase1.md).
- [Патч относительно HEAD](../artifacts/root-lab-phase1-release.patch).

В начале работы в проекте уже были провайдеры, журнал, snapshot lifecycle,
API, панель и тесты. Они сохранены и доработаны. Патч включает эту существующую
реализацию и интеграционные изменения мониторинга и baseline, а не только
исправления, перечисленные ниже.

## Что исправлено в этой работе

| Область | Изменение |
|---|---|
| Автоматическая сверка | Проверка подключений изолированных лабораторных устройств больше не зависит от включённого расписания телеметрии |
| Конфликт аренды | Если устройство оказалось занято после постановки проверки в очередь, read-only проверка повторяется при следующем обходе |
| Потеря identity | Исчезновение ранее подтверждённых fingerprint/build ID включает карантин, даже если transport token не изменился |
| Проверка UID | Ошибка свежей проверки ранее идентифицированного устройства включает карантин |
| Диспетчер | Отказ executor после admission завершает задание с `dispatcher_unavailable`; активного задания-сироты нет |
| Таймаут ADB | Частичные stdout/stderr сохраняются в квитанции с ограничением размера и признаками обрезки |
| Неопределённая запись | Таймаут изменяющей команды сохраняет ambiguity; автоматического повтора записи нет |
| Restore из карантина | Разрешён проверенный restore принадлежащей лаборатории точки baseline/recovery, связанной с инцидентом |
| Снятие карантина | Требуются проверка снимка, identity, ожидаемого UID и durable audit event |
| Причина отказа auto-root | Выключенный провайдер возвращает `device_root_provider_disabled` |
| Валидация API | Неизвестный профиль для mask/unmask возвращает 422 до обращения к устройству |
| Восстановление после рестарта | Прерванное задание сохраняет канонический `adb_root_status=unverified` |
| Emulator console | Ответы с повторными/вложенными терминальными маркерами `OK` отклоняются |
| Recovery API | `recovery_id` принимается как альтернативное имя `snapshot_id`; одновременная передача обоих полей запрещена |
| Интерфейс | Массив `reason_codes` отображается с русскими пояснениями |
| Интерфейс восстановления | Restore доступен в карантине только для разрешённой точки; сообщение о снятии карантина соответствует действию |
| Текст границ релиза | Заменён на согласованный текст о проверке фактических прав и провайдерах |

## Возможности итоговой реализации

- Read-only сбор UID ADB shell, свойств сборки и boot identity.
- Повторная сверка при переподключении и обнаруженной смене загрузки.
- Составная identity; UID хранится отдельно от устойчивой идентичности.
- Сохранение эталона и сравнение для AVD.
- SQLite-журнал с intent до отправки команды, argv, таймаутами, временем,
  кодом возврата, bounded stdout/stderr и ambiguity.
- Идемпотентность, ограниченная очередь, одна активная операция на serial.
- Постоянный карантин и блокировка обычных изменений.
- AVD snapshot/restore/rollback с проверкой владения.
- Экспериментальный ADB root для подходящих отладочных AVD под feature flag.
- Панель со статусами, причинами недоступности и журналом.
- Опрос видимой открытой панели раз в две секунды, максимум три минуты;
  закрытие панели и terminal прекращают опрос.
- Восстановление статуса потерянного HTTP-запроса без повторной отправки изменения.

## Что явно недоступно

| Запрос | Результат |
|---|---|
| Auto-root физического телефона | 409 `physical_device_root_not_supported`; также `provider_absent_root_acquisition` |
| Auto-root с выключенным провайдером | 409 `device_root_provider_disabled` |
| Mask / Unmask | 409 `provider_absent_root_hiding`, без ADB-команд |
| App root | `app_root_provider_absent` |

UID 0 подтверждает только права ADB shell. Он не подтверждает app root,
Magisk, маскировку, Play Integrity, SafetyNet или аттестацию.
Снимки AVD не являются полным резервным копированием физического телефона.

## Изменённые в этой работе файлы

### Backend

- `backend/farm/root_lab/models.py`
- `backend/farm/root_lab/providers.py`
- `backend/farm/root_lab/service.py`
- `backend/farm/root_lab/store.py`
- `backend/farm/root_lab/transport.py`
- `backend/farm/lab_avd.py`

### Frontend

- `frontend/js/root-lab.js`
- `frontend/strings/ru.json`

### Тесты и документация

- `backend/tests/test_root_lab_release.py` — новый файл регрессионных тестов.
- `backend/tests/test_root_lab.py`
- `backend/tests/test_root_lab_api.py`
- `backend/tests/test_root_lab_ui_js.py`
- `docs/root-lab-phase1.md`
- `docs/root-lab-work-report.md` — этот отчёт.

Дополнительная SQL-миграция сверх существующей v2 не понадобилась.
Существующие CSS и интеграция панели сохранены.

## Результаты проверок

| Проверка | Результат |
|---|---|
| Исходные backend-тесты Root Lab | 56 passed |
| Основной набор Root Lab после первого набора исправлений | 71 passed |
| Providers и release-регрессии после исправления конфликта аренды | 19 passed |
| Root Lab, monitoring, isolation, snapshots, UI и строки | 172 passed, 1 skipped, 1 failed — проверка ключей переводов |
| Полная pytest-suite | 5800 passed, 16 skipped, 1 failed — та же проверка ключей переводов |
| Строки и UI после исправления единственной найденной ошибки переводов | 7 passed |
| `node --check` для root-lab.js и shift-workspace.js | Успешно |
| Применимость итогового патча к HEAD и whitespace | Успешно |

Ошибка переводов возникла из-за условного выражения внутри `t()`: статическая
проверка не находила используемые ключи. Вызовы заменены на явные; повторная
проверка строк и UI прошла.

**Полная suite после последней поправки не запускалась повторно.**
Реальный AVD round-trip не выполнялся: отдельный тестовый AVD не был задан.
Проверки ADB lifecycle выполнялись с имитированным транспортом; UI —
в headless Chrome на ширинах 1280 и 1728.

## Команды повторной проверки

Из корня проекта:

```bash
cd backend
../.venv/bin/python -m pytest -q tests/test_root_lab*.py \
  tests/test_lab_snapshots.py tests/test_lab_isolation.py \
  tests/test_lab_watch.py tests/test_lab_watch_js.py \
  tests/test_lab_baseline_js.py tests/test_strings.py -rs

node --check ../frontend/js/root-lab.js
node --check ../frontend/js/shift-workspace.js

../.venv/bin/python -m pytest -q --tb=short
```

Инструкция для отдельного реального AVD приведена в
[документации Phase‑1](root-lab-phase1.md#тесты).
