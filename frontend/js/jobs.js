'use strict';

/* Журнал задач: список, живой лог, артефакты, отмена и удаление. */

const JOBS_LIMIT = 1000;
const BATCH_LIMIT = 1000;
const AUTOSCROLL_SLACK = 40;
const JOB_FILTER = {query: '', status: ''};
const JOB_PENDING = new Set();
let jobsRequest = 0;
let jobLogRequest = 0;
let jobReplayState = {job: null, seq: 0, busy: false, data: null, error: ''};
let jobLocalAiState = {job: null, busy: false, result: null, error: ''};

function jobLocalAiHtml(job) {
    if (job.status !== 'failed' || (job.timeline || []).some(step => step.private_screen)
        || ['account_screen_check', 'operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return '';
    const state = jobLocalAiState.job === job.id ? jobLocalAiState : {};
    const result = state.result;
    return `<section class="job-local-ai"><button type="button" class="sm" onclick="jobLocalAiAnalyze('${esc(job.id)}')"${state.busy ? ' disabled' : ''}>
      ${state.busy ? 'Разбираю…' : result ? 'Повторить ИИ-разбор' : 'Разобрать с локальным ИИ'}</button>
      <p class="dim">Журнал и шаги отправятся только в Ollama на этом компьютере. Снимки не отправляются.</p>
      ${state.error ? `<p role="alert" class="bad">${esc(state.error)}</p>` : ''}
      ${result ? `<div class="job-local-ai-result"><b>Подсказки ИИ · требуют проверки</b>
        ${(result.observations || []).filter(o => o.basis !== 'confirmed').slice(0, 3).map(o => `<p>${esc(o.text)}</p>`).join('')}
        ${(result.suggestions || []).slice(0, 3).map(o => `<p>${esc(o.title)} · ${esc(o.why)}</p>`).join('')}
        ${!(result.observations || []).some(o => o.basis !== 'confirmed') && !(result.suggestions || []).length
            ? '<p>ИИ не предложил дополнительных объяснений. Проверьте сохранённые факты запуска.</p>' : ''}
        <small>Подтверждённые факты смотрите в ходе запуска. ИИ не менял сценарий и не повторял действие.</small></div>` : ''}</section>`;
}

async function jobLocalAiAnalyze(id) {
    if (S.job !== id || jobLocalAiState.busy) return;
    jobLocalAiState = {job: id, busy: true, result: null, error: ''};
    const request = jobLocalAiState;
    if (jobStepView.data?.id === id) paintJobSteps(jobStepView.data);
    try {
        const settings = await api('/api/vlm');
        if (S.job !== id || jobLocalAiState !== request) return;
        if (!(settings.enabled && settings.url === 'http://127.0.0.1:11434/v1' && settings.model)) {
            jobLocalAiState.error = 'Подключите локальную Ollama в настройках ИИ.';
            if (typeof aiSettings === 'function') aiSettings();
            return;
        }
        const result = await api(`/api/jobs/${encodeURIComponent(id)}/local-ai-analysis`, {method: 'POST'});
        if (S.job === id && jobLocalAiState === request) jobLocalAiState.result = result;
    } catch (error) {
        if (S.job === id && jobLocalAiState === request) jobLocalAiState.error = String(error.message || error);
    } finally {
        if (S.job === id && jobLocalAiState === request) {
            jobLocalAiState.busy = false;
            if (jobStepView.data?.id === id) paintJobSteps(jobStepView.data);
        }
    }
}

function jobReplayReset() {
    jobReplayState = {job: null, seq: jobReplayState.seq + 1, busy: false, data: null, error: ''};
}

function jobReplayHtml(id) {
    const state = jobReplayState.job === id ? jobReplayState : {};
    if (state.busy) return `<p role="status">${esc(t('jobs.replay_loading'))}</p>`;
    if (state.error) return `<p class="job-replay-error" role="alert">${esc(state.error)}</p><button type="button" class="sm secondary" onclick="jobReplayAnalyze('${esc(id)}')">Повторить разбор</button>`;
    const data = state.data;
    if (!data) return state.notice ? `<p role="status">${esc(state.notice)}</p>` : '';
    if (data.state === 'unknown' && !data.checks.length) return '';
    const title = data.state === 'unique' ? t('jobs.replay_unique')
        : data.state === 'absent' ? t('jobs.replay_absent')
        : data.state === 'ambiguous' ? t('jobs.replay_ambiguous') : t('jobs.replay_unknown');
    const count = value => Number.isInteger(value) && value >= 0 ? String(value) : t('jobs.replay_not_reported');
    const rows = data.checks.slice(0, 16).map(check => `<li><code>${esc(check.label)}</code>
      <p>${esc(t('jobs.replay_counts', {matches:count(check.matches), visible:count(check.visible_matches), enabled:count(check.enabled_matches)}))}</p></li>`).join('');
    const step = data.step && Number.isInteger(data.step.index)
        ? `<p class="job-replay-step">${esc(t('jobs.replay_step', {n:data.step.index + 1, label:data.step.label || ''}))}</p>` : '';
    const meaning = data.step && data.step.kind === 'wait_gone' ? t('jobs.replay_disappearance')
        : data.step && ['wait', 'expect'].includes(data.step.kind) ? t('jobs.replay_presence') : '';
    return `<section class="job-replay-result" aria-live="polite"><p class="job-replay-title"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg> ${esc(title)}</p>
      ${data.message ? `<p>${esc(data.message)}</p>` : ''}${step}<p>${esc(t('jobs.replay_snapshot'))}</p>${meaning ? `<p>${esc(meaning)}</p>` : ''}
      ${rows ? `<details><summary>Проверенные селекторы</summary><ul>${rows}</ul><p class="job-replay-limit">${esc(t('jobs.replay_limits'))}</p></details>` : ''}</section>`;
}

function jobDiagnosticsVisibility(panel) {
    const group = panel?.closest?.('.job-failure-diagnostics');
    const body = group?.querySelector?.('.job-failure-diagnostics-body');
    if (body) group.hidden = !body.textContent.trim() && !body.querySelector('img');
}

function jobReplayPaint(id) {
    const panel = $('jobReplay');
    if (panel && S.job === id) {
        const open = panel.querySelector?.('details')?.open;
        setHTML(panel, jobReplayHtml(id));
        jobDiagnosticsVisibility(panel);
        if (open && panel.querySelector?.('details')) panel.querySelector('details').open = true;
        if (jobReplayState.job === id && jobReplayState.error) {
            const group = panel.closest?.('.job-failure-diagnostics');
            if (group) group.open = true;
        }
    }
}

function jobReplaySync(job) {
    if (S.job !== job.id) return;
    if (jobReplayState.job !== job.id) {
        jobReplayReset();
        jobReplayState.job = job.id;
    }
    const state = jobReplayState;
    const eligible = job.status === 'failed'
        && !['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind);
    const finished = Number.isFinite(job.finished_at) && job.finished_at > 0;
    // The artifact index can be empty even when a saved report is available.
    // Let the read-only endpoint inspect the files once the job has finished.
    state.ready = eligible && finished;
    state.reportListed = Array.isArray(job.artifacts) && job.artifacts.includes('report.json');
    if (!eligible) return;
    if (!state.ready) {
        state.notice = 'Сохраняем данные сбоя…';
        jobReplayPaint(job.id);
        return;
    }
    state.notice = '';
    // finished_at is published before report writing. A newly listed report
    // permits one recheck of an early unknown result, never a polling loop.
    if (!state.busy && state.data?.state === 'unknown' && !state.analyzedWithReport
        && state.reportListed && !state.reportRechecked) {
        state.reportRechecked = true;
        state.data = null;
    }
    if (!state.busy && !state.data && !state.error) return jobReplayAnalyze(job.id);
}

async function jobReplayAnalyze(id) {
    if (S.job !== id || jobReplayState.job !== id || !jobReplayState.ready
        || jobReplayState.busy || jobReplayState.data) return;
    const seq = jobReplayState.seq + 1;
    jobReplayState = {...jobReplayState, seq, busy:true, data:null, error:'',
        analyzedWithReport:jobReplayState.reportListed};
    jobReplayPaint(id);
    const current = () => S.job === id && jobReplayState.job === id && jobReplayState.seq === seq && jobReplayState.ready;
    try {
        const data = await api(`/api/jobs/${encodeURIComponent(id)}/failure-analysis`);
        if (!current()) return;
        if (!data || data.basis !== 'saved_snapshot' || !Array.isArray(data.checks)
            || !['unique', 'absent', 'ambiguous', 'unknown'].includes(data.state)) {
            throw Error(t('jobs.replay_unknown'));
        }
        jobReplayState.data = data;
    } catch (e) {
        if (current()) jobReplayState.error = String(e.message || e);
    } finally {
        if (current()) { jobReplayState.busy = false; jobReplayPaint(id); }
    }
}

/* One retained successful reference for the same failed step. Saved evidence only. */
let jobComparisonState = {job: null, seq: 0, busy: false, data: null, error: false};

function jobComparisonReset() {
    jobComparisonState = {job: null, seq: jobComparisonState.seq + 1, busy: false, data: null, error: false};
}

function jobComparisonEligible(job) {
    return typeof job.id === 'string' && /^[0-9a-f]{6,32}$/.test(job.id) && job.status === 'failed'
        && !['operation_uncertain', 'operation_unavailable', 'account_screen_check'].includes(job.error_info?.kind)
        && !(job.timeline || []).some(step => step.status === 'failed' && step.private_screen);
}

function jobComparisonValid(data, id) {
    const count = v => Number.isInteger(v) && v >= 0;
    const identity = v => typeof v === 'string' && /^[0-9a-f]{6,32}$/.test(v);
    if (!data || data.schema !== 1 || data.basis !== 'saved_run_comparison' || data.job_id !== id
        || !['matched', 'no_comparable', 'unknown', 'unsupported'].includes(data.state)
        || typeof data.message !== 'string' || (data.reason !== null && typeof data.reason !== 'string')
        || !data.scope || !count(data.scope.jobs_scanned) || !count(data.scope.reports_read)
        || typeof data.scope.truncated !== 'boolean') return false;
    if (data.state !== 'matched') return data.comparison === null;
    const c = data.comparison;
    if (!c || !['trusted', 'reference'].includes(c.confidence) || !['available', 'limited'].includes(c.detail_state)
        || c.inputs_equal !== true || !identity(c.baseline?.job_id) || c.baseline.job_id === id
        || !Number.isFinite(c.baseline.finished_at) || c.baseline.finished_at <= 0
        || !count(c.step?.index) || c.step.index >= 500 || typeof c.step.kind !== 'string'
        || typeof c.step.label !== 'string' || c.step.label.length > 160
        || !Array.isArray(c.unknown_environment) || !c.unknown_environment.every(v => typeof v === 'string')) return false;
    const observation = (value, status, shot) => value && value.status === status
        && [null, 'selector', 'tree-text', 'ocr', 'template', 'point'].includes(value.layer)
        && (value.shot === null || value.shot === shot);
    if (!observation(c.current, 'failed', '99_failure.jpg')
        || !observation(c.baseline_step, 'ok', `step_${String(c.step.index + 1).padStart(2, '0')}.jpg`)) return false;
    return c.current_target === null || (c.current_target
        && ['absent', 'unique', 'ambiguous'].includes(c.current_target.state)
        && Array.isArray(c.current_target.checks) && c.current_target.checks.length <= 16
        && c.current_target.checks.every(v => v && count(v.target_index) && count(v.matches)
            && [v.visible_matches, v.enabled_matches].every(n => n === null || (count(n) && n <= v.matches))));
}

function jobComparisonHtml(id) {
    const state = jobComparisonState.job === id ? jobComparisonState : {};
    if (state.busy) return '<p class="job-comparison-notice" role="status">Ищем сохранённый запуск для сравнения…</p>';
    if (state.error) return `<p class="job-comparison-notice" role="alert">Не удалось загрузить сравнение</p><button type="button" class="sm secondary" onclick="jobComparisonLoad('${esc(id)}')">Повторить</button>`;
    const data = state.data;
    if (!data) return '';
    if (data.state !== 'matched') return '';
    const c = data.comparison, n = c.step.index + 1;
    const layers = {'selector': 'по селектору', 'tree-text': 'по тексту дерева', 'ocr': 'по распознанному тексту', 'template': 'по шаблону', 'point': 'по координатам'};
    const facts = [];
    if (c.detail_state === 'available') {
        if (c.baseline_step.layer) {
            facts.push(c.step.kind === 'wait_gone'
                ? `В успешном запуске: ожидание исчезновения выполнено (${layers[c.baseline_step.layer]})`
                : `В успешном запуске: ${c.baseline_step.layer === 'point' ? 'действие выполнено' : 'цель найдена'} ${layers[c.baseline_step.layer]}`);
        }
        if (c.current_target) {
            const checks = c.current_target.checks;
            const matches = checks.length === 1 ? `${checks[0].matches} совпадений цели`
                : checks.map(v => `цель ${v.target_index + 1}: ${v.matches}`).join('; ');
            facts.push(c.step.kind === 'wait_gone'
                ? `В сохранённом дереве сбоя: ${c.current_target.state === 'absent' ? 'Цель отсутствует' : 'Цель ещё присутствует'}. Это снимок после ожидания исчезновения, а не результат всего ожидания.`
                : `В сохранённом дереве сбоя: ${matches}`);
        }
        facts.push(!c.current.layer ? 'При сбое: результат поиска не записан'
            : c.current.layer === c.baseline_step.layer ? 'Способ поиска совпал'
            : `При сбое: поиск ${layers[c.current.layer]}`);
    }
    const environmentLabels = {
        environment: 'Среда не сохранена', language: 'Язык приложения не измерен', language_source: 'Язык приложения не измерен',
        version_name: 'Версия приложения не сохранена', version_code: 'Версия приложения не сохранена',
        android: 'Версия Android не сохранена', api: 'Версия Android не сохранена', system_locale: 'Язык системы не сохранён',
        app_locale_override: 'Настройка языка приложения не сохранена', verification: 'Среда до и после запуска проверена не полностью'
    };
    const unknowns = [...new Set(c.unknown_environment.map(k => environmentLabels[k] || 'Часть среды не измерена'))];
    const image = (jobId, observation, phase) => {
        if (!observation.shot) return '';
        const caption = `${phase} · шаг ${n}`;
        const url = `/api/jobs/${encodeURIComponent(jobId)}/artifacts/${encodeURIComponent(observation.shot || '')}`;
        return `<figure><figcaption>${esc(caption)} <span>${observation.status === 'ok' ? 'Выполнен' : 'Сбой'}</span></figcaption>${observation.shot
            ? `<a href="${esc(url)}" target="_blank" rel="noopener" aria-label="${esc('Открыть снимок: ' + caption)}"><img src="${esc(url)}" alt="${esc(caption + ': ' + c.step.label)}" loading="lazy" onerror="this.hidden=true;this.parentElement.nextElementSibling.hidden=false"></a><p class="job-comparison-no-shot" hidden>Снимок недоступен</p>`
            : '<p class="job-comparison-no-shot">Снимок не сохранён</p>'}</figure>`;
    };
    const date = new Date(c.baseline.finished_at * 1000).toLocaleString('ru-RU');
    const report = `/api/jobs/${encodeURIComponent(c.baseline.job_id)}/report.html#step-${c.step.index}`;
    return `<details class="job-comparison-result"><summary><span>Сравнить шаг ${n} с успешным запуском от ${esc(date)}</span><span class="job-comparison-confidence">${c.confidence === 'trusted' ? 'Сопоставимый запуск' : 'Среда проверена не полностью'}</span></summary>
      <div class="job-comparison-body"><p class="job-comparison-step">${esc(c.step.label)}</p>
      ${unknowns.length ? `<p class="job-comparison-unknown">${unknowns.slice(0, 2).map(esc).join(' · ')}</p>` : ''}
      ${c.detail_state === 'limited' ? '<p>Подходящий запуск найден, но подробности этого шага не сохранены.</p>' : `<ul class="job-comparison-facts">${facts.slice(0, 3).map(f => `<li>${esc(f)}</li>`).join('')}</ul>`}
      ${c.current.shot || c.baseline_step.shot ? `<div class="job-comparison-frames">${image(id, c.current, 'При сбое')}${image(c.baseline.job_id, c.baseline_step, 'После успешного шага')}</div>` : ''}
      <p class="job-comparison-limit">Снимки сделаны в разные моменты шага. Наблюдения не устанавливают причину сбоя.</p>
      <details class="job-comparison-basis"><summary>Что сопоставлено</summary><p>Принятые параметры и привязки совпадают. Это не подтверждает текущий вход в аккаунт или результат на платформе.</p><p>Сравниваются сохранённые входы и измеренная среда. Дерево экрана разобрано только для сбоя.</p>${unknowns.length > 2 ? `<p>${unknowns.slice(2).map(esc).join(' · ')}</p>` : ''}</details>
      <a class="job-comparison-report" href="${esc(report)}" target="_blank" rel="noopener">Открыть этот шаг успешного запуска</a></div></details>`;
}

function jobComparisonPaint(id) {
    const panel = $('jobComparison');
    if (panel && S.job === id) {
        const open = panel.querySelector?.('details')?.open;
        setHTML(panel, jobComparisonHtml(id));
        jobDiagnosticsVisibility(panel);
        if (open && panel.querySelector?.('details')) panel.querySelector('details').open = true;
        if (jobComparisonState.job === id && jobComparisonState.error) {
            const group = panel.closest?.('.job-failure-diagnostics');
            if (group) group.open = true;
        }
    }
}

function jobComparisonSync(job) {
    if (S.job !== job.id) return;
    if (jobComparisonState.job !== job.id) {
        jobComparisonReset();
        jobComparisonState.job = job.id;
    }
    const state = jobComparisonState;
    state.ready = jobComparisonEligible(job) && Number.isFinite(job.finished_at) && job.finished_at > 0;
    state.reportListed = Array.isArray(job.artifacts) && job.artifacts.includes('report.json');
    if (!state.ready) return;
    // Completion precedes non-atomic report writing: an early read may see
    // a missing or partial file. Publication permits one recheck of either;
    // an already-published invalid report never causes automatic retries.
    if (!state.busy && ['report_missing', 'report_invalid'].includes(state.data?.reason) && !state.loadedWithReport
        && state.reportListed && !state.reportRechecked) {
        state.reportRechecked = true;
        state.data = null;
    }
    if (!state.busy && !state.data && !state.error) return jobComparisonLoad(job.id);
}

async function jobComparisonLoad(id) {
    if (S.job !== id || jobComparisonState.job !== id || !jobComparisonState.ready
        || jobComparisonState.busy || jobComparisonState.data) return;
    const seq = jobComparisonState.seq + 1;
    jobComparisonState = {...jobComparisonState, seq, busy: true, data: null, error: false,
        loadedWithReport: jobComparisonState.reportListed};
    jobComparisonPaint(id);
    const current = () => S.job === id && jobComparisonState.job === id
        && jobComparisonState.seq === seq && jobComparisonState.ready;
    try {
        const data = await api(`/api/jobs/${encodeURIComponent(id)}/failure-comparison`);
        if (!current()) return;
        if (!jobComparisonValid(data, id)) throw Error('Invalid comparison response');
        jobComparisonState.data = data;
    } catch (_) {
        if (current()) jobComparisonState.error = true;
    } finally {
        if (current()) { jobComparisonState.busy = false; jobComparisonPaint(id); }
    }
}

/* Action menus share one overlay model, including actions inside a scroller.
   Informational disclosures (for example files) remain in flow. */
function runsMenuPlace(menu) {
    const pop = menu.querySelector('.runs-more-body');
    if (!menu.open || !pop) return;
    const r = menu.querySelector('summary').getBoundingClientRect();
    const margin = 8, gap = 6;
    pop.style.maxHeight = (window.innerHeight - margin * 2) + 'px';
    const below = Math.max(0, window.innerHeight - r.bottom - gap - margin);
    const above = Math.max(0, r.top - gap - margin);
    const up = pop.offsetHeight > below && above > below;
    const available = up ? above : below;
    const height = Math.min(pop.offsetHeight, available);
    pop.style.maxHeight = available + 'px';
    pop.style.left = Math.max(margin, Math.min(r.left, window.innerWidth - pop.offsetWidth - margin)) + 'px';
    pop.style.top = (up ? r.top - height - gap : r.bottom + gap) + 'px';
}

function runsMenuClose(menu, restoreFocus = false) {
    menu.open = false;
    if (restoreFocus) menu.querySelector('summary').focus({preventScroll: true});
}

function runsMenuPointer(ev) {
    document.querySelectorAll('details[data-runs-menu][open]').forEach(menu => {
        // Do not move focus on outside input: the clicked control owns it.
        if (!menu.contains(ev.target)) runsMenuClose(menu);
    });
}

function runsMenuKey(ev) {
    if (ev.key !== 'Escape' || ev.defaultPrevented || document.querySelector('#modal.on')) return;
    const menu = ev.target.closest('details[data-runs-menu][open]');
    if (!menu) return;
    ev.preventDefault();
    ev.stopImmediatePropagation();
    runsMenuClose(menu, true);
}

function runsMenuAction(ev) {
    const action = ev.target.closest('button, a[href]');
    const menu = action && action.closest('details[data-runs-menu][open]');
    if (!menu || action.disabled || action.getAttribute('aria-disabled') === 'true') return;
    // Close before the action opens a dialog, so its return target is the
    // visible summary, not a now-hidden button. Never override dialog focus.
    runsMenuClose(menu, menu.contains(document.activeElement));
}

if (document.addEventListener && window.addEventListener) {
    document.addEventListener('pointerdown', runsMenuPointer, true);
    document.addEventListener('keydown', runsMenuKey);
    document.addEventListener('click', runsMenuAction, true);
    document.addEventListener('toggle', ev => {
        if (ev.target.matches('details[data-runs-menu]')) runsMenuPlace(ev.target);
    }, true);
    document.addEventListener('scroll', ev => {
        document.querySelectorAll('details[data-runs-menu][open]').forEach(menu => {
            const pop = menu.querySelector('.runs-more-body');
            if (!pop.contains(ev.target)) runsMenuClose(menu);
        });
    }, true);
    window.addEventListener('resize', () => {
        document.querySelectorAll('details[data-runs-menu][open]').forEach(runsMenuPlace);
    });
}

function runMoreHtml(content, label, popup = false) {
    return content ? `<details class="runs-more"${popup ? ' data-runs-menu' : ''}><summary class="btn sm ghost">${esc(label || t('held.eshe'))}<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary><div class="runs-more-body">${content}</div></details>` : '';
}

/* Keep whole batches: filtering their children would falsify totals and retries. */
function filteredJobs(jobs) {
    const query = JOB_FILTER.query.trim().toLocaleLowerCase();
    const matches = j => (!JOB_FILTER.status || j.status === JOB_FILTER.status)
        && (!query || [j.scenario_name, j.device_name, j.batch, j.id]
            .some(v => String(v || '').toLocaleLowerCase().includes(query)));
    const batches = new Set(jobs.filter(matches).map(j => j.batch).filter(Boolean));
    return jobs.filter(j => j.batch ? batches.has(j.batch) : matches(j));
}

function jobFiltersEnsure() {
    if ($('jobFilters')) return;
    const bar = $('jobBatch');
    if (!bar) return;
    bar.insertAdjacentHTML('beforebegin', `<div id="jobFilters" class="bar jobs-filters">
      <div class="jobs-filter-combined"><label class="jobs-search"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg><input id="jobSearch" type="search" aria-label="${esc(t('jobs.search'))}" placeholder="${esc(t('jobs.search'))}" oninput="setJobFilter('query',this.value)"></label>
      <select id="jobStatusFilter" aria-label="${esc(t('jobs.status_filter'))}" onchange="setJobFilter('status',this.value)">
        <option value="">${esc(t('jobs.all_statuses'))}</option>${['held','parked','failed','running','queued','passed','cancelled'].map(s => `<option value="${s}">${esc(jobStatusWord(s))}</option>`).join('')}
      </select></div><button class="sm ghost" id="jobFilterReset" onclick="resetJobFilters()" hidden>${esc(t('jobs.reset_filters'))}</button>
    </div>`);
}

function setJobFilter(key, value) {
    JOB_FILTER[key] = value;
    renderJobs();
}

function resetJobFilters() {
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    renderJobs();
}
/* Журнал не выбран — не ошибка и не пустота: слева есть что выбрать.
   Поэтому шагов и кнопки нет, только объяснение, что здесь будет. */
function jobLogEmptyHtml() {
    return emptyBig({
        image: 'assets/illustrations/farm-ready.png',
        title: 'Подробности запуска',
        text: 'Выберите запуск — здесь появятся шаги и результат.',
    });
}

function isActive(status) {
    return status === 'queued' || status === 'running' || status === 'held'
        || status === 'cancelling' || status === 'parked';
}

/* CANCELLING — отмена уже принята, но шаг ещё не дошёл до проверки. Кнопку
   отмены прятать надо: второе нажатие ничего не меняет, а выглядит как
   «первое не сработало». */
function isCancelling(status) {
    return status === 'cancelling';
}

/* Решения, которые можно принять над остановленной задачей. Строки — те же,
   что в farm/context.py: их знают шаг, очередь и API, и расхождение здесь
   означало бы 400 на каждое нажатие. */
const JOB_DECISIONS = [
    ['retry', 'повторить шаг', 'Попробовать шаг заново'],
    ['skip', 'пропустить шаг', 'Идти дальше без этого шага'],
    ['drop', 'завершить со сбоем', 'Засчитать как сбой'],
    /* Только для шага вслепую (held_kind === 'blind'): экран нужный, идти дальше. */
    ['go', 'продолжить как есть', 'Пройти шаг как записано'],
];

/* «lost» — сторож долгого цикла: не шаг промахнулся, а экран не тот. Те же
   решения, но подписи про экран, а не про шаг. */
const LOST_WORDS = {
    retry: ['я поправил — продолжить', 'Экран снова свой — работать дальше'],
    drop: ['завершить', 'Засчитать как сбой'],
};

function jobDecisions(kind) {
    const list = JOB_DECISIONS.filter(([код]) => код !== 'go' || kind === 'blind');
    return list.map(([code, ...words]) => code === 'skip'
        ? [code, t('held.skip_step'), kind === 'lost' ? t('held.skip_lost_consequence') : t('held.skip_consequence')]
        : code === 'retry' && kind !== 'lost' ? [code, t('held.povtorit'), words[1]]
        : [code, ...(kind === 'lost' ? LOST_WORDS[code] || words : words)]);
}

/* «Дошло, но не совсем»: цель нашлась запасным слоем резолвера (картинка,
   координаты), а не селектором или текстом. Задача не упала и не встала —
   выглядит обычным зелёным PASSED, — но экран в конце мог оказаться не тем,
   и без этого значка узнать об этом можно было только вручную сверив id
   задачи со списком «Отклонения». */
function jobDegradedBadge(job) {
    if (!job.degraded) return '';
    return `<span class="degraded" title="Кнопка нашлась запасным способом — проверьте результат" aria-label="Есть предупреждение">⚠</span>`;
}

/* PASSED describes execution, not the result on the final screen. Use the
   backend's explicit screen proof for the stronger list/heading label. */
function jobResultWord(job) {
    if (job.status !== 'passed') return jobStatusWord(job.status);
    if (job.finished_at == null) return 'Шаги прошли';
    // A resumed suffix proves only its remaining actions; never inherit a
    // generic full-run condition when the resume record is the authority.
    const confirmed = job.resume?.enabled
        ? job.resume.outcome?.scope === 'screen' && job.resume.outcome.coverage === 'full'
            && job.resume.outcome.state === 'confirmed'
        : job.expected_outcome?.scope === 'screen' && job.expected_outcome.state === 'confirmed';
    return confirmed ? 'Экран подтверждён' : 'Шаги прошли';
}

function jobResultBadge(job) {
    const confirmed = job.status === 'passed' && jobResultWord(job) === 'Экран подтверждён';
    const cls = job.status === 'passed' && !confirmed ? 'job-steps-only' : `b-${job.status}`;
    return `<span class="badge ${cls}">${esc(jobResultWord(job))}</span>`;
}

/* Отмена одной задачи — прямо в карточке. Раньше она жила только в строке
   артефактов справа (и то без queued), и из списка оставалось лишь
   «Отменить всё». В CANCELLING кнопки нет: второе нажатие ничего не даст. */
function jobCardAction(job) {
    if (isCancelling(job.status)) return '';
    // The selected run has one labelled stop control in its detail heading,
    // which stays available when the history is stacked on narrow screens.
    if (S.job === job.id && isActive(job.status)) return '';
    if (isActive(job.status))
        return `<button class="xstop" title="Остановить этот запуск" aria-label="Остановить запуск"
             onclick="event.stopPropagation();cancelJob('${job.id}')"><svg class="ic" viewBox="0 0 24 24" aria-hidden="true"><rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" stroke="none"/></svg></button>`;
    return `<button class="xdel" title="Удалить из журнала" aria-label="Удалить из журнала"
             onclick="event.stopPropagation();deleteJob('${job.id}')"><svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button>`;
}

function jobCard(job, grouped = false) {
    const remove = jobCardAction(job);
    return `<div class="job ${S.job === job.id ? 'on' : ''}" data-kbd tabindex="0" role="button"
         aria-label="${esc(job.device_name + ' · ' + job.scenario_name + ' · ' + jobResultWord(job))}"
         onclick="pickJob('${job.id}')">
    <span class="nm" title="${esc(job.device_name + ' · ' + job.scenario_name)}"><span class="job-name">${esc(grouped ? (job.device_name || job.serial) : job.scenario_name)}</span>${grouped ? '' : `<span class="job-device">${esc(job.device_name || job.serial)}</span>`}</span>
    <span class="job-state">${jobResultBadge(job)}${jobDegradedBadge(job)}${window.jobProgressHtml ? jobProgressHtml(job) : ''}</span>
    <span class="jdur" data-job="${esc(job.id)}" style="color:var(--dim)"></span>
    ${remove}${jobWhyHtml(job)}
  </div>`;
}

/* Длительность идущего запуска растёт каждый опрос. Будь она в разметке,
   setHTML пересоздавал бы весь список раз в 2 с, пока хоть что-то идёт:
   «■» под курсором подменялся между нажатием и отпусканием (клик терялся),
   фокус с карточки слетал. Поэтому в разметке пустой .jdur, а число
   вписывается на месте — как возраст в «Проблемах». */
function refreshJobDurations(list) {
    const byId = new Map((list || []).map(j => [j.id, j.duration]));
    document.querySelectorAll('#jobList .jdur[data-job]').forEach(node => {
        const sec = byId.get(node.dataset.job);
        setText(node, sec ? sec + ' с' : '');
    });
}

/* «Где встал» — прямо в строке упавшего телефона: в запуске на сорок без
   этого приходилось открывать каждую задачу, чтобы понять, одна ли причина. */
function jobWhereStopped(job) {
    if (!job || job.status !== 'failed') return '';
    const info = job.error_info || job.error ? jobFailureInfo(job) : null;
    const why = info && info.title ? info.title : '';
    const step = Number.isInteger(job.step_index) && job.step_index >= 0 ? job.step_index + 1 : 0;
    if (step && why) return t('jobs.vstal_na_shage', {n: step, why});
    if (step) return t('jobs.vstal_na_shage_bez', {n: step});
    return why;
}

function jobWhyHtml(job) {
    const where = jobWhereStopped(job);
    return where ? `<small class="jwhy" title="${esc(where)}">${esc(where)}</small>` : '';
}

/* The server's explanation is authoritative; older journal entries may only
   contain the exception. Never use that exception as the user-facing title. */
function jobFailureInfo(job) {
    const info = job.error_info || {};
    if (info.kind === 'not_found' || /цель не найдена ни одним слоем/.test(job.error || '')) {
        if (job.origin === 'recorder_draft') return {title: t('job.target_missing'),
            hint: 'Исправьте шаг в черновике и запустите проверку снова.'};
        const canRepair = job.scenario_key && Number.isInteger(job.step_index) && job.step_index >= 0
            && ['99_failure.jpg', 'failure_hierarchy.xml', 'failure_size.json'].every(name => (job.artifacts || []).includes(name));
        return {title: t('job.target_missing'), hint: canRepair ? t('job.target_missing_hint') : t('job.target_missing_no_snapshot')};
    }
    if (info.title && info.kind !== 'other') return info;
    if (!info.title && /^[А-Яа-яЁё][А-Яа-яЁё\s.,!?—-]{0,199}$/.test(job.error || '')) {
        return {title: job.error, hint: t('job.failed_hint')};
    }
    return {title: t('job.failed_title'), hint: t('job.failed_hint')};
}

function jobErrorDetails(job) {
    return job.error ? `<details class="job-error-details"><summary>${esc(t('job.technical_details'))}</summary><pre>${esc(job.error)}</pre></details>` : '';
}

function jobTelegramFailure(job) {
    return ['telegram_channel_input', 'telegram_channel_not_found',
        'telegram_channel_ambiguous', 'telegram_channel_unconfirmed'].includes(job?.error_info?.kind);
}

/* A navigation diagnosis opens a relevant view. It never issues a run,
   retries a click, or changes the historical run's parameters. */
function jobTelegramRecoveryPlan(job) {
    if (job?.status !== 'failed' || !jobTelegramFailure(job)) return null;
    const scenario = (S.scenarios || []).find(item => item.key === job.scenario_key);
    if (['telegram_channel_input', 'telegram_channel_ambiguous'].includes(job.error_info.kind)
        && job.origin !== 'recorder_draft' && job.scenario_available !== false
        && !job.task_package_id && !job.resume?.enabled
        && scenario && ['channel', 'channels'].some(key => Object.hasOwn(scenario.params || {}, key))) {
        return {kind: 'parameters', options: {scenario: scenario.key,
            params: {...(job.params || {})}, serials: [job.serial]}};
    }
    return (S.devices || []).some(device => device.serial === job.serial && device.online)
        ? {kind: 'phone', serial: job.serial} : null;
}

function jobTelegramRecoveryHtml(job) {
    const plan = jobTelegramRecoveryPlan(job);
    if (!plan) return '';
    return `<div class="job-repair-unavailable"><button type="button" class="sm"
      data-job="${esc(job.id)}" onclick="jobTelegramRecoveryOpen(this.dataset.job)">
      <svg class="ic" aria-hidden="true"><use href="#i-${plan.kind === 'phone' ? 'phone' : 'pencil'}"/></svg>
      ${plan.kind === 'phone' ? 'Открыть телефон' : 'Проверить параметры'}</button></div>`;
}

function jobTelegramRecoveryOpen(id) {
    const job = jobStepView.data;
    if (S.job !== id || job?.id !== id) return;
    const plan = jobTelegramRecoveryPlan(job);
    if (plan?.kind === 'parameters') openRunDialog(plan.options);
    else if (plan?.kind === 'phone') openDevice(plan.serial);
}

/* «Перезапустить упавшие»: тот же сценарий с теми же параметрами, только на
   телефонах, где задача этого запуска упала. Повтор — по одному разу. */
function rerunFailedPlan(jobs) {
    const failed = (jobs || []).filter(j => j.status === 'failed' && !j.task_package_id
        && j.origin !== 'recorder_draft' && j.scenario_available !== false);
    if (!failed.length) return null;
    // Unknown external effects must never get a one-click full rerun, even
    // when another failed job on the same phone looks repeatable.
    const blocked = new Set(failed.filter(j => j.resume?.enabled
        || ['operation_uncertain', 'operation_unavailable'].includes(j.error_info?.kind))
        .map(j => j.serial));
    const repeatable = failed.filter(j => !blocked.has(j.serial));
    if (!repeatable.length) return null;
    return {scenario: repeatable[0].scenario_key, params: repeatable[0].params || {},
        serials: [...new Set(repeatable.map(j => j.serial))]};
}

function rerunFailedButton(batch, jobs) {
    const packageId = (jobs || []).find(j => j.task_package_id)?.task_package_id;
    if (packageId) return `<button class="sm" data-package="${esc(packageId)}" onclick="event.stopPropagation();tpShow(this.dataset.package)">Результаты строк</button>`;
    const plan = rerunFailedPlan(jobs);
    /* Пока решается пробный запуск, у полосы проверки свои кнопки. */
    const trial = (jobs || []).map(j => j.trial).find(Boolean);
    if (!batch || (window.rdTrialPending && rdTrialPending(trial))) return '';
    const resumable = typeof jobBatchResumeCandidates === 'function' ? jobBatchResumeCandidates(jobs) : [];
    if (resumable.length) return `<button class="sm rg-retry" type="button" data-batch="${esc(batch)}"
      title="Проверить экраны и выполнить только оставшиеся шаги на подходящих телефонах"
      onclick="event.stopPropagation();jobBatchResumeOpen(this.dataset.batch)">Продолжить оставшиеся шаги · ${resumable.length}</button>`;
    if (!plan) return '';
    return `<button class="sm rg-retry" title="Повторить весь сценарий только на телефонах со сбоем" onclick="event.stopPropagation();rerunFailed('${esc(batch)}')">
      <svg class="ic" aria-hidden="true"><use href="#i-refresh"/></svg>Повторить сценарий · ${plan.serials.length} тел. со сбоем</button>`;
}

/* Через окно запуска, а не напрямую: сводка готовности покажет, если
   сбой был из-за аккаунта или телефон выпал из сети. */
async function rerunFailed(batch, onlySerials = null) {
    let jobs;
    try {
        jobs = await api(`/api/jobs?limit=${BATCH_LIMIT}&batch=${encodeURIComponent(batch)}`);
    } catch (e) {
        return toast(e.message, 'bad');
    }
    const scoped = Array.isArray(onlySerials) ? jobs.filter(job => onlySerials.includes(job.serial)) : jobs;
    const plan = rerunFailedPlan(scoped);
    if (!plan) return toast(t('jobs.upavshih_net'));
    if (!S.scenarios.some(s => s.key === plan.scenario)) return toast(t('jobs.stsenariya_bolshe_net'), 'bad');
    const online = new Set(S.devices.filter(d => d.online).map(d => d.serial));
    const away = plan.serials.filter(s => !online.has(s)).length;
    if (away) toast(t('jobs.upavshie_ne_v_seti', {n: away}), 'bad');
    openRunDialog({scenario: plan.scenario, params: plan.params, serials: plan.serials});
}

async function pollJobs() {
    const request = ++jobsRequest, batch = S.runBatch;
    let list;
    try {
        /* Запуск на 100 телефонов не влезает в общий лимит — его задачи
           берём целиком отдельным запросом, иначе полоса «на N тел.» врёт. */
        list = await api(S.runBatch
            ? `/api/jobs?limit=${BATCH_LIMIT}&batch=${encodeURIComponent(S.runBatch)}`
            : `/api/jobs?limit=${JOBS_LIMIT}`);
        if (batch) {
            const recent = await api(`/api/jobs?limit=${JOBS_LIMIT}`);
            const ids = new Set(list.map(j => j.id));
            list = list.concat(recent.filter(j => !ids.has(j.id)));
        }
    } catch (e) {
        if (request !== jobsRequest || batch !== S.runBatch) return;
        if (!S.jobsLoaded) setHTML($('jobList'), emptyBig({
            art: 'job', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'pollJobs()'},
        }));
        return;
    }
    if (request !== jobsRequest || batch !== S.runBatch) return;
    S.jobs = list;
    S.jobsLoaded = true;
    if (window.syncInteractive) syncInteractive();
    if (window.rdTrialNotice) rdTrialNotice(list);
    renderJobs();
}

function renderJobs() {
    const list = S.jobs || [];
    jobFiltersEnsure();
    if (window.queueForecastEnsure) queueForecastEnsure();
    if ($('jobFilters')) $('jobFilters').hidden = !list.length && !JOB_FILTER.query && !JOB_FILTER.status;
    if ($('jobFilterReset')) $('jobFilterReset').hidden = !(JOB_FILTER.query || JOB_FILTER.status);
    const batchJobs = S.runBatch ? list.filter(j => j.batch === S.runBatch) : list;
    const shown = filteredJobs(batchJobs);
    /* Пустой журнал: справа нечего «выбирать слева», а кнопки чистки и
       отмены работать не с чем — объясняем, а не молчим. */
    $('view-jobs').classList.toggle('no-jobs', !list.length);
    /* Не серые, а скрытые: «Остановить всё» красное и всегда на виду рядом с
       безобидными кнопками, а чистить и останавливать, когда нечего, незачем. */
    $('btnClearJobs').hidden = !list.some(j => !isActive(j.status));
    $('btnCancelAll').hidden = !list.some(j => isActive(j.status));
    const dl = document.querySelector('#view-jobs .dl-menu');
    if (dl) dl.hidden = !list.length;   // скачивать нечего, пока запусков не было
    renderBatchBar(batchJobs);
    setHTML($('jobList'), shown.length
        ? (S.runBatch ? shown.map(job => jobCard(job, true)).join('')
            : runGroupsHtml(shown))
        : (JOB_FILTER.query || JOB_FILTER.status) ? emptyBig({
            art: 'job', title: t('jobs.no_matches'), text: t('jobs.no_matches_hint'),
            action: {label: t('jobs.reset_filters'), icon: 'refresh', onClick: 'resetJobFilters()'},
        }) : emptyBig({
            art: 'job',
            image: 'assets/illustrations/farm-ready.png',
            title: 'Запусков пока не было',
            text: 'Запустите сценарий на телефонах — здесь будет журнал.',
            action: {label: 'К сценариям', icon: 'right', onClick: "showView('scen')"},
        }));
    refreshJobDurations(shown);
    /* Правая колонка на первом открытии раздела: resetJobView() зовут
       только при удалении и отмене, а объяснить, что здесь будет, надо и
       до первого клика по задаче. */
    if (S.job) refreshJobLog();
    else if (!$('jobLogEmpty').innerHTML) $('jobLogEmpty').innerHTML = jobLogEmptyHtml();
}

/* Список запусков сгруппирован по нажатию «Запустить», как прогоны в CI:
   «vk_auth на 40 · 30 готово · 2 сбоя» одной строкой с прогрессом, а сорок
   задач внутри — по клику. Сплошной список из сорока одинаковых строк не
   отвечал на вопрос «как прошёл запуск». Одиночные задачи — как есть. */
const RUNS_OPEN = new Set();

function runGroupsHtml(jobs) {
    const groups = [];
    const byBatch = new Map();
    for (const j of jobs) {
        if (j.batch && byBatch.has(j.batch)) {
            byBatch.get(j.batch).jobs.push(j);
            continue;
        }
        const g = {batch: j.batch, jobs: [j]};
        groups.push(g);
        if (j.batch) byBatch.set(j.batch, g);
    }
    /* Запуск с пробой — группа даже из одной задачи: пока идёт проба,
       остальные телефоны ещё без задач, а полоса пробы должна быть видна. */
    return groups.map(g => g.jobs.length < 2 && !g.jobs[0].trial ? jobCard(g.jobs[0]) : runGroupHtml(g)).join('');
}

function runGroupHtml(g) {
    const n = g.jobs.length;
    const done = g.jobs.filter(j => j.status === 'passed').length;
    const fail = g.jobs.filter(j => j.status === 'failed').length;
    const held = g.jobs.filter(j => j.status === 'held').length;
    const parked = g.jobs.filter(j => j.status === 'parked').length;
    const cancelled = g.jobs.filter(j => j.status === 'cancelled').length;
    const live = g.jobs.filter(j => isActive(j.status)).length;
    const running = g.jobs.filter(j => j.status === 'running').length;
    const queued = g.jobs.filter(j => j.status === 'queued').length;
    const cancelling = g.jobs.filter(j => j.status === 'cancelling').length;
    const open = RUNS_OPEN.has(g.batch) || g.jobs.some(j => j.id === S.job);
    const trial = g.jobs[0].trial;
    /* Пока остальные ждут пробы, «на 1 телефоне» врало бы о размере запуска. */
    const phones = Math.max(new Set(g.jobs.map(j => j.serial)).size, trial ? trial.rest + 1 : 0);
    const st = held ? 'held' : live > parked ? 'running' : parked ? 'parked' : fail ? 'failed' : cancelled ? 'cancelled' : 'passed';
    return `<section class="rgroup rg-${st}${open ? ' open' : ''}">
    <button class="rg-head" aria-expanded="${open}" aria-controls="rg-${esc(g.batch)}" onclick="toggleRunGroup('${esc(g.batch)}')">
      <span class="rg-title"><b>${esc(g.jobs[0].scenario_name)}</b><span class="rg-scope">${phones} ${declOfNum(phones, ['телефон', 'телефона', 'телефонов'])}</span></span>
      ${g.jobs[0].created_at ? `<time class="rg-date" datetime="${new Date(g.jobs[0].created_at * 1000).toISOString()}">${esc(new Date(g.jobs[0].created_at * 1000).toLocaleString('ru-RU', {day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'}))}</time>` : ''}
      <span class="rg-counts">
        ${done ? `<span class="ok">${done} готово</span>` : ''}
        ${fail ? `<span class="bad">${fail} ${declOfNum(fail, ['сбой', 'сбоя', 'сбоев'])}</span>` : ''}
        ${held ? `<span class="warn">${held} ждёт</span>` : ''}
        ${parked ? `<span>${parked} на паузе</span>` : ''}
        ${cancelled ? `<span>${esc(t('jobs.cancelled_count', {n: cancelled}))}</span>` : ''}
        ${running ? `<span class="busy">${esc(t('jobs.running_count', {n: running}))}</span>` : ''}
        ${queued ? `<span>${esc(t('jobs.queued_count', {n: queued}))}</span>` : ''}
        ${cancelling ? `<span>${esc(t('jobs.cancelling_count', {n: cancelling}))}</span>` : ''}
      </span>
      <span class="rg-toggle"><svg class="ic" aria-hidden="true"><use href="#i-down"/></svg>${esc(open ? t('jobs.collapse_batch') : t('jobs.expand_batch', {n}))}</span>
    </button>
    ${window.rdTrialBarHtml ? rdTrialBarHtml(g.jobs) : ''}
    <div class="rg-body" id="rg-${esc(g.batch)}"${open ? '' : ' hidden'}>${open ? `<div class="rg-acts" role="group" aria-label="Действия со всей группой">
        <a class="btn sm ghost" href="/api/batches/${encodeURIComponent(g.batch)}/report.html" target="_blank">Общий отчёт</a>
        ${S.runBatch === g.batch ? '' : rerunFailedButton(g.batch, g.jobs)}
      </div><div class="rg-rows" role="group" aria-label="Телефоны запуска">${g.jobs.map(job => jobCard(job, true)).join('')}</div>` : ''}</div>
  </section>`;
}

function toggleRunGroup(batch) {
    if (RUNS_OPEN.has(batch)) RUNS_OPEN.delete(batch); else RUNS_OPEN.add(batch);
    if ((S.jobs || []).some(j => j.batch === batch && j.id === S.job) && !RUNS_OPEN.has(batch)) resetJobView();
    renderJobs();
    document.querySelectorAll('#jobList .rg-head').forEach(btn => {
        if (btn.getAttribute('onclick') === `toggleRunGroup('${batch}')`) btn.focus({preventScroll:true});
    });
}

/* «Запуски» после нажатия «Запустить» — про этот запуск, а не про всю
   историю: «auth на 40: 12 готово · 1 сбой · 27 в работе». */
function showRuns(batch, focusJob) {
    S.runBatch = batch || '';
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    // Accepted receipts own this selection. Explicit null means the batch
    // overview; omitted keeps existing navigation callers unchanged.
    if (focusJob !== undefined) {
        resetJobView();
        if (focusJob) {
            S.job = focusJob;
            $('jobLogEmpty').innerHTML = `<p role="status">${esc(t('jobs.loading_report'))}</p>`;
        }
    }
    showView('jobs');
    pollJobs();
    if (focusJob) refreshJobLog();
}

function renderBatchBar(jobs) {
    const bar = $('jobBatch');
    if (!bar) return;
    if (!S.runBatch || !jobs.length) {
        if (S.runBatch) {
            bar.hidden = false;
            setHTML(bar, `<span>${esc(t('jobs.batch_missing'))}</span><button class="sm" onclick="showRuns()">${esc(t('jobs.all_runs'))}</button>`);
            return;
        }
        bar.hidden = true;
        return;
    }
    const done = jobs.filter(j => j.status === 'passed').length;
    const fail = jobs.filter(j => j.status === 'failed').length;
    const parked = jobs.filter(j => j.status === 'parked').length;
    const live = jobs.filter(j => isActive(j.status) && j.status !== 'parked').length;
    const trial = jobs[0].trial;
    const phones = Math.max(new Set(jobs.map(j => j.serial)).size, trial ? trial.rest + 1 : 0);
    bar.hidden = false;
    setHTML(bar, `<span class="bb-title"><b>${esc(jobs[0].scenario_name)}</b> на ${phones} тел.</span>
      ${done ? `<span class="bb-n ok"><b>${done}</b> готово</span>` : ''}
      ${fail ? `<span class="bb-n bad"><b>${fail}</b> сбой</span>` : ''}
      ${live ? `<span class="bb-n busy"><b>${live}</b> в работе</span>` : ''}
      ${parked ? `<span class="bb-n"><b>${parked}</b> на паузе</span>` : ''}
      <span class="sp"></span>
      ${rerunFailedButton(S.runBatch, jobs)}
      <button class="sm" onclick="showRuns()">Показать все запуски</button>
      ${window.rdTrialBarHtml ? rdTrialBarHtml(jobs) : ''}`);
}

/* «Починить шаг» у упавшей задачи — та же кнопка, что на карточке
   «Проблем»: падение уже лежит там отклонением со скрином и шагом. */
function jobRepairHtml(job) {
    if (jobTelegramFailure(job)) return jobTelegramRecoveryHtml(job);
    if (job.origin === 'recorder_draft' || job.scenario_available === false
        || job.status !== 'failed' || !window.deviationRepairButton
        || ['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return '';
    /* A JPEG alone cannot repair a target: the picker also needs the tree
       and original screen size. Old/cleaned runs used to offer a dead end. */
    if (Array.isArray(job.artifacts) && !['99_failure.jpg', 'failure_hierarchy.xml', 'failure_size.json']
        .every(name => job.artifacts.includes(name))) {
        return job.scenario_key ? `<div class="job-repair-unavailable">
          <button class="sm" onclick="editScenario('${esc(job.scenario_key)}')">${esc(t('repair.open_editor'))}</button></div>` : '';
    }
    const item = (S.deviations || []).find(d => d.job_id === job.id && d.kind === 'fail');
    if (!item) {
        /* Отклонения грузятся только на «Проблемах» — подтягиваем один раз
           на задачу, а не на каждом опросе журнала. */
        if (S.repairAskedFor !== job.id && window.pollDeviations) {
            S.repairAskedFor = job.id;
            pollDeviations().then(refreshJobLog);
        }
        return '';
    }
    if (typeof window.repairRolloutStartForJob === 'function' && !job.task_package_id
        && item.id && item.shot && Number.isInteger(item.step_index) && item.step_index >= 0) {
        return `<div class="dvn-repair"><button type="button" class="sm accent" data-job="${esc(job.id)}"
          data-deviation="${esc(item.id)}" onclick="repairRolloutStartForJob(this.dataset.job,this.dataset.deviation)">
          <svg class="ic" aria-hidden="true"><use href="#i-wrench"/></svg>Исправить сбой</button></div>`;
    }
    return deviationRepairButton(item);
}

function pickJob(id) {
    if (S.job !== id) {
        resetJobView();
        $('jobLogEmpty').innerHTML = `<p role="status">${esc(t('jobs.loading_report'))}</p>`;
    }
    S.job = id;
    pollJobs();
    refreshJobLog();
}

function cancelLink(job, label) {
    return `<button type="button" class="sm danger job-cancel" onclick="cancelJob('${job.id}')">${esc(label)}</button>`;
}

/* Почему задача ещё жива после нажатия: шаг прервётся на ближайшей проверке
   отмены, а не посреди ожидания элемента. */
function cancellingNote() {
    return `<span style="color:var(--warn)">останавливаю — жду конца шага…</span>`;
}

/* Снимок экрана в момент остановки: ферма его уже сняла (hold_N.jpg,
   последний по счёту — самый свежий), просто раньше нигде не показывала
   рядом с решением. Без него человек не мог решить retry/skip/drop, не
   сходив на устройство и не вернувшись — лишний круг на каждую остановку. */
function jobHeldShotName(job) {
    const shots = (job.artifacts || []).filter(name => /^hold_\d+\.jpg$/.test(name));
    if (!shots.length) return '';
    return shots.sort((a, b) => Number(a.match(/\d+/)[0]) - Number(b.match(/\d+/)[0])).pop();
}

function jobHeldShotHtml(job, repair) {
    const name = jobHeldShotName(job);
    if (!name) return '';
    const url = `/api/jobs/${job.id}/artifacts/${encodeURIComponent(name)}`;
    const img = `<img loading="lazy" decoding="async" alt="" src="${esc(url)}"
           onload="this.parentNode.classList.add('ok')"
           onerror="this.parentNode.classList.add('gone')">`;
    /* Миниатюра — самое заметное в полосе, и по ней кликают первой. Если шаг
       можно починить кликом, она ведёт туда же, куда главная кнопка. */
    if (repair) {
        return `<button type="button" class="held-shot" onclick="${repair}"
          title="Указать на снимке, куда нажать" aria-label="Указать на снимке, куда нажать">${img}</button>`;
    }
    return `<a class="held-shot" href="${url}" target="_blank"
      aria-label="Открыть снимок экрана в момент остановки">${img}</a>`;
}

/* Что человеку делать с остановленной задачей — одна разметка на три места
   (журнал задач, рабочее место устройства, «Отклонения»).

   Раньше это были пять равных кнопок подряд, а самый прямой путь — «ткнуть
   на скрине, куда надо было нажать» — жил только в «Отклонениях», и о нём
   просто не знали. Теперь один главный шаг с подписью, что будет, остальное
   — мелкими «или:» ниже, а «уронить задачу» отодвинуто и красное.

   Главный шаг выбирается по тому, что вообще возможно:
     указать на скрине — шаг записанного сценария, кликом его и чинят;
     продолжить как есть — шаг вслепую: вопрос «экран тот?», а не «куда жать»;
     открыть устройство — поправить руками, когда чинить кликом нечего;
     повторить шаг — то же, но устройство уже открыто.

   opts.repair — onclick для починки (или '' — нельзя), opts.open — onclick
   «открыть устройство» (или '' — уже на нём). */
function heldChoiceHtml(job, opts) {
    const o = opts || {};
    const blind = job.held_kind === 'blind';
    const lost = job.held_kind === 'lost';
    const stamp = Number.isFinite(job.held_at) ? `,${job.held_at}` : '';
    const decide = код => `decideJob('${esc(job.id)}','${код}'${stamp})`;
    const решения = jobDecisions(job.held_kind);
    /* Одна главная кнопка — по тому, что вообще возможно (см. выше). */
    const главное = window.situationTeach && Number.isFinite(job.held_at) && !blind
        ? {onclick: `situationTeach('${esc(job.id)}',${job.held_at})`, icon: 'crosshair', label: t('situations.show_actions'), code: 'teach'}
        : lost && job.held_obstacle ? {onclick: `teachDetour('${esc(job.id)}','${esc(job.held_obstacle)}'${stamp})`,
        icon: 'crosshair', label: t('held.pokazat_kak'), code: 'teach'}
        : lost && o.open ? {onclick: o.open, icon: 'phone', label: t('held.otkryt_telefon'), code: 'open'}
        : lost ? {onclick: decide('retry'), icon: 'check', label: t('held.popravil'), code: 'retry'}
        : blind ? {onclick: decide('go'), icon: 'check', label: t('held.ekran_nuzhnyy'), code: 'go'}
        : o.repair ? {onclick: o.repair, icon: 'crosshair', label: t('held.ukazat'), code: 'repair'}
        : o.open ? {onclick: o.open, icon: 'phone', label: t('held.otkryt_telefon'), code: 'open'}
        : {onclick: decide('retry'), icon: 'refresh', label: t('held.povtorit'), code: 'retry'};
    /* Главное решение и телефон видны сразу; остальные ответы — в общем меню. */
    const меню = решения.filter(([код]) => код !== 'drop' && код !== главное.code)
        .map(([код, подпись, зачем]) => `<button type="button" title="${esc(зачем)}" onclick="${decide(код)}">${esc(подпись)}</button>`);
    /* Окно-помеха: научить ферму закрывать его — прямо отсюда, на экране
       этого телефона (он сейчас держит это окно). */
    if (o.repair && главное.code === 'teach') меню.push(`<button type="button" onclick="${o.repair}">${recIcon('crosshair')}${esc(t('held.ukazat'))}</button>`);
    if (job.serial && window.popNew) меню.push(`<button type="button" onclick="${window.situationTeach && Number.isFinite(job.held_at) ? `situationTeach('${esc(job.id)}',${job.held_at})` : `popNew('', '${esc(job.serial)}')`}">${recIcon('layers')}${esc(t('held.meshaet_okno'))}</button>`);
    const разделитель = '<hr class="held-menu-separator" aria-hidden="true">';
    if (меню.length) меню.unshift('<p class="menu-heading">Продолжение запуска</p>');
    if (o.extra?.length) меню.push(разделитель + '<p class="menu-heading">Перейти и организовать</p>');
    (o.extra || []).forEach(([label, onclick, icon]) =>
        меню.push(`<button type="button" onclick="${onclick}">${recIcon(icon || 'external')}${esc(label)}</button>`));
    const уронить = решения.find(([код]) => код === 'drop');
    if (уронить) {
        if (меню.length) меню.push(разделитель + '<p class="menu-heading">Завершение</p>');
        меню.push(`<button type="button" class="danger" onclick="${decide('drop')}">${recIcon('x')}${esc(t('held.zavershit'))}</button>`);
    }
    const step = Number.isInteger(job.step_index) && job.step_index >= 0
        ? `<b>${esc(t('held.shag_n', {n: job.step_index + 1}))}</b>${job.step_label
            ? ` · <span>${esc(window.jobLabelWords ? jobLabelWords(job.step_label) : job.step_label)}</span>` : ''}` : '';
    const what = lost ? t('held.chto_lost') : blind ? t('held.chto_blind') : t('held.chto_miss');
    const ждёт = job.held_at ? Math.max(1, Math.round((Date.now() / 1000 - job.held_at) / 60)) : 0;
    return `<div class="held-choice">
      ${step || ждёт ? `<div class="held-step">${step}${ждёт ? `<span class="held-age">${esc(t('held.zhdet_min', {n: ждёт}))}</span>` : ''}</div>` : ''}
      <p class="held-what" title="${esc(job.held_reason || '')}">${esc(what)}</p>
      ${job.held_hint ? `<p class="held-hint"><b>${esc(t('vlm.podskazka'))}</b> ${esc(job.held_hint)}</p>` : ''}
      <div class="held-acts">
        <button class="sm primary held-main" onclick="${главное.onclick}">${recIcon(главное.icon)}${esc(главное.label)}</button>
        ${o.open && главное.code !== 'open' ? `<button class="sm" onclick="${o.open}">${recIcon('phone')}${esc(t('held.otkryt_telefon'))}</button>` : ''}
        ${меню.length ? `<details class="held-actions-menu runs-more" data-runs-menu><summary class="btn sm ghost">${esc(t('held.eshe'))}<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
          <div class="runs-more-body">${меню.join('')}</div></details>` : ''}
      </div>
    </div>`;
}

/* Починка шага прямо из задачи: те же данные, что у отклонения «ждёт»
   (сценарий, номер шага, живой экран), лежат и в самой задаче. Промах (miss)
   берём у отклонения этой задачи, если оно уже пришло: с ним repair.js
   ловит сдвиг шагов в сценарии. */
function jobCanRepair(job) {
    /* repairable считает сервер по рецепту (runner.hold_repairable): только он
       знает, во что рендерится шаг. */
    return !!(job && job.origin !== 'recorder_draft' && job.scenario_available !== false
        && job.repairable && job.held_kind !== 'blind' && job.scenario_key
        && Number.isInteger(job.step_index) && job.step_index >= 0);
}

function jobRepairHold(id) {
    const job = (S.jobs || []).find(j => j.id === id);
    if (!jobCanRepair(job)) return;
    if (typeof repairOpen !== 'function') {
        toast('починка шага не загрузилась — обновите страницу', 'bad');
        return;
    }
    const dvn = (S.deviations || []).find(d => d.job_id === id && d.kind === 'hold'
        && d.held_at === job.held_at);
    repairOpen({
        mode: 'hold',
        scenarioKey: job.scenario_key,
        stepIndex: job.step_index,
        dumpUrl: '/api/devices/' + encodeURIComponent(job.serial) + '/inspect',
        jobId: job.id,
        heldAt: job.held_at,
        miss: dvn && dvn.miss ? dvn.miss : '',
        title: job.held_reason,
        onDone: () => { if (dvn && window.deviationSeen) deviationSeen(dvn.id); },
    });
}

/* Остановленная задача держит устройство и экран: пока она ждёт, решение —
   единственное, что от человека нужно. Поэтому кнопки стоят прямо под
   журналом, а не в отдельной модалке. opts.onDevice — полоса стоит на
   рабочем месте этого же устройства: «открыть устройство» там лишнее. */
function decisionBar(job, opts) {
    if (job.status !== 'held') return '';
    const onDevice = !!(opts && opts.onDevice);
    const repair = jobCanRepair(job) ? `jobRepairHold('${esc(job.id)}')` : '';
    return `<div class="held-bar">
    <div class="held-body">
      ${jobHeldShotHtml(job, repair)}
      <div class="held-text">
        ${heldChoiceHtml(job, {repair, open: onDevice ? '' : (opts && opts.open) || `openDevice('${esc(job.serial)}')`})}
      </div>
    </div>
  </div>`;
}

/* Ссылка на обучение. Показывается только там, где есть чему учить: слепок
   преграды снимается лишь при падении. */
function teachLink(job) {
    if (job.status !== 'failed'
        || ['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)
        || !(job.artifacts || []).includes('obstacle.json')) return '';
    return `<a href="#" onclick="teachDetour('${job.id}');return false"
             style="color:var(--warn)">научить обходить</a>`;
}

// Один отчёт с кадрами шагов — у заголовка завершённой задачи.
function reportLinks(job) {
    if (!['passed', 'failed', 'cancelled'].includes(job.status)) return '';
    const u = `/api/jobs/${encodeURIComponent(job.id)}/report.html`;
    return `<a href="${u}" target="_blank">${esc(t('jobs.otchet'))}</a>`;
}

function renderArtifacts(job) {
    const box = $('jobArts');
    const отменяется = isCancelling(job.status);

    const files = (job.artifacts || []).map(name => `<a href="/api/jobs/${job.id}/artifacts/${encodeURIComponent(name)}" target="_blank">${esc(name)}</a>`).join('');
    const teach = teachLink(job);
    box.hidden = !(отменяется || files || teach);
    box.style.display = box.hidden ? 'none' : 'flex';
    setHTML(box, (files || teach ? runMoreHtml(files + teach, t('runs.files')) : '')
        + (отменяется ? cancellingNote() : '')
);
}

/* The run owns its recorded timeline. Do not borrow today's recipe or live
   phone frames: either would misrepresent what happened in this run. */
let jobStepView = {job: null, index: null, manual: false, data: null};

function jobRetryProgress(job) {
    const p = job.retry_progress;
    if (job.status !== 'running' || !p || !Number.isInteger(p.step_index) || p.step_index < -1
        || p.step_index !== job.step_index || !Number.isSafeInteger(p.attempt) || p.attempt < 1
        || !Number.isSafeInteger(p.max_attempts) || p.max_attempts < 2 || p.max_attempts < p.attempt
        || !['running', 'waiting'].includes(p.phase)) return null;
    if (p.phase === 'waiting' && (!Number.isFinite(p.wait_remaining_seconds)
        || p.wait_remaining_seconds < 0 || p.attempt >= p.max_attempts)) return null;
    return p;
}

function jobRetryHtml(job) {
    const p = jobRetryProgress(job);
    if (!p) return '';
    const remaining = p.phase === 'waiting' ? Math.ceil(p.wait_remaining_seconds) : null;
    const wait = remaining === null ? '' : remaining > 0
        ? ` · До следующей попытки: около ${remaining} с` : ' · Ожидаем следующую попытку';
    return `<span class="job-retry-progress">Попытка ${p.attempt} из ${p.max_attempts}${wait}</span>`;
}

function jobStepStatus(job, step) {
    if (step.i === job.step_index) {
        if (job.status === 'held') return ['held', 'Ждёт решения'];
        if (job.status === 'running') return ['running', 'Выполняется'];
        if (job.status === 'cancelling') return ['held', 'Останавливается'];
        if (job.status === 'cancelled' && step.status !== 'failed') return ['cancelled', 'Прерван'];
    }
    const statuses = {ok: 'Выполнен', retried: 'С повтором', blind: 'Без проверки экрана',
        skipped: 'Пропущен', failed: 'Сбой'};
    return [statuses[step.status] ? step.status : 'unknown', statuses[step.status] || 'Статус не указан'];
}

function jobStepIcon(label) {
    if (/нажа|тап|клик/i.test(label)) return 'pointer';
    if (/ввод|ввести|текст/i.test(label)) return 'text-input';
    if (/свайп|прокрут/i.test(label)) return 'swipe';
    if (/ожида|пауза|ждать/i.test(label)) return 'timer';
    if (/приложени/i.test(label)) return 'app';
    if (/провери|найти|поиск/i.test(label)) return 'search';
    return 'activity';
}

function jobAccountChecksHtml(step) {
    const checks = Array.isArray(step.account_checks) ? step.account_checks : [];
    if (!checks.length) return '';
    const labels = {match: 'Логин на экране совпал', mismatch: 'Логин не совпал — запуск остановлен', unknown: 'Проверка не выполнена — запуск остановлен'};
    return `<div class="job-account-checks">${checks.map(check => `<p><b>${labels[check.result] || labels.unknown}</b><br>
      ${esc(check.platform || '')} · аккаунт ${esc(check.account_id || 'не определён')} · revision ${esc(check.identity_revision || 'исходная')}<br>
      ${esc(check.package || '')} · шаг ${esc(check.step_id || '')}${check.scenario ? ' · ' + esc(check.scenario) : ''}</p>`).join('')}
      <p>Это наблюдение экрана в момент проверки. Оно не подтверждает серверную сессию.</p></div>`;
}

function jobStepHasEvidence(step, job) {
    if (!step) return false;
    const saved = name => !!name && (!Array.isArray(job?.artifacts) || job.artifacts.includes(name));
    return !!(saved(step.shot) || saved(step.expected) || Array.isArray(step.account_checks) && step.account_checks.length);
}

function jobStepEvidenceHtml(job, step, label) {
    if (!jobStepHasEvidence(step, job)) return '';
    const url = name => `/api/jobs/${encodeURIComponent(job.id)}/artifacts/${encodeURIComponent(name)}`;
    const image = (name, caption, failure = false) => {
        if (Array.isArray(job.artifacts) && !job.artifacts.includes(name)) return '';
        const tap = failure && Array.isArray(step.tap) && step.tap.length === 2 && step.tap.every(Number.isFinite)
            ? `<i class="jtap" style="left:${Math.min(1, Math.max(0, step.tap[0])) * 100}%;top:${Math.min(1, Math.max(0, step.tap[1])) * 100}%" aria-hidden="true"></i>` : '';
        return `<figure><figcaption>${caption}</figcaption><a class="job-step-image jimg" href="${esc(url(name))}" target="_blank" aria-label="Открыть снимок: ${esc(label)}"><img src="${esc(url(name))}" alt="${esc(caption + ': ' + label)}" loading="lazy">${tap}</a>${tap ? '<span class="jlegend"><i></i>Место нажатия</span>' : ''}</figure>`;
    };
    const shots = (step.shot ? image(step.shot, step.status === 'failed' ? 'Экран при сбое' : 'Сохранённый экран шага', step.status === 'failed') : '')
        + (step.expected ? image(step.expected, 'Ожидаемый элемент') : '');
    return `<div class="job-step-evidence" id="job-step-evidence-${step.i}">${jobAccountChecksHtml(step)}${shots}</div>`;
}

function jobOperationsHtml(job) {
    const operations = Array.isArray(job.operations) ? job.operations.filter(op => op && typeof op === 'object') : [];
    if (!operations.length) return '';
    const labels = {confirmed: 'Подтверждено квитанцией', uncertain: 'Результат неизвестен', unavailable: 'Подтверждение не получено'};
    const confirmed = operations.filter(op => op.state === 'confirmed').length;
    const unknown = operations.filter(op => op.state === 'uncertain').length;
    const summary = `${confirmed} из ${operations.length} подтверждено` + (unknown ? ` · ${unknown} без определённого результата` : '');
    const rows = operations.map(op => {
        const state = Object.hasOwn(labels, op.state) ? op.state : 'unavailable';
        const external = state === 'confirmed' ? `<span>Квитанция: ${esc(String(op.external_id || '').slice(0, 512))}</span>` : '';
        return `<li><b class="operation-${state}">${labels[state]}</b><span>Операция: ${esc(String(op.operation_id || '').slice(0, 256))}</span>${external}</li>`;
    }).join('');
    return `<section class="job-operations" aria-label="Результат на платформе"><h4>Результат на платформе</h4>
      <p>${summary}</p><details><summary>Квитанции и статусы</summary><ul>${rows}</ul>
      <p>Квитанции проверяет адаптер собственной платформы. Выполнение шагов само по себе не подтверждает внешний результат.</p>
      ${unknown ? '<p>Повторная отправка заблокирована. Для неизвестного результата нужна сверка с платформой.</p>' : ''}</details></section>`;
}

function jobVisualStepsHtml(job) {
    const timeline = [...(job.timeline || [])].sort((a, b) => a.i - b.i);
    const info = job.status === 'failed' ? jobFailureInfo(job) : job.error_info;
    const assisted = (job.operator_actions || []).length;
    if (jobStepView.job !== job.id) jobStepView = {job: job.id, index: null, manual: false, data: job};
    jobStepView.data = job;
    if (!jobStepView.manual || !timeline.some(step => step.i === jobStepView.index)) {
        const current = (job.status === 'failed' && timeline.find(step => step.status === 'failed'))
            || timeline.find(step => step.i === job.step_index) || timeline[timeline.length - 1];
        jobStepView.index = current ? current.i : null;
    }
    const notes = [job.origin === 'recorder_draft' ? 'Проверка черновика · без сохранения' : '',
        job.start_step ? `Запуск с шага ${job.start_step + 1}` : '',
        job.speed && job.speed < 1 ? `Замедление ×${job.speed}` : '',
        assisted ? t('jobs.assisted', {n: assisted}) : ''].filter(Boolean);
    const replay = job.status === 'failed' && !['operation_uncertain', 'operation_unavailable', 'account_screen_check'].includes(job.error_info?.kind)
        ? `<div id="jobReplay" data-job-id="${esc(job.id)}">${jobReplayHtml(job.id)}</div>` : '';
    const comparison = jobComparisonEligible(job)
        ? `<div id="jobComparison" data-job-id="${esc(job.id)}">${jobComparisonHtml(job.id)}</div>` : '';
    const resume = typeof jobResumeButton === 'function' ? jobResumeButton(job) : '';
    const repair = jobRepairHtml(job);
    const secondaryRepair = resume ? repair : '';
    const err = info ? `<div class="jerr job-failure-summary ${info.timeout ? 'timeout' : ''}"><b>${info.timeout ? 'Не дождались' : 'Сбой'}: ${esc(info.title)}</b>${info.hint ? `<p>${esc(info.hint)}</p>` : ''}${resume ? '' : repair}</div>` : '';
    const failureStep = job.status === 'failed' ? timeline.find(step => step.status === 'failed')
        || timeline.find(step => step.i === job.step_index) : null;
    const selectedStep = job.status === 'failed' ? timeline.find(step => step.i === jobStepView.index) : null;
    const selectedLabel = selectedStep && ((window.jobLabelWords ? jobLabelWords(selectedStep.label) : selectedStep.label) || 'Название шага не сохранено');
    const failureLabel = failureStep && ((window.jobLabelWords ? jobLabelWords(failureStep.label) : failureStep.label) || 'Название шага не сохранено');
    const failureShotAvailable = !!failureStep?.shot && (!Array.isArray(job.artifacts) || job.artifacts.includes(failureStep.shot));
    const failureEvidence = failureStep ? jobStepEvidenceHtml(job, failureStep, failureLabel) : '';
    const failureCard = job.status === 'failed' ? `<section class="job-failure-card" aria-label="Сбой запуска">
      <div class="job-failure-main">${err}${resume ? `<div class="job-next-action">${resume}</div>` : ''}</div>
      <div class="job-failure-frame"><h4>${failureStep ? `Шаг ${failureStep.i + 1}: ${esc(failureLabel)}` : 'Шаг сбоя не сохранён'}</h4>
        ${failureShotAvailable ? '' : '<p class="job-failure-no-shot">Кадр сбоя недоступен</p>'}${failureEvidence}</div></section>` : '';
    const selectedEvidence = selectedStep && selectedStep.i !== failureStep?.i && jobStepHasEvidence(selectedStep, job)
        ? `<section class="job-selected-evidence"><h4>${esc(t('jobs.replay_step', {n:selectedStep.i + 1, label:selectedLabel}))}</h4>${jobStepEvidenceHtml(job, selectedStep, selectedLabel)}</section>` : '';
    const technical = job.status === 'failed' ? jobErrorDetails(job) : '';
    const localAi = jobLocalAiHtml(job);
    const diagnosticContent = secondaryRepair + comparison + replay + localAi + technical;
    const hasDiagnostics = secondaryRepair || technical || localAi || (comparison && jobComparisonHtml(job.id)) || (replay && jobReplayHtml(job.id));
    const diagnosticError = (jobComparisonState.job === job.id && jobComparisonState.error)
        || (jobReplayState.job === job.id && jobReplayState.error);
    const diagnostics = diagnosticContent
        ? `<details class="job-diagnostic-empty job-failure-diagnostics" data-job-detail="diagnostics" data-job-id="${esc(job.id)}"${diagnosticError ? ' open' : ''}${hasDiagnostics ? '' : ' hidden'}><summary>Разбор сбоя</summary><div class="job-failure-diagnostics-body">${diagnosticContent}</div></details>` : '';
    const rows = timeline.map(step => {
        const label = (window.jobLabelWords ? jobLabelWords(step.label) : step.label) || 'Название шага не сохранено';
        const [status, word] = jobStepStatus(job, step);
        const selectable = jobStepHasEvidence(step, job);
        const selected = selectable && step.i === jobStepView.index;
        const shotAvailable = !!step.shot && (!Array.isArray(job.artifacts) || job.artifacts.includes(step.shot));
        const preview = shotAvailable ? `<img src="/api/jobs/${encodeURIComponent(job.id)}/artifacts/${encodeURIComponent(step.shot)}" alt="" loading="lazy" onerror="this.remove()">` : '';
        const time = step.secs != null ? `${step.secs} с` : '';
        return `<li class="job-visual-step ${status}${selected ? ' selected' : ''}${shotAvailable ? '' : ' without-shot'}">
          ${selectable ? `<button type="button" class="job-step-select" data-job-step="${step.i}" aria-pressed="${selected}"${selected ? ` aria-controls="job-step-evidence-${step.i}"` : ''} onclick="jobStepSelect('${esc(job.id)}',${step.i})">` : '<div class="job-step-static">'}
            <span class="job-step-preview" aria-hidden="true"><svg class="ic"><use href="#i-${jobStepIcon(label)}"/></svg>${preview}</span>
            <span class="job-step-copy"><span class="job-step-label"><span class="job-step-number">${step.i + 1}.</span> ${esc(label)}</span>
              <span class="job-step-meta"><span class="job-step-status">${word}</span>${time ? `<span>${esc(time)}</span>` : ''}${step.n > 1 ? `<span>Проходов: ${step.n}</span>` : ''}${step.i === job.step_index ? jobRetryHtml(job) : ''}</span></span>
            ${selectable ? `<svg class="ic job-step-chevron" aria-hidden="true"><use href="#i-${selected ? 'check' : 'right'}"/></svg></button>` : '</div>'}${selected && !selectedStep ? jobStepEvidenceHtml(job, step, label) : ''}</li>`;
    }).join('');
    const empty = isActive(job.status) ? 'Шаги появятся, когда сценарий начнёт выполняться.' : 'Подробности шагов не сохранены для этого запуска.';
    return `<div class="jsteps job-visual-steps">${jobOperationsHtml(job)}${notes.length ? `<p class="jnote">${notes.map(esc).join(' · ')}</p>` : ''}${failureCard || err}${job.status === 'failed' ? '' : resume ? `<div class="job-next-action">${resume}</div>` : ''}${selectedEvidence}${diagnostics}
      <div class="job-steps-heading"><h4>Ход выполнения</h4>${job.resume?.attempt_id || job.resume?.outcome?.coverage === 'suffix' ? `<span>В этом продолжении: ${timeline.length} шагов</span>` : job.step_total ? `<span>${timeline.length} из ${job.step_total} шагов начато</span>` : ''}</div>
      ${jobRetryProgress(job) && !timeline.some(step => step.i === job.step_index) ? `<p class="jnote">${jobRetryHtml(job)}</p>` : ''}${rows ? `<ol class="job-step-flow">${rows}</ol>` : `<p class="job-steps-empty">${empty}</p>`}</div>`;
}

function jobStepSelect(id, index) {
    if (S.job !== id || jobStepView.job !== id || !jobStepView.data
        || !jobStepHasEvidence((jobStepView.data.timeline || []).find(step => step.i === index), jobStepView.data)) return;
    jobStepView.index = index;
    jobStepView.manual = true;
    paintJobSteps(jobStepView.data);
    const evidence = $('jobSteps')?.querySelector?.(`#job-step-evidence-${index}`);
    const group = evidence?.closest?.('.job-failure-diagnostics');
    if (group) group.open = true;
}

function paintJobSteps(job) {
    const box = $('jobSteps');
    if (!box) return;
    const focused = document.activeElement;
    const openDetails = [...(box.querySelectorAll?.('details[data-job-detail][open]') || [])]
        .filter(node => node.dataset.jobId === job.id).map(node => node.dataset.jobDetail);
    const stepIndex = focused && box.contains(focused) && focused.dataset.jobStep;
    const comparison = box.querySelector?.('#jobComparison');
    const retainComparison = comparison?.dataset.jobId === job.id && jobComparisonEligible(job);
    const comparisonFocused = retainComparison && focused && comparison.contains(focused);
    const replay = box.querySelector?.('#jobReplay');
    const retainReplay = replay?.dataset?.jobId === job.id && job.status === 'failed';
    const replayFocused = retainReplay && focused && replay.contains(focused);
    setHTML(box, jobVisualStepsHtml(job));
    for (const node of box.querySelectorAll?.('details[data-job-detail]') || []) {
        if (node.dataset.jobId === job.id && openDetails.includes(node.dataset.jobDetail)) node.open = true;
    }
    if (retainReplay) {
        const replacement = box.querySelector('#jobReplay');
        if (replacement && replacement !== replay) replacement.replaceWith(replay);
        if (replayFocused) focused.focus({preventScroll: true});
    }
    // The step list can change while the operator reads the comparison. Move
    // its original node back: native details, focus and loaded images survive.
    if (retainComparison) {
        const replacement = box.querySelector('#jobComparison');
        if (replacement && replacement !== comparison) replacement.replaceWith(comparison);
        jobComparisonPaint(job.id);
        if (comparisonFocused) focused.focus({preventScroll: true});
    }
    if (stepIndex !== false && stepIndex != null) box.querySelector(`[data-job-step="${stepIndex}"]`)?.focus({preventScroll: true});
}

/* Живой экран задачи не пересоздаётся на каждый опрос (раз в POLL_JOBS_MS) —
   иначе собственное расписание кадра из thumbArm сбрасывалось бы чаще, чем
   успевал бы прийти новый. Пересобираем только когда сменилась сама задача
   или она перестала/начала быть активной. */
let jobLiveFor = null;

function jobLiveHtml(job) {
    return `<div class="job-live">
    <img class="job-live-img" alt="Экран телефона сейчас">
    <div class="job-live-info">
      <span>обновляется сам</span>
      <a href="#" onclick="openDevice('${esc(job.serial)}');return false">открыть телефон →</a>
    </div>
  </div>`;
}

function syncJobLive(job) {
    const box = $('jobLive');
    if (!box) return;
    const active = isActive(job.status) && job.status !== 'parked';
    const ключ = active ? job.id : null;
    if (ключ === jobLiveFor) return;
    const old = box.querySelector('.job-live-img');
    if (old && window.thumbStop) thumbStop(old);
    if (!active) {
        box.innerHTML = '';
        jobLiveFor = null;
        return;
    }
    box.innerHTML = jobLiveHtml(job);
    const img = box.querySelector('.job-live-img');
    if (img && window.thumbArm) thumbArm(img, job.serial);
    jobLiveFor = ключ;
}

/* Screen evidence belongs to the accepted run, never to its green status. */
function jobExpectedOutcomeHtml(job) {
    let screen;
    if (job.resume?.enabled) {
        const result = job.resume.outcome;
        const valid = result?.scope === 'screen' && ['full', 'suffix'].includes(result.coverage)
            && ['confirmed', 'not_confirmed'].includes(result.state);
        const confirmed = valid && result.state === 'confirmed';
        const subject = valid && result.coverage === 'suffix' ? 'оставшейся части сценария' : 'всего сценария';
        const label = !valid ? 'Экранный результат продолжения не проверен'
            : confirmed ? `Контрольные экраны ${subject} подтверждены`
            : isActive(job.status) ? `Контрольные экраны ${subject} ещё проверяются`
            : `Контрольные экраны ${subject} не подтверждены`;
        screen = `<p class="job-screen-outcome"><svg class="ic" aria-hidden="true"><use href="#i-${confirmed ? 'check' : 'search'}"/></svg><span>${esc(label)} <small>Только экран приложения</small></span></p>`;
    } else {
        const outcome = job.expected_outcome?.scope === 'screen' ? job.expected_outcome : {};
        const labels = {
            confirmed: 'Ожидаемый текст найден',
            not_confirmed: isActive(job.status) ? 'Ожидаемый текст ещё не проверен' : 'Экранный результат не подтверждён',
            not_requested: 'Проверка результата не задана',
            unknown: 'Результат не проверен',
        };
        const state = Object.hasOwn(labels, outcome.state) ? outcome.state : 'unknown';
        const details = outcome.text ? `Ожидалось на экране: «${outcome.text}» · ${outcome.package || ''}` : '';
        const criterion = outcome.text ? `<small>Ожидалось на экране: «${esc(outcome.text)}»</small>` : '';
        screen = `<p class="job-screen-outcome"${details ? ` title="${esc(details)}"` : ''}><svg class="ic" aria-hidden="true"><use href="#i-${state === 'confirmed' ? 'check' : 'search'}"/></svg><span>${esc(labels[state])}${criterion}</span></p>`;
    }
    const operations = Array.isArray(job.operations) ? job.operations.filter(op => op && typeof op === 'object') : [];
    const confirmed = operations.filter(op => op.state === 'confirmed').length;
    const uncertain = operations.some(op => op.state === 'uncertain');
    const platform = !operations.length ? 'Действие на платформе не проверялось'
        : uncertain ? 'Результат действия на платформе неизвестен'
        : confirmed === operations.length ? 'Действие на платформе подтверждено квитанцией'
        : 'Действие на платформе не подтверждено';
    const count = operations.length > 1 ? `<small>${confirmed} из ${operations.length} подтверждено</small>` : '';
    return `<div class="job-proof" aria-label="Подтверждение результата">${screen}<p class="job-platform-outcome"><svg class="ic" aria-hidden="true"><use href="#i-${operations.length && confirmed === operations.length ? 'check' : 'search'}"/></svg><span>${platform}${count}</span></p></div>`;
}

async function refreshJobLog() {
    if (!S.job) return;
    const wanted = S.job, request = ++jobLogRequest;
    let job;
    try {
        job = await api('/api/jobs/' + wanted);
    } catch (e) {
        if (S.job === wanted && request === jobLogRequest) {
            if (jobStepView.data?.id === wanted && jobStepView.data.retry_progress) {
                paintJobSteps({...jobStepView.data, retry_progress: null});
            }
            $('jobLogEmpty').innerHTML = emptyBig({art:'job', title:t('common.load_error'), text:t('common.load_error_hint'),
                action:{label:t('common.retry'), icon:'refresh', onClick:'refreshJobLog()'}});
        }
        return;
    }
    if (S.job !== wanted || request !== jobLogRequest) return;
    const summary = $('jobSummary');
    if (summary) {
        summary.hidden = false;
        setHTML(summary, `<div class="job-summary-title"><h3>${esc(job.scenario_name || job.scenario_key)}</h3>${isActive(job.status) && !isCancelling(job.status) ? cancelLink(job, 'Остановить запуск') : reportLinks(job) ? `<a class="btn sm job-summary-report" href="/api/jobs/${encodeURIComponent(job.id)}/report.html" target="_blank">${esc(t('jobs.otchet'))}</a>` : ''}</div><p>${esc(job.device_name || job.serial)} ${jobResultBadge(job)}</p>${jobExpectedOutcomeHtml(job)}`);
    }
    syncJobLive(job);

    const pre = $('jobLog');
    /* Raw log is secondary to the human-readable step report. Keep its node
       intact so polling preserves selection and scroll inside the disclosure. */
    if (!$('jobLogDetails') && document.createElement && pre.parentNode) {
        const details = document.createElement('details');
        details.id = 'jobLogDetails';
        const summary = document.createElement('summary');
        summary.textContent = t('runs.log');
        details.appendChild(summary);
        pre.parentNode.insertBefore(details, pre);
        details.appendChild(pre);
    }
    const logText = (job.log || []).join('\n');
    if ($('jobLogDetails')) $('jobLogDetails').hidden = !logText.trim();
    /* Заглушку прячем до замера прокрутки: пока журнал скрыт, его
       scrollHeight равен нулю, и atBottom вышел бы ложным. */
    $('jobLogEmpty').innerHTML = '';
    pre.hidden = !logText.trim();
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < AUTOSCROLL_SLACK;
    /* Тот же журнал не переписываем: выделенная мышью строка слетала бы
       каждые 2 с. */
    setText(pre, logText);
    if (atBottom) pre.scrollTop = pre.scrollHeight;

    const held = $('jobHeld');
    /* setHTML, а не innerHTML: в полосе миниатюра снимка — переписанная
       каждый опрос, она заново грузилась и мигала пустой рамкой. */
    setHTML(held, decisionBar(job));
    setHTML($('jobRepair'), '');
    paintJobSteps(job);
    jobReplaySync(job);
    jobComparisonSync(job);
    renderArtifacts(job);
}

function resetJobView() {
    jobLogRequest++;
    jobComparisonReset();
    jobReplayReset();
    jobLocalAiState = {job: null, busy: false, result: null, error: ''};
    jobStepView = {job: null, index: null, manual: false, data: null};
    S.job = null;
    if ($('jobSummary')) { $('jobSummary').hidden = true; setHTML($('jobSummary'), ''); }
    if ($('jobLive')) {
        const img = $('jobLive').querySelector('.job-live-img');
        if (img && window.thumbStop) thumbStop(img);
        $('jobLive').innerHTML = '';
    }
    jobLiveFor = null;
    setHTML($('jobHeld'), '');
    setHTML($('jobRepair'), '');
    setHTML($('jobSteps'), '');
    $('jobLog').textContent = '';
    $('jobLog').hidden = true;
    if ($('jobLogDetails')) $('jobLogDetails').hidden = true;
    $('jobLogEmpty').innerHTML = jobLogEmptyHtml();
    $('jobArts').style.display = 'none';
    $('jobArts').hidden = true;
    setHTML($('jobArts'), '');
}

/* 409 здесь не ошибка интерфейса, а опоздание: пока человек читал, истёк
   HOLD_TIMEOUT или ответил кто-то другой. Говорим это прямо. */
function decideJob(id, decision, heldAt) {
    if (JOB_PENDING.has(id)) return Promise.resolve(false);
    if (heldAt === undefined) heldAt = (S.jobs || []).find(j => j.id === id)?.held_at;
    JOB_PENDING.add(id);
    jobPendingControls(id, true);
    return post(`/api/jobs/${id}/decide`, {decision, held_at: heldAt})
        .then(() => true)
        .catch(e => { toast(e.message, 'bad'); return false; })
        .finally(() => {
            JOB_PENDING.delete(id);
            jobPendingControls(id, false);
            pollJobs();
            if (window.pollDeviations && S.view === 'deviations') pollDeviations();
        });
}

function jobPendingControls(id, pending) {
    document.querySelectorAll('button[onclick]').forEach(btn => {
        const action = btn.getAttribute('onclick') || '';
        if (action.includes(`decideJob('${esc(id)}'`) || action.includes(`cancelJob('${id}'`)) {
            btn.disabled = pending;
            btn.setAttribute('aria-busy', String(pending));
        }
    });
}

function cancelJob(id) {
    if (JOB_PENDING.has(id)) return Promise.resolve();
    JOB_PENDING.add(id);
    jobPendingControls(id, true);
    /* Работающая задача отменяется не мгновенно: поток прерывается на
       ближайшей проверке отмены. Обещать «отменено» до этого нельзя — статус
       в списке ещё не тот, и человек решает, что кнопка не сработала. */
    return post(`/api/jobs/${id}/cancel`).then(result => {
        /* ok:false — задача успела закончиться или отмена уже принята:
           обещать «останавливаю» тогда неправда. */
        toast(result && result.ok ? 'останавливаю — запуск закончит текущий шаг'
            : 'запуск уже завершён или останавливается');
        pollJobs();
        if (S.job === id) refreshJobLog();
    }).catch(e => toast(e.message, 'bad'))
        .finally(() => { JOB_PENDING.delete(id); jobPendingControls(id, false); });
}

/* Аварийная остановка: запуски, включённые смены и отложенные массовые
   действия — иначе смена через полчаса запускала ферму снова. */
function cancelAll(ev) {
    const live = (S.jobs || []).filter(j => isActive(j.status)).length;
    const shifts = (window.SCHED && SCHED.items || []).filter(s => s.enabled).length;
    if (ev && !armConfirm(ev.currentTarget, t('jobs.ostanovit_vse_podtv', {
        n: live, slovo: declOfNum(live, ['запуск', 'запуска', 'запусков']),
    }))) return;
    return post('/api/jobs/cancel_all?everything=1').then(result => {
        const parts = [`остановлено запусков: ${result.cancelled}`];
        if (result.shifts_paused) parts.push(`смен на паузе: ${result.shifts_paused}`);
        if (result.actions_dropped) parts.push(`отменено действий: ${result.actions_dropped}`);
        toast(parts.join(', '));
        pollJobs();
        if (window.loadSchedules) loadSchedules();
    }).catch(e => toast(e.message, 'bad'));
}

function deleteJob(id) {
    return api('/api/jobs/' + id, {method: 'DELETE'})
        .then(() => {
            if (S.job === id) resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad'));
}

function clearJobs() {
    return post('/api/jobs/clear')
        .then(result => {
            toast(`удалено запусков: ${result.removed}`, 'ok');
            resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad'));
}
