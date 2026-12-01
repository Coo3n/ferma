# Актуальный UX-аудит: подготовка → проба → остальные строки → результаты

Проверено статически на `main`, HEAD `ae3d92d`, 01.12.2026. Продуктовый код не менялся. Browser, устройства, HTTP-запросы не использовались. Незакоммиченные diagnostics/index/device-tools не читались. Skill: `/Users/hlamov.ilya/.codex/skills/ux/SKILL.md`, model/profile/audit/report-template. Контрактные артефакты: `/tmp/farm-task-journey-ux/{profile,audit}.{json,html}`. .gitignore не менялся согласно делегированному ограничению.

## Результат

Найдено **2 конкретных трения**, а не новый большой список функций. Для ближайшего сокращения ручной работы предпочтителен **read-only readiness сразу после успешной явной проверки таблицы**, с сохранением отдельной кнопки запуска пробы. Не объединять получение диагностического ответа с запуском сценария.

| Приоритет по шкале ux | Место | Подтверждённое трение | Дешёвое изменение |
|---|---|---|---|
| 1 · critical (правило 11) | Остановка пакета | `task-package.js:1017` напрямую вызывает `tpCommand('cancel')`. `task_packages.py:564–572` необратимо отменяет весь пакет и запрещает его продолжение. На кнопке нет этого последствия или подтверждения. | Локальное подтверждение только остановки с числом незапущенных строк и предупреждением, что этот пакет продолжить нельзя. Не добавлять шаг к обычной пробе/продолжению. Не входит в ближайший readiness-срез. |
| 2 · minor (правило 8) | Успешный preview | `task-package.js:436–470` проверяет таблицу; затем `:612–632` требует отдельный клик для read-only readiness и ещё один для запуска. `:197` оставляет повторное «Проверить таблицу» и при неизменном valid preview. | Один раз автоматически прочитать readiness после successful explicit preview. Сохранить отдельное «Выполнить пробу». Повторную проверку таблицы показывать при изменении/ошибке; recheck окружения оставить доступным. |

Critical/major/minor — фиксированные категории skill, не частота инцидентов и не обещание продуктовой выгоды. Последствия остановки доказаны кодом; частота случайных остановок не измерена. Ускорение за счёт readiness пока ожидаемое: убирается один ручной клик, число диагностических запросов не должно вырасти.

## Что уже хорошо и не следует изобретать заново

- Exact device picker передаёт выбранные serials в нативную редактируемую таблицу (`rundialog.js:343–345`, `task-package-draft.js:15–34,271–285`). Общие значения не требуется вновь вводить в CSV.
- Массовое назначение материалов уже имеет immutable preview, проверку владельца/состава и заполнение только пустых ячеек (`task-package-draft.js:186–269`).
- Preview автоматически выбирает первую валидную пробную строку (`task-package.js:462`). CSV автоматически проходит preview после импорта (`:417–433`).
- Результаты автоматически обновляются, а чистое продолжение автоматически получает readiness (`:59–65,105–140`). Вновь предлагать «автообновление результатов» или «автопроверку перед следующей волной» не нужно.
- Contextual package list направляет к результату, проблеме или продолжению (`task-package-list.js:15–35,61–71`), не запускает работу.
- Детали уже свёрнуты; неизвестный исход отличён от чистого выполнения и ручного подтверждения (`task-package.js:967–1017`).
- `package_insights.py` агрегирует только durable evidence и допускает честное отсутствие измерений. Это не внешнее доказательство публикации/отправки.
- Backend запрещает retry после входа в сценарий (`task_packages.py:466,585–588`); recovery переиспользует исходный command_id (`task-package.js:833–859`). Эти ограничения сохраняются.

## Контраргумент к «проверить и сразу запустить»

Двухшаговость намеренная: комментарий `task-package.js:472–475` прямо закрепляет отдельный клик запуска; тест `backend/tests/test_task_package_readiness_ui_js.py:25–32` проверяет отсутствие accept после readiness. Проверка — диагностический совет, не общий gate: `hasErrors` учитывает только offline/error (`:657`), а partial/requirements mismatch могут допускаться после явного решения. Нельзя реализовывать auto-accept проверкой `!hasErrors`.

Более дешёвый и подходящий срез — автоматизировать само чтение после explicit preview. Тогда разрешения, partial/error policy, trial command и idempotency не меняются.

## Короткий план для implementer

1. В успешной ветке `tpPreview` сохранить owner, generation/seq и актуальный scope после окончательного preview/mapping. Выполнить один read-only `tpCheckReadiness('accept')`. Не вызывать из render, oninput, открытия пустого draft, ответа asset catalog или каждого timer.
2. Сохранить существующий focus на таблице/preview: фоновая readiness не должна перемещать фокус на heading или сбрасывать скролл. Не использовать `automatic=true` вслепую: текущая automatic ветка `tpCheckReadiness.current()` ожидает `state.auto`, которого на preparation нет.
3. Не потерять wave plan: `tpCheckReadiness` ставит общий busy=true, а `tpLoadWavePlan` при busy выходит. Сначала начать/получить актуальный plan или явно оркестрировать обе read-only операции; нельзя сделать representative selection вечно blocked. Не считать получение плана разрешением запуска.
4. Сброс/смена owner, draft, CSV, mapping, requirements, выбранных файлов, закрытие/переоткрытие диалога делают поздний ответ неактуальным. Trial/rollout/wave_selection не входят в `tpReadinessScope` accept, потому что измеряются **все serials** preview; диагностический scope не менять на один trial. Plan отдельно остаётся связан со своим trial/selection/revision.
5. Результат readiness не вызывает `tpCommand`, accept, retry или start. После измерения только обновить текст существующей primary в «Выполнить пробу». Ошибка/unknown/partial остаются видимыми с нынешней политикой manual acknowledgement. Не блокировать весь продукт из-за заведомо неизвестных Play Integrity/server acceptance.
6. TTL 30 секунд учитывает возраст исходного измерения плюс elapsed после HTTP (`:605–610`). Просроченный результат по явному клику вновь проверяется; автоматического бесконечного polling preparation не добавлять.

## Минимальные проверки изменения

- Successful explicit preview → ровно один readiness request, **ноль launch requests**; отдельный click → исходный accept с исходным command_id.
- Invalid preview/ошибка preview/пустая таблица → ноль readiness.
- Поздний ответ после close/reopen, edit CSV/requirements/assets или смены owner не меняет текущий диалог и не запускает работу.
- Partial, offline/error, malformed/unknown time и просроченный cached result сохраняют корректные предупреждения/acknowledgement; response сам не запускает сценарий.
- Представительная первая волна получает свой plan, не застревает из-за busy; trial/selection drift не использует чужой plan.
- Фокус, caret и scroll не прыгают от фонового ответа.
- Существующие recovery/idempotency и automatic continuation observation tests сохраняются; волны не запускаются автоматически.

Релевантные тесты: `backend/tests/test_task_package_readiness_ui_js.py`, `test_task_package_auto_readiness_js.py`, `test_task_package_waves_ui_js.py`, `test_task_package_draft_ui_js.py`, `test_task_package_import_ui_js.py`. В этом аудите они прочитаны выборочно, **не запускались**: текущая задача — статический аудит.

## Покрытие и пределы

4 логические поверхности (подготовка, список, результаты/продолжение, recovery), 20 состояний в profile. Прочитаны актуальные task-package JS, owning task_packages/package_insights, узкие modal exit functions, связанный handoff и research docs. Research использованы для исключения повторных предложений, не как доказательство поведения. Live-UX, размеры/адаптивность и реальная длительность не проверялись. Третья сильная проблема в этом узком потоке не установлена; не добавлена ради количества.


## Root decision

Implement automatic read-only readiness after valid explicit preview first; keep launch explicit and retain current warning/recovery policy. Cancellation consequence remains an open finding, not claimed fixed. See upcoming trial-preflight implementation verification.

## Реализация выбранного среза

Автоматическая read-only готовность после успешной проверки таблицы внедрена. Проверки и ограничения: [trial-preflight](2026-12-01-trial-preflight.md). Остальные находки аудита не объявлены исправленными.
