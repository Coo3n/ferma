'use strict';

/* Durable command identity survives closing the dialog, reload and a lost reply. */
let jobResumeState = null;
const jobResumeInflight = new Set();
function jobResumeKey(id) { return 'farm.resume.command.v1.' + id; }
function jobResumePending(id) {
    const raw = localStorage.getItem(jobResumeKey(id));
    if (!raw) return null;
    const command = JSON.parse(raw);
    if (!command || typeof command.command_id !== 'string' || typeof command.preview_revision !== 'string')
        throw Error('Сохранённая команда повреждена. Продолжение заблокировано до проверки запуска.');
    return command;
}
function jobResumeButton(job) {
    if (job.status !== 'failed' || !job.resume?.enabled || job.resume.attempt_id
        || job.resume.outcome?.coverage === 'suffix'
        || ['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return '';
    return `<p><button class="sm" type="button" data-job="${esc(job.id)}" onclick="jobResumeOpen(this.dataset.job)">Продолжить оставшиеся шаги</button></p>`;
}
function jobBatchResumeCandidates(jobs) {
    const failed = (jobs || []).filter(job => job.status === 'failed' && !job.task_package_id);
    const serialCounts = new Map();
    for (const job of failed) serialCounts.set(job.serial, (serialCounts.get(job.serial) || 0) + 1);
    // Two failed jobs on one phone can describe different screens. Exclude
    // that phone from suffix continuation; a full rerun stays explicit.
    return failed.filter(job => typeof job.serial === 'string' && job.serial
        && serialCounts.get(job.serial) === 1 && job.resume?.enabled && !job.resume.attempt_id
        && job.resume.outcome?.coverage !== 'suffix'
        && !['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind));
}

/* A group continuation is one durable command. A lost reply can only be
   checked with the same identity; it must never become another run request. */
let jobBatchResumeState = null;
const jobBatchResumeInflight = new Set();
function jobBatchResumeKey(batch) { return 'farm.resume.batch-command.v1.' + batch; }
function jobBatchResumePending(batch) {
    const raw = localStorage.getItem(jobBatchResumeKey(batch));
    if (!raw) return null;
    let command;
    try { command = JSON.parse(raw); }
    catch (_) { throw Error('Сохранённая команда повреждена. Проверьте журнал перед новым запуском.'); }
    const items = command?.items;
    if (typeof command?.command_id !== 'string' || !command.command_id || !Array.isArray(items) || !items.length
        || items.some(item => typeof item?.source_job_id !== 'string' || !item.source_job_id
            || typeof item.preview_revision !== 'string' || !item.preview_revision)
        || new Set(items.map(item => item.source_job_id)).size !== items.length)
        throw Error('Сохранённая команда повреждена. Проверьте журнал перед новым запуском.');
    if (command.receipt && !jobBatchResumeReceiptValid(command.receipt, command))
        throw Error('Сохранённая квитанция повреждена. Проверьте журнал перед новым запуском.');
    return command;
}
function jobBatchResumeCurrent(state) {
    return jobBatchResumeState === state && $('modal')?.classList.contains('on')
        && $('jobBatchResumePanel') === state.panel;
}
function jobBatchResumeReceiptValid(result, pending) {
    if (!result || !Array.isArray(result.items) || result.items.length !== pending.items.length) return false;
    const expected = new Map(pending.items.map(item => [item.source_job_id, item.preview_revision]));
    const seen = new Set(), attempts = new Set();
    return result.items.every(row => row && typeof row.attempt_id === 'string' && row.attempt_id
        && typeof row.source_job_id === 'string' && expected.has(row.source_job_id)
        && expected.get(row.source_job_id) === row.checkpoint_id && !seen.has(row.source_job_id)
        && !attempts.has(row.attempt_id) && seen.add(row.source_job_id) && attempts.add(row.attempt_id)
        && ['claimed', 'running', 'confirmed', 'failed', 'unknown'].includes(row.attempt?.state));
}
function jobBatchResumePaint(state) {
    if (!jobBatchResumeCurrent(state)) return;
    const count = state.pending?.items.length || state.rows.length;
    const receipt = state.result;
    const rows = state.rows.map(({job, preview}) => `<li><b>${esc(job.device_name || job.serial)}</b>
      <span>С шага ${preview.boundary + 1} · осталось ${preview.remaining_steps.length}</span></li>`).join('');
    const excluded = state.excluded.map(({job, reason}) => `<li>${esc(job.device_name || job.serial)}${reason ? ` · ${esc(reason)}` : ''}</li>`).join('');
    const resultRows = (receipt?.items || []).map(row => `<li>${esc(state.names.get(row.source_job_id) || row.source_job_id)} · ${row.attempt.state === 'unknown'
        ? 'результат неизвестен — действий не повторяем' : row.attempt.state === 'failed'
        ? 'продолжение остановилось' : 'команда принята, результат проверяется'}</li>`).join('');
    const rerunPlan = !state.pending && typeof rerunFailedPlan === 'function'
        ? rerunFailedPlan(state.excluded.map(({job}) => job)) : null;
    state.panel.innerHTML = `${state.busy ? `<p role="status">${state.pending ? 'Проверяем отправленную команду…' : state.total ? `Проверено ${state.checked} из ${state.total} телефонов…` : 'Готовлю проверку телефонов…'}</p>` : ''}
      ${state.error ? `<p role="alert">${esc(state.error)}</p>` : ''}
      ${receipt ? `<p role="status"><b>Команда принята.</b> Телефонов: ${count}. Результат появится в журнале запусков.</p><ul class="job-batch-resume-rows">${resultRows}</ul>`
        : state.pending ? `<p>Команда уже отправлялась. Телефонов: ${count}. Проверка не создаст новые попытки.</p>`
        : state.rows.length ? `<p><b>Продолжим только оставшиеся шаги.</b> Телефонов: ${count}.</p><ul class="job-batch-resume-rows">${rows}</ul><p class="dim">Экран проверен; внешний результат ещё не подтверждён.</p>` : ''}
      ${!state.pending && excluded ? `<details class="job-batch-resume-excluded"${!state.rows.length && !state.busy ? ' open' : ''}><summary>Продолжение недоступно: ${state.excluded.length}</summary><ul>${excluded}</ul>
        ${!state.busy && rerunPlan ? `<button type="button" class="sm" onclick="jobBatchResumeRerunExcluded()">Повторить весь сценарий · ${rerunPlan.serials.length}</button>` : ''}</details>` : ''}`;
    $('mActs').innerHTML = '<span class="sp"></span>'
        + (receipt ? `<button type="button" class="primary" onclick="closeModal();showRuns()">Открыть запуски</button>`
            : state.pending ? `<button type="button" class="primary" onclick="jobBatchResumeSubmit()" ${state.busy ? 'disabled' : ''}>Проверить отправленную команду</button>`
            : state.rows.length ? `<button type="button" class="primary" onclick="jobBatchResumeSubmit()" ${state.busy ? 'disabled' : ''}>Выполнить оставшиеся шаги · ${count}</button>`
            : state.error && !state.busy && !state.locked ? '<button type="button" class="sm" onclick="jobBatchResumeOpen(jobBatchResumeState.batch)">Проверить телефоны снова</button>' : '');
}
async function jobBatchResumeOpen(batch) {
    const state = {batch, panel:null, busy:false, checked:0, total:0, rows:[], excluded:[], names:new Map(),
        pending:null, result:null, error:'', locked:false};
    jobBatchResumeState = state;
    $('mTitle').textContent = 'Продолжить после сбоя';
    $('mBody').innerHTML = '<div id="jobBatchResumePanel" aria-live="polite"></div>';
    state.panel = $('jobBatchResumePanel');
    modalSheet(); openModal();
    try {
        state.pending = jobBatchResumePending(batch);
        state.result = state.pending?.receipt || null;
        state.names = new Map(Object.entries(state.pending?.names || {}));
    } catch (error) { state.error = error.message; state.locked = true; }
    jobBatchResumePaint(state);
    if (state.pending || state.locked) return;
    state.busy = true; jobBatchResumePaint(state);
    try {
        const jobs = await api(`/api/jobs?limit=1000&batch=${encodeURIComponent(batch)}`);
        if (!jobBatchResumeCurrent(state)) return;
        const failed = (Array.isArray(jobs) ? jobs : []).filter(job => job.status === 'failed' && !job.task_package_id);
        const candidates = jobBatchResumeCandidates(failed);
        const candidateIds = new Set(candidates.map(job => job.id));
        state.excluded = failed.filter(job => !candidateIds.has(job.id)).map(job => ({job,
            reason:['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)
                ? 'результат действия неизвестен — проверьте его вручную'
                : job.resume?.enabled ? 'проверьте экран и состояние предыдущей попытки'
                : 'сценарий требует полного запуска'}));
        state.total = candidates.length;
        for (let at = 0; at < candidates.length; at += 4) {
            const chunk = await Promise.all(candidates.slice(at, at + 4).map(async job => {
                try {
                    const preview = await post(`/api/jobs/${encodeURIComponent(job.id)}/resume-preview`, {});
                    return {job, preview};
                } catch (error) { return {job, reason:String(error.message || error)}; }
            }));
            if (!jobBatchResumeCurrent(state)) return;
            for (const item of chunk) {
                state.checked++;
                if (item.preview && jobResumeValid(item.preview, item.job.id) && item.preview.eligible) {
                    state.rows.push(item);
                    state.names.set(item.job.id, item.job.device_name || item.job.serial);
                } else {
                    state.excluded.push({job:item.job, reason:item.reason || item.preview?.reason || 'экран не совпал'});
                }
            }
            jobBatchResumePaint(state);
        }
        if (!state.rows.length) state.error = 'Безопасное продолжение сейчас недоступно. Проверьте причины перед повтором.';
    } catch (error) { if (jobBatchResumeCurrent(state)) state.error = String(error.message || error); }
    finally { state.busy = false; jobBatchResumePaint(state); }
}
function jobBatchResumeRerunExcluded() {
    const state = jobBatchResumeState;
    if (!state || !jobBatchResumeCurrent(state) || state.busy || state.pending || !state.excluded.length) return;
    const plan = rerunFailedPlan(state.excluded.map(({job}) => job));
    if (!plan) return;
    closeModal();
    rerunFailed(state.batch, plan.serials);
}
async function jobBatchResumeSubmit() {
    const state = jobBatchResumeState;
    if (!state || !jobBatchResumeCurrent(state) || state.busy || state.locked
        || state.result || jobBatchResumeInflight.has(state.batch)) return;
    if (!navigator.locks?.request) {
        state.error = 'Браузер не поддерживает защиту от повторной отправки. Продолжение заблокировано.';
        jobBatchResumePaint(state); return;
    }
    jobBatchResumeInflight.add(state.batch);
    try {
        await navigator.locks.request('farm.resume.batch.' + state.batch, async () => {
            if (!jobBatchResumeCurrent(state)) return;
            let pending = jobBatchResumePending(state.batch);
            if (!pending) {
                if (!state.rows.length || state.busy) return;
                pending = {command_id:crypto.randomUUID(), items:state.rows.map(({job, preview}) =>
                    ({source_job_id:job.id, preview_revision:preview.preview_revision})),
                    names:Object.fromEntries(state.names)};
                localStorage.setItem(jobBatchResumeKey(state.batch), JSON.stringify(pending));
                pending = jobBatchResumePending(state.batch);
            }
            state.pending = pending;
            if (pending.receipt) { state.result = pending.receipt; jobBatchResumePaint(state); return; }
            state.busy = true; state.error = ''; jobBatchResumePaint(state);
            try {
                const result = await post('/api/jobs/resume-batch', {items:pending.items, command_id:pending.command_id});
                if (!jobBatchResumeReceiptValid(result, pending))
                    throw Error('Ответ не подтверждает группу. Проверьте отправленную команду ещё раз.');
                try { localStorage.setItem(jobBatchResumeKey(state.batch), JSON.stringify({...pending, receipt:result})); }
                catch (_) { /* Original command remains available for recovery. */ }
                if (!jobBatchResumeCurrent(state)) return;
                state.result = result;
                if (typeof pollJobs === 'function') pollJobs();
            } catch (error) {
                if (error.command_consumed === false) {
                    try {
                        if (jobBatchResumePending(state.batch)?.command_id === pending.command_id)
                            localStorage.removeItem(jobBatchResumeKey(state.batch));
                    } catch (_) { /* Keep the uncertain command when storage cannot be checked. */ }
                    state.pending = null; state.rows = [];
                }
                if (jobBatchResumeCurrent(state)) state.error = String(error.message || error);
            } finally { state.busy = false; jobBatchResumePaint(state); }
        });
    } catch (error) {
        if (jobBatchResumeCurrent(state)) {
            state.error = 'Продолжение заблокировано: ' + String(error.message || error);
            jobBatchResumePaint(state);
        }
    } finally { jobBatchResumeInflight.delete(state.batch); }
}
function jobResumeCurrent(state) {
    return jobResumeState === state && $('modal')?.classList.contains('on')
        && $('jobResumePanel') === state.panel;
}
// Navigation context stays in memory; it never creates or replays a command.
let jobResumePhoneReturn = null;
function jobResumePhoneSource(id) {
    if (typeof S === 'undefined' || S.job !== id) return null;
    const jobs = (S.jobs || []).filter(job => job.id === id);
    const job = jobs.length === 1 ? jobs[0] : null;
    if (!job || typeof job.serial !== 'string' || !job.serial.trim() || !jobResumeButton(job)) return null;
    return Object.fromEntries(['id', 'serial', 'scenario_key', 'execution_revision', 'execution_bundle_revision']
        .map(key => [key, job[key] ?? null]));
}
function jobResumePhoneSame(source, job) {
    return !!source && !!job && job.status === 'failed' && !!jobResumeButton(job)
        && Object.keys(source).every(key => source[key] === (job[key] ?? null));
}
function jobResumePhoneListChanged(source) {
    const jobs = (S.jobs || []).filter(job => job.id === source.id);
    // Recent lists are bounded and may replace a batch; omission is not deletion.
    return jobs.length > 1 || jobs.length === 1 && !jobResumePhoneSame(source, jobs[0]);
}
function jobResumePhoneReturnSync() {
    let button = $('jobResumePhoneReturn');
    const context = jobResumePhoneReturn;
    if (context && (S.active !== context.source.serial || S.job !== context.source.id
        || jobResumePhoneListChanged(context.source))) {
        jobResumePhoneReturn = null;
    }
    if (!button && jobResumePhoneReturn && $('pult')) {
        button = document.createElement('button');
        button.id = 'jobResumePhoneReturn'; button.type = 'button'; button.className = 'sm job-resume-return';
        button.textContent = 'Вернуться к проверке продолжения';
        button.addEventListener('click', jobResumeReturnToCheck);
        $('pult').prepend(button);
    }
    if (button) button.hidden = !jobResumePhoneReturn;
}
async function jobResumeOpenPhone() {
    const state = jobResumeState;
    if (!state || !jobResumeCurrent(state) || state.busy || state.pending || state.locked
        || state.preview?.eligible !== false || !state.phoneSource) return;
    const active = S.active, view = S.view;
    const current = () => jobResumeCurrent(state) && S.job === state.id && S.active === active && S.view === view;
    state.busy = true; state.openingPhone = true; state.error = ''; jobResumePaint(state);
    try {
        const job = await api('/api/jobs/' + encodeURIComponent(state.id));
        if (!current()) return;
        if (!jobResumePhoneSame(state.phoneSource, job) || jobResumePhoneListChanged(state.phoneSource))
            throw Error('Данные исходного запуска изменились. Откройте его заново в «Запусках».');
        // Another tab may have sent a continuation while its source was loading.
        if (jobResumePending(state.id)) throw Error('Команда уже отправлялась. Откройте запуск и проверьте её состояние.');
        jobResumePhoneReturn = {source: state.phoneSource, preview: state.preview};
        closeModal(); openDevice(state.phoneSource.serial);
        jobResumePhoneReturnSync();
        $('jobResumePhoneReturn')?.focus();
    } catch (error) {
        if (current()) state.error = error.message || 'Не удалось подтвердить телефон исходного запуска.';
    } finally { state.busy = false; state.openingPhone = false; jobResumePaint(state); }
}
function jobResumeReturnToCheck() {
    jobResumePhoneReturnSync();
    const context = jobResumePhoneReturn;
    if (!context || S.view !== 'device') return;
    jobResumePhoneReturn = null; jobResumePhoneReturnSync();
    showView('jobs');
    return jobResumeOpen(context.source.id, {refusal: context.preview, phoneSource: context.source});
}
function jobResumePaint(state) {
    if (!jobResumeCurrent(state)) return;
    const data = state.preview;
    const list = rows => rows.map(row => `<li>Шаг ${row.index + 1}${row.label ? ': ' + esc(row.label) : ''}</li>`).join('');
    const steps = count => `${count} ${count % 10 === 1 && count % 100 !== 11 ? 'шаг' : count % 10 >= 2 && count % 10 <= 4 && (count % 100 < 12 || count % 100 > 14) ? 'шага' : 'шагов'}`;
    const plan = data?.eligible && !state.pending ? `<section class="job-resume-plan" aria-label="План продолжения">
      <p class="job-resume-phone">${esc(data.device_name || data.serial || '')}</p>
      <ol class="job-resume-path"><li><span class="job-resume-mark" aria-hidden="true">✓</span>
        <div><b>Уже сделано</b><span>Подтверждено: ${steps(data.skipped_steps.length)}</span></div></li>
        <li><span class="job-resume-mark" aria-hidden="true">→</span>
        <div><b>С шага ${data.boundary + 1}</b><span>${steps(data.remaining_steps.length)} осталось</span></div></li></ol>
      <p class="job-resume-caveat">Проверен экран телефона. Результат в приложении ещё не подтверждён.</p>
      <details><summary>Посмотреть шаги</summary><div class="job-resume-step-list">
        <div><b>Пропустим</b><ol>${list(data.skipped_steps)}</ol></div>
        <div><b>Выполним</b><ol>${list(data.remaining_steps)}</ol></div></div></details>
    </section>` : '';
    state.panel.innerHTML = `${state.busy ? '<p role="status">' + (state.openingPhone ? 'Проверяем исходный запуск…' : state.pending ? 'Проверяем отправленную команду…' : 'Проверяем текущий экран телефона…') + '</p>' : ''}
      ${state.error ? `<p role="alert">${esc(state.error)}</p>` : ''}
      ${state.receipt ? `<p role="status">${esc(state.receipt)}</p>` : ''}
      ${state.pending && !state.busy && !state.receipt ? '<p>Команда уже отправлялась. Проверьте её состояние — новый запуск не будет создан.</p>' : ''}
      ${plan}${data && !state.pending && !data.eligible ? `<p role="status">${esc(data.reason || 'Продолжение сейчас недоступно.')}</p>${!state.phoneSource ? '<p class="job-resume-caveat">Телефон исходного запуска не подтверждён. Откройте исходный запуск в «Запусках».</p>' : ''}` : ''}`;
    $('mActs').innerHTML = '<span class="sp"></span>'
        + (data?.eligible === false && !state.pending && !state.locked && state.phoneSource
            ? `<button type="button" class="sm primary" onclick="jobResumeOpenPhone()" ${state.busy ? 'disabled' : ''}>Открыть этот телефон</button>` : '')
        + (state.pending ? `<button type="button" class="primary" onclick="jobResumeSubmit()" ${state.busy ? 'disabled' : ''}>Проверить отправленную команду</button>`
        : data?.eligible ? `<button type="button" class="primary" onclick="jobResumeSubmit()" ${state.busy ? 'disabled' : ''}>Выполнить оставшиеся шаги</button>`
        : `<button type="button" class="sm" onclick="jobResumePreview()" ${state.busy || state.locked ? 'disabled' : ''}>Проверить телефон</button>`);
}
async function jobResumeOpen(id, options = {}) {
    jobResumePhoneReturn = null; jobResumePhoneReturnSync();
    const state = {id, busy:false, preview:options.refusal || null, pending:null, error:'', locked:false, receipt:'',
        phoneSource:options.phoneSource || jobResumePhoneSource(id)};
    jobResumeState = state;
    $('mTitle').textContent = 'Продолжить сценарий';
    $('mBody').innerHTML = '<div id="jobResumePanel" aria-live="polite"></div>';
    state.panel = $('jobResumePanel');
    modalSheet(); openModal();
    try { state.pending = jobResumePending(id); }
    catch (e) { state.error = e.message; state.locked = true; }
    jobResumePaint(state);
    if (!state.pending && !state.locked && !options.refusal) await jobResumePreview();
}
function jobResumeValid(data, id) {
    const rows = value => Array.isArray(value) && value.every(row => Number.isInteger(row?.index) && row.index >= 0 && (row.label === undefined || typeof row.label === 'string'));
    return data && typeof data.eligible === 'boolean' && data.source_job_id === id
        && (!data.eligible || data.scope === 'screen' && typeof data.preview_revision === 'string'
            && data.preview_revision.length > 0 && Number.isInteger(data.boundary)
            && rows(data.skipped_steps) && rows(data.remaining_steps) && data.remaining_steps.length > 0);
}
async function jobResumePreview() {
    const state = jobResumeState;
    if (!state || !jobResumeCurrent(state) || state.busy || state.pending || state.locked) return;
    state.busy = true; state.error = ''; state.preview = null; jobResumePaint(state);
    try {
        const data = await post(`/api/jobs/${encodeURIComponent(state.id)}/resume-preview`, {});
        if (!jobResumeCurrent(state)) return;
        if (!jobResumeValid(data, state.id)) throw Error('Не удалось проверить план продолжения. Проверьте телефон ещё раз.');
        state.preview = data;
    } catch (e) { if (jobResumeCurrent(state)) state.error = e.message; }
    finally { state.busy = false; jobResumePaint(state); }
}
async function jobResumeSubmit() {
    const state = jobResumeState;
    if (!state || !jobResumeCurrent(state) || state.busy || state.locked || jobResumeInflight.has(state.id)) return;
    try {
        // Re-read shared storage: another dialog/tab may have already persisted a command.
        state.pending = jobResumePending(state.id) || state.pending;
        if (!state.pending) {
            if (!state.preview?.eligible) return;
            const command = {preview_revision:state.preview.preview_revision, command_id:crypto.randomUUID()};
            localStorage.setItem(jobResumeKey(state.id), JSON.stringify(command));
            state.pending = command;
        }
    } catch (e) {
        state.error = 'Не удалось сохранить команду в браузере. Запуск не отправлен. ' + e.message;
        jobResumePaint(state); return;
    }
    state.busy = true; state.error = ''; state.receipt = ''; jobResumeInflight.add(state.id); jobResumePaint(state);
    try {
        const data = await post(`/api/jobs/${encodeURIComponent(state.id)}/resume`, state.pending);
        if (!data || typeof data.job_id !== 'string' || data.source_job_id !== state.id)
            throw Error('Ответ не подтверждает запуск. Проверьте отправленную команду ещё раз.');
        // Retain accepted identity too: reopening the source must resolve the same attempt.
        if (!jobResumeCurrent(state)) return;
        const attempt = data.attempt?.state;
        if (attempt === 'unknown' || attempt === 'failed') {
            state.receipt = attempt === 'unknown'
                ? 'Команда принята, но результат неизвестен. Повторный запуск заблокирован: проверьте телефон.'
                : 'Продолжение остановилось со сбоем. Повторная проверка не отправляет действия заново.';
        }
        if (!['claimed', 'running', 'confirmed', 'failed', 'unknown'].includes(attempt))
            throw Error('Состояние принятой команды не подтверждено. Проверьте отправленную команду ещё раз.');
        let job;
        try { job = await api(`/api/jobs/${encodeURIComponent(data.job_id)}`); }
        catch (_) {
            if (jobResumeCurrent(state)) state.receipt = state.receipt
                ? state.receipt + ' Данные запуска недоступны.'
                : 'Команда сохранена, но данные запуска недоступны. Повторная проверка не создаст новый запуск.';
            return;
        }
        if (!jobResumeCurrent(state)) return;
        if (!job || job.id !== data.job_id) throw Error('Данные запуска не подтверждены. Проверьте отправленную команду ещё раз.');
        closeModal(); pickJob(data.job_id);
        if (typeof pollJobs === 'function') pollJobs();
    } catch (e) {
        if (e.command_consumed === false) {
            try { localStorage.removeItem(jobResumeKey(state.id)); state.pending = null; state.preview = null; }
            catch (_) { /* Keep the same command if durable storage cannot be cleared. */ }
        }
        if (jobResumeCurrent(state)) state.error = e.message;
    } finally { state.busy = false; jobResumeInflight.delete(state.id); jobResumePaint(state); }
}

/* Conservative mirror for discoverability; the server validates the saved recipe. */
function recResumeSupported(steps, params) {
    if (Object.keys(params || {}).length || !Array.isArray(steps) || steps.length < 3 || steps.length > 201 || steps.length % 2 !== 1) return false;
    let packageName;
    return steps.every((step, index) => {
        if (step.optional || step.retries || step.param) return false;
        const args = step.args || {};
        if (index % 2) return step.kind === 'tap' && Object.keys(args).sort().join(',') === 'x,y'
            && [args.x,args.y].every(n => typeof n === 'number' && Number.isFinite(n) && n >= 0);
        if (step.kind !== 'wait' || (args.on_fail || 'fail') !== 'fail' || step.any?.length !== 1 || typeof step.any[0] !== 'string') return false;
        const raw = step.any[0], values = {};
        // Only literal exact selectors; never execute Python expressions in the browser.
        const token = /\s*(text|resourceId|description|packageName)\s*=\s*("(?:[^"\\]|\\.)*"|'(?:[^'\\]|\\.)*')\s*(,|$)/gy;
        let at = 0, match;
        while ((match = token.exec(raw))) {
            if (Object.hasOwn(values, match[1])) return false;
            values[match[1]] = match[2].slice(1,-1);
            if (!values[match[1]].trim()) return false;
            at = token.lastIndex;
            if (!match[3]) break;
        }
        if (at !== raw.length || Object.keys(values).length < 2 || !/^[A-Za-z]\w*(?:\.\w+)+$/.test(values.packageName || '')) return false;
        packageName ||= values.packageName;
        return packageName === values.packageName;
    });
}
function recResumeOption(meta) {
    const supported = recResumeSupported(REC.steps, REC.params), enabled = !!meta.resume;
    if (!supported && !enabled) return '';
    return `<label class="kb rec-save-check"><input type="checkbox" id="recResume" ${enabled ? 'checked' : ''} onchange="recResumeToggle()"><span>Разрешить продолжение после сбоя</span></label><p class="rec-save-hint">При включении отключаются обработчики всплывающих окон и естественные паузы и движения. Проверяется только экран приложения.</p>${!supported ? '<p role="alert">Шаги больше не подходят для продолжения. Исправьте цепочку или отключите эту настройку перед сохранением.</p>' : ''}`;
}
function recResumeToggle() {
    const checked = !!$('recResume')?.checked;
    for (const id of ['recPopups','recHuman']) {
        const input = $(id);
        if (!input) continue;
        if (checked && !input.disabled) { input.dataset.resumePrevious = String(input.checked); input.checked = false; }
        if (!checked && input.disabled) input.checked = input.dataset.resumePrevious === 'true';
        input.disabled = checked;
    }
}
