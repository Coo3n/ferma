'use strict';

/* Only GET requests; the wizard's draft and execution state stay untouched. */
const SCENARIO_COMPARE = {seq: 0, key: '', name: '', versions: [], before: '', after: '', result: null, busy: false, error: '', listed: false};
const SCENARIO_COMPARE_SCOPE = 'Только сохранённые шаги AI-мастера. Параметры сценария и содержимое вызываемых сценариев не входят в снимки. Несохранённые правки не сравниваются.';

function scenarioComparisonLabel(step) {
    try { return aiStepLabel(step); }
    catch (_) { return String(step?.kind || 'Шаг') + ' (сохранённая версия)'; }
}

function scenarioComparisonValue(value, present = true) {
    return present ? esc(JSON.stringify(value, null, 2) ?? 'null') : 'Поле отсутствует';
}

function scenarioComparisonStepCount(value) {
    const count = Number(value), last = count % 10, lastTwo = count % 100;
    const word = lastTwo >= 11 && lastTwo <= 14 ? 'шагов' : last === 1 ? 'шаг' : last >= 2 && last <= 4 ? 'шага' : 'шагов';
    return `${count} ${word}`;
}

function scenarioComparisonEmptyField(field) {
    const empty = (value, present) => !present || value === null || value === ''
        || (Array.isArray(value) && !value.length)
        || (typeof value === 'object' && value !== null && !Object.keys(value).length);
    // False and zero can change execution, so they always stay in the main list.
    return empty(field.before, field.before_present) && empty(field.after, field.after_present);
}

function scenarioComparisonResult(result) {
    const counts = result.counts;
    const summary = `<p class="scmp-counts" role="status">Добавлено: ${Number(counts.added)} · Удалено: ${Number(counts.removed)} · Изменено: ${Number(counts.changed)} · Без изменений: ${Number(counts.unchanged)}</p>`;
    if (!result.changes.length) return summary + '<p>Сохранённые шаги совпадают.</p>';
    const kinds = {added: 'Добавлен', removed: 'Удалён', changed: 'Изменён'};
    const labels = {kind: 'Действие', args: 'Настройки', selector: 'Элемент', optional: 'Необязательный шаг', retries: 'Повторы', note: 'Заметка', pos: 'Позиция', param: 'Параметр', text: 'Текст', value: 'Значение', seconds: 'Секунды', package: 'Приложение', timeout: 'Ожидание', any: 'Признаки', arms: 'Ветви'};
    const cell = (step, index, title) => `<div><h4>${title}${index === null ? '' : ' · шаг ' + (index + 1)}</h4>${step === null ? '<p>Нет шага</p>' : `<p>${esc(scenarioComparisonLabel(step))}</p><pre>${scenarioComparisonValue(step)}</pre>`}</div>`;
    const fields = list => `<dl>${list.map(field => `<div class="scmp-field"><dt>${esc(field.path.map(key => labels[key] || key).join(' → '))}</dt><dd class="scmp-pair"><div><b>Было</b><pre>${scenarioComparisonValue(field.before, field.before_present)}</pre></div><div><b>Стало</b><pre>${scenarioComparisonValue(field.after, field.after_present)}</pre></div></dd></div>`).join('')}</dl>`;
    return summary + result.changes.map(change => {
        const empty = change.fields.filter(scenarioComparisonEmptyField);
        const primary = change.fields.filter(field => !scenarioComparisonEmptyField(field));
        const position = change.kind === 'changed' ? `Было: шаг ${change.before_index + 1} → стало: шаг ${change.after_index + 1}`
            : change.kind === 'added' ? `Стало: шаг ${change.after_index + 1}` : `Было: шаг ${change.before_index + 1}`;
        return `<article class="scmp-change" data-kind="${esc(change.kind)}"><h3>${esc(kinds[change.kind] || change.kind)}: ${esc(scenarioComparisonLabel(change.after || change.before))}</h3>
          <p class="ai-note">${position}</p>
          ${change.kind === 'changed' ? `${primary.length ? fields(primary) : ''}${empty.length ? `<details class="scmp-empty-fields"><summary>Изменения пустых полей · ${empty.length}</summary>${fields(empty)}</details>` : ''}` : ''}
          <details><summary>Полные данные шага</summary><div class="scmp-pair">${cell(change.before, change.before_index, 'Было')}${cell(change.after, change.after_index, 'Стало')}</div></details></article>`;
    }).join('');
}

function scenarioComparisonPaint() {
    const dialog = document.getElementById('scenarioComparison');
    if (!dialog?.open) return;
    const state = SCENARIO_COMPARE;
    const option = value => state.versions.map(v => `<option value="${esc(v.version)}"${value === v.version ? ' selected' : ''}>${esc(aiWhen(v.created_at) || 'Дата не сохранена')} · ${esc(v.label || 'Без названия')} · ${scenarioComparisonStepCount(v.steps_count)} · ${esc(v.version)}</option>`).join('');
    dialog.innerHTML = `<div class="scmp-header"><h2 id="scenarioComparisonTitle">Сравнение версий</h2><button type="button" data-compare-close aria-label="Закрыть сравнение">Закрыть</button></div>
      <p class="ai-note">Сценарий: ${esc(state.name || state.versions.find(v => v.label)?.label || state.key)}</p>
      <p class="ai-note">Сохранённые шаги; несохранённые правки не входят.</p>
      <details class="scmp-scope"><summary>Что сравнивается</summary><p class="ai-note">${SCENARIO_COMPARE_SCOPE}</p><p class="ai-note">Перемещение может отображаться как удаление и добавление. Изменённые шаги сопоставлены по действию и позиции между совпадающими шагами; это не оценка качества версии.</p></details>
      ${state.listed && state.versions.length >= 2 ? `<div class="scmp-pair scmp-controls"><label>Было<select data-compare-side="before">${option(state.before)}</select></label><label>Стало<select data-compare-side="after">${option(state.after)}</select></label></div><button type="button" data-compare-run ${state.busy ? 'disabled' : ''}>${state.busy ? 'Сравниваем…' : 'Сравнить шаги'}</button>` : ''}
      ${state.busy && !state.listed ? '<p role="status">Загружаем сохранённые версии…</p>' : ''}
      ${state.listed && state.versions.length < 2 ? '<p>Нужны две разные сохранённые версии. Откройте сценарий в AI-мастере, измените шаги и сохраните — после этого появится вторая версия.</p>' : ''}
      ${state.error ? `<p role="alert">${esc(state.error)}</p><button type="button" data-compare-retry>Обновить историю</button>` : ''}
      <div class="scmp-results" aria-busy="${state.busy}">${state.result ? scenarioComparisonResult(state.result) : ''}</div>`;
}

function scenarioComparisonClose() {
    SCENARIO_COMPARE.seq++;
    document.getElementById('scenarioComparison')?.close();
}

async function scenarioComparisonOpen(key, name = '') {
    if (!key) return;
    let dialog = document.getElementById('scenarioComparison');
    if (!dialog) {
        dialog = document.createElement('dialog');
        dialog.id = 'scenarioComparison';
        dialog.className = 'scmp-dialog';
        dialog.setAttribute('aria-labelledby', 'scenarioComparisonTitle');
        dialog.addEventListener('cancel', () => { SCENARIO_COMPARE.seq++; });
        dialog.addEventListener('close', () => { SCENARIO_COMPARE.seq++; });
        dialog.addEventListener('click', event => {
            if (event.target.closest('[data-compare-close]')) scenarioComparisonClose();
            else if (event.target.closest('[data-compare-run]')) scenarioComparisonRun();
            else if (event.target.closest('[data-compare-retry]')) scenarioComparisonOpen(SCENARIO_COMPARE.key, SCENARIO_COMPARE.name);
        });
        dialog.addEventListener('change', event => {
            const side = event.target.dataset.compareSide;
            if (!['before', 'after'].includes(side)) return;
            const state = SCENARIO_COMPARE;
            state.seq++; state[side] = event.target.value; state.busy = false; state.result = null; state.error = '';
            scenarioComparisonPaint();
            dialog.querySelector(`[data-compare-side="${side}"]`)?.focus();
        });
        document.body.appendChild(dialog);
    }
    const state = SCENARIO_COMPARE, seq = ++state.seq;
    Object.assign(state, {key, name, versions: [], before: '', after: '', result: null, error: '', busy: true, listed: false});
    if (!dialog.open) dialog.showModal();
    scenarioComparisonPaint();
    dialog.querySelector('[data-compare-close]')?.focus();
    try {
        const data = await api('/api/scenario-comparison/' + encodeURIComponent(key));
        if (seq !== state.seq || !dialog.open) return;
        if (data.scope !== 'ai_saved_steps' || !Array.isArray(data.versions)) throw Error('Формат истории не распознан.');
        state.versions = data.versions;
        state.after = data.versions[0]?.version || '';
        state.before = data.versions[1]?.version || state.after;
        state.listed = true;
    } catch (error) {
        if (seq === state.seq) state.error = 'Не удалось загрузить историю: ' + (error.message || error);
    } finally {
        if (seq === state.seq) { state.busy = false; scenarioComparisonPaint(); dialog.querySelector('[data-compare-close]')?.focus(); }
    }
}

async function scenarioComparisonRun() {
    const state = SCENARIO_COMPARE, dialog = document.getElementById('scenarioComparison');
    if (!dialog?.open || state.busy || !state.before || !state.after) return;
    const seq = ++state.seq;
    state.busy = true; state.error = ''; state.result = null;
    scenarioComparisonPaint();
    try {
        const data = await api('/api/scenario-comparison/' + encodeURIComponent(state.key) + '/compare?before=' + encodeURIComponent(state.before) + '&after=' + encodeURIComponent(state.after));
        if (seq !== state.seq || !dialog.open) return;
        if (data.scope !== 'ai_saved_steps' || !Array.isArray(data.changes) || !data.counts) throw Error('Формат сравнения не распознан.');
        state.result = data;
    } catch (error) {
        if (seq === state.seq) state.error = 'Не удалось сравнить версии: ' + (error.message || error);
    } finally {
        if (seq === state.seq) { state.busy = false; scenarioComparisonPaint(); dialog.querySelector('[data-compare-run]')?.focus(); }
    }
}
