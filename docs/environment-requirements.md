# Требования среды для проверки выбранных устройств

`POST /api/devices/readiness` принимает необязательное `requirements`. Это диагностическое сравнение выбранных условий с текущими наблюдениями, а не разрешение запуска, Play Integrity или допуск backend приложения. Механика запуска не изменена.

```json
{
  "serials": ["selected-device"],
  "force": true,
  "requirements": {
    "schema": 1,
    "min_api": 33,
    "apps": [{"package": "com.example.test", "version_code": "42"}],
    "emulator_policy": "physical_only"
  }
}
```

## Валидация

- `schema` обязателен: строго целое `1`, не `true` или строка.
- `min_api`: необязательное целое 1–999; строки, дроби и bool не принимаются.
- `apps`: по умолчанию пустой список, не больше восьми уникальных packages. Package проверяется существующим `valid_package`; `version_code` — строка из 1–24 ASCII-цифр. Это точная числовая версия, без диапазонов и semver.
- `emulator_policy`: `unspecified` по умолчанию, `allow` или `physical_only`.
- Неизвестные поля внутри requirements и элементов apps отклоняются.

Сервер сортирует apps по package, удаляет ведущие нули versionCode, добавляет значения по умолчанию. `requirements_revision` — SHA-256 канонического JSON с сортировкой ключей. Изменение только порядка apps или ведущих нулей не меняет revision. Отсутствие требований возвращает revision `null`.

## Результат устройства

Существующие `status`, `report`, `history`, `cached`, `age_ms` сохраняются. Дополнительно всегда возвращается `requirements_check`:

```json
{
  "status": "mismatch",
  "requirements_revision": "<sha256>",
  "checks": [{
    "id": "min_api",
    "status": "mismatch",
    "expected": 33,
    "observed": 29,
    "observed_at": "2026-11-30T12:00:00+00:00",
    "method": "getprop ro.build.version.sdk",
    "reason": "below_required_api",
    "action": "Выберите устройство с API 33 или выше для этого теста."
  }]
}
```

Идентификаторы: `min_api`, `app:<package>`, `emulator_policy`. `expected` и `observed` — скаляры: API как число, versionCode как строка, emulator policy/status как строка; неизвестное значение `null`. `observed_at` — ISO UTC или `null`.

Общий статус: любое `mismatch` → `mismatch`; иначе любое `unknown` → `unknown`; все применимые условия совпали → `matched`; применимых условий нет → `not_configured`. Условие может иметь статус `not_applicable`.

- API сравнивается только с измеренным положительным `os.sdk`. Неполный профиль не отменяет известный API.
- Версия приложения измеряется существующим `compatibility_environment.probe_many`. Неизвестные locale/versionName не отменяют измеренный versionCode. Пустой вывод, неверный числовой токен, незакрытый раздел package или ошибка чтения дают неизвестную версию. Это не доказательство отсутствия приложения. Большие номера сравниваются без JavaScript Number.
- `physical_only`: `hints_found` → `mismatch`; `not_observed` и `unknown` → `unknown`. Физическое устройство не подтверждается отсутствием признаков эмулятора.
- `allow`: `not_applicable`; `unspecified`: проверки emulator нет. Только `allow` без остальных условий даёт `not_configured`.
- Невалидное время, время из будущего или возраст от 30 секунд дают `unknown`. Есть отдельные причины `invalid_observation_time`, `stale_observation`; исчерпанный бюджет app probe — `timeout`.
- Ошибка профиля не мешает измерить версию приложения в оставшееся время. Ошибка app probe не отменяет измеренные сведения профиля.

## Пределы и кеш

Сохранены максимум 200 устройств, общий пул из четырёх workers, максимум 200 активных/ожидающих работ, общий дедлайн batch 20 секунд, кеш 30 секунд от начала наблюдения. App probe выполняется внутри того же worker и расходует остаток batch; максимум три секунды на существующий transport. При остатке меньше 50 мс probe не начинается из-за минимального transport timeout.

Ключ кеша и in-flight: `(serial, отсортированный точный набор packages)`. Набор из одного package не подменяет запрос двух. Значения требуемых версий не входят в ключ: свежие raw-наблюдения повторно сравниваются с текущими требованиями. Кеш ограничен 200 записями суммарно по всем наборам. После обнаружения отключения инвалидируются все кешированные наборы устройства.

`age_ms` учитывает исходное начало наблюдения, кеш и ожидание остальных устройств. Даже кешированный результат, достигший 30 секунд во время ожидания batch, не получает `matched`. У ответа с ошибкой профиля возраст профиля не объявляется; время отдельной версии передаётся в её check. `force` обновляет выбранный набор, сохраняя дедупликацию уже выполняющейся работы того же набора.

Запрос без requirements не вызывает дополнительных ADB-команд. Пользовательские требования не записываются в capability history. Сравнение не меняет устройства, установки, права, соединения с backend приложения или запуск задач.

## Проверка

Принятый пакет сохраняет нормализованные требования и `requirements_revision` в
неизменяемом manifest. Они возвращаются через `GET /api/task-packages/{id}` после
закрытия окна и перезапуска сервера. Новые волны используют эти же требования.
Старые пакеты без требований и старые клиенты остаются поддержаны.

### Серверные диагностические квитанции

`POST /api/devices/readiness` дополнительно возвращает `receipt_id`, `receipt_saved`,
`requirements`, `requirements_revision`. Квитанция создаётся только из результата
серверного checker; поля с измерениями, переданные клиентом, не являются фактами.
Если локальное хранилище недоступно или снимок превышает предел, ответ диагностики
сохраняется, но `receipt_id=null`, `receipt_saved=false`,
`receipt_error=storage_unavailable`.

Accept принимает необязательные `requirements` и `readiness_receipt_id`.
Start/retry-failed принимают необязательный `readiness_receipt_id`; правила берутся
из принятого manifest, а не из нового клиентского payload. В момент сохранения
команды сервер проверяет revision требований и точный набор serials квитанции:
для accept — все устройства предпросмотра, для start/retry — устройства выбранных
сервером строк. Одна свежая квитанция может повторно использоваться для того же
набора устройств и правил: это снимок наблюдений, не одноразовое разрешение запуска.
Точные row IDs, действие, command ID и manifest revision связываются с ним при
атомарном сохранении команды и всех попыток, до регистрации jobs у runner.

`GET` пакета возвращает `readiness_history`, по одному снимку на accept/start/retry:

```json
{
  "command_id": "accept-example",
  "mode": "accept",
  "manifest_revision": "<revision>",
  "receipt_id": "<opaque-id>",
  "status": "recorded",
  "reason": null,
  "requirements_revision": "<revision-or-null>",
  "checked_at": "2026-11-30T12:00:00+00:00",
  "decided_at": "2026-11-30T12:00:02+00:00",
  "row_ids": ["trial-row"],
  "serials": ["trial-device"],
  "checked_serials": ["trial-device", "later-wave-device"],
  "devices": {}
}
```

В `devices` сохранены серверные report/history, статус чтения и checks. `serials`
и `row_ids` описывают запускаемую часть команды; `checked_serials` — полный scope
снимка (при accept включает будущие волны). `source_requirements_check` и
`source_age_ms` сохраняют исходное сравнение. `requirements_check`, `age_ms` и
`observation_fresh` отражают состояние на `decided_at`: прошедшее время добавляется
к исходному возрасту кеша, проверяются timestamps каждого условия. Старое или
невалидное измерение становится unknown; новый receipt ID не омолаживает факты.
Report сохраняет исторические технические факты, а не утверждает их актуальность.
Повторный GET не переоценивает историческое решение сегодняшним временем.

Без подходящей квитанции snapshot имеет `status=unavailable`, пустые devices и
`reason`: `not_provided`, `receipt_unavailable`, `scope_mismatch`,
`requirements_mismatch`, `storage_unavailable` или `history_limit`. Эти состояния,
как mismatch/unknown, не создают нового запрета запуска. Существующее подтверждение
ошибок чтения в UI и ограничения clean trial, отмены и неизвестного исхода не меняются.
Попытка и ответ команды содержат только ссылку
`readiness_evidence: {command_id, receipt_id}`; наличие ID само по себе не означает
успешную диагностику. Полный снимок хранится один раз в command history.
Повтор запроса с прежним command_id сначала возвращает сохранённый ответ:
он не обновляет диагностику и не повторяет запуск даже после удаления/старения
квитанции или перезапуска сервера.

Исходные квитанции: отдельный локальный SQLite, не больше 64 записей по 4 МиБ,
срок использования один час. Сохранение следующей квитанции удаляет старые записи;
истёкшие записи никогда не используются. Снимки, уже связанные с командами, от
этой очистки независимы. Бюджет полных снимков одного пакета — 16 МиБ; затем остаются
компактные записи unavailable/history_limit. Метаданные дополнительно ограничены
существующим лимитом 4003 команд пакета. Список пакетов и проверки допуска команды
не читают подробную readiness_history; полный GET делает это по запросу пакета.

MCP, 2026-11-30: API >=33 and com.example.demo versionCode42 yielded matched on
DEMO-01 (34/42), mismatch on DEMO-02 (32/41), unknown on unreadable DEMO-03.
physical_only yielded unknown, not physical-device confirmation, when no hints
were observed on DEMO-01. After changing only the synthetic DEMO-02 environment
to 34/42 and explicitly refreshing, its comparison became matched; DEMO-03 stayed
unknown. No task was launched. This proves comparison behavior, not fewer real
application refusals. Evidence: /tmp/farm-requirements-audit/mcp-requirements-proof.json.

Синтетические проверки используют настоящий parser, evaluator, очередь и историю; заменяется только ADB transport. Проверены строгая валидация, нормализация revision, API границы, большие точные версии, неизвестные и устаревшие факты, все emulator policies, независимость app/profile, scope кеша и concurrent requests, общий остаток бюджета, регрессии legacy readiness и parser. Реальные устройства и приложения не запускались; производительность на ферме этим не подтверждается.

## Проверка истории пакета после перезапуска

MCP, 2026-11-30, отдельный стенд на порту 8811: пакет из двух строк,
API >=33 и versionCode42. Перед пробой проверены оба учебных устройства:
DEMO-01 соответствует, DEMO-02 имеет API32/version41. Выполнена только пробная
строка DEMO-01. После закрытия окна и реального перезапуска сервера принятые
условия и первый отчёт восстановились без изменений.

После изменения учебного окружения DEMO-02 на API34/version42 новая проверка
только этого устройства показала совпадение. Отдельная команда выполнила вторую
строку. SQLite и журнал стенда подтверждают две команды, два независимых отчёта
и ровно одну попытку каждой строки. Исходный отчёт с расхождением не изменился.
На ширине 390 px раскрытая история, значения и длинные идентификаторы не создают
горизонтальное переполнение (модальное тело 348/348 px).

В этом эксперименте очередь, сохранение, parser и evaluator настоящие; транспорт
телефонов и выполнение сценария заменены учебной реализацией. Публикаций и вызовов
модели не было. Это проверка сохранности и связности отчётов, не реальной
производительности фермы. Доказательство: `/tmp/farm-receipts-audit/mcp-durable-receipts-proof.json`.
Родительский адресный набор: 66 passed; после правок двух подписей отдельно
проверены Node-сценарии волн и итоговой таблицы.

## Real emulator package pilot — 2026-11-30

Two CSV rows on **one** actual Android emulator (`emulator-5556`, API34) were
submitted through the browser: trial, then an explicitly started remaining row.
The frozen scenario opened Android Settings, waited for Battery, clicked it,
and strictly confirmed Battery usage in `com.android.settings`. No settings
were changed and no publication or model calls occurred.

Both rows completed once, with four successful steps each and the same frozen
bundle. UI durations were 2.4s and 1.8s. Two server-owned diagnostic snapshots
were linked to the exact commands. API minimum34 matched; unknown root/app/server
acceptance and boot values remained unknown rather than being inferred from a
successful run. Original foreground app was restored and the temporary real
pilot server stopped (exit143).

Evidence: `/tmp/farm-real-package-pilot/proof.json`, actual runner reports in that
isolated data/artifacts directory. This is a functional integration check on one
emulator, not a physical-fleet reliability or speed benchmark.
