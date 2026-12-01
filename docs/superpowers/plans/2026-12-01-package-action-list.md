# Package action list — implementation and integration plan

**Goal:** В существующем списке пакетов различать завершённые, выполняющиеся и требующие действия пакеты без открытия каждого.

**Architecture:** Чистая консервативная проекция ответа list API и HTML renderer в отдельном vanilla JS файле. Фильтр меняет только список. Единственное действие карточки открывает существующий detail, не отправляет команду запуска.

**Tech Stack:** Existing plain JavaScript/CSS, Python pytest invoking Node VM.

**Spec:** Рекомендация 1 `/tmp/farm-low-effort-research.md` и согласованный task handoff. Внешний файл исследования не является runtime-зависимостью.

## Design and constraints

Выбран компактный список в существующем модальном окне. Альтернативы — отдельный dashboard и таблица — добавляют навигацию либо хуже помещаются на узком экране. Не создаём новые баннеры, поясняющий блок и дублирующие кнопки.

Сохраняются токены из `frontend/design/tokens.css`: panel `#1d1f1e`, line `#323634`, text `#eceeed`, dim `#9aa19e`, accent `#3ddc84`, warn `#e9b44f`; существующий шрифт и размеры. Имя и состояние сверху, дата/ID ниже, четыре счётчика и действие. На 390 px счётчики занимают две колонки, действие полную ширину; цвет всегда дополнен текстом. Клавиатурный фокус видим, фильтры имеют `aria-pressed` и группу с именем.

Контракт owning source: `backend/farm/task_packages.py:get/list` и `backend/farm/package_insights.py:execution_summary`. Используется только версия 1 сводки; значения должны быть безопасными неотрицательными целыми; clean+pending+active+attention=total, unknown — подмножество attention. Завершение требует clean=total>0 и непротиворечивых метаданных. Проба сама по себе ничего не завершает. Отмена имеет отдельный статус; active остаётся видимым. Held и проверенные оператором unknown сохраняют attention. Ожидание работающей волны не считается требующим действия из-за одного wave_block_reason.

После freeze параллельной таблицы интеграция разрешена только в `tpList`/`tpShow` и двух includes `index.html`. Эти изменения применены; остальные участки сохранены. Никаких ADB, runner, сетевых операций, browser, full suite или commit в этом slice.

## Implemented files and checks

- [x] `frontend/js/task-package-list.js`: `tpPackageListProject(pkg)`, `tpPackageListMarkup(list,filter,scenarios)`, `tpPackageListFilter(value)`; counts/date/escape helpers.
- [x] `frontend/css/task-package-list.css`: только scoped `.tp-package-list*` стили.
- [x] `backend/tests/test_task_package_list_ui_js.py`: 9 точечных поведенческих тестов, включая реальные tpList/tpShow и renderer.
- [x] Красная проверка: первый тест падает на отсутствующей projection.
- [x] `.venv/bin/python -m pytest backend/tests/test_task_package_list_ui_js.py -q --disable-warnings`: 8 passed.
- [x] `node --check frontend/js/task-package-list.js`: exit 0.
- [x] Интеграция после завершения параллельной таблицы: tpList/tpShow и 2 includes. Existing import-test harness дополнительно загружает новый list module.
- [ ] Проверка detail context и UI на 390 px после интеграции.

## Integration changes (applied after table freeze)

1. В `frontend/index.html` подключить `css/task-package-list.css` после `task-package.css` и `js/task-package-list.js` перед `task-package.js` (оба обычные scripts, функции вызываются после загрузки).

2. В `tpList` оставить без изменений pending-recovery guard, draft resume, empty-list create path, load error и finally. Заменить только старый непустой renderer:

```js
state.packageList=list;
state.packageListFilter='all';
state.root.innerHTML=`${typeof tpDraftResumeLink==='function'?tpDraftResumeLink():''}<div id="tpPackageList">${tpPackageListMarkup(list,'all',S.scenarios)}</div>`;
```

3. `tpShow(id,context='results')`: сохранить tpOpen/pending-recovery и request lifetime guards. После успешного `tpHydratePackage`, если текущий state и новый data доступны:

```js
if(context==='attention') {
    const hasAttention=(data.rows || []).some(tpNeedsAttention);
    state.resultFilter=hasAttention?'attention':'all';
    // Snapshot/trial blockers may have only untouched rows, so do not hide those.
    if(!hasAttention)state.resultDetailsOpen=true;
}
if(context==='continuation')state.resultFilter='all';
```

В finally уже есть tpRender. После render attention можно фокусировать `tpFilter-attention`, continuation — существующую кнопку проверки готовности следующего этапа. Не вызывать start/readiness/accept и не доверять старому list summary для разрешения запуска. Detail заново получает пакет с сервера.

## Review focus

- Не превращать `continuation_basis=operator_review` в clean evidence.
- Unknown/malformed summary, несовпадение total, неизвестная версия и невалидные управляющие поля никогда не показывают completed/ready.
- На фильтре действие недоступно только при невалидном ID; escaped строки не создают HTML/handler.
- Внимание: отменённый пакет может содержать active: статус «Остановка запрошена», счётчик остаётся.
- Pending recovery и draft resume живут за пределами нового renderer; интеграция должна сохранить оба пути и остановку polling при закрытии.

**Integration verification:** 17 passed: list + draft + recovery + insights + import UI test files. Navigation test использует реальные tpOpen/tpList/tpShow/render, управляемые ответы API и DOM boundary doubles; проверяет late responses, contexts, pending command priority, оба empty-list пути и доступность saved draft. В VM нет DOM timers: сама навигация отправляет zero POST, а существующие фоновые POST диагностических readiness probes не изменены и не являются запуском.

**Remaining limitation:** layout проверен по CSS и HTML, не в браузере. Полный suite не запускался по согласованному ограничению. Функции не меняют API, историю, сценарии и команды.
