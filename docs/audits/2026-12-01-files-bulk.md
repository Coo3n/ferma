# APK, файлы и массовые действия — ограниченный аудит и исправления

Дата: 2026-12-01. Область: frontend `apklib.js`, `files.js`, `bulk.js`, `device-connect.js`, `device-tools.js` и owning API. Исследование и проверки без браузера, ADB, сети, моделей и production data. Изменены только `frontend/js/bulk.js`, `backend/farm/api/files.py` и два новых файла тестов.

## Подтверждённые ошибки и результат

1. **P1: очистка другого приложения без нового подтверждения.** `bulkAppDo` использовал generic `armConfirm`, привязанный только к кнопке. После первого клика для A смена select на B позволяла одним кликом отправить `pm clear B`. Теперь подтверждение содержит package и snapshot serials, смена select сбрасывает его; подтверждение потребляется перед отправкой. Backend получает зафиксированные package и serials. Таймер относится к конкретному подтверждению.
2. **P1: upload перезаписывал файл после ошибки проверки имени.** `_free_name` в `api/files.py` подавлял ошибку `ls` и возвращал исходное имя, а следующий `adb push` мог затереть существующий файл. Теперь ошибка проверки возвращает HTTP 503; push не выполняется, временная загрузка удаляется через существующий finally. Успешная проверка по-прежнему выбирает свободное имя, например `photo (2).jpg`.
3. **P2: старые размеры перезаписывали новый bulk-диалог.** Запрос `bulkResLoad` от A мог заполнить текущие поля B. Теперь проверяются identity элемента, поколение запроса, видимость modal и состав телефонов. Ручные изменения полей после старта запроса не заменяются ответом. Новый запрос сбрасывает устаревшую базу пропорций.
4. **P2: старое чтение файла заменяло новые строки/контакты.** Последним применялось завершившееся чтение, независимо от последнего выбора. `bulkLinesLoad` и `bulkContactsFile` теперь применяют только актуальный read в исходном открытом контексте. Ручное редактирование строк защищено поколением правок и проверкой значения; stale read не заполняет переоткрытую форму и не меняет global список контактов. Ошибка чтения показывается только в актуальном контексте.
5. **P2: повторный GET фраз стирал несохранённые изменения.** `phrasesLoad` безусловно заменял PH.state и PH.saved, в том числе в debounce-окне autosave. Загрузка теперь не начинается поверх dirty/inflight state и не применяет ответ после изменения локальной версии. Dirty draft остаётся доступен обычному `phrasesFlush`; чистый reload продолжает обновлять данные сервера.

## Доказательства

`backend/tests/test_bulk_async_ownership_js.py` исполняет полный настоящий bulk.js в Node VM. Управляемые promises задают порядок ответов; подменены только DOM и транспорт. Проверены:

- package/phone changes между кликами, повторный запуск после подтверждения;
- reopen, другой набор телефонов, ручная правка, более новый запрос и обычное применение display snapshot;
- порядок двух локальных file reads, закрытие/переоткрытие формы, нормальная загрузка строк и контактов;
- ручная правка строк во время чтения;
- dirty phrases до/во время GET, последующее сохранение, обычный clean reload.

`backend/tests/test_files_upload_safety.py` вызывает настоящий `upload` с fake ADB и временным input. Проверены failure без перезаписи и обычный конфликт имени; временный файл очищается в обоих случаях.

До исправлений новые тесты дали **17 failed, 5 passed**: failures — ожидаемые wrong-package dispatch, stale values, потеря фразы и отсутствие HTTP ошибки после failed listing. После исправлений — **22 passed**.

Итоговая узкая проверка:

```sh
.venv/bin/python -B /tmp/farm-pool-tests.py \
 backend/tests/test_bulk_async_ownership_js.py \
 backend/tests/test_files_upload_safety.py \
 backend/tests/test_files_paths.py \
 backend/tests/test_bulk_resolution_js.py \
 backend/tests/test_bulk_lines_js.py \
 backend/tests/test_bulk_phrases_editing_js.py \
 backend/tests/test_phrase_groups_js.py \
 backend/tests/test_phrase_store.py \
 backend/tests/test_bulk_result_journey_js.py \
 backend/tests/test_bulk_extras.py
```

Результат: **75 passed in 3.38s**. Runner перенаправляет FARM_* paths во временное дерево до импорта backend; production stores не используются. Дополнительно `node --check frontend/js/bulk.js` и `git diff --check` прошли.

## Границы проверки

- APK/connect/tools прочитаны по ownership и API; новых подтверждённых багов в выбранных категориях не найдено. Это не гарантия отсутствия ошибок.
- Реальные Android операции, browser E2E, full suite, commit и push не выполнялись.
- Fix upload закрывает конкретную ветку failed listing. Он не обещает атомарную защиту от другого процесса, создающего файл между успешным ls и push.
- Контексты phrasesImport/параллельных записей разных клиентов, APK index/file crash consistency и network watcher lifetime не изменялись и не считались исправленными.
- Вне scope: recorder, steptools, schedule, detours, task-package и изменения других агентов.
