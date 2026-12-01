'use strict';

/* A read-only lens on the execution journal, independent of seen/cleared deviations. */
const FAILURE_CLUSTERS = {data:null, selected:'', mode:'repeated', seq:0, busy:false,
    opening:'', error:'', notice:'', last:0};

function failureClustersMount() {
    const list = $('dvnList');
    if (!list || $('failureClusters')) return;
    const entry = document.createElement('div');
    entry.id = 'failureClusters';
    entry.className = 'failure-clusters-entry';
    entry.innerHTML = '<button type="button" class="sm" aria-haspopup="dialog" onclick="failureClustersOpen()"><svg class="ic" aria-hidden="true"><use href="#i-layers"/></svg><span id="failureClustersTitle">Похожие сбои</span></button>';
    if ($('deviationFilters')) $('deviationFilters').append(entry);
    else list.before(entry);
}

function failureClustersOpen() {
    $('mTitle').textContent = 'Похожие сбои';
    $('mBody').innerHTML = '<div id="failureClustersBody" class="failure-clusters-panel"><p role="status">Загружаем группы сбоев…</p></div>';
    $('mActs').innerHTML = '';
    modalSheet('wide');
    openModal();
    failureClustersPaint();
    failureClustersPoll(true);
}

function failureClustersInvalidate() {
    FAILURE_CLUSTERS.seq += 1;
    FAILURE_CLUSTERS.busy = false;
    FAILURE_CLUSTERS.last = 0;
    FAILURE_CLUSTERS.data = null;
    FAILURE_CLUSTERS.selected = '';
    failureClustersPaint();
}

async function failureClustersPoll(force = false) {
    const state = FAILURE_CLUSTERS;
    if (!force && (!$('view-deviations')?.classList.contains('on') || state.busy || Date.now() - state.last < 15000)) return;
    if (state.busy) return;
    const seq = ++state.seq;
    state.busy = true;
    state.last = Date.now();
    try {
        const data = await api('/api/failure-clusters?limit=200');
        if (seq !== state.seq) return;
        if (data?.basis !== 'accepted_execution' || !Array.isArray(data.groups)) throw Error('Ответ с группами не распознан.');
        state.data = data;
        state.error = '';
    } catch (error) {
        if (seq === state.seq) state.error = String(error.message || error);
    } finally {
        if (seq === state.seq) { state.busy = false; failureClustersPaint(); }
    }
}

function failureClustersFilter(mode) {
    FAILURE_CLUSTERS.mode = mode === 'all' ? 'all' : 'repeated';
    FAILURE_CLUSTERS.selected = '';
    failureClustersPaint();
}

function failureClusterSelect(id) {
    if (!FAILURE_CLUSTERS.data?.groups.some(group => group.id === id)) return;
    FAILURE_CLUSTERS.selected = id;
    failureClustersPaint();
}

function failureClustersPaint() {
    const state = FAILURE_CLUSTERS, box = $('failureClustersBody');
    const data = state.data;
    const repeated = data?.groups.filter(group => group.count > 1) || [];
    setText($('failureClustersTitle'), data ? `Похожие сбои · ${repeated.length}` : 'Повторяющиеся сбои');
    if (!box) return;
    if (state.error) {
        setHTML(box, `<p role="alert">Не удалось обновить группы: ${esc(state.error)}</p><button class="sm" onclick="failureClustersPoll(true)">Обновить</button>`);
        return;
    }
    if (!data) { setHTML(box, '<p role="status">Загружаем группы сбоев…</p>'); return; }
    const groups = state.mode === 'all' ? data.groups : repeated;
    if (!groups.some(group => group.id === state.selected)) state.selected = groups[0]?.id || '';
    const group = groups.find(item => item.id === state.selected);
    const filters = `<div class="failure-clusters-filters"><label>Показать <select onchange="failureClustersFilter(this.value)">
      <option value="repeated"${state.mode === 'repeated' ? ' selected' : ''}>Повторяющиеся (${repeated.length})</option>
      <option value="all"${state.mode === 'all' ? ' selected' : ''}>Все случаи (${data.failed_count})</option></select></label>
      ${typeof repairRolloutResumeButton === 'function' ? repairRolloutResumeButton() : ''}</div>`;
    const scope = `<details class="failure-clusters-method"><summary>Что вошло в разбор</summary><p class="failure-clusters-note">Проверены последние запуски: ${data.scanned}. ${data.truncated ? 'Более ранние запуски не вошли. ' : ''}
      ${data.ungrouped_count ? `Без достаточных данных: ${data.ungrouped_count}; они показаны отдельно в «Все случаи».` : ''}</p></details>`;
    if (!group) {
        setHTML(box, filters + `<p>${state.mode === 'repeated' ? 'Подтверждённых повторяющихся сбоев пока нет.' : 'В этой части журнала нет упавших запусков.'}</p>` + scope);
        return;
    }
    const rep = group.representative;
    const selector = groups.length < 2 ? '' : `<label class="failure-clusters-select">Группа <select onchange="failureClusterSelect(this.value)">${groups.map(item =>
        `<option value="${esc(item.id)}"${item.id === group.id ? ' selected' : ''}>${esc(item.scenario_name)} — ${esc(item.error_title)} (${item.count})</option>`).join('')}</select></label>`;
    const shot = rep.shot ? `<img class="failure-cluster-shot" loading="lazy" alt="Сохранённый экран сбоя выбранного запуска"
      src="/api/jobs/${encodeURIComponent(rep.job_id)}/artifacts/${encodeURIComponent(rep.shot)}" onerror="this.hidden=true;this.nextElementSibling.hidden=false"><span hidden>Снимок больше недоступен</span>`
        : '<div class="failure-no-shot"><svg class="ic" aria-hidden="true"><use href="#i-image"/></svg><span>Нет снимка</span></div>';
    setHTML(box, filters + selector + `<article class="failure-cluster-preview"><div>${shot}</div><div>
      <h3>${esc(group.error_title)}</h3><div class="failure-cluster-counts"><span><b>${group.count}</b> сбоя</span><span><b>${group.devices.length}</b> устройства</span></div>
      <p>${esc(group.scenario_name)}${Number.isInteger(group.step_index) ? `, шаг ${group.step_index + 1}: ${esc(group.step_label)}` : ''}</p>
      <div class="failure-device-chips">${group.devices.map(device => `<span>${esc(device.name || device.serial)}</span>`).join('')}</div>
      ${group.target ? `<details><summary>Цель и версия сценария</summary><code>${esc(group.target)}</code><p class="failure-clusters-note">Снимок: ${esc(group.execution_revision)}<br>Набор блоков: ${esc(group.execution_bundle_revision)}</p></details>` : ''}
      ${group.evidence_note ? `<details><summary>Основание группировки</summary><p>${esc(group.evidence_note)}</p></details>` : ''}
      <details><summary>Пример сбоя: ${esc(rep.device_name)}</summary><p>${esc(rep.error)}</p></details>
      ${state.notice ? `<p role="status">${esc(state.notice)}</p>` : ''}
      <button type="button" class="sm" onclick="failureClusterOpen('${esc(group.id)}')"${state.opening ? ' disabled' : ''}>${state.opening ? 'Открываем…' : 'Открыть пример'}</button>
      ${typeof repairRolloutStart === 'function' && Number.isInteger(group.step_index) ? `<button type="button" class="sm primary" onclick="repairRolloutStart('${esc(group.id)}')">Найти исправление</button>` : ''}
      <p class="failure-clusters-note">Исправление сначала проверяется на одном устройстве.</p>
      </div></article>` + scope);
}

async function failureClusterOpen(id) {
    const state = FAILURE_CLUSTERS;
    const owner = $('failureClustersBody'), view = S.view;
    const isCurrent = () => owner && owner === $('failureClustersBody')
        && $('modal')?.classList.contains('on') && S.view === view;
    const group = state.data?.groups.find(item => item.id === id);
    if (!isCurrent() || state.opening) return;
    if (!group || state.error || state.selected !== id) {
        state.notice = 'Группа обновилась. Выберите нужный случай заново.';
        failureClustersPaint();
        return;
    }
    state.notice = '';
    const jobId = group.representative.job_id;
    state.opening = id;
    failureClustersPaint();
    try {
        const job = await api('/api/jobs/' + encodeURIComponent(jobId));
        if (!isCurrent()) return;
        const current = state.data?.groups.find(item => item.id === id);
        if (state.selected !== id || state.error || current?.representative.job_id !== jobId) {
            state.notice = 'Пример в группе изменился. Проверьте выбранный запуск и откройте его снова.';
            return;
        }
        if (job.id !== jobId || job.status !== 'failed' || job.scenario_key !== group.scenario_key
            || (group.execution_revision && (job.execution_revision !== group.execution_revision
                || job.execution_bundle_revision !== group.execution_bundle_revision))) {
            throw Error('Данные запуска изменились. Обновите группы перед разбором.');
        }
        if (typeof closeModal === 'function' && $('failureClustersBody')) closeModal();
        showRuns(job.batch);
        pickJob(jobId);
        if (typeof jobReplayAnalyze === 'function') await jobReplayAnalyze(jobId);
    } catch (error) {
        if (!isCurrent()) return;
        state.notice = String(error.message || error);
        toast(state.notice, 'bad');
    }
    finally { state.opening = ''; failureClustersPaint(); }
}
