'use strict';

/* Profiles and runs are independent historical observations. This panel never
   collects diagnostics or starts work without the existing run dialog. */
const CM = {owner: null, request: 0, data: null, query: '', filter: 'all', android: '', version: '', language: '', package: '', measuring: false, filtersOpen: false, measureOpen: false, expandedRows: new Set()};
const CM_STATES = {
    clean: ['Чистый прогон', 'ok'], failed: ['Сбой прогона', 'bad'],
    partial: ['Неполный / с вмешательством', 'warn'],
    unknown: ['Недостаточно данных', ''], needs_recheck: ['Сценарий изменился', ''],
    app_updated: ['Версия приложения изменилась', 'warn'],
    untested: ['Нет проверки', ''],
};

function compatibilityMatrixHtml(key) {
    return `<section id="compatibilityMatrix" class="compatibility-matrix" data-scenario="${esc(key)}" aria-label="Проверки на телефонах" hidden>
        <div data-cm-body><p class="cm-note">Откройте таблицу, чтобы сравнить сохранённые проверки устройств.</p></div>
    </section>`;
}

function compatibilityMatrixToggle(owner) {
    if (!owner.hidden && (CM.owner !== owner || !CM.data)) loadCompatibilityMatrix(owner.dataset.scenario);
}

function compatibilityDate(value, seconds = false) {
    if (!value) return 'Время неизвестно';
    const date = new Date(seconds ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? 'Время неизвестно' : date.toLocaleString('ru-RU');
}

function compatibilityDisplayState(row) {
    return row.state === 'clean' && row.app_version_review?.state === 'changed' ? 'app_updated' : row.state;
}

function compatibilityFilterRows(rows, query, filter, dimensions = {}) {
    const needle = query.trim().toLocaleLowerCase('ru');
    return rows.filter(row => {
        if (filter === 'untested' ? row.tested_current : filter !== 'all' && compatibilityDisplayState(row) !== filter) return false;
        const combinations = row.environment?.combinations || [];
        if (['android', 'version_name', 'language'].some(key => dimensions[key]) && !combinations.some(item =>
            ['android', 'version_name', 'language'].every(key => !dimensions[key] || String(item.tested?.[key] ?? '__unknown__') === dimensions[key]))) return false;
        const values = row.profile?.values || {};
        return [row.name, row.serial, ...Object.values(values), ...combinations.flatMap(item => [item.package, ...Object.values(item.tested || {})])].join(' ').toLocaleLowerCase('ru').includes(needle);
    });
}

function compatibilityValue(value) {
    return value == null ? '<span class="cm-note">Неизвестно</span>' : esc(Array.isArray(value) ? value.join(', ') : value);
}

function compatibilityRepeatabilityHtml(row, index) {
    const repeat = row.repeatability;
    if (!repeat || ['not_recorded', 'uncomparable'].includes(repeat.state)) return '';
    const unavailable = '<div class="cm-repeat-error cm-row-message"><p class="cm-note" role="alert">Результаты повторов недоступны.</p><button type="button" class="sm ghost" onclick="compatibilityRefresh()">Повторить загрузку</button></div>';
    if (repeat.state === 'unavailable') return unavailable;
    if (repeat.state !== 'available') return '';
    const outcomes = [['clean', 'Без сбоя'], ['failed', 'Сбой'], ['intervened', 'С вмешательством'], ['cancelled', 'Отменено'], ['unknown', 'Итог неизвестен']];
    const limit = Math.min(20, Number.isInteger(repeat.max_attempts) && repeat.max_attempts > 0 ? repeat.max_attempts : 20);
    if (!Number.isInteger(repeat.total) || repeat.total < 0 || repeat.total > limit || !repeat.counts
        || outcomes.some(([key]) => !Number.isInteger(repeat.counts[key]) || repeat.counts[key] < 0)
        || outcomes.reduce((sum, [key]) => sum + repeat.counts[key], 0) !== repeat.total) return unavailable;
    if (repeat.total < 2) return '';
    const counts = outcomes.filter(([key]) => repeat.counts[key] > 0)
        .map(([key, label]) => `${label}: ${repeat.counts[key]}`).join(' · ');
    const retention = repeat.retention || {};
    return `<details class="cm-repeatability"${CM.expandedRows.has(row.serial) ? ' open' : ''} ontoggle="compatibilityRememberDetails(${index},this.open)">
      <summary><span class="cm-repeat-summary"><span>Результаты повторов</span><span class="cm-repeat-counts">${counts}</span></span></summary>
      <div class="cm-repeat-body">
        ${repeat.mixed && repeat.counts.clean > 0 && repeat.counts.failed > 0 ? '<p>Разные результаты: есть прогоны без сбоя и со сбоем.</p>' : ''}
        <p>В выборке: ${repeat.total}. Показываем до ${limit} последних сопоставимых попыток из сохранённых.${repeat.limited ? ' В этой группе есть более старые попытки — они не показаны.' : ''}</p>
        <p>Период: ${esc(compatibilityDate(repeat.first_at, true))} — ${esc(compatibilityDate(repeat.last_at, true))}.</p>
        <p>Один телефон, версия сценария и совпадающие измеренные поля среды. Не учитываются параметры запуска и состояние аккаунта. Причина сбоев по этим числам не определяется.</p>
        ${retention.truncated ? '<p>Часть старой истории удалена при заполнении хранилища.</p>' : ''}
        ${retention.history_reset ? '<p>История сбрасывалась; более ранние попытки недоступны.</p>' : ''}
      </div>
    </details>`;
}

function compatibilityRowHtml(row, index) {
    const profile = row.profile || {}, values = profile.values || {};
    const state = CM_STATES[compatibilityDisplayState(row)] || CM_STATES.unknown;
    const error = profile.last_error;
    const errorText = error?.code === 'offline' ? 'Последний замер: устройство было не в сети'
        : 'Последний замер не удался';
    const profileRows = [
        ['Android / API', [values.android, values.api].filter(value => value != null && value !== '').join(' / ')],
        ['Сборка', [values.build_type, ...(values.build_tags || [])].filter(Boolean).join(' · ')],
        ['Обновление безопасности', values.security_patch],
    ].filter(([, value]) => value != null && value !== '');
    const profileHtml = profile.checked_at && profileRows.length
        ? `<dl class="cm-facts">${profileRows.map(([label, value]) => `<div><dt>${label}</dt><dd>${compatibilityValue(value)}</dd></div>`).join('')}</dl><span class="cm-note">Исторический снимок · ${esc(compatibilityDate(profile.checked_at))}</span>` : '';
    const environment = compatibilityEnvironmentHtml(row);
    const versionReview = compatibilityVersionReviewHtml(row);
    const canMeasure = !!(CM.package || row.environment?.combinations?.[0]?.package);
    const extra = profileHtml || environment || versionReview || error || canMeasure;
    return `<article class="cm-device-row" role="listitem"><div class="cm-device-main">
      <span class="cm-device-link">
        <span class="cm-device-icon" aria-hidden="true"><svg class="ic"><use href="#i-phone"/></svg></span>
        <span><span class="cm-device-name">${esc(row.name)}</span><span class="cm-note">${row.online ? 'В сети' : 'Не в сети'}</span></span>
      </span>
      <span class="cm-result"><strong class="cm-status" data-tone="${state[1]}">${state[0]}</strong>
        ${row.evidence ? `<span class="cm-note">${esc(compatibilityDate(row.evidence.finished_at, true))}</span>` : ''}
      </span><button type="button" class="sm cm-check" aria-label="${esc(t('cm.check_phone', {name: row.name}))}" onclick="compatibilityRun(${index})"${row.online ? '' : ` disabled title="${esc(t('cm.connect_hint'))}"`}>${esc(t('cm.check'))}</button></div>
      ${row.app_version_review?.state === 'changed' ? versionReview : ''}
      ${!row.online ? `<p class="cm-note cm-row-message">${esc(t('cm.connect_hint'))}</p>` : row.evidence && !row.tested_current ? `<p class="cm-note cm-row-message">${esc(t('cm.old_result'))}</p>` : ''}
      ${error ? `<p class="cm-note cm-measure-error cm-row-message" role="alert">${errorText} · ${esc(compatibilityDate(error.checked_at))}</p>` : ''}
      ${compatibilityRepeatabilityHtml(row, index)}
      ${extra ? `<details class="cm-diagnostics"><summary>Данные устройства и замеры</summary><div class="cm-diagnostics-body cm-device-data">
          ${row.app_version_review?.state === 'changed' ? '' : versionReview}${environment}
          ${profileHtml ? `<div class="cm-profile"><h4>Системный профиль</h4>${profileHtml}</div>` : ''}
          <div class="cm-row-actions"><button type="button" class="sm" onclick="compatibilityMeasure(${index})"${row.online && !CM.measuring ? '' : ' disabled'}>${error ? 'Повторить замер' : 'Измерить среду'}</button><button type="button" class="sm ghost" onclick="compatibilityDevice(${index})">Об устройстве</button></div>
        </div></details>` : ''}
    </article>`;
}

function compatibilityCurrent() {
    return CM.owner && $('compatibilityMatrix') === CM.owner
        && CM.data?.scenario_key === CM.owner.dataset.scenario;
}

function compatibilityRememberDetails(index, open) {
    if (!compatibilityCurrent()) return;
    const serial = CM.data.rows[index]?.serial;
    if (serial) CM.expandedRows[open ? 'add' : 'delete'](serial);
}

function compatibilityRenderRows() {
    if (!compatibilityCurrent()) return;
    const rows = compatibilityFilterRows(CM.data.rows, CM.query, CM.filter, {android: CM.android, version_name: CM.version, language: CM.language});
    const target = $('cmRows'), count = $('cmCount');
    if (target) target.innerHTML = rows.length ? rows.map(row => compatibilityRowHtml(row, CM.data.rows.indexOf(row))).join('')
        : '<p class="cm-empty">Ничего не найдено. Измените поиск или фильтр.</p>';
    if (count) count.textContent = `Показано ${rows.length} из ${CM.data.rows.length}`;
    const filterSummary = $('cmFiltersSummary'), active = [CM.android, CM.version, CM.language].filter(Boolean).length;
    if (filterSummary) filterSummary.textContent = 'Фильтры среды' + (active ? ` · ${active}` : '');
}

function compatibilitySetFilter(value) { CM.filter = value; compatibilityRenderRows(); }
function compatibilitySetQuery(value) { CM.query = value; compatibilityRenderRows(); }

function compatibilityRun(index) {
    if (!compatibilityCurrent()) return;
    const row = CM.data.rows[index];
    if (row?.online) openRunDialog({scenario: CM.data.scenario_key, serials: [row.serial]});
}

function compatibilityDevice(index) {
    if (!compatibilityCurrent()) return;
    const row = CM.data.rows[index];
    if (row) deviceInfo(row.serial);
}

function compatibilityRefresh() {
    const owner = $('compatibilityMatrix');
    if (owner) loadCompatibilityMatrix(owner.dataset.scenario);
}

async function loadCompatibilityMatrix(key) {
    const owner = $('compatibilityMatrix');
    if (!owner || owner.dataset.scenario !== key) return;
    const body = owner.querySelector('[data-cm-body]');
    if (!body) return;
    if (CM.owner !== owner) { CM.query = ''; CM.filter = 'all'; CM.android = ''; CM.version = ''; CM.language = ''; CM.package = ''; CM.filtersOpen = false; CM.measureOpen = false; CM.expandedRows.clear(); }
    CM.owner = owner; CM.data = null;
    const request = ++CM.request;
    const current = () => CM.request === request && $('compatibilityMatrix') === owner && owner.dataset.scenario === key;
    body.innerHTML = '<p class="cm-note" role="status">Загружаем сохранённые проверки…</p>';
    try {
        const data = await api('/api/scenarios/' + encodeURIComponent(key) + '/compatibility');
        if (!current()) return;
        if (data.scenario_key !== key || !Array.isArray(data.rows)) throw new Error('Сервер вернул неполный ответ.');
        CM.data = data;
        if (!data.rows.length) {
            body.innerHTML = '<p>Нет устройств для сравнения. Подключите устройство в разделе «Ферма».</p><button type="button" class="sm" onclick="compatibilityRefresh()">Обновить</button>';
            return;
        }
        const hasResults = data.rows.some(row => row.evidence || row.environment?.combinations?.length);
        const showSearch = data.rows.length > 5 || hasResults;
        if (!hasResults) { CM.filter = 'all'; CM.android = ''; CM.version = ''; CM.language = ''; }
        if (!showSearch) CM.query = '';
        const durable = data.evidence_scope === 'durable_and_retained_completed_jobs';
        const historyNote = durable
            ? 'История сохраняется после перезапуска. При заполнении старые записи удаляются.'
            : 'После очистки журнала или перезапуска сервера старые результаты могут отсутствовать.';
        const historyWarning = data.evidence_storage === 'unavailable'
            ? '<p class="cm-note" role="alert">История проверок недоступна. Показаны только результаты текущего сеанса.</p>' : '';
        body.innerHTML = `${historyWarning}${hasResults ? `<div class="cm-overview"><strong>Есть прогоны: ${data.summary.tested} из ${data.summary.total}</strong><span class="cm-note">Текущая версия сценария · без прогона: ${data.summary.untested}${data.summary.app_updates ? ` · обновлено приложение: ${data.summary.app_updates}` : ''}</span></div>` : '<p class="cm-note cm-first-check"><strong>Проверок пока нет.</strong> Выберите телефон и нажмите «Проверить».</p>'}
          ${!hasResults && showSearch ? `<div class="cm-controls"><label for="cmSearch">Найти телефон<input id="cmSearch" type="search" placeholder="Имя телефона" value="${esc(CM.query)}" oninput="compatibilitySetQuery(this.value)"></label></div>` : ''}
          ${!hasResults ? '<details class="cm-tool cm-advanced"><summary>Дополнительно</summary>' : ''}
          <div class="cm-controls">${hasResults ? `<label for="cmSearch">Поиск<input id="cmSearch" type="search" placeholder="Устройство, Android, приложение" value="${esc(CM.query)}" oninput="compatibilitySetQuery(this.value)"></label>` : ''}
            ${hasResults ? `<label for="cmFilter">Результат<select id="cmFilter" onchange="compatibilitySetFilter(this.value)">
              ${[['all', 'Все устройства'], ['untested', 'Без проверки текущей версии'], ['clean', 'Чистый прогон'], ['failed', 'Сбой прогона'], ['partial', 'Неполный / с вмешательством'], ['needs_recheck', 'Сценарий изменился'], ['app_updated', 'Версия приложения изменилась'], ['unknown', 'Недостаточно данных']].map(([value, label]) => `<option value="${value}"${CM.filter === value ? ' selected' : ''}>${label}</option>`).join('')}
            </select></label>` : ''}<button type="button" class="sm" onclick="compatibilityRefresh()">Обновить</button></div>
          <div class="cm-tools">${hasResults ? `<details class="cm-tool"${CM.filtersOpen ? ' open' : ''} ontoggle="CM.filtersOpen=this.open"><summary id="cmFiltersSummary">Фильтры среды</summary><div class="cm-controls cm-dimensions">${compatibilityDimensionFilters(data.rows)}</div></details>` : ''}
          <details id="cmMeasureOptions" class="cm-tool"${CM.measureOpen ? ' open' : ''} ontoggle="CM.measureOpen=this.open"><summary>Измерить среду</summary><label class="cm-package" for="cmPackage">Приложение для замера<input id="cmPackage" type="text" placeholder="com.example.app" value="${esc(CM.package)}" oninput="CM.package=this.value.trim();compatibilityRenderRows()" aria-describedby="cmPackageHelp"></label>
          <p id="cmPackageHelp" class="cm-note">Без package — приложение из прогона. Замер только читает версии и язык. Затем откройте «Данные устройства и замеры» под нужным телефоном.</p></details></div>${!hasResults ? '</details>' : ''}<p id="cmMeasureStatus" class="cm-note" role="status"></p>
          <p id="cmCount" class="cm-note" role="status"${!showSearch ? ' hidden' : ''}></p>
          <div id="cmRows" class="cm-device-list" role="list" aria-label="Проверки сценария по устройствам"></div>
          ${hasResults ? `<details class="cm-explanation"><summary>Как читать результаты</summary>
            <ul class="cm-guide"><li>Результат — последний завершённый прогон. «Проверить» откроет окно запуска.</li><li>Нет проверки — нет вывода о совместимости. Прогон не подтверждает допуск сервисом.</li><li>После изменения версии приложения нужна повторная проверка на этом телефоне. Совпадение версий само по себе не подтверждает совместимость.</li><li>Среда связана с запуском; системный профиль измерен отдельно. Текущий замер актуален 5 минут.</li><li>Язык — настройка Android для приложения. Язык экранов может отличаться; неизвестное значение не заменяется системным.</li><li>${historyNote}</li></ul>
          </details>` : ''}`;
        compatibilityRenderRows();
    } catch (error) {
        if (!current()) return;
        CM.data = null;
        body.innerHTML = `<div class="cm-load-error" role="alert"><svg class="ic" aria-hidden="true"><use href="#i-alert-circle"/></svg><span>${esc(t('compatibility.load_error'))}</span><button type="button" class="sm" onclick="compatibilityRefresh()">${esc(t('common.retry'))}</button></div>`;
    }
}


function compatibilityDimensionFilters(rows) {
    return [['android', 'Android', 'android'], ['version_name', 'Версия приложения', 'version'], ['language', 'Язык приложения', 'language']].map(([key, label, field]) => {
        const values = [...new Set(rows.flatMap(row => (row.environment?.combinations || []).map(item => String(item.tested?.[key] ?? '__unknown__'))))].sort();
        return `<label for="cmDim${field}">${label}<select id="cmDim${field}" onchange="CM.${field}=this.value;compatibilityRenderRows()"><option value="">Все</option>${values.map(value => `<option value="${esc(value)}"${CM[field] === value ? ' selected' : ''}>${value === '__unknown__' ? 'Неизвестно' : esc(value)}</option>`).join('')}</select></label>`;
    }).join('');
}

function compatibilitySnapshotHtml(snapshot) {
    if (!snapshot) return '<span class="cm-note">Не измерено</span>';
    return `Android ${compatibilityValue(snapshot.android)} · v${compatibilityValue(snapshot.version_name)} (${compatibilityValue(snapshot.version_code)})<br>Язык Android для приложения: ${compatibilityValue(snapshot.language)}<br><span class="cm-note">Системная локаль: ${compatibilityValue(snapshot.system_locale)} · ${esc(compatibilityDate(snapshot.observed_at, true))}</span>`;
}

function compatibilityEnvironmentHtml(row) {
    const environment = row.environment || {}, combinations = environment.combinations || [], current = environment.current || {};
    const states = {verified: 'Измеренные поля совпадают', changed: 'Среда изменилась', unknown: 'Недостаточно замеров', stale: 'Текущий замер устарел'};
    if (!combinations.length && !Object.keys(current).length) return '';
    return `<details class="cm-environment"><summary>${combinations.length ? `Сочетания запусков: ${combinations.length}` : 'Текущая среда'}</summary>
      ${combinations.map(item => `<div class="cm-combination"><strong>${esc(item.package)}</strong><span class="cm-note">${esc(CM_STATES[item.run_state]?.[0] || 'Недостаточно данных')} · ${esc(compatibilityDate(item.finished_at, true))}</span><p>При запуске: ${compatibilitySnapshotHtml(item.tested)}</p><span class="cm-note">Замеры до/после: ${item.measurement_state === 'verified' ? 'поля совпали' : item.measurement_state === 'changed' ? 'обнаружены изменения' : 'неполные данные'}</span><p>Сейчас: ${compatibilitySnapshotHtml(current[item.package])}</p><strong>${esc(states[item.current_state] || states.unknown)}</strong></div>`).join('')}
      ${Object.entries(current).filter(([packageName]) => !combinations.some(item => item.package === packageName)).map(([packageName, snapshot]) => `<div class="cm-combination"><strong>${esc(packageName)}</strong><p>Текущий замер: ${compatibilitySnapshotHtml(snapshot)}</p><span class="cm-note">Нет связанного завершённого прогона</span></div>`).join('')}
      </details>`;
}

async function compatibilityMeasure(index) {
    if (!compatibilityCurrent() || CM.measuring) return;
    const owner = CM.owner, key = CM.data.scenario_key, row = CM.data.rows[index];
    if (!row?.online) return;
    const packageName = CM.package || row.environment?.combinations?.[0]?.package;
    const status = $('cmMeasureStatus');
    if (!packageName) {
        if (status) status.textContent = 'Укажите package приложения для замера.';
        CM.measureOpen = true;
        const options = $('cmMeasureOptions');
        if (options) options.open = true;
        $('cmPackage')?.focus();
        return;
    }
    CM.measuring = true;
    if (status) status.textContent = 'Измеряем версии и локаль…';
    compatibilityRenderRows();
    try {
        await api('/api/scenarios/' + encodeURIComponent(key) + '/compatibility/environment', {
            method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({package: packageName, serials: [row.serial]})
        });
        if (CM.owner === owner && $('compatibilityMatrix') === owner) await loadCompatibilityMatrix(key);
    } catch (error) {
        if (CM.owner === owner && $('compatibilityMatrix') === owner && status) status.textContent = 'Замер не выполнен. ' + error.message;
    } finally {
        CM.measuring = false;
        compatibilityRenderRows();
    }
}


function compatibilityVersionReviewHtml(row) {
    const review = row.app_version_review;
    if (!review?.apps?.length || review.state === 'unknown') return '';
    if (review.state === 'changed') {
        const version = value => `v${esc(value?.version_name ?? 'неизвестно')} (${esc(value?.version_code ?? 'неизвестно')})`;
        return `<div class="cm-combination"><strong>Нужна повторная проверка</strong><p>Прошлый чистый прогон относится к другой версии приложения. Нажмите «Проверить сценарий», чтобы открыть окно запуска.</p>
          ${review.apps.filter(app => app.state === 'changed').map(app => `<p>${esc(app.package)}: ${version(app.tested)} → ${version(app.current)}<br><span class="cm-note">Замер: ${esc(compatibilityDate(app.current?.observed_at, true))}</span></p>`).join('')}</div>`;
    }
    const note = review.state === 'same' ? 'Измеренные версии приложений совпадают с прошлым прогоном. Это не подтверждает работу сценария сейчас.'
        : review.state === 'stale' ? 'Замер версии устарел. Измерьте среду, чтобы проверить, менялось ли приложение.'
        : 'Недостаточно данных для сравнения версий приложения. Измерьте среду; неизвестная версия не считается обновлением.';
    return `<p class="cm-note">${note}</p>`;
}
