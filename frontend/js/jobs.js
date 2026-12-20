'use strict';

/* Журнал задач: список, живой лог, артефакты, отмена и удаление. */

const JOBS_LIMIT = 1000;
const BATCH_LIMIT = 1000;
const AUTOSCROLL_SLACK = 40;
const JOB_FILTER = {query: '', status: ''};
const JOB_PENDING = new Set();
let jobsRequest = 0;
let jobLogRequest = 0;
let jobHelpTarget = null;
let jobReplayState = {job: null, seq: 0, busy: false, data: null, error: ''};
let jobLocalAiState = {job: null, busy: false, result: null, error: ''};

function jobLocalAiHtml(job) {
    if (job.status !== 'failed' || (job.timeline || []).some(step => step.private_screen)
        || ['account_screen_check', 'operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return '';
    const state = jobLocalAiState.job === job.id ? jobLocalAiState : {};
    const result = state.result;
    if (!result && !state.error && !state.busy && !(job.timeline || []).length && !(job.log || []).some(line => String(line).trim())) return '';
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

function jobCaption(label) {
    return typeof jobLabelWords === 'function' ? jobLabelWords(label) : label;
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
        ? `<p class="job-replay-step">${esc(t('jobs.replay_step', {n:data.step.index + 1, label:jobCaption(data.step.label) || ''}))}</p>` : '';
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
    if (c.path !== undefined) {
        const path = c.path;
        const validLayer = layer => ['selector', 'tree-text', 'ocr', 'template', 'point'].includes(layer);
        if (!path || !Array.isArray(path.states) || path.states.length !== c.step.index + 1
            || !count(path.first) || typeof path.paired_shots !== 'boolean'
            || path.states[c.step.index] !== 'failed'
            || !path.states.slice(0, -1).every(s => ['status', 'same', 'changed', 'private'].includes(s))
            || path.first !== path.states.findIndex(s => s === 'changed' || s === 'failed')) return false;
        if (path.first < c.step.index) {
            if (!validLayer(path.current) || !validLayer(path.baseline) || path.baseline === path.current) return false;
        } else if (path.current !== null || path.baseline !== null || path.paired_shots) return false;
    }
    return c.current_target === null || (c.current_target
        && ['absent', 'unique', 'ambiguous'].includes(c.current_target.state)
        && Array.isArray(c.current_target.checks) && c.current_target.checks.length <= 16
        && c.current_target.checks.every(v => v && count(v.target_index) && count(v.matches)
            && [v.visible_matches, v.enabled_matches].every(n => n === null || (count(n) && n <= v.matches))));
}

function jobComparisonPath(id, c, layers) {
    const path = c.path;
    if (!path) return '';
    const {states, first} = path, last = c.step.index;
    const early = first < last;
    const ranges = [];
    // Adjacent steps with the same evidence share one timeline marker.
    states.forEach((state, index) => {
        const row = ranges[ranges.length - 1];
        if (row && row.state === state && state !== 'changed') row.end = index;
        else ranges.push({start:index, end:index, state});
    });
    const describe = ({start, end, state}) => {
        const span = start === end ? 'Шаг ' + (start + 1) : 'Шаги ' + (start + 1) + '–' + (end + 1);
        const reason = {same:'Способ поиска совпал', private:'Закрытый экран · сравнение пропущено',
            status:'Выполнено в обоих запусках · нет пары методов поиска',
            changed:'Способ поиска различается', failed:'В этот раз шаг завершился с ошибкой'}[state];
        const change = state === 'changed' && start === first
            ? `<span>В успешном запуске ${layers[path.baseline]}</span><strong>В этом запуске ${layers[path.current]}</strong>`
            : `<span>${reason}</span>`;
        return `<li data-trace="${state}"><b>${span}</b><div>${change}</div></li>`;
    };
    const gap = states.slice(0, first).filter(s => s === 'status' || s === 'private').length;
    const title = early ? 'Первая разница в поиске · шаг ' + (first + 1)
        : last ? 'Первое подтверждённое отличие · сбой на шаге ' + (last + 1) : 'Сбой на первом шаге';
    const link = (job, label) => {
        const name = 'step_' + String(first + 1).padStart(2, '0') + '.jpg';
        const url = '/api/jobs/' + encodeURIComponent(job) + '/artifacts/' + name;
        return `<a href="${esc(url)}" target="_blank" rel="noopener">${label}</a>`;
    };
    const pair = path.paired_shots ? `<p>Снимки после шага ${first + 1} · ${link(c.baseline.job_id, 'Успешный запуск')} · ${link(id, 'Этот запуск')}</p>`
        : early ? '<p>Для этого шага нет пары доступных снимков.</p>' : '';
    return `<section class="job-step-trace" aria-label="Хронология сравнения">
      <strong>${title}</strong>
      ${gap ? `<p>Раньше могли быть другие отличия. Пропущено при сравнении поиска — ${gap}.</p>` : ''}
      <ol${ranges.length > 6 ? ' tabindex="0" aria-label="Шаги двух запусков"' : ''}>${ranges.map(describe).join('')}</ol>
      ${pair}
      <p>Сравнили исходы шагов и способы поиска. Содержимое экранов автоматически не сравнивалось.</p>
    </section>`;
}

function jobComparisonHtml(id) {
    const state = jobComparisonState.job === id ? jobComparisonState : {};
    if (state.busy) return '<p class="job-comparison-notice" role="status">Ищем сохранённый запуск для сравнения…</p>';
    if (state.error) return `<p class="job-comparison-notice" role="alert">Не удалось загрузить сравнение</p><button type="button" class="sm secondary" onclick="jobComparisonLoad('${esc(id)}')">Повторить</button>`;
    const data = state.data;
    if (!data) return '';
    if (data.state !== 'matched') {
        if (!['unknown', 'unsupported'].includes(data.state) || !data.message || data.reason === 'private_evidence') return '';
        return `<p class="job-comparison-notice">Сравнение недоступно. ${esc(data.message)}</p>`;
    }
    const c = data.comparison, n = c.step.index + 1;
    const layers = {'selector': 'по селектору', 'tree-text': 'по тексту элементов экрана', 'ocr': 'по распознанному тексту', 'template': 'по шаблону', 'point': 'по координатам'};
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
                ? `Среди элементов экрана после сбоя: ${c.current_target.state === 'absent' ? 'Цель отсутствует' : 'Цель ещё присутствует'}. Это снимок после ожидания исчезновения, а не результат всего ожидания.`
                : `Среди элементов экрана после сбоя: ${matches}`);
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
    const heading = c.path && c.path.first < c.step.index
        ? `Поиск изменился на шаге ${c.path.first + 1} · сбой на шаге ${n}`
        : `Сравнить шаг ${n} с успешным запуском от ${esc(date)}`;
    return `<details class="job-comparison-result"><summary><span>${heading}</span><span class="job-comparison-confidence">${c.confidence === 'trusted' ? 'Сопоставимый запуск' : 'Среда проверена не полностью'}</span></summary>
      <div class="job-comparison-body">
      ${c.path && c.path.first < c.step.index ? `<p>Успешный запуск от ${esc(date)}</p>` : ''}
      ${jobComparisonPath(id, c, layers)}
      <p class="job-comparison-step">Шаг ${n} · ${esc(jobCaption(c.step.label))}</p>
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
function jobSearchText(value) {
    return String(value || '').toLocaleLowerCase().replaceAll('ё', 'е');
}
function jobSearchTerms(value) {
    return jobSearchText(value).split(/\s+/).filter(Boolean);
}
function jobMatches(job, terms, status) {
    if (status && job.status !== status) return false;
    if (!terms.length) return true;
    const haystack = jobSearchText([job.scenario_name, job.scenario_key, job.device_name, job.serial, job.batch,
        job.id, job.step_label, jobCaption(job.step_label), job.held_reason, job.error_info?.title, job.error_info?.hint, job.error,
        typeof jobStatusWord === 'function' ? jobStatusWord(job.status) : job.status,
        job.status === 'passed' ? jobResultWord(job) : ''].join(' '));
    return terms.every(term => haystack.includes(term));
}
function filteredJobs(jobs, direct = false) {
    const terms = jobSearchTerms(JOB_FILTER.query);
    if (!terms.length && !JOB_FILTER.status) return jobs;
    const matches = jobs.filter(j => jobMatches(j, terms, JOB_FILTER.status));
    if (direct) return matches;
    const batches = new Set(matches.map(j => j.batch).filter(Boolean));
    const selected = new Set(matches);
    return jobs.filter(j => selected.has(j) || batches.has(j.batch));
}

// Only an operator's change of scope should close the detail pane. A status
// update from the poller must never dismiss an open report in the middle of work.
function syncJobMatchSelection() {
    if (!S.job) return;
    const jobs = (S.jobs || []).filter(j => !S.runBatch || j.batch === S.runBatch);
    if (!filteredJobs(jobs, JOB_FILTER.direct).some(j => j.id === S.job)) resetJobView();
}

function jobMatchMode(only) {
    JOB_FILTER.direct = only;
    syncJobMatchSelection();
    renderJobs();
    $('jobList').scrollTop = 0;
    $('jobList').querySelector('.job-match-mode [aria-pressed="true"]')?.focus({preventScroll:true});
}

/* Retain the actual rows, not just focus. Polling one changed batch should
   not discard hundreds of other buttons, open menus and thumbnails. */
function runRowsPaint(box, rows) {
    if (!box?.insertAdjacentHTML) return setHTML(box, rows.map(row=>row[1]).join(''));
    const previous = box._runRows || new Map();
    const keys = new Set(rows.map(row=>row[0]));
    if (keys.size !== rows.length) {
        box._runRows = null;
        return setHTML(box, rows.map(row=>row[1]).join(''));
    }
    const retained = new Map();
    function patch() {
        if (!previous.size) box.replaceChildren();
        for (const [key, row] of previous) {
            if (!keys.has(key)) row.element.remove();
        }
        let cursor = box.firstElementChild;
        for (const [key,html] of rows) {
            const row = previous.get(key);
            let element = row?.element;
            if (!row || row.html !== html || element.parentNode !== box) {
                if (element === cursor) cursor = element.nextElementSibling;
                element?.remove();
                if (cursor) cursor.insertAdjacentHTML('beforebegin', html);
                else box.insertAdjacentHTML('beforeend', html);
                element = cursor ? cursor.previousElementSibling : box.lastElementChild;
            } else if (element !== cursor) {
                box.insertBefore(element, cursor);
            }
            cursor = element.nextElementSibling;
            retained.set(key, {element,html});
        }
    }
    const unchanged = previous.size === rows.length && rows.every(([key,html],i) =>
        previous.get(key)?.html === html && previous.get(key).element === box.children[i]);
    if (unchanged) return;
    if (window.keepUi) keepUi(box,patch);
    else patch();
    box._html = null;
    box._runRows = retained;
}

function savedJobReportsHTML(reports, dialog = false) {
    if (!Array.isArray(reports)) throw new Error(t('common.load_error'));
    if (!reports.length) return dialog ? `<p>${esc(t('jobs.saved_empty'))}</p>` : '';
    const groups = new Map();
    for (const report of reports) {
        if (!groups.has(report.scenario)) groups.set(report.scenario, []);
        groups.get(report.scenario).push(report);
    }
    const dates = new Intl.DateTimeFormat('ru-RU', {day:'numeric', month:'short', hour:'2-digit', minute:'2-digit'});
    const link = (report, latest) => {
        const failed = report.status==='failed' && Number.isSafeInteger(report.failed_index) && report.failed_index>=0;
        const status = failed ? t('jobs.history_step',{n:report.failed_index+1}) : jobStatusWord(report.status);
        return `<a class="saved-job-link" data-state="${esc(report.status)}"
            href="/api/jobs/${encodeURIComponent(report.id)}/report.html${failed?'#step-'+report.failed_index:''}" target="_blank" rel="noopener"
            title="${esc(failed?t('jobs.history_open_error'):t('jobs.saved_open'))}">
            <span>${latest ? `<strong>${esc(report.scenario)}</strong>` : ''}
                <span>${esc(dates.format(report.finished_at * 1000))} · ${esc(t('jobs.saved_steps',{n:report.step_count}))}</span></span>
            <b>${esc(status)}</b>
            <svg class="ic" aria-hidden="true"><use href="#i-external"/></svg>
        </a>`;
    };
    const stats=t('jobs.history_stats',{ok:reports.filter(r=>r.status==='passed').length,total:reports.length});
    return `<section class="job-reports"><header><h3>${esc(dialog?t('jobs.history_recent'):t('jobs.saved_title'))}</h3>
        <span>${esc(stats)}</span></header>
        ${groups.size>5?`<input type="search" placeholder="${esc(t('jobs.history_search'))}" aria-label="${esc(t('jobs.history_search'))}" oninput="savedReportsFilter(this)">
          <p role="status" hidden>${esc(t('jobs.history_none'))}</p>`:''}
        ${Array.from(groups.values(), ([current,...older]) => `<div class="job-report-group">
            ${link(current,true)}
            ${older.length ? `<details><summary>${esc(t('jobs.saved_older',{n:older.length}))}
                <span class="saved-trend" aria-hidden="true">${older.slice(0,12).reverse().map(r=>`<i data-state="${esc(r.status)}"></i>`).join('')}</span>
                </summary>${older.map(r=>link(r,false)).join('')}</details>` : ''}
        </div>`).join('')}</section>`;
}
function savedReportsFilter(input) {
    const root=input.closest('.job-reports');
    const terms=input.value.toLowerCase().trim().split(/\s+/);
    let count=0;
    for(const group of root.querySelectorAll('.job-report-group')){
        const name=group.querySelector('strong').textContent.toLowerCase();
        group.hidden=!terms.every(term=>name.includes(term));
        if(!group.hidden)count++;
    }
    root.querySelector('p[role=status]').hidden=!!count;
}

async function savedJobReportsLoad(dialog) {
    try {
        return savedJobReportsHTML(await api('/api/jobs/reports', {cache:'no-store'}),dialog);
    } catch {
        return `<div class="job-reports" role="status"><p>${esc(t('common.load_error'))}</p>
            <button type="button" class="sm" onclick="${dialog ? 'savedJobReportsOpen()' : 'jobArchive=null;renderJobs()'}">${esc(t('common.retry'))}</button></div>`;
    }
}

// Read once when the live journal becomes empty. Polling must preserve open groups.
let jobArchive = null;
function savedJobReportsPanel() {
    if (!jobArchive) {
        const archive = jobArchive = {html:`<p role="status">${esc(t('common.loading'))}</p>`};
        savedJobReportsLoad(false).then(html => {
            archive.html = html;
            if (jobArchive === archive && S.view === 'jobs' && !S.jobs?.length) renderJobs();
        });
    }
    return jobArchive.html;
}

async function savedJobReportsOpen() {
    $('mTitle').textContent = t('jobs.saved_title');
    $('mBody').innerHTML = `<p role="status" id="jobArchiveLoading">${esc(t('common.loading'))}</p>`;
    $('mActs').innerHTML = '';
    const loading = $('jobArchiveLoading');
    openModal();
    const html = await savedJobReportsLoad(true);
    if (loading === $('jobArchiveLoading')) $('mBody').innerHTML = html;
}

function jobFiltersEnsure() {
    if ($('jobFilters')) return;
    document.querySelector?.('#view-jobs .dl-menu .runs-more-body')?.insertAdjacentHTML('afterbegin',
        `<button type="button" class="sm" aria-haspopup="dialog" onclick="this.closest('details').open=false;savedJobReportsOpen()"><svg class="ic" aria-hidden="true"><use href="#i-sheet"/></svg>${esc(t('jobs.saved_title'))}</button>`);
    if (typeof stepMetricsOpen === 'function') {
        document.querySelector?.('#view-jobs .dl-menu .runs-more-body')?.insertAdjacentHTML('afterbegin',
            '<button type="button" class="sm" aria-haspopup="dialog" onclick="stepMetricsOpen()"><svg class="ic" aria-hidden="true"><use href="#i-list-checks"/></svg>Успешность шагов</button>');
    }
    const bar = $('jobBatch');
    if (!bar) return;
    bar.insertAdjacentHTML('beforebegin', `<div id="jobFilters" class="bar jobs-filters">
      <div class="jobs-filter-combined"><label class="jobs-search"><svg class="ic" aria-hidden="true"><use href="#i-search"/></svg><input id="jobSearch" autocomplete="off" spellcheck="false" type="search" aria-label="${esc(t('jobs.search'))}" placeholder="${esc(t('jobs.short_search'))}" oninput="setJobFilter('query',this.value)"></label>
      <button type="button" class="sm ghost" id="jobFilterReset" onclick="resetJobFilters()" hidden
          title="${esc(t('jobs.reset_filters'))}" aria-label="${esc(t('jobs.reset_filters'))}"><svg class="ic" aria-hidden="true"><use href="#i-x"/></svg></button>
      <select id="jobStatusFilter" aria-label="${esc(t('jobs.status_filter'))}" onchange="setJobFilter('status',this.value)">
        <option value="">${esc(t('jobs.all_statuses'))}</option>${['held','parked','failed','running','queued','passed','cancelling','cancelled'].map(s => `<option value="${s}">${esc(jobStatusWord(s))}</option>`).join('')}
      </select></div>
      <button type="button" class="sm" id="jobHelp" hidden onclick="jobHelpOpen()"></button>
    </div>`);
}

function setJobFilter(key, value) {
    const wasFiltered = !!(JOB_FILTER.query.trim() || JOB_FILTER.status);
    JOB_FILTER[key] = value;
    if (!JOB_FILTER.query.trim() && !JOB_FILTER.status) JOB_FILTER.direct = false;
    else if (!wasFiltered) JOB_FILTER.direct = true;
    syncJobMatchSelection();
    if ($('jobList')) $('jobList').scrollTop = 0;
    renderJobs();
}

function resetJobFilters() {
    JOB_FILTER.direct = false;
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobList')) $('jobList').scrollTop = 0;
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    renderJobs();
    $('jobSearch')?.focus?.({preventScroll:true});
}
// Summarise the same tasks as the visible list, including whole matched batches.
function jobAttentionRows(jobs, fromProblems = false) {
    return jobs.map(j => {
        const step = Number.isInteger(j.step_index) && j.step_index >= 0 ? t('held.shag_n', {n:j.step_index + 1}) : '';
        const detail = [j.device_name || j.serial, jobStatusWord(j.status), step, j.status === 'failed' ? jobFailureInfo(j).title : j.error_info?.title || jobCaption(j.step_label)].filter(Boolean).join(' · ');
        return `<button type="button" class="job-report-link part-${j.status}" data-id="${esc(j.id)}" onclick="${fromProblems ? 'inboxOpenRun' : 'pickJob'}(this.dataset.id)">
            <svg class="ic" aria-hidden="true"><use href="#i-${j.status === 'held' ? 'pause' : 'alert-circle'}"/></svg>
            <span><b>${esc(j.scenario_name || j.scenario_key)}</b><small>${esc(detail)}</small></span>
            <span><span>${esc(t('jobs.view_report'))}</span><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></span>
        </button>`;
    }).join('');
}

const JOB_STATUS_LABELS = {
    held:()=>t('jobs.held_count'), failed:()=>t('jobs.fail_count'), running:()=>t('jobs.overview_running'),
    queued:()=>t('jobs.overview_queued'), parked:()=>t('jobs.overview_parked'), cancelling:()=>t('jobs.overview_stopping'),
    passed:()=>t('jobs.complete_count'), cancelled:()=>t('jobs.overview_cancelled'),
};

function jobStatusCounts(jobs) {
    const counts = Object.create(null);
    for (const {status} of jobs) {
        const key = Object.hasOwn(JOB_STATUS_LABELS,status) ? status : 'other';
        counts[key] = (counts[key] || 0) + 1;
    }
    return counts;
}

function jobOverviewFilter(status) {
    const next = JOB_FILTER.status === status ? '' : status;
    const select = $('jobStatusFilter');
    if (select) select.value = next;
    setJobFilter('status',next);
    // The summary is repainted when the filter changes. Keep keyboard focus here.
    const toggle = document.querySelector('#view-jobs .job-status-hit[data-status="' + status + '"]');
    (toggle || select)?.focus({preventScroll:true});
}

function jobOverviewHtml(jobs) {
    if (!jobs.length) return '';
    const counts = jobStatusCounts(jobs);
    const stats = [...Object.keys(JOB_STATUS_LABELS),'other'].filter(key=>counts[key]);
    // Whole-group totals include phones that do not match the query. They are
    // informative only: clicking that count could otherwise yield zero hits.
    const inContext = !JOB_FILTER.direct && (JOB_FILTER.status || JOB_FILTER.query.trim());
    const counters = stats.map(key => {
        const label = JOB_STATUS_LABELS[key]?.() || t('jobs.rest_count');
        const selected = JOB_FILTER.status === key;
        const filterable = !inContext && key !== 'other' && (stats.length > 1 || selected);
        const title = selected ? t('jobs.clear_status') : t('jobs.only_status',{label});
        return `<div class="part-${key}"><dt>${filterable ?
            `<button type="button" class="job-status-hit" data-status="${key}" aria-pressed="${selected}"
                title="${esc(title)}" aria-label="${esc(label)} · ${counts[key]}" onclick="jobOverviewFilter(this.dataset.status)">
                ${esc(label)}<svg class="ic" aria-hidden="true"><use href="#i-${selected ? 'x' : 'filter'}"/></svg>
            </button>` : esc(label)}</dt><dd>${counts[key]}</dd></div>`;
    }).join('');
    const terms = jobSearchTerms(JOB_FILTER.query);
    const attention = ['held','failed'].flatMap(status => jobs.filter(j => j.status === status
        && jobMatches(j,terms,JOB_FILTER.status)).sort((a,b) => status === 'held'
            ? (a.created_at || 0) - (b.created_at || 0)
            : (b.finished_at || b.created_at || 0) - (a.finished_at || a.created_at || 0))).slice(0, 4);
    return `<section class="job-overview">
        <div class="job-overview-head"><h3>${esc(inContext ? t('jobs.filtered_overview') : t('jobs.overview'))}</h3>
        <div class="job-overview-total">${esc(t('jobs.total_tasks'))} <strong>${jobs.length}</strong></div></div>
        <div class="job-distribution" aria-hidden="true">${stats.map(key =>
            `<i class="part-${key}" style="flex:${counts[key]}"></i>`).join('')}</div>
        <dl>${counters}</dl>
        <p>${esc(t('jobs.overview_note'))}</p>
        ${S.runBatch && typeof stepMetricsOpen === 'function' && (counts.failed || counts.passed) ? '<button class="sm step-metrics-open" type="button" aria-haspopup="dialog" onclick="stepMetricsOpen()"><svg class="ic" aria-hidden="true"><use href="#i-list-checks"/></svg>Успешность шагов</button>' : ''}
        ${attention.length ? `<h4>${esc(t('jobs.attention_title'))}</h4>
        ${jobAttentionRows(attention)}` : `<p>${esc(t('jobs.report_hint'))}</p>`}</section>`;
}

function jobBackToList() {
    const current = S.job;
    const batch = (S.jobs || []).find(j => j.id === current)?.batch;
    if (batch) RUNS_OPEN.add(batch);
    resetJobView();
    renderJobs();
    const duration = [...document.querySelectorAll('#jobList .jdur')].find(el => el.dataset.job === current);
    const target = duration?.closest('.job') || $('jobSearch');
    target?.focus({preventScroll:true});
    target?.scrollIntoView({block:'nearest'});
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
    return '';
}

function jobDetailAction(job) {
    if (isActive(job.status)) return isCancelling(job.status) ? '' : cancelLink(job, 'Остановить запуск');
    const report = reportLinks(job) ? `<a class="btn sm job-summary-report" href="/api/jobs/${encodeURIComponent(job.id)}/report.html" target="_blank" rel="noopener">${esc(t('jobs.otchet'))}</a>` : '';
    return `<span class="job-detail-actions">${report}
        <button type="button" class="sm ghost job-remove" title="Удалить из журнала" aria-label="Удалить из журнала" data-id="${esc(job.id)}"
          onclick="deleteJob(this.dataset.id)"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg></button></span>`;
}

// The API returns one job per phone per repetition, newest first. Number only
// the retained rows, before search/pagination. Never mix table rows or resumes.
const jobRepeatCache = new WeakMap();
function jobRepeatIndex(jobs) {
    if (jobRepeatCache.has(jobs)) return jobRepeatCache.get(jobs);
    const groups = new Map(), index = new Map(), phone = new Map();
    for (const row of jobs) {
        if (!phone.has(row.batch)) phone.set(row.batch,row.serial);
        if (row.serial !== phone.get(row.batch) || row.trial || row.task_package_id || row.resume?.enabled) {
            phone.set(row.batch,null);
        }
    }
    const revision = value => typeof value === 'string' && value.trim().length > 0;
    for (const job of jobs) {
        if (!job.id || !job.scenario_key || !job.serial || !job.batch || job.task_package_id
            || job.resume?.enabled || !Number.isFinite(job.created_at)) continue;
        // Across launches, require a single phone per batch and immutable code
        // and dependency revisions. Equal names or empty revision strings are not evidence.
        const params = job.params && typeof job.params === 'object' && !Array.isArray(job.params)
            ? Object.entries(job.params).sort(([a],[b]) => a < b ? -1 : a > b ? 1 : 0) : null;
        const comparable = phone.get(job.batch) === job.serial && params
            && revision(job.execution_revision) && revision(job.execution_bundle_revision);
        const key = JSON.stringify([comparable ? null : job.batch, job.origin, job.serial, job.scenario_key,
            job.execution_revision, job.execution_bundle_revision, job.start_step, job.stop_step,
            job.speed, params, job.account_bindings]);
        if (!groups.has(key)) groups.set(key,[]);
        groups.get(key).push(job);
    }
    for (const group of groups.values()) {
        if (group.length < 2) continue;
        group.reverse().sort((a,b)=>a.created_at-b.created_at);
        const comparable = group.some(job=>job.batch !== group[0].batch);
        group.forEach((job,i)=>index.set(job.id,{group,n:i+1,comparable}));
    }
    jobRepeatCache.set(jobs,index);
    return index;
}

function jobRepeatLabel(job, plain = false) {
    const repeat = S.jobs && jobRepeatIndex(S.jobs).get(job.id);
    if (!repeat) return '';
    const scope = job.origin === 'recorder_draft' ? t('jobs.repeat_draft_scope')
        : repeat.comparable ? t('jobs.repeat_comparable_scope') : t('jobs.repeat_scope');
    const label = t('jobs.repeat_position',{n:repeat.n,total:repeat.group.length});
    return plain ? label : `<span class="job-repeat" title="${esc(scope)}">${esc(label)}</span>`;
}

function jobRepeatSummary(job) {
    const repeat = S.jobs && jobRepeatIndex(S.jobs).get(job.id);
    if (!repeat) return '';
    const {group} = repeat;
    const latest = [...group].reverse().filter(row=>row.id !== job.id);
    let html = repeat.comparable ? `<span class="job-repeat" title="${esc(t('jobs.repeat_comparable_scope'))}">${esc(t('jobs.repeat_comparable'))} · ${repeat.n}/${group.length}</span>`
        : jobRepeatLabel(job);
    if (job.status === 'failed' && Number.isInteger(job.step_index) && job.step_index >= 0) {
        const same = latest.filter(row=>row.status === 'failed' && row.step_index === job.step_index);
        if (same.length) html += `<span class="job-repeat-issue">${esc(t('jobs.repeat_same_step',
            {step:job.step_index+1,n:same.length+1}))}</span>`;
    }
    // Never open a row hidden by the operator's filter.
    const candidates = filteredJobs(group,JOB_FILTER.direct).filter(row=>row.id !== job.id).reverse();
    const other = (job.status === 'failed' && candidates.find(row=>row.status === 'passed'))
        || candidates.find(row=>row.status === 'failed'
            && (job.status !== 'failed' || row.step_index !== job.step_index))
        || (repeat.comparable && job.status === 'passed' && (
            candidates.find(row=>row.status === 'passed' && row.created_at < job.created_at)
            || candidates.find(row=>row.status === 'passed')));
    if (!other) return html;
    const n = group.indexOf(other)+1;
    const result = other.status === 'failed' && Number.isInteger(other.step_index) && other.step_index >= 0
        ? t('jobs.history_step',{n:other.step_index+1})
        : other.status === 'passed' && job.status === 'passed' && Number.isFinite(other.duration) && other.duration > 0
            ? jobDurationText(other.duration) : jobResultWord(other);
    return html + `<button type="button" class="sm ghost job-repeat-target" data-id="${esc(other.id)}"
        data-status="${esc(other.status)}" title="${esc(t('jobs.repeat_open',{n}))}"
        onclick="jobRepeatOpen(this.dataset.id)">${esc(t('jobs.repeat_target',{n,result}))}
        <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`;
}

function jobRepeatOpen(id) {
    const group = S.jobs && jobRepeatIndex(S.jobs).get(S.job)?.group;
    const target = group && filteredJobs(group,JOB_FILTER.direct).find(row=>row.id === id);
    if (!target || target.id === S.job) return;
    if (S.runBatch && target.batch !== S.runBatch) S.runBatch = target.batch || '';
    pickJob(target.id,true);
}

function jobCard(job, grouped = false) {
    const remove = jobCardAction(job);
    const repeat = jobRepeatLabel(job);
    const device = job.device_name || job.serial || '';
    const scenario = job.scenario_name || job.scenario_key || '';
    return `<div class="job ${S.job === job.id ? 'on' : ''}" data-state="${esc(job.status)}" aria-current="${S.job === job.id}" data-kbd tabindex="0" role="button"
         aria-label="${esc([device,scenario,repeat && jobRepeatLabel(job,true),jobResultWord(job)].filter(Boolean).join(' · '))}"
         onclick="pickJob('${job.id}')">
    <span class="nm" title="${esc(device + ' · ' + scenario)}"><span class="job-name">${esc(grouped ? device : scenario)}${repeat}</span>${grouped ? '' : `<span class="job-device">${esc(job.device_name || job.serial)}</span>`}</span>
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
function jobDurationText(seconds) {
    if (!Number.isFinite(seconds) || seconds <= 0) return '';
    if (seconds < 60) return seconds + ' с';
    const minutes = Math.floor(seconds / 60);
    return minutes < 60 ? minutes + ' мин ' + Math.floor(seconds % 60) + ' с'
        : Math.floor(minutes / 60) + ' ч ' + minutes % 60 + ' мин';
}

function refreshJobDurations(list) {
    const byId = new Map((list || []).map(j => [j.id, j.duration]));
    document.querySelectorAll('#jobList .jdur[data-job]').forEach(node => {
        const sec = byId.get(node.dataset.job);
        setText(node, jobDurationText(sec));
    });
}

/* «Где встал» — прямо в строке упавшего телефона: в запуске на сорок без
   этого приходилось открывать каждую задачу, чтобы понять, одна ли причина. */
function jobWhereStopped(job) {
    if (!job || job.status !== 'failed') return '';
    const info = job.error_info || job.failure_kind || job.error ? jobFailureInfo(job) : null;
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
    const kind = info.kind && info.kind !== 'other' ? info.kind : job.failure_kind;
    if (info.wait_kind === 'wait' || info.wait_kind === 'wait_gone') return info;
    // Older reports stored failed waits as generic exceptions. Only extract
    // direction and duration, never echo arbitrary selector text.
    const wait = (!kind || kind === 'other' || kind === 'timeout')
        && /^(?:StepFailed: )?не дождался: «[\s\S]*» не (появится|исчезнет) за (\d+(?:\.\d+)?) с$/.exec(job.error || '');
    if (wait) return {timeout:true, wait_kind:wait[1] === 'появится' ? 'wait' : 'wait_gone',
        title:wait[1] === 'появится' ? t('jobs.wait_missing',{n:wait[2]}) : t('jobs.wait_still',{n:wait[2]}),
        hint:t('jobs.wait_hint')};
    if (['not_found', 'target_missing'].includes(kind)
        || ((!kind || kind === 'other' || kind === 'timeout')
            && /цель не найдена ни одним слоем|нужный элемент не появился|кнопка «[^»]+» не найдена/i.test(job.error || ''))) {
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
    // The run dialog applies a single parameter set to every phone.
    const signature = j => JSON.stringify([j.scenario_key, Object.entries(j.params || {}).sort(([a],[b]) => a.localeCompare(b))]);
    const first = signature(repeatable[0]);
    if (repeatable.some(job => signature(job) !== first)) return null;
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
            : `/api/jobs?limit=${JOBS_LIMIT}&include_held=true`);
        if (batch) {
            const recent = await api(`/api/jobs?limit=${JOBS_LIMIT}&include_held=true`);
            const ids = new Set(list.map(j => j.id));
            // The newer snapshot may already have resolved a hold from the batch.
            const latest = new Map(recent.map(j => [j.id, j]));
            list = list.map(j => latest.get(j.id) || j).concat(recent.filter(j => !ids.has(j.id)));
        }
    } catch (e) {
        if (request !== jobsRequest || batch !== S.runBatch) return;
        S.jobsRefreshFailed = true;
        if (!S.jobsLoaded) setHTML($('jobList'), emptyBig({
            art: 'job', title: t('common.load_error'), text: t('common.load_error_hint'),
            action: {label: t('common.retry'), icon: 'refresh', onClick: 'pollJobs()'},
        }));
        return;
    }
    if (request !== jobsRequest || batch !== S.runBatch) return;
    S.jobs = list;
    if (list.length) jobArchive = null;
    S.jobsLoaded = true;
    S.jobsRefreshFailed = false;
    if (typeof syncAlertBadge === 'function') syncAlertBadge();
    if (window.syncInteractive) syncInteractive();
    if (window.rdTrialNotice) rdTrialNotice(list);
    renderJobs();
    if (S.view === 'deviations' && S.deviationsLoaded && window.renderDeviations) renderDeviations();
}

function jobWaitingInView(jobs=S.jobs || []) {
    return jobs.filter(job => job.status === 'held' && (!S.runBatch || job.batch === S.runBatch));
}
function jobHelpOpen() {
    const held = jobWaitingInView();
    if (!held.length) return toast('Все остановки уже разобраны.');
    if (held.length === 1) return pickJob(held[0].id, true);
    $('mTitle').textContent = 'Нужна помощь · ' + held.length;
    $('mBody').innerHTML = `${held.length > 6 ? `<input class="job-help-search" type="search" aria-label="${esc(t('held.help_search'))}" placeholder="${esc(t('held.help_search'))}" oninput="jobHelpSearch(this.value)">
        <p id="jobHelpEmpty" role="status" hidden>${esc(t('held.nothing'))}</p>` : ''}<div class="job-help-list">${held.map(job =>
        `<button type="button" data-id="${esc(job.id)}" onclick="closeModal();pickJob(this.dataset.id, true)">
          <strong>${esc(job.device_name || job.serial)} · ${esc(job.scenario_name || job.scenario_key)}</strong>
          <span>${Number.isInteger(job.step_index) && job.step_index >= 0 ? 'Шаг ' + (job.step_index + 1) + ' · ' : ''}${esc(jobCaption(job.step_label) || 'Открыть отчёт')}</span>
        </button>`).join('')}</div>`;
    $('mActs').innerHTML = '<button onclick="closeModal()">Закрыть</button>';
    openModal();
}

function jobHelpSearch(query) {
    const terms = jobSearchTerms(query);
    const held = new Map(jobWaitingInView().map(j=>[j.id,j]));
    let found = 0;
    for (const b of $('mBody').querySelectorAll('.job-help-list button')) {
        const job = held.get(b.dataset.id);
        b.hidden = !job || !jobMatches(job,terms);
        if (!b.hidden) found++;
    }
    $('jobHelpEmpty').hidden = found > 0;
}

function renderJobs() {
    const list = [...(S.jobs || [])].sort((a,b) => (b.created_at || 0) - (a.created_at || 0));
    jobFiltersEnsure();
    const help = $('jobHelp');
    const batchJobs = S.runBatch ? list.filter(j => j.batch === S.runBatch) : list;
    const statusSelect = $('jobStatusFilter');
    if (statusSelect?.options) {
        const totals = new Map(), terms = jobSearchTerms(JOB_FILTER.query);
        for (const job of batchJobs) {
            if (!jobMatches(job, terms, '')) continue;
            totals.set('', (totals.get('') || 0) + 1);
            totals.set(job.status, (totals.get(job.status) || 0) + 1);
        }
        for (const option of statusSelect.options) {
            const label = option.value ? jobStatusWord(option.value) : t('jobs.all_statuses');
            const total = totals.get(option.value) || 0;
            setText(option, `${label} · ${total}`);
            option.hidden = !!option.value && !total && option.value !== JOB_FILTER.status;
        }
    }
    const pending = jobWaitingInView(batchJobs);
    const waiting = pending.length;
    if (help) {
        // A single stop already heads the unfiltered overview. Keep the shortcut
        // in filtered or detail views only when the waiting run is elsewhere.
        const inOverview = !S.job && !JOB_FILTER.query.trim() && !JOB_FILTER.status
            && window.matchMedia?.('(min-width: 901px)').matches;
        help.hidden = !waiting || (waiting === 1 && (inOverview || pending[0].id === S.job));
        help.textContent = 'Нужна помощь · ' + waiting;
    }
    if (window.queueForecastEnsure) queueForecastEnsure();
    const smallBatch = S.runBatch && batchJobs.length <= 5 && !waiting && !batchJobs.some(j=>isActive(j.status));
    if ($('jobFilters')) $('jobFilters').hidden = (!list.length || smallBatch) && !JOB_FILTER.query && !JOB_FILTER.status;
    if ($('jobFilterReset')) $('jobFilterReset').hidden = !(JOB_FILTER.query || JOB_FILTER.status);
    const groups = filteredJobs(batchJobs);
    const filtered = JOB_FILTER.query.trim() || JOB_FILTER.status;
    const hits = filtered ? filteredJobs(groups,true) : groups;
    const direct = filtered && JOB_FILTER.direct;
    const shown = direct ? hits : groups;
    /* Пустой журнал: справа нечего «выбирать слева», а кнопки чистки и
       отмены работать не с чем — объясняем, а не молчим. */
    $('view-jobs').classList.toggle('no-jobs', !list.length);
    $('view-jobs').classList.toggle('no-job-matches', !!filtered && !shown.length && !S.job);
    /* Не серые, а скрытые: «Остановить всё» красное и всегда на виду рядом с
       безобидными кнопками, а чистить и останавливать, когда нечего, незачем. */
    $('btnClearJobs').hidden = !list.some(j => !isActive(j.status));
    $('btnCancelAll').hidden = !!S.runBatch || !list.some(j => isActive(j.status));
    const dl = document.querySelector('#view-jobs .dl-menu');
    if (dl) dl.hidden = !list.length || !!S.runBatch; // Экспорт и очистка относятся ко всей ферме.
    renderBatchBar(batchJobs);
    const box = $('jobList');
    if (shown.length) {
        const rows = S.runBatch || direct ? shown.map(job=>['job:'+job.id,jobCard(job, !!S.runBatch)]) : runGroupRows(shown);
        if (hits.length !== groups.length) {
            rows.unshift(['mode',`<div class="job-match-mode">
                <button class="sm" aria-pressed="${!!direct}" onclick="jobMatchMode(true)">${esc(t('runs.found',{n:hits.length}))}</button>
                <button class="sm" aria-pressed="${!direct}" onclick="jobMatchMode(false)">${esc(t('runs.batch_context',{n:groups.length}))}</button>
            </div>`]);
        }
        runRowsPaint(box,rows);
    } else {
        box._runRows = null;
        const archive = !filtered && !list.length && !S.job && !S.runBatch && S.view === 'jobs' && S.jobsLoaded
            ? savedJobReportsPanel() : '';
        setHTML(box, archive || (filtered ? emptyBig({
            image: 'assets/illustrations/farm-phone-search-empty.png', title: t('jobs.no_matches'), text: t('jobs.no_matches_hint'),
            action: {label:t('jobs.reset_filters'), icon:'refresh', onClick:'resetJobFilters()'},
        }) : emptyBig({
            intro: true, image: 'assets/illustrations/farm-ready.png',
            title: t('jobs.first_title'), text: t('jobs.first_text'),
            action: {label: S.scenarios?.length ? t('start.existing_task') : t('welcome.prepare'),
                icon: 'scroll', onClick: "showView('scen')"},
        })));
    }
    refreshJobDurations(shown);
    refreshWaitAges(document);
    /* Правая колонка на первом открытии раздела: resetJobView() зовут
       только при удалении и отмене, а объяснить, что здесь будет, надо и
       до первого клика по задаче. */
    if ($('jobToList')) $('jobToList').hidden = !S.job;
    if (S.job) refreshJobLog();
    else setHTML($('jobLogEmpty'), jobOverviewHtml(shown));
}

/* Список запусков сгруппирован по нажатию «Запустить», как прогоны в CI:
   «vk_auth на 40 · 30 готово · 2 сбоя» одной строкой с прогрессом, а сорок
   задач внутри — по клику. Сплошной список из сорока одинаковых строк не
   отвечал на вопрос «как прошёл запуск». Одиночные задачи — как есть. */
const RUNS_OPEN = new Set();

function runGroupsHtml(jobs) {
    return runGroupRows(jobs).map(row=>row[1]).join('');
}

function runGroupRows(jobs) {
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
    return groups.map(g => g.jobs.length < 2 && !g.jobs[0].trial
        ? ['job:'+g.jobs[0].id, jobCard(g.jobs[0])] : ['batch:'+g.batch,runGroupHtml(g)]);
}

function runGroupHtml(g) {
    const mixed = new Set(g.jobs.map(j => j.scenario_key || j.scenario_name)).size > 1;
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
    <div class="rg-heading"><button class="rg-head" aria-expanded="${open}" aria-controls="rg-${esc(g.batch)}" onclick="toggleRunGroup('${esc(g.batch)}')">
      <span class="rg-title"><b>${esc(mixed ? 'Разные сценарии' : g.jobs[0].scenario_name)}</b><span class="rg-scope">${phones} ${declOfNum(phones, ['телефон', 'телефона', 'телефонов'])}</span></span>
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
      <span class="rg-toggle">${esc(open ? t('jobs.collapse_batch') : t('jobs.expand_batch', {n}))}<svg class="ic" aria-hidden="true"><use href="#i-down"/></svg></span>
    </button><a class="rg-report"${open ? '' : ' hidden'} aria-label="${esc(t('jobs.group_report'))}" title="${esc(t('jobs.group_report'))}" href="/api/batches/${encodeURIComponent(g.batch)}/report.html" target="_blank" rel="noopener"><svg class="ic" aria-hidden="true"><use href="#i-clipboard"/></svg><span>${esc(t('jobs.group_report'))}</span></a></div>
    ${window.rdTrialBarHtml ? rdTrialBarHtml(g.jobs) : ''}
    <div class="rg-body" id="rg-${esc(g.batch)}"${open ? '' : ' hidden'}>${open ? `${S.runBatch !== g.batch && rerunFailedButton(g.batch, g.jobs) ? `<div class="rg-acts" role="group" aria-label="Действия со всей группой">${rerunFailedButton(g.batch, g.jobs)}</div>` : ''}<div class="rg-rows" role="group" aria-label="Телефоны запуска">${g.jobs.map(job => jobCard(job, !mixed)).join('')}</div>` : ''}</div>
  </section>`;
}

// Keep the heading visible and reveal the first newly opened row. Avoid
// scrollIntoView here, as it can also move the surrounding workspace.
function revealRunRow(list, heading, row) {
    if (!list || !heading || !row) return;
    const frame = list.getBoundingClientRect();
    const available = Math.max(0, heading.getBoundingClientRect().top - frame.top);
    const clipped = Math.max(0, row.getBoundingClientRect().bottom - frame.bottom);
    if (available && clipped) list.scrollTop += Math.min(available, clipped);
}

function toggleRunGroup(batch) {
    const selected = (S.jobs || []).some(j => j.batch === batch && j.id === S.job);
    if (selected || RUNS_OPEN.has(batch)) RUNS_OPEN.delete(batch);
    else RUNS_OPEN.add(batch);
    if (selected) resetJobView();
    renderJobs();
    document.querySelectorAll('#jobList .rg-head').forEach(btn => {
        if (btn.getAttribute('onclick') !== `toggleRunGroup('${batch}')`) return;
        btn.focus({preventScroll:true});
        if (btn.getAttribute('aria-expanded') === 'true')
            revealRunRow($('jobList'), btn, btn.closest('.rgroup')?.querySelector('.rg-body .job'));
    });
}

/* «Запуски» после нажатия «Запустить» — про этот запуск, а не про всю
   историю: «auth на 40: 12 готово · 1 сбой · 27 в работе». */
function showRuns(batch, focusJob) {
    S.runBatch = batch || '';
    JOB_FILTER.direct = false;
    JOB_FILTER.query = JOB_FILTER.status = '';
    if ($('jobList')) $('jobList').scrollTop = 0;
    if ($('jobSearch')) $('jobSearch').value = '';
    if ($('jobStatusFilter')) $('jobStatusFilter').value = '';
    // Accepted receipts own this selection. Explicit null means the batch
    // overview; omitted keeps existing navigation callers unchanged.
    if (focusJob !== undefined) {
        resetJobView();
        if (focusJob) {
            S.job = focusJob;
            setHTML($('jobLogEmpty'), `<p role="status">${esc(t('jobs.loading_report'))}</p>`);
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
            setHTML(bar, `<span>${esc(t('jobs.batch_missing'))}</span><button class="sm" onclick="showRuns(null,null)">${esc(t('jobs.all_runs'))}</button>`);
            return;
        }
        bar.hidden = true;
        return;
    }
    const mixed = new Set(jobs.map(j => j.scenario_key || j.scenario_name)).size > 1;
    const counts = jobStatusCounts(jobs);
    const {passed:done,failed:fail,parked,held,cancelling,cancelled} = counts;
    const live = (counts.running || 0) + (counts.queued || 0);
    const trial = jobs[0].trial;
    const phones = Math.max(new Set(jobs.map(j => j.serial)).size, trial ? trial.rest + 1 : 0);
    bar.hidden = false;
    setHTML(bar, `<span class="bb-title"><b>${esc(mixed ? 'Разные сценарии' : jobs[0].scenario_name)}</b> на ${phones} тел.</span>
      ${done ? `<span class="bb-n ok"><b>${done}</b> готово</span>` : ''}
      ${fail ? `<span class="bb-n bad"><b>${fail}</b> сбой</span>` : ''}
      ${live ? `<span class="bb-n busy"><b>${live}</b> в работе</span>` : ''}
      ${held ? `<span class="bb-n warn">${esc(t('jobs.batch_waiting'))} · <b>${held}</b></span>` : ''}
      ${parked ? `<span class="bb-n"><b>${parked}</b> на паузе</span>` : ''}
      ${cancelling ? `<span class="bb-n">${esc(t('jobs.batch_stopping'))} · <b>${cancelling}</b></span>` : ''}
      ${cancelled ? `<span class="bb-n">${esc(t('jobs.batch_cancelled'))} · <b>${cancelled}</b></span>` : ''}
      <span class="sp"></span>
      ${rerunFailedButton(S.runBatch, jobs)}
      <button class="sm" onclick="showRuns(null,null)">Показать все запуски</button>
      ${window.rdTrialBarHtml ? rdTrialBarHtml(jobs) : ''}`);
}

/* «Починить шаг» у упавшей задачи — та же кнопка, что на карточке
   «Проблем»: падение уже лежит там отклонением со скрином и шагом. */
function jobRepairContext(job) {
    const failure = job.timeline?.find(step => step.status === 'failed')
        || job.timeline?.find(step => step.i === job.step_index);
    return {id: job.id, key: job.scenario_key, serial: job.serial, name: job.device_name || job.serial,
        index: failure?.i ?? job.step_index, uid: failure?.uid || '', label: failure?.label || job.step_label || ''};
}

function jobRepairPhone(serial) {
    return (S.devices || []).find(d => d.serial === serial && d.online && !d.busy_job
        && d.enabled !== false && !S.hidden?.has(serial));
}

function editScenarioFromJob(id) {
    const job = jobStepView.data;
    if (S.job !== id || job?.id !== id || job.status !== 'failed' || !job.scenario_key
        || job.origin === 'recorder_draft' || job.scenario_available === false) return;
    const context = jobRepairContext(job);
    const open = serial => {
        if (S.job !== id || jobStepView.data?.id !== id || !jobRepairPhone(serial)) return;
        if (REC.on || REC.teach || REC.situationSession || REC.situationRuleEdit || REC.runOpen)
            return toast('Сначала завершите текущую работу в конструкторе.', 'bad');
        if (REC.edit || REC.steps.length) {
            if (REC.edit?.key !== context.key || S.active !== serial)
                return toast('В конструкторе есть черновик. Сохраните или закройте его перед исправлением.', 'bad');
            recOpen(true);
            return jobFocusEditor(context);
        }
        openDevice(serial);
        editScenario(context.key, context);
    };
    if (jobRepairPhone(context.serial)) return open(context.serial);
    pickPhone('Исходный телефон недоступен. Выберите замену', open, true);
}

function jobFocusEditor(context) {
    if (REC.edit?.key !== context.key) return;
    const matches = context.uid ? REC.steps.filter(step => step.uid === context.uid) : [];
    const index = context.uid ? (matches.length === 1 ? REC.steps.indexOf(matches[0]) : -1) : context.index;
    const found = Number.isInteger(index) && index >= 0 && !!REC.steps[index];
    if (found) recRunShow(index);
    const differentLabel = found && !context.uid && context.label && typeof recLabel === 'function'
        && String(recLabel(REC.steps[index])).trim() !== context.label.trim();
    const status = !found ? 'Не удалось однозначно определить шаг. Сверьте сценарий с отчётом.'
        : differentLabel ? 'Подпись шага сейчас другая. Сверьте сценарий с отчётом перед правкой.'
        : !context.uid ? 'Открыт шаг по номеру. Проверьте, не изменился ли порядок.'
        : index !== context.index ? 'Этот шаг теперь под номером ' + (index + 1) + '.' : 'Открыт шаг со сбоем.';
    const step = Number.isInteger(context.index) && context.index >= 0 ? ' · шаг ' + (context.index + 1) : '';
    recBanner('В отчёте ' + context.name + step + (context.label ? ' · ' + context.label : '') + '. ' + status, found && context.uid ? 'info' : '');
    const banner = $('recBanner');
    if (!banner) return;
    const back = document.createElement('button');
    back.type = 'button';
    back.className = 'sm';
    back.textContent = 'К отчёту';
    back.onclick = () => { showView('jobs'); pickJob(context.id); };
    banner.appendChild(back);
}

function jobRepairHtml(job) {
    if (jobTelegramFailure(job)) return jobTelegramRecoveryHtml(job);
    if (job.origin === 'recorder_draft' || job.scenario_available === false
        || job.status !== 'failed' || !window.deviationRepairButton
        || ['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return '';
    /* A JPEG alone cannot repair a target: the picker also needs the tree
       and original screen size. Old/cleaned runs used to offer a dead end. */
    const waiting = !!jobFailureInfo(job).wait_kind;
    if (waiting || (Array.isArray(job.artifacts) && !['99_failure.jpg', 'failure_hierarchy.xml', 'failure_size.json']
        .every(name => job.artifacts.includes(name)))) {
        const ctx = jobRepairContext(job);
        const label = Number.isInteger(ctx.index) && ctx.index >= 0
            ? (waiting ? 'Открыть шаг ' : 'Исправить шаг ') + (ctx.index + 1) : t('repair.open_editor');
        const phone = jobRepairPhone(ctx.serial);
        return job.scenario_key ? `<div class="job-repair-unavailable">
          <button type="button" class="sm" data-job="${esc(job.id)}" onclick="editScenarioFromJob(this.dataset.job)">
            ${esc(label)} · ${phone ? esc(phone.name || ctx.name) : 'выбрать телефон'}</button></div>` : '';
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

function pickJob(id, focusHelp = false) {
    if (S.job !== id) {
        resetJobView();
        setHTML($('jobLogEmpty'), `<p role="status">${esc(t('jobs.loading_report'))}</p>`);
    }
    S.job = id;
    const back = $('jobToList');
    if (back) {
        back.hidden = false;
        back.parentElement.scrollTop = 0;
        back.focus({preventScroll:true});
    }
    jobHelpTarget = focusHelp ? id : null;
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
function refreshWaitAges(scope) {
    for (const node of scope?.querySelectorAll?.('.held-age[data-wait]') || []) {
        const minutes = Math.floor((Date.now() / 1000 - Number(node.dataset.wait)) / 60);
        setText(node, minutes > 0 ? t('held.zhdet_min', {n: minutes}) : t('held.just_now'));
    }
}

function heldChoiceHtml(job, opts) {
    const o = opts || {};
    const blind = job.held_kind === 'blind';
    const lost = job.held_kind === 'lost';
    const stamp = Number.isFinite(job.held_at) ? `,${job.held_at}` : '';
    const decide = код => `decideJob('${esc(job.id)}','${код}'${stamp})`;
    const решения = jobDecisions(job.held_kind);
    /* Одна главная кнопка — по тому, что вообще возможно (см. выше). */
    const teach = window.situationTeach && Number.isFinite(job.held_at)
        ? `situationTeach('${esc(job.id)}',${job.held_at})` : '';
    const главное = blind ? {onclick: decide('go'), icon: 'check', label: t('held.ekran_nuzhnyy'), code: 'go'}
        : !lost && o.repair ? {onclick: o.repair, icon: 'crosshair', label: t('held.ukazat'), code: 'repair'}
        : teach ? {onclick: teach, icon: 'crosshair', label: t('situations.show_actions'), code: 'teach'}
        : lost && job.held_obstacle ? {onclick: `teachDetour('${esc(job.id)}','${esc(job.held_obstacle)}'${stamp})`,
            icon: 'crosshair', label: t('held.pokazat_kak'), code: 'teach'}
        : o.open ? {onclick: o.open, icon: 'phone', label: t('held.otkryt_telefon'), code: 'open'}
        : {onclick: decide('retry'), icon: 'refresh', label: lost ? t('held.popravil') : t('held.povtorit'), code: 'retry'};
    /* Остальные действия доступны один раз, с привязкой к текущей остановке. */
    const меню = решения.filter(([код]) => код !== 'drop' && код !== главное.code)
        .map(([код, подпись, зачем]) => `<button type="button" title="${esc(зачем)}" onclick="${decide(код)}">${recIcon(({retry: 'refresh', skip: 'right', go: 'play'})[код])}${esc(подпись)}</button>`);
    if (teach && главное.code !== 'teach' && (!blind || (window.popNew && job.serial)))
        меню.unshift(`<button type="button" onclick="${teach}">${recIcon('layers')}${esc(t('situations.show_actions'))}</button>`);
    else if (!teach && job.serial && window.popNew)
        меню.push(`<button type="button" onclick="popNew('', '${esc(job.serial)}')">${recIcon('layers')}${esc(t('held.meshaet_okno'))}</button>`);
    if (o.open && !o.livePhone && главное.code !== 'open')
        меню.unshift(`<button type="button" onclick="${o.open}">${recIcon('phone')}${esc(t('held.otkryt_telefon'))}</button>`);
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
    const reason = String(job.held_reason || '').trim();
    const readable = /^[А-Яа-яЁё]/.test(reason) && reason.length <= 200 && !/[<>{}\n]|Traceback|Exception|:id\//.test(reason);
    const cause = readable ? reason : ['branch_unknown','situation'].includes(job.held_kind)
        ? t('held.unexpected') : t('held.missing');
    const next = главное.code === 'repair' ? t('held.find_target')
        : главное.code === 'teach' ? t('held.show_next') : 'Верните нужный экран на телефоне и повторите шаг.';
    const what = lost ? t('held.chto_lost') : blind ? t('held.chto_blind')
        : cause + (/[.!?…]$/.test(cause) ? ' ' : '. ') + next;
    const ждёт = Number.isFinite(job.held_at) && job.held_at > 0;
    return `<div class="held-choice">
      ${step || ждёт ? `<div class="held-step">${step}${ждёт ? `<span class="held-age" data-wait="${job.held_at}"></span>` : ''}</div>` : ''}
      <p class="held-what">${esc(what)}</p>
      ${job.held_hint ? `<p class="held-hint"><b>${esc(t('vlm.podskazka'))}</b> ${esc(job.held_hint)}</p>` : ''}
      <div class="held-acts">
        <button class="sm primary held-main" onclick="${главное.onclick}">${recIcon(главное.icon)}${esc(главное.label)}</button>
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

function jobRepairHold(id, heldAt) {
    const job = (S.jobs || []).find(j => j.id === id);
    if (heldAt !== undefined && (job?.status !== 'held' || job.held_at !== heldAt))
        return toast('Эта остановка уже завершена. Откройте актуальный шаг.', 'bad');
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
    const stamp = Number.isFinite(job.held_at) ? `,${job.held_at}` : '';
    const repair = jobCanRepair(job) ? `jobRepairHold('${esc(job.id)}'${stamp})` : '';
    return `<div class="held-bar">
    <div class="held-body">
      ${jobHeldShotHtml(job, repair)}
      <div class="held-text">
        ${heldChoiceHtml(job, {repair, livePhone: opts?.livePhone, open: onDevice ? '' : (opts && opts.open) || `openDevice('${esc(job.serial)}')`})}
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
    const count = (job.artifacts || []).length;
    const content = count > 1 ? runMoreHtml(files, t('jobs.artifacts_count', {n:count})) : files;
    setHTML(box, content + teach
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

// A later declared selector is still a normal selector. Only degraded
// evidence needs manual review. Do not copy raw selectors or OCR into the UI.
function jobSearchMethod(step) {
    if (step.private_screen) return '';
    if (step.degraded === true) {
        const label = step.layer === 'tree-text' ? t('jobs.search_tree')
            : step.layer === 'ocr' ? t('jobs.search_ocr')
            : step.layer === 'template' ? t('jobs.search_template')
            : step.layer === 'point' ? t('jobs.search_point')
            : step.layer === 'vlm' ? t('jobs.search_vlm') : t('jobs.search_fallback');
        return `<span class="job-step-fallback">${esc(label)}</span>`;
    }
    if (step.layer === 'selector' && Number.isSafeInteger(step.selector_rank) && step.selector_rank > 1)
        return `<span>${esc(t('jobs.search_selector_alt',{n:step.selector_rank}))}</span>`;
    return '';
}

function jobFallbackHint(job) {
    const step = Array.isArray(job.timeline) && job.timeline.find(s=>s?.degraded === true);
    if (!step && !job.degraded && !job.review_flags?.includes('fallback')) return '';
    const hint = step && !step.private_screen && Number.isSafeInteger(step.i) && step.i >= 0
        ? t('jobs.check_fallback_step',{n:step.i+1}) : t('jobs.check_fallback');
    return `<small class="job-step-fallback">${esc(hint)}</small>`;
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

// A saved "before" is the previous step's post-action frame, never a live
// screen. The runner collapses repeated indices and sorts its final timeline,
// so adjacent display rows alone are not evidence of adjacent execution.
function jobPreviousFrame(job, step) {
    if (job.status !== 'passed' || !job.step_shots || job.resume?.enabled || job.operator_actions?.length
        || !Array.isArray(job.artifacts) || !Array.isArray(job.timeline) || step.i < 1) return null;
    const rows = job.timeline;
    const at = rows.indexOf(step);
    if (at < 1) return null;
    const prev = rows[at-1];
    const start = job.start_step || 0;
    for (let i=0; i<=at; i++) {
        const row = rows[i];
        if (!row || row.i !== start+i || row.status !== 'ok' || 'open' in row || (row.n ?? 1) !== 1
            || row.degraded || row.private_screen || row.account_checks?.length || row.expected
            || !Number.isFinite(row.t0) || !Number.isFinite(row.secs) || row.secs < 0
            || (i && rows[i-1].t0 >= row.t0)
            || !/^(?:Нажать «[^»]+»|Клавиша: [a-z_]+|Свайп|Ввод текста(?:: .*)?|Скриншот|Запуск приложения: .+)$/i.test(row.label)) return null;
    }
    const gap = step.t0 - prev.t0 - prev.secs;
    // Allow hundredth-second rounding and normal capture latency only.
    if (gap < -0.01 || gap > 3) return null;
    for (const row of [prev,step]) {
        if (row.shot !== `step_${String(row.i+1).padStart(2,'0')}.jpg` || !job.artifacts.includes(row.shot)
            || rows.some(other=>other !== row && (other.i === row.i || other.shot === row.shot
                || (row.uid && row.uid === other.uid)))) return null;
    }
    return prev;
}

function jobStepEvidenceHtml(job, step, label) {
    if (!jobStepHasEvidence(step, job)) return '';
    const url = name => `/api/jobs/${encodeURIComponent(job.id)}/artifacts/${encodeURIComponent(name)}`;
    const image = (name, caption, failure = false, hint = '') => {
        if (Array.isArray(job.artifacts) && !job.artifacts.includes(name)) return '';
        const tap = failure && !jobFailureInfo(job).wait_kind && Array.isArray(step.tap) && step.tap.length === 2 && step.tap.every(Number.isFinite)
            ? `<i class="jtap" style="left:${Math.min(1, Math.max(0, step.tap[0])) * 100}%;top:${Math.min(1, Math.max(0, step.tap[1])) * 100}%" aria-hidden="true"></i>` : '';
        return `<figure><figcaption>${esc(caption)}${hint ? `<small>${esc(hint)}</small>` : ''}</figcaption><a class="job-step-image jimg" href="${esc(url(name))}" target="_blank" rel="noopener" aria-label="${esc(t('jobs.open_frame',{label:hint || caption}))}"><img src="${esc(url(name))}" alt="${esc(hint || caption + ': ' + label)}" loading="lazy">${tap}</a>${tap ? '<span class="jlegend"><i></i>Место нажатия</span>' : ''}</figure>`;
    };
    const previous = jobPreviousFrame(job,step);
    if (previous) {
        const before = image(previous.shot,t('jobs.before_step',{n:step.i+1}),false,t('jobs.after_step',{n:previous.i+1}));
        const after = image(step.shot,t('jobs.after_step',{n:step.i+1}));
        return `<div class="job-step-evidence job-step-pair" id="job-step-evidence-${step.i}">${before}${after}</div>`;
    }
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

// A loop header is visited again to check for exit. Its visit count
// cannot tell us how often the body ran (early exit and nested loops).
function jobLoopHeader(step) {
    if (step.kind) return ['loop','until','while'].includes(step.kind);
    return /^(?:Повтор(?:: \d+(?:[.,]\d+)? (?:раз[а]?|мин))?|Пока не найд[ёе]шь(?:: [^\n]*)?)(?: — .*)?$/i.test(step.label || '');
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
    const err = info ? `<div class="jerr job-failure-summary ${info.timeout ? 'timeout' : ''}"><b>${info.wait_kind ? '' : info.timeout ? 'Не дождались: ' : 'Сбой: '}${esc(info.title)}</b>${info.hint ? `<p>${esc(info.hint)}</p>` : ''}${resume ? '' : repair}</div>` : '';
    const failureStep = job.status === 'failed' ? timeline.find(step => step.status === 'failed')
        || timeline.find(step => step.i === job.step_index) : null;
    const selectedStep = job.status === 'failed' ? timeline.find(step => step.i === jobStepView.index) : null;
    const selectedLabel = selectedStep && ((window.jobLabelWords ? jobLabelWords(selectedStep.label) : selectedStep.label) || 'Название шага не сохранено');
    const failureLabel = failureStep && ((window.jobLabelWords ? jobLabelWords(failureStep.label) : failureStep.label) || 'Название шага не сохранено');
    const failureEvidence = failureStep ? jobStepEvidenceHtml(job, failureStep, failureLabel) : '';
    const failureCard = job.status === 'failed' ? `<section class="job-failure-card${failureEvidence ? '' : ' without-evidence'}" aria-label="Сбой запуска">
      <div class="job-failure-main">${failureStep ? `<p class="job-failure-step">${esc(t('jobs.replay_step', {n:failureStep.i + 1, label:failureLabel}))}</p>` : ''}${err}${resume ? `<div class="job-next-action">${resume}</div>` : ''}</div>
      ${failureEvidence ? `<div class="job-failure-frame">${failureEvidence}</div>` : ''}</section>` : '';
    const selectedEvidence = selectedStep && selectedStep.i !== failureStep?.i && jobStepHasEvidence(selectedStep, job)
        ? `<section class="job-selected-evidence"><h4>${esc(t('jobs.replay_step', {n:selectedStep.i + 1, label:selectedLabel}))}</h4>${jobStepEvidenceHtml(job, selectedStep, selectedLabel)}</section>` : '';
    const technical = job.status === 'failed' ? jobErrorDetails(job) : '';
    const localAi = jobLocalAiHtml(job);
    const rehearsal = window.runRehearsal?.button(job) || '';
    const diagnosticContent = secondaryRepair + comparison + replay + rehearsal + localAi + technical;
    const hasLog = job.status === 'failed' && (job.log || []).some(line => String(line).trim());
    const hasDiagnostics = hasLog || secondaryRepair || rehearsal || technical || localAi || (comparison && jobComparisonHtml(job.id)) || (replay && jobReplayHtml(job.id));
    const diagnosticError = (jobComparisonState.job === job.id && jobComparisonState.error)
        || (jobReplayState.job === job.id && jobReplayState.error);
    const diagnostics = diagnosticContent || hasLog
        ? `<details class="job-diagnostic-empty job-failure-diagnostics" data-job-detail="diagnostics" data-job-id="${esc(job.id)}"${diagnosticError ? ' open' : ''}${hasDiagnostics ? '' : ' hidden'}><summary><svg class="ic" aria-hidden="true"><use href="#i-info"/></svg>${esc(t('jobs.failure_details'))}<svg class="ic job-details-chevron" aria-hidden="true"><use href="#i-right"/></svg></summary><div class="job-failure-diagnostics-body">${diagnosticContent}</div></details>` : '';
    const completed = new Set();
    const rows = timeline.map(step => {
        const label = (window.jobLabelWords ? jobLabelWords(step.label) : step.label) || 'Название шага не сохранено';
        const [status, word] = jobStepStatus(job, step);
        if (status === 'ok' || status === 'retried') completed.add(step.i);
        const selectable = jobStepHasEvidence(step, job);
        const selected = selectable && step.i === jobStepView.index;
        const shotAvailable = !!step.shot && (!Array.isArray(job.artifacts) || job.artifacts.includes(step.shot));
        const preview = shotAvailable ? `<img src="/api/jobs/${encodeURIComponent(job.id)}/artifacts/${encodeURIComponent(step.shot)}" alt="" loading="lazy" onerror="this.remove()">` : '';
        const rule = step.situation_verified === true
            ? `<span class="job-step-rule" title="${esc(t('jobs.rule_helped_hint'))}"><svg class="ic" aria-hidden="true"><use href="#i-wrench"/></svg>${esc(t('jobs.rule_helped'))}</span>` : '';
        const header = jobLoopHeader(step);
        const passes = !header && Number.isSafeInteger(step.n) && step.n > 1;
        const time = step.secs != null && (!header || step.secs > 0) ? `${step.secs} с` : '';
        return `<li class="job-visual-step ${status}${selected ? ' selected' : ''}${shotAvailable ? '' : ' without-shot'}">
          ${selectable ? `<button type="button" class="job-step-select" data-job-step="${step.i}" aria-pressed="${selected}"${selected ? ` aria-controls="job-step-evidence-${step.i}"` : ''} onclick="jobStepSelect('${esc(job.id)}',${step.i},event.detail)">` : '<div class="job-step-static">'}
            <span class="job-step-preview" aria-hidden="true"><svg class="ic"><use href="#i-${jobStepIcon(label)}"/></svg>${preview}</span>
            <span class="job-step-copy"><span class="job-step-label"><span class="job-step-number">${step.i + 1}.</span> ${esc(label)}</span>
              <span class="job-step-meta"><span class="job-step-status">${word}</span>${rule}${jobSearchMethod(step)}${time ? `<span>${esc(time)}</span>` : ''}${passes ? `<span>Проходов: ${step.n}</span>` : ''}${step.i === job.step_index ? jobRetryHtml(job) : ''}</span></span>
            ${selectable ? `<svg class="ic job-step-chevron" aria-hidden="true"><use href="#i-${selected ? 'check' : 'right'}"/></svg></button>` : '</div>'}${selected && !selectedStep ? jobStepEvidenceHtml(job, step, label) : ''}</li>`;
    }).join('');
    const retry = jobRetryProgress(job) && !timeline.some(step => step.i === job.step_index)
        ? `<p class="jnote">${jobRetryHtml(job)}</p>` : '';
    const context = jobOperationsHtml(job) + (failureCard || err)
        + (job.status !== 'failed' && resume ? `<div class="job-next-action">${resume}</div>` : '')
        + selectedEvidence;
    // Queue/held context already lives above the report. Do not invent a
    // timeline from step_total before an actual step or retry was recorded.
    if (!rows && !retry && !context) return '';
    return `<div class="jsteps job-visual-steps">${notes.length ? `<p class="jnote">${notes.map(esc).join(' · ')}</p>` : ''}${context}
      ${rows ? `<div class="job-steps-heading"><h4>Ход выполнения</h4>${job.resume?.attempt_id || job.resume?.outcome?.coverage === 'suffix' ? `<span>Шагов в продолжении · ${timeline.length}</span>` : job.step_total ? `<span>Выполнено ${completed.size} из ${job.step_total}</span>` : ''}</div>` : ''}
      ${retry}${rows ? `<ol class="job-step-flow">${rows}</ol>` : ''}${diagnostics}</div>`;
}

function jobStepSelect(id, index, clicks = 0) {
    if (S.job !== id || jobStepView.job !== id || !jobStepView.data
        || !jobStepHasEvidence((jobStepView.data.timeline || []).find(step => step.i === index), jobStepView.data)) return;
    const changed = jobStepView.index !== index;
    jobStepView.index = index;
    jobStepView.manual = true;
    paintJobSteps(jobStepView.data);
    const evidence = $('jobSteps')?.querySelector?.(`#job-step-evidence-${index}`);
    const group = evidence?.closest?.('.job-failure-diagnostics');
    if (group) group.open = true;
    // Only the explicit step choice owns the transition, never a polling repaint.
    if (changed && clicks > 0 && evidence?.querySelector?.('.job-step-image img')
        && !evidence.closest?.('.job-failure-frame')
        && window.matchMedia?.('(prefers-reduced-motion: no-preference)')?.matches) {
        evidence.animate?.([{opacity:0.55, transform:'translateY(-3px)'}, {opacity:1,transform:'none'}],
            {duration:140,easing:'cubic-bezier(.16,1,.3,1)'});
    }
}

// Park the original log outside the changing step HTML: selection and scroll survive.
function jobLogPark() {
    const log = $('jobLogDetails'), box = $('jobSteps');
    if (log && box?.contains?.(log)) box.after(log);
    return log;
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
    const oldLog = $('jobLogDetails');
    const logFocused = focused && oldLog?.contains?.(focused);
    const selection = window.getSelection?.();
    const logSelection = selection && oldLog?.contains?.(selection.anchorNode) && oldLog.contains(selection.focusNode)
        ? [selection.anchorNode, selection.anchorOffset, selection.focusNode, selection.focusOffset] : null;
    const html = jobVisualStepsHtml(job);
    // Keep an unchanged log mounted across polls, including focused summaries.
    const logDetails = box._html === html && !oldLog?.hidden ? oldLog : jobLogPark();
    setHTML(box, html);
    const diagnosticBody = box.querySelector?.('.job-failure-diagnostics-body');
    if (job.status === 'failed' && diagnosticBody && logDetails && !logDetails.hidden
        && logDetails.parentNode !== diagnosticBody) {
        diagnosticBody.appendChild(logDetails);
    }
    for (const node of box.querySelectorAll?.('details[data-job-detail]') || []) {
        if (node.dataset.jobId === job.id && openDetails.includes(node.dataset.jobDetail)) node.open = true;
    }
    if (logFocused) focused.focus({preventScroll: true});
    if (logSelection) selection.setBaseAndExtent(...logSelection);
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
    return `<button type="button" class="job-live" data-serial="${esc(job.serial)}" onclick="openDevice(this.dataset.serial)">
    <img class="job-live-img" alt="">
    <span class="job-live-info"><strong>${esc(t('jobs.live_screen'))}</strong><span>${esc(t('jobs.live_view'))}</span></span>
    <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg>
  </button>`;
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
    const operations = Array.isArray(job.operations) ? job.operations.filter(op => op && typeof op === 'object') : [];
    const outcome = job.expected_outcome?.scope === 'screen' ? job.expected_outcome : {};
    const hasScreenCheck = job.resume?.enabled || ['confirmed', 'not_confirmed'].includes(outcome.state);
    if (!hasScreenCheck && !operations.length && isActive(job.status)) return '';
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
        const labels = {
            confirmed: 'Ожидаемый текст найден',
            not_confirmed: isActive(job.status) ? 'Ожидаемый текст ещё не проверен' : 'Экранный результат не подтверждён',
            not_requested: t('jobs.proof_not_requested'),
            unknown: t('jobs.proof_steps_only'),
        };
        const state = Object.hasOwn(labels, outcome.state) ? outcome.state : 'unknown';
        const details = outcome.text ? `Ожидалось на экране: «${outcome.text}» · ${outcome.package || ''}` : '';
        const criterion = (outcome.text ? `<small>Ожидалось на экране: «${esc(outcome.text)}»</small>` : '')
            + (state === 'not_confirmed' && !isActive(job.status) ? jobFallbackHint(job) : '')
            + (state === 'confirmed' && !operations.length ? `<small>${esc(t('jobs.proof_screen_only'))}</small>` : '');
        screen = `<p class="job-screen-outcome"${details ? ` title="${esc(details)}"` : ''}><svg class="ic" aria-hidden="true"><use href="#i-${state === 'confirmed' ? 'check' : 'search'}"/></svg><span>${esc(labels[state])}${criterion}</span></p>`;
    }
    if (!hasScreenCheck && operations.length) screen = '';
    const confirmed = operations.filter(op => op.state === 'confirmed').length;
    const uncertain = operations.some(op => op.state === 'uncertain');
    const platform = uncertain ? 'Результат действия на платформе неизвестен'
        : confirmed === operations.length ? 'Действие на платформе подтверждено квитанцией'
        : 'Действие на платформе не подтверждено';
    const count = operations.length > 1 ? `<small>${confirmed} из ${operations.length} подтверждено</small>` : '';
    return `<div class="job-proof" aria-label="Подтверждение результата">${screen}${operations.length ? `<p class="job-platform-outcome"><svg class="ic" aria-hidden="true"><use href="#i-${operations.length && confirmed === operations.length ? 'check' : 'search'}"/></svg><span>${platform}${count}</span></p>` : ''}</div>`;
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
            setHTML($('jobLogEmpty'), emptyBig({art:'job', title:t('common.load_error'), text:t('common.load_error_hint'),
                action:{label:t('common.retry'), icon:'refresh', onClick:'refreshJobLog()'}}));
        }
        return;
    }
    if (S.job !== wanted || request !== jobLogRequest) return;
    const summary = $('jobSummary');
    if (summary) {
        summary.hidden = false;
        setHTML(summary, `${typeof stTrialReturnLink === 'function' ? stTrialReturnLink(job) : ''}<div class="job-summary-title"><h3>${esc(job.scenario_name || job.scenario_key)}</h3>${jobDetailAction(job)}</div><p>${esc(job.device_name || job.serial)} ${jobResultBadge(job)}${jobRepeatSummary(job)}</p>${jobExpectedOutcomeHtml(job)}`);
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
    const logPanel = $('jobLogDetails');
    if (logPanel) {
        logPanel.hidden = !logText.trim();
        const title = logPanel.querySelector?.('summary');
        if (title) setText(title, t('runs.log_entries', {count: job.log?.length || 0}));
    }
    /* Заглушку прячем до замера прокрутки: пока журнал скрыт, его
       scrollHeight равен нулю, и atBottom вышел бы ложным. */
    setHTML($('jobLogEmpty'), '');
    pre.hidden = !logText.trim();
    const atBottom = pre.scrollHeight - pre.scrollTop - pre.clientHeight < AUTOSCROLL_SLACK;
    /* Тот же журнал не переписываем: выделенная мышью строка слетала бы
       каждые 2 с. */
    setText(pre, logText);
    if (atBottom) pre.scrollTop = pre.scrollHeight;

    const held = $('jobHeld');
    /* setHTML, а не innerHTML: в полосе миниатюра снимка — переписанная
       каждый опрос, она заново грузилась и мигала пустой рамкой. */
    setHTML(held, decisionBar(job, {livePhone: !!$('jobLive')?.querySelector?.('.job-live')}));
    refreshWaitAges(held);
    setHTML($('jobRepair'), '');
    paintJobSteps(job);
    jobReplaySync(job);
    jobComparisonSync(job);
    renderArtifacts(job);
    if (jobHelpTarget === wanted) {
        jobHelpTarget = null;
        const target = job.status === 'held' ? held : summary;
        if (target) {
            target.tabIndex = -1;
            target.focus({preventScroll:true});
            target.scrollIntoView({block:'nearest'});
        }
    }
}

function resetJobView() {
    jobHelpTarget = null;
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
    jobLogPark();
    setHTML($('jobSteps'), '');
    $('jobLog').textContent = '';
    $('jobLog').hidden = true;
    if ($('jobLogDetails')) $('jobLogDetails').hidden = true;
    if ($('jobToList')) $('jobToList').hidden = true;
    const jobs = (S.jobs || []).filter(job => !S.runBatch || job.batch === S.runBatch);
    setHTML($('jobLogEmpty'), jobOverviewHtml(filteredJobs(jobs)));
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
    const job = (S.jobs || []).find(item => item.id === id);
    const label = job ? [job.scenario_name || job.scenario_key, job.device_name || job.serial].filter(Boolean).join(' · ') : id;
    confirmModal('Удалить запуск из журнала?', `<p>${esc(label)}</p><p>${esc(t('jobs.saved_retained'))}</p>`, 'Удалить', () =>
        api('/api/jobs/' + encodeURIComponent(id), {method: 'DELETE'})
        .then(() => {
            if (S.job === id) resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad')), true);
}

function clearJobs() {
    confirmModal('Очистить завершённые запуски?',
        `<p>Из журнала исчезнут все завершённые запуски, в том числе скрытые фильтрами. ${esc(t('jobs.saved_retained'))}</p>`, 'Очистить', () =>
        post('/api/jobs/clear')
        .then(result => {
            toast(`удалено запусков: ${result.removed}`, 'ok');
            resetJobView();
            pollJobs();
        })
        .catch(e => toast(e.message, 'bad')), true);
}
