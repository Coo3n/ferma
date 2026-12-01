# Сравнение шага сбоя с чистым запуском — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Работать в разрешённом изолированном checkout; не запускать устройства, сценарии или сеть ради проверки. User поручил автономную работу без approval loops; дополнительного согласования дизайна этот handoff не требует.

**Goal:** В существующей карточке ошибки автоматически выбрать один наиболее надёжный сохранённый clean run и показать факты одного и того же шага: результат поиска цели, текущий XML-разбор и два имеющихся кадра.

**Architecture:** Read-only bounded join retained Job → frozen execution recipe → matching report.json. Отбор точных входных данных обязателен; полнота среды определяет подпись «Сопоставимый запуск» или «Для сравнения · среда проверена не полностью», а известные различия среды исключают пару. Новый GET и небольшой модуль UI рядом с существующим failure replay; ноль LLM, запусков, изменения сценария или новых продуктовых разделов.

**Tech Stack:** Python/FastAPI, текущие модули runner/failure_replay/compatibility_environment, vanilla JS/CSS, pytest и существующий Node VM test harness.

**Spec:** `/Users/hlamov.ilya/android-farm_final/docs/research/2026-12-01-effortless-next.md`, первый кандидат + «Дополнительная проверка root»; уточнённый дизайн ниже. Проверены owning sources на main HEAD `731cb7c`; дерево содержит чужие незакоммиченные изменения. Код в рамках этого исследования не менялся.

## Global Constraints

- Exact nonempty execution_revision + execution_bundle_revision, scenario_key, serial, resolved params, accepted account_bindings, full range и speed обязательны. Сравнение входов только на сервере, без вывода значений/хэшей секретов.
- Clean означает полный самостоятельный успешный проход без error, operator_actions, review_flags, degraded, retried/blind/skipped и пропущенных индексов.
- «Наблюдаемое отличие» никогда не называется установленной причиной. Нет вывода о серверном результате по успешному UI-шагу.
- Только линейный recorded recipe; циклы, ветвления, вложенные вызовы, досрочный выход и автоматические повторы не реконструировать из агрегированного timeline.
- Не получать сегодняшнюю версию сценария/аккаунтов/среды. Не вызывать ADB, current-app, environment.current/probe, execution.freeze, LLM или runner.submit.
- Unknown/missing evidence отличается от ошибки HTTP. Старые отчёты не достраивать. Оба кадра необязательны, но не заменять отсутствующий кадр снимком другого шага/текущим экраном.
- Пределы: 500 последних retained jobs; не больше 25 candidate report reads; report ≤512 KiB; ≤500 steps; JSON входов ≤32 KiB; глубина входных JSON ≤16; XML и target checks — текущие failure_replay limits (2 MiB / 5000 nodes / depth100 / ≤16 targets). Никакого обхода всех artifact directories.

## Review Focus

1. Legacy artifact-only reports, удалённый Job, выпавший frozen snapshot → unknown, никогда fallback на current recipe (Task 1).
2. Unknown язык обычного Android → reference, а не ложный trusted и не тотальное отключение полезной функции; любое known mismatch → исключение (Task 1).
3. Clean post-step JPEG и failure-time JPEG относятся к разным фазам; отсутствие XML у clean не превращается в «цель присутствовала» (Task 2).
4. finished_at публикуется до report; смена/закрытие карточки и поздний ответ не обновляют чужой UI; нет бесконечного polling retry (Task 3).
5. Private screen, symlink в другой job, malformed evidence и секретные параметры → ни утечки, ни переезда к произвольному пути (Tasks 1–3).

## Дизайн и проверенные ограничения

### Рассмотренные варианты

1. Последний passed по имени сценария: дешёвый, но неверный при изменённых параметрах, account identity или bundle; отвергнут.
2. Только полностью verified environment: сильнее по известным условиям, но практически лишает функцию многих обычных устройств. `compatibility_environment.probe_many` не подставляет system locale вместо неизвестного языка приложения; пустой override часто даёт partial. Отвергнут как единственный режим.
3. **Выбран:** одинаковые принятые входы + запрет известных несовпадений среды, два уровня достоверности автоматически. Один автоматически выбранный reference, без выбора режима пользователем. Unknown language остаётся видимым неизвестным, а не выдуманной идентичностью среды.

### Что реально хранится

- `devices/runner.py:68–205`: Job хранит resolved params, accepted account_bindings, execution snapshot, timeline и compatibility_environment; `to_dict(with_log=True)` включает среду. `Runner.jobs/order` in-memory; `_prune` удаляет completed Jobs, default JOB_HISTORY=1000. Перезапуск процесса стирает эту историю; заявлять durable retained jobs нельзя.
- `execution.py:_Catalog.get/freeze`: frozen recipe и code/assets в temporary bundle, удерживаемом Job. Не исполнять/перезагружать эти модули для сравнения.
- `_finish_timeline`: report содержит identity/steps/flags/actions, но не params/bindings/полную среду. `_open_step` объединяет повторения по i, считает n, оставляет худший статус/слой; chronology потеряна.
- `device_run_evidence.py`: производные proofs и среда; params/bindings отсутствуют, запись заменяется по scenario/serial/bundle/environment, поэтому новый failed может вытеснить прошлый clean. **Не использовать этот store как каталог baseline** и не менять его в slice.
- `runner._step_shot`: optional JPEG после успешного шага, последний проход; clean XML не пишется. `_collect_failure_artifacts` отдельно сохраняет failure XML/size/JPEG. `99_expected.png` — asset сценария, не снимок clean run.
- `failure_replay.analyze`: saved current target facts по XML, безопасные bounded readers; многократное совпадение не доказывает видимость/кликабельность. `report.py` пока не даёт anchors шагов.
- Локальные 3 legacy report без bundle не являются данными для доказательства работающего baseline. Fixture-пары ниже синтетические и так и называются; реальное покрытие остаётся неизмеренным.

### Обязательная сопоставимость входов

Для failed Job и candidate:

1. Retained completed Job с finite started_at/finished_at; failed.status=failed, candidate.status=passed. Candidate.finished_at ≤ failed.started_at: reference уже существовал до сбоя, включая случай отдельного repeat Job. Последовательные независимые Jobs из submit(repeat=N) не считать loop внутри recipe.
2. Frozen sc.recorded=true, recipe dict, nonempty identity, recipe.code_sha256==sc.sha256; проверенная frozen line_map без fallback на disk/current. Report job/status/serial/finished_at/revisions и relevant timeline совпадают с retained snapshot. Required keys отсутствуют → unknown; missing defaults не доказывают clean.
3. scenario_key, serial, execution_revision, execution_bundle_revision совпадают. start_step строго 0, stop_step None, finite speed одинаковый. step_shots может отличаться: это наличие evidence, не исполнение действия.
4. params должны быть JSON object. Canonical encoding sort_keys + compact separators + ensure_ascii=False + allow_nan=False; сравнить bytes, сохранив типы (True не равно 1, missing не равно null). Проверить limit/depth до канонизации, не логировать encoded values и не возвращать digest.
5. account_bindings должны быть list, а не None. Применить строгую shape validation по accepted identity полям id/platform/serial и optional identity_revision; все serial совпадают с Job. Сравнить **полную упорядоченную** последовательность (runtime выбирает первый аккаунт платформы); пустой список — известное отсутствие привязок, None — неизвестность. Missing legacy identity_revision не считать mismatch с таким же missing, но `identity_revision` missing vs present/different исключает пару. Подпись UI «Принятые привязки совпадают» не означает подтверждённый текущий логин/серверную сессию. Значения raw account fields, которыми runtime пользуется динамически (например proxy/account type fields), в Job не сохранены; для recipe с type.args.account или другими account-derived inputs → inputs_unknown, даже при равных identities. Не считать identity snapshot полным снимком credentials.
6. Для failed исключить assisted prefix: operator_actions непусто, retried/blind/skipped до сбоя, partial-range. Fallback/degraded failed допустимы как наблюдаемое отличие. Candidate — `_full_clean` + независимая валидация report: все statuses=ok, no flags/actions/degraded/error, полный range 0..recipe_len-1, нет дубликатов, n отсутствует или строго int1. Нельзя доверять одному full_clean derived boolean.
7. Явный allowlist линейных kinds v1: click, tap, double_tap, long_tap, swipe, type, key, unlock, launch_app, stop_app, sleep, wait, wait_gone, expect, screenshot. Любой другой kind → unsupported_flow. Даже в allowlist исключить step.optional=true, step.retries>0; unknown kind не пропускать. Exclude recipe branch/loop/chance/until/if_seen/if_phone/break/finish/budget/call и shell/open_url/proxy/ensure_app/account_check, где нужная динамика не входит в v1. Humanization/watch_popups не превращают outer flow в линейный trace внутренних действий: сравнивается только сохранённый outer step, не вся хронология.
8. Failed timeline — единственная failed запись, i=k, полный уникальный prefix 0..k, n=1; retained step_total==recipe_len. Private_screen на сравниваемом шаге, account_screen_check и operation_uncertain/unavailable → unavailable state без кадров/target analysis.

### Среда и автоматический выбор

Использовать только `compatibility_environment.bound(saved, job_id, serial, bundle)`; если env присутствует, но malformed/binding mismatch — evidence invalid, не превращать это в обычное отсутствие.

Expected package set получить чистой функцией `packages_for(frozen_scenario, resolved_params)`; она читает только recipe intent. Сравнивать Android/API, version_name/code, system_locale, app_locale_override, language, language_source для expected packages. По каждому полю:

- Любые два имеющихся наблюдения before/after внутри одного run отличаются → этот run исключается (environment_changed), даже если status erroneously unknown.
- Все имеющиеся наблюдения двух runs для поля различаются → candidate исключается. Проверять known mismatch даже если соседнее поле отсутствует.
- Null/отсутствие before/after/expected package остаётся unknown; не заменять app language системным. Пустая строка app_locale_override — известный пустой override, не неизвестное значение.
- `trusted`: оба env полностью bound, все expected packages имеют verified before/after, все перечисленные dimensions известны с обеих сторон и совпадают (пустой override — известный), expected package set не пуст. Самого app.status=verified недостаточно, если отдельный dimension остаётся null. UI «Сопоставимый запуск» означает совпадение сохранённых входов и измеренной среды, не всех факторов телефона.
- Иначе `reference`: обязательные входы совпали, известных несовпадений нет, среда частична/отсутствует. UI «Для сравнения · среда проверена не полностью» + максимум 2 групп неизвестного («Язык приложения не измерен», «Версия приложения не сохранена»); остальные под одним existing disclosure. Если пакетов нет/оба env отсутствуют, это reference с «Среда не сохранена», а не trusted.

Metadata предварительно фильтрует exact inputs, clean Jobs и environment. Отсортировать survivors: trusted first, затем число неизвестных dimensions ascending, затем finished_at descending и job.id для стабильного tie-break. Проверить максимум первые 25 reports. Первый валидный со содержательным evidence — выбор. Если все валидные candidates бедны evidence, вернуть наиболее надёжного первого с `detail_state=limited` и честным текстом; не утверждать найденное отличие. Отбор не использует outcome difference как score и не ищет «самую эффектную картинку».

Содержательный evidence: пара реальных кадров; или saved current target facts + известный baseline resolver layer; или оба известные resolver layers отличаются. Время/green-red само по себе этого условия не выполняет.

### Что именно показывает сравнение

Сравниваем **тот же индекс шага сбоя**, не «первое расхождение». Не анализировать pixel diff и не объявлять изображения разными автоматически. Показывать 2–3 коротких факта:

- «В успешном запуске: цель найдена по селектору». Только если baseline.layer==selector. Не писать «по id»: layer не доказывает конкретный использованный selector/fallback.
- «В сохранённом дереве сбоя: 0 совпадений цели» / «Несколько совпадений» с counts из failure_replay для этого же step index. Это current-only snapshot, не сопоставимый clean XML diff. Для wait_gone писать о присутствии/исчезновении соответственно; не выдавать 0 matches за ошибку ожидания исчезновения.
- Если current layer записан, показать его; отсутствие layer означает «Результат поиска не записан», а не «цель не найдена». Если оба записанных слоя одинаковы — «Способ поиска совпал» допустимо, «Отличий нет» недопустимо.

Снимки: failed step.shot='99_failure.jpg' — «При сбое»; baseline exact step_i JPEG — «После успешного шага». Никогда не подставлять baseline predecessor, expected crop, новый live screenshot или чужой Job. Один из двух может отсутствовать: нейтральная ячейка «Снимок не сохранён» / при HTTP error «Снимок недоступен». `private_screen` не возвращает asset даже если файл случайно лежит на диске.

Одна короткая строка внутри раскрытия: «Это сохранённые наблюдения, а не установленная причина сбоя». Не добавлять стену дисклеймеров.

## DTO / API (зафиксированный контракт)

Новый `GET /api/jobs/{job_id}/failure-comparison` без body/query режима/выбранного baseline. Invalid ID →400; current retained Job not found →404; внутренний storage/request exception →обычный error, не no-match. Missing/mismatched supported evidence →200 с typed state.

```ts
type FailureComparison = {
  schema: 1;
  basis: 'saved_run_comparison';
  state: 'matched' | 'no_comparable' | 'unknown' | 'unsupported';
  job_id: string;
  reason: string | null; // фиксированный reason code, не сырой exception
  message: string;      // короткая локализованная причина
  scope: {jobs_scanned: number; reports_read: number; truncated: boolean};
  comparison: null | {
    confidence: 'trusted' | 'reference';
    detail_state: 'available' | 'limited';
    baseline: {job_id: string; finished_at: number};
    step: {index: number; kind: string; label: string};
    inputs_equal: true;
    unknown_environment: string[]; // fixed field keys, no observed secret values
    current: StepObservation;
    baseline_step: StepObservation;
    current_target: null | {
      state: 'absent' | 'unique' | 'ambiguous';
      checks: {target_index: number; matches: number;
               visible_matches: number|null; enabled_matches: number|null}[];
    };
  };
};
type StepObservation = {
  status: 'ok' | 'failed';
  layer: 'selector' | 'tree-text' | 'ocr' | 'template' | 'point' | null;
  shot: string|null; // safe validated basename only, URLs compose client-side
};
```

Не передавать params, account identities, XML, raw recipe, resolver.detail, error/log либо environment snapshots в новый DTO. label ≤160 символов из frozen recorded label; UI esc на любом тексте. Target selector strings повторно не передавать: существующий replay уже показывает их в деталях; new comparison uses ordinal counts. Секции DTO не означают, что baseline имеет target XML.

Reasons: `snapshot_missing`, `report_missing`, `report_invalid`, `inputs_unknown`, `environment_invalid`, `unsupported_flow`, `private_evidence`, `no_clean_history`, `known_environment_mismatch`, `no_matching_inputs`, `search_window_exhausted`. Reason choice: current prerequisites fail first → unknown/unsupported; иначе наличие eligible input candidates определяет no_matching_inputs / no_clean_history, затем environment rejects, затем missing/corrupt reports. Если окно исчерпано — message явно «В проверенной части журнала…». Пустое множество ≠ доказательство, что clean никогда не было.

Внутренние интерфейсы:

```python
# backend/farm/failure_comparison.py
compare(job, retained_jobs: list, artifacts_root) -> dict
# Чистый относительно окружения: единственное I/O — bounded reads saved artifacts.
# Верхний orchestration: validate failed, filter/rank candidates, load reports,
# once failure_replay.analyze(job, root) if useful and index-safe, project DTO.
```

В API собрать latest 501 ссылку на Job под runner._lock, затем отпустить lock; первый 500 передать compare + отдельный признак truncation через внутренний wrapper/argument `truncated=False` (сигнатуру реализовать `compare(job, retained_jobs, artifacts_root, *, truncated=False)`). Не использовать list_jobs(with_log) и не сериализовать 500 logs. Completed snapshots копировать под job._state_lock без удержания runner lock во время disk reads. Keep strong `_scenario` refs на время запроса. Для snapshot запрещено передавать live mutable params/timeline дальше без deepcopy. Report identity reconciliation защищает от finished_at-before-write.

## UI placement и состояния

`frontend/js/jobs.js:jobVisualStepsHtml`: после `${err}`, перед `${replay}` добавить `<div id="jobComparison">…</div>`. Не добавлять панель в failure-clusters modal: существующая «Открыть пример» ведёт сюда и автоматически получает её.

- Один auto GET после failed + finite finished_at; loading «Ищем сохранённый запуск для сравнения…» компактно в этом месте.
- matched collapsed `<details>` summary: «Сравнить шаг N с успешным запуском от …». Badge внутри summary: trusted «Сопоставимый запуск» или reference «Среда проверена не полностью». Содержание — максимум 3 факта + 2 изображения; baseline report link `/api/jobs/{baseline_id}/report.html#step-{index}`.
- limited: summary остаётся, внутри «Подходящий запуск найден, но подробности этого шага не сохранены»; не показывать green/red как полное объяснение.
- no_comparable/unknown/unsupported: одна спокойная строка с конкретной причиной; без disabled CTA и без автоповторов. Unknown env сам по себе приводит к reference, не к no-comparable.
- network/500/schema error: «Не удалось загрузить сравнение» + «Повторить». Manual retry — только чтение.
- Сохранить open state `<details>`, focus и кадры при refreshJobLog/paintJobSteps; сетевые ответы owned by job id + seq, смена job/reset отменяет владение. Report появляется в artifacts после early report_missing: один bounded recheck, аналог existing replay. Не retry для постоянного invalid/unsupported. Успешный/unknown ответ cache только на время выбранной карточки; повторное открытие читает retention заново.
- 2 колонки на широком экране, 1 на узком, img object-fit:contain; captions/alt с фазой и номером шага, текстовый status, keyboard native details. Без новых библиотек.

## Task 1: Подбор baseline и безопасный read-only контракт

**Files:** Create `backend/farm/failure_comparison.py`, `backend/tests/test_failure_comparison.py`; Modify `backend/farm/api/jobs.py`; reuse `failure_replay.py` readers/parsers и `block_catalog._full_clean` без ослабления их проверок.

**Interfaces:** produces `compare(job, retained_jobs, artifacts_root, *, truncated=False) -> dict` и GET выше; consumes retained Job/frozen recipe + existing report/environment contracts.

- [ ] Написать fixture builder с двумя normalized recorded frozen scenarios (через существующий fake setup), full retained Jobs, explicitly bound env и on-disk reports. Fixtures не выдают себя за реальные runs; patched ADB/control/VLM/submit должны бросать при вызове.
- [ ] Добавить parametrized tests: exact clean pair accepted; same bundle but changed params/bindings/serial/speed excluded; empty bindings valid, None unknown; bool/int и missing/null inputs distinct; order bindings preserved; passed+operator/retried/skipped/blind/fallback/incomplete timeline не clean; revision/report/job/time mismatch; future baseline excluded; newer failure не затирает более старый retained clean.
- [ ] Добавить flow cases: loop/branch/call/optional/retries/finish/budget unknown kinds unsupported; n>1, duplicate indices, hole prefix, two failed records rejected; submit repeat отдельными Jobs допустим.
- [ ] Добавить environment cases: known Android/version/language mismatch excludes even amid unknowns; same stable measured env trusted; unknown language/absent env reference; empty override known; changed during run excluded; malformed bound env unknown, not reference. Trusted older outranks partial newer; tie stable.
- [ ] Добавить retention/bounds cases: missing Job/scenario/report, report-only legacy fixture, too large/deep params/report, ≤500 metadata/≤25 report reads и truthful truncation. No secret strings in DTO/logs. Missing current is API404, invalid id400.
- [ ] Run `cd backend && python -m pytest -q tests/test_failure_comparison.py` → сначала ожидаемый failure нового контракта, затем implement и PASS. Не выполнять реальные freeze/execute сценарии вне isolated fixtures.

## Task 2: Содержательные факты шага и безопасные ссылки

**Files:** Modify `backend/farm/failure_comparison.py`, `backend/farm/api/jobs.py`, `backend/farm/report.py`; extend `backend/tests/test_failure_comparison.py`, `backend/tests/test_report_html.py`; create `backend/tests/test_comparison_artifact_safety.py`.

**Interfaces:** Task1 comparison DTO наполнить StepObservation/current_target; report anchor `step-{integer index}`; существующий artifact endpoint сохраняет формат ответа/CSP/nosniff.

- [ ] Tests: clean selector + current XML absent/ambiguous → available facts; unique target without visibility flags retains null; wait_gone wording semantics in Task3; current layer None не absent; no clean XML не генерирует baseline target count; both shots selected exactly at failed index; post-step clean caption contract. No shots + unknown target + same/no layer → limited.
- [ ] Tests: private_screen/account failure returns no shot/targets; failure replay index отличается → do not borrow its facts. Absent image remains null even if Job.artifacts lists it; valid saved file works even if artifacts list empty. Never use expected crop as baseline.
- [ ] Implement projection using failure_replay.analyze once for current only; do not return raw selector/detail/error. Verify shot names against exact expected names (`99_failure.jpg`, `step_{i+1:02d}.jpg`), regular files in exact Job directory, no symlinks.
- [ ] Harden existing image transport route `artifact` narrowly: validate job ID + basename, no slash/backslash/NUL, reject symlink directory/file and paths outside **this** Job, not merely global ARTIFACTS_DIR. Preserve existing file types and response headers. Tests external symlink, symlink to sibling Job, traversal, missing file and valid jpg; no change to unrelated storage.
- [ ] Add numeric anchors to valid report steps in `report.render_html`; malformed index gets no anchor. Test #step-0/#step-N resolves to actual index, labels HTML escaped. Link uses same validated baseline Job/report from DTO.
- [ ] Run Task1 tests + `tests/test_comparison_artifact_safety.py tests/test_report_html.py tests/test_failure_replay.py` → PASS. Это ограниченная regression проверка изменённых paths.

## Task 3: Автоматическое сравнение в существующей карточке ошибки

**Files:** Modify `frontend/js/jobs.js`, `frontend/css/jobs.css`; Create `backend/tests/test_job_failure_comparison_js.py`; при наличии owning localized keys использовать текущий ru locale файл, не вводить новый i18n слой.

**Interfaces:** produces `jobComparisonReset()`, `jobComparisonSync(job)`, `jobComparisonLoad(id)`, `jobComparisonHtml(id)`; consumes DTO Task1/2. Hook resetJobView, refreshJobLog and jobVisualStepsHtml.

- [ ] Node VM test на actual backend DTO: one request on completed failure opening; no request while unfinished/passed/private excluded; polling does not duplicate; switching/closing ignores late response; manual retry only after request/schema error; one report appearance recheck after early report_missing.
- [ ] Test matched trusted/ref labels, 2 frames + explicit phases, missing image fallback, no clean XML assertions, wait_gone interpretation, same layer/no details limited, no-comparable specific reason, escaped hostile label/message, encoded safe job URLs, correct #step index link.
- [ ] Implement state/request ownership mirroring replay, but keep separate state to avoid making replay dependent on comparison success. Preserve details open state across refresh; don't reset focus on repaint or show stale cached response on new Job.
- [ ] Style only new comparison block: inline placement after error, native disclosure, 2→1 column responsive image grid; no tabs/settings/modal.
- [ ] Run `cd backend && python -m pytest -q tests/test_job_failure_comparison_js.py tests/test_job_failure_replay_js.py tests/test_job_visual_steps_js.py tests/test_failure_clusters_js.py` → PASS.
- [ ] Run combined targeted suite once after final edits; if no new changes/failures, не повторять full suite ради количества проверок. Использовать текущий project Python env, при отсутствии pytest сообщить limitation, не устанавливать пакет без необходимости.
- [ ] Render local fixture view с deterministic test server/fake API, если доступен UI harness; inspect desktop/mobile collapse, captions, empty/error state и one-click report anchor. Никаких запросов к реальным устройствам/production. Если браузерный harness недоступен, явно отделить Node contract checks от визуальной проверки.

## Hard blocks и граница готовности

**Для реализации blockers нет:** все нужные входы есть у современных retained Jobs, полезные наблюдения доступны условно, DTO/UI реализуемы без runtime изменений. **Для каждой конкретной пары blockers:** отсутствие exact inputs/frozen snapshot/matching report; известная несовместимость среды; unsupported control flow; private evidence. Это нормальные локальные состояния функции.

**Не решается этим slice:** история после process restart/pruning; полный chronological trace циклов; clean per-step XML/pre-action frames; идентичность серверной сессии, network/backend flags или невидимого app state; семантический screenshot diff; causal diagnosis. Для durable baseline нужен отдельный осознанный формат сохранения входных fingerprints/recipe/evidence и retention policy, а не реконструкция из старого report. Не расширять эту задачу до такого хранилища.

**Минимальный end-to-end done:** реальный backend fixture route отдаёт правильную пару + XML target facts/два кадра; реальный job detail auto-load показывает этот DTO на том же шаге и link открывает anchored baseline report; несовпадающие/unknown/private cases правдивы; no ADB/LLM/execution; targeted tests pass. Только green/red сравнение не считается выполнением feature. На текущих 3 legacy local reports expected unknown/no-comparable, а не fake baseline. Пользовательская польза/покрытие реальных запусков пока не измерены.

## Brief следующему исполнителю

Реализовать только Tasks1–3, без расширения runtime, без новых разделов, без loop trace и durable store. Сначала строгие identity/clean/input guards и двухуровневая классификация среды, затем содержательные step evidence, затем авто-показ в job detail. Опаснее всего: требовать verified locale и скрыть функцию у большинства устройств; либо, наоборот, молча назвать unknown environment совпавшей. Правильный компромисс — один автоматически подобранный reference с короткой честной подписью. Не выдавать current XML vs clean resolver hit за два одинаковых снимка одной фазы, а различие за причину. Изменяемые файлы проверить на параллельные правки перед каждым patch; не затрагивать чужой dirty tree.


## Implementation verification — 2026-12-01

Implemented and reviewed. Final bounds include the current report within the 25-read budget. A pre-publication `report_invalid` (partially written report) is rechecked once upon report publication, just like `report_missing`; already-published invalid reports never poll. See the accompanying comparison audit for actual coverage and limits.
