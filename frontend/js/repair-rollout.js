'use strict';
/* Staged copy → explicit new canary → clean proof → selected new-run dialog. */
const RRO = {data:null, busy:false, seq:0, selected:new Set(), error:'', trialJobs:[], tracking:null, watcher:null};
const RRO_KEY = 'farm.repair-rollout.last';
const RRO_TRIAL_KEY = 'farm.repair-rollout.trial.';
let RRO_MEMORY = null;

function repairRolloutTrackingMatches(tracking, candidate) {
    return !!tracking?.job_id && tracking.candidate_id === candidate?.id
        && tracking.representative === candidate.representative && !!candidate.copy
        && ['key', 'revision', 'bundle'].every(key => typeof tracking.copy?.[key] === 'string'
            && tracking.copy[key] && tracking.copy[key] === candidate.copy[key]);
}
function repairRolloutReadTracking(candidate) {
    const saved = store.get(RRO_TRIAL_KEY + candidate.id, null);
    if (repairRolloutTrackingMatches(saved, candidate)) {
        if (candidate.trial?.job_id !== saved.job_id) return saved;
        store.set(RRO_TRIAL_KEY + candidate.id, null);
        return {...saved, bound:true};
    }
    return candidate.copy && typeof candidate.trial?.job_id === 'string' && candidate.trial.job_id
        ? {candidate_id:candidate.id, representative:candidate.representative,
            copy:{...candidate.copy}, job_id:candidate.trial.job_id, bound:true} : null;
}
function repairRolloutSameParams(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length && keys.every(key => Object.hasOwn(b, key) && repairRolloutSameParams(a[key], b[key]));
}
async function repairRolloutAccepted(candidate, expected, receipt, scope, owner) {
    const representative = candidate.cases.find(row => row.job_id === candidate.representative);
    if (!representative || scope.scenario !== expected.scenario || scope.repeat !== 1
        || scope.serials?.length !== 1 || scope.serials[0] !== representative.serial
        || !repairRolloutSameParams(scope.params, expected.params)
        || receipt?.ok !== true || receipt.command_id !== scope.command_id || !receipt.batch || receipt.jobs?.length !== 1) return false;
    let job = receipt.jobs[0];
    const tracking = {candidate_id:candidate.id, representative:candidate.representative,
        copy:{...candidate.copy}, job_id:job?.id, bound:false};
    if (!repairRolloutTrackingMatches(tracking, RRO.data) || ['cancelled', 'applied'].includes(RRO.data.state)
        || typeof job?.id !== 'string' || !job.id || job.batch !== receipt.batch || job.serial !== representative.serial) return false;
    // Recovered command receipts are intentionally compact. Hydrate only this
    // exact job; a search for the latest matching run is not ownership evidence.
    if (!job.scenario_key || !job.execution_revision || !job.execution_bundle_revision || !job.params)
        job = await api('/api/jobs/' + encodeURIComponent(tracking.job_id));
    if (!repairRolloutTrackingMatches(tracking, RRO.data) || ['cancelled', 'applied'].includes(RRO.data.state) || job?.id !== tracking.job_id
        || job.batch !== receipt.batch || job.serial !== representative.serial || job.scenario_key !== expected.scenario
        || job.execution_revision !== candidate.copy.revision || job.execution_bundle_revision !== candidate.copy.bundle
        || !repairRolloutSameParams(job.params, expected.params)) return false;
    const saved = store.get(RRO_TRIAL_KEY + candidate.id, null);
    const replacing = candidate.trial.state === 'not_clean' && RRO.data.trial.state === 'not_clean'
        && candidate.trial.job_id === RRO.data.trial.job_id;
    if (!replacing && ((repairRolloutTrackingMatches(saved, candidate) && saved.job_id !== tracking.job_id)
        || (repairRolloutTrackingMatches(RRO.tracking, candidate) && RRO.tracking.job_id !== tracking.job_id))) return false;
    store.set(RRO_TRIAL_KEY + candidate.id, tracking); // Lost verifier reply can be recovered without a new run.
    RRO.tracking = tracking;
    RRO.data.trial = {state:'pending', status:job.status, job_id:job.id};
    RRO.trialJobs = []; RRO.error = '';
    if (!owner?.isCurrent()) return false;
    repairRolloutPaint();
    return true;
}
function repairRolloutStopTracking() {
    if (!RRO.watcher) return;
    clearTimeout(RRO.watcher.timer);
    RRO.watcher.observer?.disconnect();
    RRO.watcher = null;
}
function repairRolloutTrialStatus() {
    const trial = RRO.data?.trial || {};
    return trial.state === 'clean' ? 'Копия проверена на одном телефоне.'
        : trial.state === 'not_clean' ? 'Проба не прошла чисто. Групповой запуск закрыт.'
        : trial.status === 'held' ? 'Проба ждёт решения в журнале запусков.'
        : trial.status === 'queued' ? 'Проба в очереди. Результат появится здесь.' : 'Проба выполняется. Результат появится здесь.';
}
function repairRolloutTrack() {
    repairRolloutStopTracking();
    const tracking = RRO.tracking, panel = $('rroPanel'), seq = RRO.seq;
    if (!repairRolloutTrackingMatches(tracking, RRO.data) || !repairRolloutAlive(panel) || RRO.busy) return;
    const view = typeof S === 'undefined' ? null : S.view;
    const watcher = RRO.watcher = {timer:null, observer:null, polls:0, deadline:Date.now() + 120000};
    const current = () => RRO.watcher === watcher && RRO.tracking === tracking && RRO.seq === seq
        && repairRolloutTrackingMatches(tracking, RRO.data) && repairRolloutAlive(panel)
        && (view === null || S.view === view);
    if (typeof MutationObserver !== 'undefined') {
        watcher.observer = new MutationObserver(() => { if (!current() && RRO.watcher === watcher) repairRolloutStopTracking(); });
        watcher.observer.observe($('modal'), {attributes:true, attributeFilter:['class']});
        watcher.observer.observe($('mBody'), {childList:true});
        if (view && $('view-' + view)) watcher.observer.observe($('view-' + view), {attributes:true, attributeFilter:['class']});
    }
    $('rroTrackingError').hidden = true; $('rroTrackingRetry').hidden = true; $('rroTrackingWait').hidden = true;
    const verify = () => api('/api/repair-rollouts/' + encodeURIComponent(tracking.candidate_id) + '/trial',
        {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({job_id:tracking.job_id})});
    const pause = () => {
        $('rroTrackingWait').textContent = 'Проба продолжается. Обновите результат, когда будете готовы.';
        $('rroTrackingWait').hidden = false; $('rroTrackingRetry').hidden = false; repairRolloutStopTracking();
    };
    const poll = async () => {
        if (!current()) { if (RRO.watcher === watcher) repairRolloutStopTracking(); return; }
        if (Date.now() >= watcher.deadline) { pause(); return; }
        watcher.polls++;
        try {
            let verified;
            if (!tracking.bound) verified = await verify();
            else {
                const job = await api('/api/jobs/' + encodeURIComponent(tracking.job_id));
                if (!current()) return;
                if (job?.id !== tracking.job_id || !['queued','running','held','cancelling','passed','failed','cancelled'].includes(job.status))
                    throw Error('Ответ не соответствует отслеживаемой пробе.');
                if (['passed','failed','cancelled'].includes(job.status)) verified = await verify();
                else RRO.data.trial.status = job.status;
            }
            if (!current()) return;
            if (verified) {
                if (!repairRolloutTrackingMatches(tracking, verified) || verified.trial?.job_id !== tracking.job_id
                    || !['pending','clean','not_clean'].includes(verified.trial.state)) throw Error('Ответ проверки не совпадает с этой пробой.');
                RRO.data = verified; tracking.bound = true;
                store.set(RRO_TRIAL_KEY + tracking.candidate_id, null); // The candidate now owns the durable binding.
            }
            $('rroTrialStatus').textContent = repairRolloutTrialStatus();
            $('rroTrialReason').textContent = RRO.data.trial.reason || '';
            if (['clean','not_clean'].includes(RRO.data.trial.state)) { repairRolloutPaint(); return; }
            if (watcher.polls >= 40 || Date.now() >= watcher.deadline) pause();
            else watcher.timer = setTimeout(poll, 3000);
        } catch (error) {
            if (!current()) return;
            $('rroTrackingError').textContent = 'Не удалось обновить результат. Новый запуск не нужен: ' + error.message;
            $('rroTrackingError').hidden = false; $('rroTrackingRetry').hidden = false;
            repairRolloutStopTracking();
        } finally { if (!current() && RRO.watcher === watcher) repairRolloutStopTracking(); }
    };
    void poll();
}

function repairRolloutResumeButton() {
    return store.get(RRO_KEY, '') ? '<button class="sm" onclick="repairRolloutResume()">Продолжить проверку исправления</button>' : '';
}
async function repairRolloutResume() {
    const id = store.get(RRO_KEY, '');
    if (id) await repairRolloutOpen(id);
}
function repairRolloutGroupContext(groupId) {
    const group = FAILURE_CLUSTERS.data?.groups.find(g => g.id === groupId);
    if (!group || FAILURE_CLUSTERS.error || group.id !== FAILURE_CLUSTERS.selected) return null;
    const jobId = group.representative.job_id;
    return {groupId, scenarioKey:group.scenario_key, scenarioName:group.scenario_name,
        stepIndex:group.step_index, revision:group.execution_revision, bundle:group.execution_bundle_revision,
        chosen:{representative:jobId, job_ids:[jobId, ...group.job_ids.filter(id => id !== jobId)].slice(0, 16)}};
}
function repairRolloutMemoryAlive(memory) {
    return !!memory && RRO_MEMORY === memory && memory.seq === RRO.seq
        && $('rroMemory') === memory.panel && $('modal').classList.contains('on');
}
function repairRolloutMemoryReady(memory) {
    if (!repairRolloutMemoryAlive(memory)) return false;
    const current = memory.context.source === 'job'
        ? repairRolloutJobContext(memory.context.jobId, memory.context.deviationId)
        : repairRolloutGroupContext(memory.context.groupId);
    if (JSON.stringify(current) === JSON.stringify(memory.context)) return true;
    memory.loading = false; memory.busy = false; memory.stale = true;
    memory.error = memory.context.source === 'job'
        ? 'Запуск изменился. Откройте его снова и проверьте актуальные данные.'
        : 'Группа обновилась. Закройте окно и выберите нужную группу снова.';
    repairRolloutMemoryPaint(memory);
    return false;
}
function repairRolloutJobContext(jobId, deviationId) {
    const job = (S.jobs || []).find(item => item.id === jobId);
    const deviation = (S.deviations || []).find(item => item.id === deviationId);
    if (S.job !== jobId || job?.status !== 'failed' || !deviation || deviation.job_id !== jobId
        || deviation.kind !== 'fail' || !deviation.shot || !deviation.scenario_key
        || !Number.isInteger(deviation.step_index) || deviation.step_index < 0
        || job.scenario_key !== deviation.scenario_key || job.task_package_id
        || ['operation_uncertain', 'operation_unavailable'].includes(job.error_info?.kind)) return null;
    return {source:'job', jobId, deviationId, scenarioKey:job.scenario_key,
        scenarioName:job.scenario_name, stepIndex:deviation.step_index,
        revision:job.execution_revision, bundle:job.execution_bundle_revision,
        chosen:{representative:jobId, job_ids:[jobId]}};
}
async function repairRolloutStartForJob(jobId, deviationId) {
    const context = repairRolloutJobContext(jobId, deviationId);
    if (!context) return toast('Данные сбоя изменились. Откройте запуск снова.', 'bad');
    return repairRolloutStartContext(context);
}
async function repairRolloutStart(groupId) {
    return repairRolloutStartContext(repairRolloutGroupContext(groupId));
}
async function repairRolloutStartContext(context) {
    if (!context) return;
    if (!Number.isInteger(context.stepIndex)) return toast('Сохранённый шаг неизвестен.', 'bad');
    if (repairRolloutMemoryAlive(RRO_MEMORY) && JSON.stringify(RRO_MEMORY.context) === JSON.stringify(context)
        && (RRO_MEMORY.loading || RRO_MEMORY.busy)) return;
    const memory = RRO_MEMORY = {context, seq:++RRO.seq, suggestions:[], loading:true, busy:false, error:'', stale:false};
    repairRolloutMemoryPaint(memory);
    try {
        const result = await api('/api/repair-rollouts/suggestions/' + encodeURIComponent(context.chosen.representative));
        if (!repairRolloutMemoryReady(memory)) return;
        if (!Array.isArray(result?.suggestions)) throw Error('Ответ с проверенными исправлениями не распознан.');
        memory.suggestions = result.suggestions.filter(item => item && typeof item.id === 'string'
            && item.scenario_key === context.scenarioKey && item.step_index === context.stepIndex
            && item.evidence === 'local_clean_trial' && typeof item.trial_job_id === 'string').slice(0, 5);
        memory.loading = false; memory.truncated = !!result.truncated;
        if (!memory.suggestions.length) return repairRolloutManual();
        repairRolloutMemoryPaint(memory);
    } catch (e) {
        if (!repairRolloutMemoryReady(memory)) return;
        if (e.status === 404) return repairRolloutManual();
        memory.loading = false; memory.error = (e.status === 409 ? 'История исправлений недоступна для этого сбоя: ' : 'Не удалось найти проверенные исправления: ') + e.message;
        repairRolloutMemoryPaint(memory);
    }
}
function repairRolloutMemoryPaint(memory) {
    const context = memory.context, disabled = memory.busy || memory.stale;
    $('mTitle').textContent = 'Проверенные исправления';
    $('mBody').innerHTML = `<div id="rroMemory" class="repair-rollout rro-memory" aria-busy="${memory.loading || memory.busy}">
      <p class="rro-memory-scope"><b>${esc(context.scenarioName)}</b><span>шаг ${context.stepIndex + 1}</span></p>
      ${memory.loading ? '<p role="status">Ищем исправления с успешной пробой…</p>' : ''}
      ${memory.suggestions.length ? `<p>Эти исправления прошли полную пробу. Перед новой пробой проверим текущий экран.</p>
      <ul class="rro-memory-list">${memory.suggestions.map((item, index) => {
        const date = new Date(Number(item.verified_at) * 1000);
        const when = Number.isFinite(Number(item.verified_at)) && item.verified_at > 0 && !Number.isNaN(date.getTime())
            ? date.toLocaleString('ru-RU', {day:'numeric', month:'short', year:'numeric', hour:'2-digit', minute:'2-digit'}) : '';
        return `<li class="rro-memory-item"><div><b>Проба без ошибок${when ? ` · ${esc(when)}` : ''}</b>
          <span class="rro-memory-source">Источник: проба <code>${esc(item.trial_job_id)}</code></span></div>
          <button type="button" class="${index === 0 ? 'primary' : ''}" onclick="repairRolloutReuse(${index})" ${disabled ? 'disabled' : ''}>${memory.busy && memory.busyIndex === index ? 'Проверяем текущий экран…' : 'Проверить это исправление'}</button></li>`;
      }).join('')}</ul>
      <details class="rro-memory-details"><summary>Где применимо исправление</summary><p>Совпали версия сценария, шаг, параметры, приложение и сохранённый экран. Прошлая проба подтверждает выполнение на телефоне; результат публикации или отправки на стороне сервиса здесь не проверен.</p></details>
      ${memory.truncated ? '<p class="rro-memory-note">Показаны совпадения из проверенной части истории.</p>' : ''}` : ''}
      ${memory.error ? `<p class="rro-memory-error" role="alert">${esc(memory.error)}</p>` : ''}</div>`;
    $('mActs').innerHTML = (!memory.stale ? `<button type="button" onclick="repairRolloutManual()" ${memory.busy ? 'disabled' : ''}>Выбрать цель вручную</button>` : '')
        + (memory.error && !memory.suggestions.length && !memory.stale ? `<button type="button" class="primary" onclick="repairRolloutStartContext(RRO_MEMORY.context)">Повторить поиск</button>` : '');
    memory.panel = $('rroMemory');
    modalSheet('wide', 'repair-rollout-sheet'); openModal();
}
async function repairRolloutManual() {
    const memory = RRO_MEMORY;
    if (!repairRolloutMemoryReady(memory) || memory.busy) return;
    const {context} = memory, jobId = context.chosen.representative;
    RRO_MEMORY = null; ++RRO.seq;
    if (context.source === 'job') return deviationRepairFail(context.deviationId);
    await repairOpen({mode:'fail', scenarioKey:context.scenarioKey, stepIndex:context.stepIndex,
        jobId, dumpUrl:'/api/repair-rollouts/snapshot/' + encodeURIComponent(jobId),
        title:'Одна правка для совместимых случаев', rolloutGroup:context.chosen});
}
async function repairRolloutReuse(index) {
    const memory = RRO_MEMORY;
    if (!repairRolloutMemoryReady(memory) || memory.busy || memory.loading) return;
    const item = memory.suggestions[index];
    if (!item) return;
    memory.busy = true; memory.busyIndex = index; memory.error = '';
    repairRolloutMemoryPaint(memory);
    try {
        const data = await api('/api/repair-rollouts/' + encodeURIComponent(item.id) + '/reuse',
            {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(memory.context.chosen)});
        if (RRO_MEMORY !== memory || RRO.seq !== memory.seq) return;
        // A closed dialog stays closed; the explicitly created candidate remains resumable.
        store.set(RRO_KEY, data.id);
        if (!repairRolloutMemoryReady(memory)) return;
        RRO_MEMORY = null;
        RRO.data = data; RRO.busy = false; RRO.error = ''; RRO.selected = new Set(); RRO.trialJobs = [];
        repairRolloutPaint();
    } catch (e) {
        if (!repairRolloutMemoryReady(memory)) return;
        memory.busy = false;
        if (e.status === 404) {
            toast('Исправление больше недоступно. Выберите цель вручную.', 'bad');
            return repairRolloutManual();
        }
        memory.error = 'Исправление не подготовлено: ' + e.message;
        repairRolloutMemoryPaint(memory);
    } finally {
        if (RRO_MEMORY === memory) memory.busy = false;
    }
}
async function repairRolloutCandidate(opts, built) {
    if (built.within || built.near) throw Error('Групповая проверка пока поддерживает только цель без области поиска.');
    const selector = repairParseSel(built.selector?.args);
    if (!selector) throw Error('Нужен точный селектор элемента.');
    const data = await api('/api/repair-rollouts', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({...opts.rolloutGroup, selector})});
    store.set(RRO_KEY, data.id);
    return data;
}
async function repairRolloutOpen(id) {
    repairRolloutStopTracking();
    RRO_MEMORY = null;
    const seq = ++RRO.seq;
    RRO.error = '';
    try {
        const data = await api('/api/repair-rollouts/' + encodeURIComponent(id));
        if (seq !== RRO.seq) return;
        RRO.data = data; RRO.tracking = repairRolloutReadTracking(data);
        RRO.busy = false; RRO.selected = new Set(); RRO.trialJobs = [];
        repairRolloutPaint();
    } catch (e) { if (seq === RRO.seq) toast(e.message, 'bad'); }
}
function repairRolloutPaint() {
    repairRolloutStopTracking();
    const c = RRO.data;
    if (!c) return;
    if (!repairRolloutTrackingMatches(RRO.tracking, c)) RRO.tracking = repairRolloutReadTracking(c);
    const tracked = repairRolloutTrackingMatches(RRO.tracking, c);
    if (tracked && c.trial.job_id !== RRO.tracking.job_id)
        c.trial = {state:'pending', job_id:RRO.tracking.job_id};
    const closed = ['cancelled','applied'].includes(c.state), clean = c.trial.state === 'clean';
    const rows = c.receipt ? c.cases.filter(row => c.receipt.job_ids.includes(row.job_id))
        : clean ? c.cases : c.cases.filter(row => row.job_id === c.representative);
    const label = {compatible:'Совместим на момент проверки', unknown:'Не проверен', rejected:'Не подходит'};
    const trial = {unverified:'Исправление ещё не проверено запуском.',pending:'Проба ещё не завершена.',not_clean:'Проба не прошла чисто. Групповой запуск закрыт.',clean:'Копия проверена на одном телефоне.'};
    $('mTitle').textContent = 'Проверка исправления';
    $('mBody').innerHTML = `<div id="rroPanel" class="repair-rollout"><p>Сценарий: ${esc(c.scenario_name)} · шаг ${c.step_index + 1}.</p>
      <p class="rro-warning">Это <b>новый запуск с начала</b>. Проверьте, не произошли ли уже публикация или отправка.</p>
      ${!clean && !closed ? `<ol class="rro-stages"><li>${c.copy?'✓ ':''}Проверить экран</li><li>Провести пробу</li><li>Выбрать телефоны</li></ol>` : ''}<p role="status"><span id="rroTrialStatus">${esc(tracked ? repairRolloutTrialStatus() : trial[c.trial.state] || '')}</span> <span id="rroTrialReason">${esc(c.trial.reason || '')}</span></p>
      ${!c.copy ? `<p>${esc(t('rro.copy_hint'))}</p>` : ''}
      ${c.copy && !clean && !closed ? `<p>${esc(t('rro.trial_phone', {name: rows[0]?.name || rows[0]?.serial || ''}))}</p>` : ''}
      ${clean && !closed ? `<p>${esc(t('rro.choose_hint'))}</p>` : ''}
      ${!c.copy || clean ? `<div class="rro-cases">${rows.map(row => `<div class="rro-case"><label>${clean && !closed ? `<input type="checkbox" ${RRO.selected.has(row.job_id)?'checked':''} ${row.state !== 'compatible' || RRO.busy?'disabled':''}
        onchange="repairRolloutSelect('${esc(row.job_id)}',this.checked)">` : ''}<span><b>${esc(row.name || row.serial || row.job_id)}</b><br>${esc(label[row.state])}${row.state !== 'compatible' && row.reason ? `<small>${esc(row.reason)}</small>` : ''}</span></label>
        ${closed?'':`<button class="sm" onclick="repairRolloutAction('probe',{job_id:'${esc(row.job_id)}'})" ${RRO.busy?'disabled':''}>${esc(row.state === 'compatible' ? t('rro.recheck') : t('rro.check_screen'))}</button>`}</div>`).join('')}</div>` : ''}
      <details><summary>Условия проверки · ${c.cases.length} случаев</summary><p>Максимум 16 случаев. Совместимость требует того же приложения, версии, экрана и единственной доступной цели. Перед применением проверим снова. Проверка цели без нажатия не подтверждает результат действия. Исходный сценарий и старые запуски не меняются.</p></details>
      ${!closed && !c.copy ? `<button class="primary" onclick="repairRolloutAction('stage')" ${RRO.busy?'disabled':''}>Создать копию для пробы</button>` : ''}
      ${!closed && tracked && !clean ? `<div id="rroTrackedTrial"><p id="rroTrackingWait" role="status" hidden></p><p id="rroTrackingError" role="alert" hidden></p><button id="rroTrackingRetry" onclick="repairRolloutTrack()" hidden>Обновить результат</button>
      ${c.trial.state === 'not_clean' ? `<button class="primary" onclick="repairRolloutLaunch(false)" ${RRO.busy?'disabled':''}>Открыть новую пробу</button>` : ''}</div>` : ''}
      ${!closed && c.copy && !clean && !tracked ? `<div class="rro-actions"><button class="primary" onclick="repairRolloutLaunch(false)" ${RRO.busy?'disabled':''}>Открыть пробный запуск</button><button onclick="repairRolloutTrials()" ${RRO.busy?'disabled':''}>Найти результат пробы</button></div>
      ${RRO.trialJobs.length ? `<label>Пробный запуск<select id="rroTrialJob">${RRO.trialJobs.map(j=>`<option value="${esc(j.id)}">${esc(j.id)} · ${esc(j.status)}</option>`).join('')}</select></label><button onclick="repairRolloutAction('trial',{job_id:$('rroTrialJob').value})">Проверить результат</button>` : ''}` : ''}
      ${c.state === 'cancelled' ? `<p>Кандидат отменён.${c.copy ? ' Копия сохранена в сценариях. Уже начатую пробу это не останавливает.' : ''}</p>` : ''}
      ${c.receipt ? `<p>${esc(t('rro.selection_saved'))}</p><button class="primary" onclick="repairRolloutLaunch(true)" ${RRO.busy?'disabled':''}>${esc(t('rro.open_group'))}</button>` : ''}
      <p id="rroError" role="alert">${esc(RRO.error)}</p></div>`;
    $('mActs').innerHTML = !closed ? `<button onclick="repairRolloutAction('cancel')" ${RRO.busy?'disabled':''}>${esc(t('rro.cancel'))}</button>${clean ? `<button class="primary" onclick="repairRolloutApply()" ${!RRO.selected.size || RRO.busy?'disabled':''}>${esc(t('rro.prepare_selected', {n: RRO.selected.size}))}</button>` : ''}` : '';
    modalSheet('wide', 'repair-rollout-sheet'); openModal();
    if (tracked && !closed && !RRO.busy && c.trial.state === 'pending') repairRolloutTrack();
}
function repairRolloutSelect(id, checked) {
    if (checked) RRO.selected.add(id); else RRO.selected.delete(id);
    repairRolloutPaint();
}
async function repairRolloutAction(action, body = {}) {
    if (RRO.busy || !RRO.data) return;
    if (action === 'trial' && repairRolloutTrackingMatches(RRO.tracking, RRO.data)) return;
    const id = RRO.data.id, seq = ++RRO.seq;
    RRO.busy = true; RRO.error = ''; repairRolloutPaint();
    const panel = $('rroPanel');
    try {
        const data = await api('/api/repair-rollouts/' + encodeURIComponent(id) + '/' + action, {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify(body)});
        if (seq !== RRO.seq || RRO.data?.id !== id) return;
        RRO.data = data;
        RRO.selected = new Set([...RRO.selected].filter(jid=>data.cases.some(row=>row.job_id===jid && row.state==='compatible')));
    } catch(e) { if(seq === RRO.seq) RRO.error = e.message; }
    finally { if(seq === RRO.seq) { RRO.busy = false; if (repairRolloutAlive(panel)) repairRolloutPaint(); } }
}
function repairRolloutApply() {
    if (RRO.data?.trial.state !== 'clean') return;
    return repairRolloutAction('apply', {job_ids:[...RRO.selected]});
}
async function repairRolloutTrials() {
    if (RRO.busy || repairRolloutTrackingMatches(RRO.tracking, RRO.data)) return;
    const id = RRO.data.id, seq = ++RRO.seq, panel = $('rroPanel');
    try {
        const result = await api('/api/repair-rollouts/' + encodeURIComponent(id) + '/trial-options');
        if(seq !== RRO.seq || RRO.data?.id !== id || repairRolloutTrackingMatches(RRO.tracking, RRO.data)) return;
        RRO.trialJobs = result.jobs;
        RRO.error = result.jobs.length ? '' : 'Новых запусков этой копии на представителе пока нет.';
        if (repairRolloutAlive(panel)) repairRolloutPaint();
    } catch(e) { if(seq === RRO.seq) { RRO.error=e.message; if (repairRolloutAlive(panel)) repairRolloutPaint(); } }
}
async function repairRolloutLaunch(group) {
    if (RRO.busy || !RRO.data || (group && !RRO.data.receipt)) return;
    if (!group && repairRolloutTrackingMatches(RRO.tracking, RRO.data) && RRO.data.trial.state !== 'not_clean')
        return toast('Проба уже принята. Повторный запуск не нужен; результат доступен при открытии проверки исправления.', 'warn');
    const id = RRO.data.id, seq = ++RRO.seq, panel = $('rroPanel');
    RRO.busy = true;
    try {
        const options = await api('/api/repair-rollouts/' + encodeURIComponent(id) + '/launch?group=' + (group?'true':'false'));
        await loadScenarios(true);
        if(seq !== RRO.seq || RRO.data?.id !== id) return;
        if (repairRolloutAlive(panel)) {
            if (!group) {
                const candidate = JSON.parse(JSON.stringify(RRO.data)), expected = JSON.parse(JSON.stringify(options));
                options.onAccepted = (receipt, scope, owner) => repairRolloutAccepted(candidate, expected, receipt, scope,
                    {isCurrent:() => seq === RRO.seq && owner?.isCurrent()});
            }
            openRunDialog(options);
            $('mBody').insertAdjacentHTML('afterbegin', '<p class="rro-warning" role="note">Новый запуск исправленной копии с начала. Перед запуском проверьте исход прежних публикаций и отправок.</p>');
        }
    } catch(e) { if(seq === RRO.seq) { RRO.error=e.message; if (repairRolloutAlive(panel)) repairRolloutPaint(); } }
    finally { if(seq === RRO.seq) RRO.busy = false; }
}

function repairRolloutAlive(panel) { return !!panel && $('rroPanel') === panel && $('modal').classList.contains('on'); }
