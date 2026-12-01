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
        || job.resume.outcome?.coverage === 'suffix') return '';
    return `<p><button class="sm" type="button" data-job="${esc(job.id)}" onclick="jobResumeOpen(this.dataset.job)">Продолжить оставшиеся шаги</button></p>`;
}
function jobResumeCurrent(state) {
    return jobResumeState === state && $('modal')?.classList.contains('on')
        && $('jobResumePanel') === state.panel;
}
function jobResumePaint(state) {
    if (!jobResumeCurrent(state)) return;
    const data = state.preview;
    const list = rows => rows.map(row => `<li>Шаг ${row.index + 1}${row.label ? ': ' + esc(row.label) : ''}</li>`).join('');
    state.panel.innerHTML = `${state.busy ? '<p role="status">' + (state.pending ? 'Проверяем отправленную команду…' : 'Проверяем текущий экран телефона…') + '</p>' : ''}
      ${state.error ? `<p role="alert">${esc(state.error)}</p>` : ''}
      ${state.receipt ? `<p role="status">${esc(state.receipt)}</p>` : ''}
      ${state.pending && !state.busy && !state.receipt ? '<p>Команда уже отправлялась. Проверьте её состояние — новый запуск не будет создан.</p>' : ''}
      ${data && !state.pending ? data.eligible ? `<p>Телефон: ${esc(data.device_name || data.serial || '')}</p><p>Пропустим подтверждённые шаги: ${data.skipped_steps.length}. Продолжим с шага ${data.boundary + 1}; осталось ${data.remaining_steps.length}.</p><details><summary>Какие шаги будут выполнены</summary><div style="max-height:40vh;overflow:auto"><p>Пропустим:</p><ol>${list(data.skipped_steps)}</ol><p>Выполним:</p><ol>${list(data.remaining_steps)}</ol></div></details><p>Подтверждён только экран приложения. Это не подтверждение внешнего результата.</p>` : `<p role="status">${esc(data.reason || 'Продолжение сейчас недоступно.')}</p>` : ''}`;
    $('mActs').innerHTML = '<span class="sp"></span>'
        + (state.pending ? `<button type="button" class="primary" onclick="jobResumeSubmit()" ${state.busy ? 'disabled' : ''}>Проверить отправленную команду</button>`
        : data?.eligible ? `<button type="button" class="primary" onclick="jobResumeSubmit()" ${state.busy ? 'disabled' : ''}>Выполнить оставшиеся шаги</button>`
        : `<button type="button" class="sm" onclick="jobResumePreview()" ${state.busy || state.locked ? 'disabled' : ''}>Проверить телефон</button>`);
}
async function jobResumeOpen(id) {
    const state = {id, busy:false, preview:null, pending:null, error:'', locked:false, receipt:''};
    jobResumeState = state;
    $('mTitle').textContent = 'Продолжить сценарий';
    $('mBody').innerHTML = '<div id="jobResumePanel" aria-live="polite"></div>';
    state.panel = $('jobResumePanel');
    modalSheet(); openModal();
    try { state.pending = jobResumePending(id); }
    catch (e) { state.error = e.message; state.locked = true; }
    jobResumePaint(state);
    if (!state.pending && !state.locked) await jobResumePreview();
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
