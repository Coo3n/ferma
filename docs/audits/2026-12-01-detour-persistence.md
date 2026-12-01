# Detours: исправление потери правил

Статус: **GREEN / freeze**. Изменены только:
- `backend/farm/api/detours.py`
- `backend/farm/guards.py` (дополнительный файл согласован с root)
- `backend/tests/test_detour_persistence.py` (19 целевых тестов)

## Причина и исправление

Подтверждена гонка read/modify/write всех JSON mutations: два успешных вызова могли записать один старый снимок. Вторая причина — перенос сначала удалял source, затем писал destination.

В `guards.py` добавлен общий процессный RLock; create/add/delete/edit/ignore и set_scenario_off держат его на всём read/modify/write. guards.load держит тот же lock только при чтении файлов и формировании списка; device actions выполняются после освобождения. Другие writers GUARDS_DIR в backend/farm поиском не обнаружены.

JSON записывается в уникальный приватный tempfile рядом с целевым файлом, затем flush + fsync + os.replace; cache инвалидируется после успешной публикации. Ошибки staging/replace оставляют старый файл, временный файл очищается. После успешного replace нет fallible cleanup, который мог бы представить совершённую запись как отказ. Мутации трактуют как пустой список только отсутствующий файл: битый JSON, неверная структура и I/O error больше не превращаются в пустой набор для перезаписи.

Перенос сначала публикует destination, затем удаляет правило из source. При ошибке source откатывается destination (восстановление прежнего списка или удаление нового файла). Если откат тоже не удался, выбрасывается явный OSError: оригинал сохранён, но копию назначения удалить не удалось. Ответ ok не возвращается. При таком отказе остаётся дубликат, а не потеря.

## RED

Исходная репродукция:
`.venv/bin/python /tmp/farm-pool-tests.py /tmp/test_farm_functional_audit.py -k 'detour_adds or move_rule'`

**2 failed**: concurrent add сохраняет только first при двух ok; destination failure оставляет source пустым.

Новые проверки до изменения production воспроизвели потери при add/delete/edit/move, коллизии имени, toggle/ignore и перезапись повреждённого JSON. Исходный teaching fixture содержал недопустимый шаг и был исправлен до production change; повторный RED teaching отдельно подтвердил потерю second.

Исходный audit тест concurrency использует barrier после read и несовместим с корректным lock: второй поток не должен попадать внутрь защищённого участка. Новый regression удерживает первый реальный read и запускает конкурирующий запрос, разрешая сериализацию, затем проверяет итоговые данные. Исходный failure-move тест включён в финальный GREEN без изменений.

## GREEN

Финальный запуск:
```sh
.venv/bin/python /tmp/farm-pool-tests.py backend/tests/test_detour_persistence.py backend/tests/test_detour_api.py backend/tests/test_detours.py backend/tests/test_guards.py /tmp/test_farm_functional_audit.py -k 'not test_detour_adds_do_not_lose_rules and not test_teach_response_does_not_destroy_next_teach and not test_recorder_start_does_not_retarget_after_validation and not test_schedule_old_poll_does_not_revert_latest'
```

**62 passed, 4 deselected in 4.93s**. Три deselected frontend tests вне ownership; четвёртый — barrier-based audit concurrency, заменённый корректным regression. Дополнительно `git diff --check -- backend/farm/api/detours.py backend/farm/guards.py` прошёл.

Покрыто: конкурентные add/delete/edit/move/teach; уникальность имён; concurrent destination add; off toggles и ignored obstacles; failure destination/source/rollback; удаление нового destination при rollback; partial temp-write/fsync/replace failures; сохранность исходного файла и cache; повреждённый JSON/не-list; успешный move с collision + reload engine. Существующие detour API/engine/guards тесты также прошли.

## Границы

- Lock на один процесс; несколько uvicorn workers и внешние редакторы файлов им не синхронизируются.
- **Нет crash-atomic транзакции двух файлов.** Авария процесса между двумя заменами может оставить дубликат. Power-loss/filesystem crash не тестировались; directory fsync/journal отсутствуют, durability при потере питания не заявляется.
- Teaching сохраняет scenario отдельно до rule: отказ записи rules может оставить сохранённый scenario без правила. Существующая граница не является транзакцией scenarios+guards.
- Полная suite, HTTP/browser, реальные устройства/ADB, сеть и deployment не запускались. FARM data/guards/artifacts изолированы до импорта через `/tmp/farm-pool-tests.py`; scenario writes в тесте тоже изолированы.
- Изменения не committed/pushed. Backend файлы заморожены для интеграции root.
