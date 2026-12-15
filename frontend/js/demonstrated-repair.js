'use strict';

/* A recording belongs to this failed execution and this recorder session.
   No save of the source scenario, submit, hold decision or group promotion. */
const DR = {source:null, capture:null, payload:null, candidate:null, busy:false, submitted:false, seq:0, error:'', trials:[], tracking:null, watcher:null};
const DR_KEY = 'farm.demonstrated-repair.last';
const DR_API = '/api/repair-rollouts/demonstrations';

function demonstratedRepairPayload(capture, rec, recipe) {
    if (!capture || capture.owner !== rec.steps || rec.teach || rec.edit
        || !rec.steps.length || rec.steps.length > 12 || recipe.steps.length !== rec.steps.length
        || rec.steps.some(step => step.recordedSerial !== capture.source.source_serial || step.adopted
            || !Number.isInteger(step.id) || step.id < capture.minId)) {
        throw Error('Запись не принадлежит этому показу. Начните новый показ на исходном телефоне; текущие шаги сохранены в редакторе.');
    }
    const source = capture.source;
    return {id:capture.id, job_id:source.representative, source_serial:source.source_serial,
        source_revision:source.source_revision, source_bundle:source.source_bundle,
        steps:recipe.steps.map((step, index) => {
            const out = JSON.parse(JSON.stringify(step));
            // Do not mix template pixels from a new recording with source assets.
            delete out.crop;
            out.recordedSerial = rec.steps[index].recordedSerial;
            return out;
        }), expected:{text:'', package:source.context.package}};
}
function demonstratedRepairRemember() {
    store.set(DR_KEY, {source:DR.source, payload:DR.payload, candidate_id:DR.candidate?.id || '', submitted:DR.submitted, tracking:DR.tracking});
}
function demonstratedRepairEntry(opts) {
    return (opts?.mode === 'fail' && opts.jobId && !opts.rolloutGroup
        ? '<button type="button" onclick="demonstratedRepairOpen(RP.opts.jobId)">Показать правильные действия</button>' : '')
        + (store.get(DR_KEY, null)?.payload ? '<button type="button" class="sm" onclick="demonstratedRepairResume()">Продолжить показанное исправление</button>' : '');
}
function demonstratedRepairAlive(panel) {
    return !!panel && $('drPanel') === panel && $('modal')?.classList.contains('on');
}
function demonstratedRepairError(error) {
    DR.error = error.message || String(error);
    toast(DR.error, 'bad');
}
async function demonstratedRepairOpen(jobId) {
    if (DR.capture) return demonstratedRepairPending();
    if (DR.busy) return toast(t('demonstration.loading'));
    const seq = ++DR.seq, owner = $('mBody')?.firstElementChild;
    DR.busy = true;
    try {
        const source = await api(DR_API + '/source/' + encodeURIComponent(jobId));
        if (seq !== DR.seq || $('mBody')?.firstElementChild !== owner || !$('modal')?.classList.contains('on')) return;
        Object.assign(DR, {source, payload:null, candidate:null, submitted:false, error:'', trials:[], tracking:null});
        demonstratedRepairPaint();
    } catch (error) { demonstratedRepairError(error); }
    finally { DR.busy = false; }
}
async function demonstratedRepairResume() {
    if (DR.capture) return demonstratedRepairPending();
    if (DR.busy) return;
    const saved = store.get(DR_KEY, null);
    if (!saved?.payload) return toast('Сохранённого показанного исправления нет.', 'bad');
    const seq = ++DR.seq, owner = $('mBody')?.firstElementChild;
    DR.busy = true;
    try {
        const candidate = saved.candidate_id ? await api(DR_API + '/' + encodeURIComponent(saved.candidate_id)) : null;
        if (seq !== DR.seq || $('mBody')?.firstElementChild !== owner || !$('modal')?.classList.contains('on')) return;
        const tracking = demonstratedRepairTrackingMatches(saved.tracking, candidate) ? saved.tracking : null;
        Object.assign(DR, {source:saved.source, payload:saved.payload, submitted:!!saved.submitted, candidate, error:'', trials:[], tracking});
        // A server candidate can contain a different, manually checked job.
        // Reopening our receipt always verifies our exact accepted job again.
        if (tracking) candidate.trial = {state:'pending', job_id:tracking.job_id};
        demonstratedRepairPaint();
    } catch (error) { demonstratedRepairError(error); }
    finally { DR.busy = false; }
}
function demonstratedRepairJobStatus(status) {
    return ({failed:'Сбой', passed:'Завершён', running:'Выполняется', queued:'В очереди',
        held:'Ждёт решения', paused:'На паузе', cancelled:'Отменён', cancelling:'Отменяется'})[status]
        || 'Статус неизвестен';
}
function demonstratedRepairTrialMessage(candidate) {
    const trial = candidate.trial || {};
    if (trial.state === 'clean') return 'Копия проверена полным запуском на одном телефоне без вмешательства.';
    if (trial.state === 'pending') {
        if (!trial.status) return 'Проверяем результат принятого запуска. Исправление ещё не подтверждено.';
        if (trial.status === 'held') return 'Проба ждёт решения оператора. Исправление ещё не подтверждено.';
        if (trial.status === 'queued') return 'Проба в очереди. Исправление ещё не подтверждено.';
        return 'Проба выполняется. Исправление ещё не подтверждено.';
    }
    if (trial.state === 'not_clean') {
        if (trial.status === 'failed') return 'Проба завершилась ошибкой. Исправление не подтверждено.';
        if (trial.status === 'cancelled') return 'Проба отменена. Исправление не подтверждено.';
        return 'Проба не прошла проверку: нужен полный запуск без вмешательства и отклонений. Исправление не подтверждено.';
    }
    return candidate.copy ? 'Копия готова. Успешная проба ещё не подтверждена.' : 'Показ сохранён. Теперь создайте копию для пробы.';
}
function demonstratedRepairOpenTrial() {
    const id = DR.tracking?.job_id || DR.candidate?.trial?.job_id;
    if (!id) return;
    closeModal(); showRuns(); pickJob(id);
}
function demonstratedRepairPaint() {
    demonstratedRepairStopTracking();
    const c = DR.candidate, source = c || DR.source, payload = DR.payload;
    if (!source) return;
    const tracked = demonstratedRepairTrackingMatches(DR.tracking, c);
    if (tracked && c.trial?.job_id !== DR.tracking.job_id) c.trial = {state:'pending', job_id:DR.tracking.job_id};
    const clean = c?.trial?.state === 'clean';
    $('mTitle').textContent = 'Исправить шаг показом';
    $('mBody').innerHTML = `<div id="drPanel" class="repair-rollout">
      <p><b>${esc(source.scenario_name)}</b> · шаг ${source.step_index + 1} · ${esc(source.device_name || source.source_serial)}</p>
      <div id="drSetup" class="dr-setup" ${tracked || clean ? 'hidden' : ''}>
      <p>Покажите короткую последовательность вместо упавшего шага. Создадим отдельную копию сценария и проверим её на одном телефоне.</p>
      <details><summary>Исходный сбой сохранён</summary><p>${esc(source.original_error || '')}</p><p>Исходный сценарий и прежний запуск останутся в истории без изменений.</p></details>
      ${!payload && !c ? '<p class="rro-warning">Действия во время показа выполняются на телефоне. Сначала вручную верните приложение к месту сбоя. Для показа нужен пустой редактор записи: сохраните имеющийся черновик отдельно.</p>' : ''}
      ${!payload && !c && typeof REC !== 'undefined' && REC.steps?.length && S.active ? '<button type="button" class="sm" onclick="closeModal();recOpen(true)">Открыть текущий черновик</button>' : ''}
      ${payload || c ? `<p>Записано действий: ${(c?.replacement || payload.steps).length}. Они заменят один шаг; затем проверим текст результата.</p>
      <label for="drText">Какой текст должен быть на экране после исправления?</label>
      <input id="drText" maxlength="500" value="${esc(c?.expected.text || payload.expected.text)}" ${c || DR.submitted ? 'disabled' : ''} oninput="if(!DR.submitted){DR.payload.expected.text=this.value;demonstratedRepairRemember()}">
      <p class="rp-hint">Приложение: ${esc(source.context.package)}. Проверяем наличие текста; результат публикации или отправки на стороне сервиса этим не подтверждается.</p>` : ''}
      </div>
      ${c ? `<div class="dr-outcome">
        <img id="drOutcomeArt" src="assets/illustrations/farm-ready.png" width="96" height="96" alt="" ${clean ? '' : 'hidden'}>
        <div><p id="drTrialStatus" role="status" aria-live="polite">${esc(demonstratedRepairTrialMessage(c))}</p>
        <button id="drOpenTrial" type="button" class="sm" onclick="demonstratedRepairOpenTrial()" ${c.trial?.job_id ? '' : 'hidden'}>Открыть запуск</button></div>
      </div>
      <details id="drEvidence" ${tracked || clean ? '' : 'hidden'}><summary>Что проверяли</summary>
        <p>Действий вместо упавшего шага: ${c.replacement.length}. Ожидаемый текст: «${esc(c.expected.text)}».</p>
        <p>Приложение: ${esc(source.context.package)}. Проверка экрана не подтверждает результат на сервере.</p>
        <p>Исходный сценарий и прежний сбой сохранены без изменений.</p>
      </details>` : ''}
      ${c?.copy && !clean && !tracked ? '<div id="drReplaySection"><p class="rro-warning">Проба выполнит сценарий с начала, включая действия до сбоя. Проверьте прежние отправки и публикации, а также действия, выполненные во время показа.</p><label><input type="checkbox" id="drReplayAck"> Я проверил прежние действия и допускаю полный новый запуск</label></div>' : ''}
      ${DR.trials.length && !tracked ? `<div id="drManualTrial"><label for="drTrial">Запуск исправленной копии</label><select id="drTrial">${DR.trials.map(j=>`<option value="${esc(j.id)}">${esc(demonstratedRepairJobStatus(j.status))} · ${esc(j.id)}</option>`).join('')}</select><button type="button" onclick="demonstratedRepairCheckTrial()">Проверить результат пробы</button></div>` : ''}
      ${DR.error ? `<p role="alert" class="rro-warning">${esc(DR.error)}</p>` : ''}
      <p id="drTrialReason" ${c?.trial?.reason ? '' : 'hidden'}>${esc(c?.trial?.reason || '')}</p>
      ${c?.copy ? '<p id="drTrackingError" role="alert" class="rro-warning" hidden></p><button id="drTrackingRetry" type="button" onclick="demonstratedRepairTrack()" hidden>Обновить проверку этого запуска</button>' : ''}
      </div>`;
    $('mActs').innerHTML = '<button type="button" onclick="closeModal()">Закрыть</button>'
        + (!payload && !c ? '<button type="button" class="primary" onclick="demonstratedRepairRecord()">Начать показ на телефоне</button>'
        : !c ? `<button type="button" class="primary" onclick="demonstratedRepairSave()">${DR.submitted ? 'Повторить сохранение показа' : 'Сохранить показанное исправление'}</button>`
        : !c.copy ? '<button type="button" class="primary" onclick="demonstratedRepairAction(\'stage\')">Создать копию для пробы</button>'
        : tracked || clean ? ''
        : '<span id="drOrdinaryTrialActions"><button type="button" onclick="demonstratedRepairTrials()">Найти пробный запуск</button><button type="button" class="primary" onclick="demonstratedRepairLaunch()">Подготовить пробу на одном телефоне</button></span>')
        + (c?.copy ? `<button id="drVerifiedCopy" type="button" class="primary" onclick="editScenario(DR.candidate.copy.key)" ${clean ? '' : 'hidden'}>Открыть проверенную копию</button>
          <button id="drEditCopy" type="button" class="primary" onclick="editScenario(DR.candidate.copy.key)" ${c.trial?.state === 'not_clean' ? '' : 'hidden'}>Исправить копию</button>` : '');
    if ($('drPanel')) {
        $('drPanel')._drCandidateId = c?.id;
        $('drPanel')._drView = typeof S !== 'undefined' ? S.view : null;
    }
    modalSheet('wide', 'repair-rollout-sheet');
    openModal();
    if (tracked && !['clean', 'not_clean'].includes(c.trial?.state)) demonstratedRepairTrack();
}

function demonstratedRepairTrackingMatches(tracking, candidate) {
    return !!tracking && typeof tracking.job_id === 'string' && !!tracking.job_id
        && tracking.candidate_id === candidate?.id && !!candidate?.copy
        && ['key', 'revision', 'bundle'].every(key => tracking.copy?.[key] === candidate.copy[key]);
}
function demonstratedRepairTrackingStatus() {
    const panel = $('drPanel');
    if (!demonstratedRepairAlive(panel) || panel._drCandidateId !== DR.candidate?.id
        || (panel._drView !== null && panel._drView !== S.view)) return false;
    $('drTrialStatus').textContent = demonstratedRepairTrialMessage(DR.candidate);
    if ($('drOpenTrial')) $('drOpenTrial').hidden = false;
    if ($('drSetup')) $('drSetup').hidden = true;
    if ($('drEvidence')) $('drEvidence').hidden = false;
    if ($('drReplaySection')) $('drReplaySection').hidden = true;
    if ($('drOrdinaryTrialActions')) $('drOrdinaryTrialActions').hidden = true;
    if ($('drManualTrial')) $('drManualTrial').hidden = true;
    return true;
}
function demonstratedRepairStopTracking() {
    if (!DR.watcher) return;
    clearTimeout(DR.watcher.timer);
    DR.watcher.observer?.disconnect();
    DR.watcher = null;
}
function demonstratedRepairTrack() {
    demonstratedRepairStopTracking();
    const tracking = DR.tracking, panel = $('drPanel');
    if (!demonstratedRepairTrackingMatches(tracking, DR.candidate) || !demonstratedRepairAlive(panel)) return;
    const watcher = DR.watcher = {timer:null, observer:null};
    const view = typeof S !== 'undefined' ? S.view : null;
    const current = () => DR.watcher === watcher && DR.tracking === tracking
        && demonstratedRepairTrackingMatches(tracking, DR.candidate) && demonstratedRepairAlive(panel)
        && (view === null || S.view === view);
    if (typeof MutationObserver !== 'undefined') {
        watcher.observer = new MutationObserver(() => {
            if (!current() && DR.watcher === watcher) demonstratedRepairStopTracking();
        });
        watcher.observer.observe($('modal'), {attributes:true, attributeFilter:['class']});
        watcher.observer.observe($('mBody'), {childList:true});
        const viewNode = view && $('view-' + view);
        if (viewNode) watcher.observer.observe(viewNode, {attributes:true, attributeFilter:['class']});
    }
    const errorNode = $('drTrackingError'), retry = $('drTrackingRetry');
    if (errorNode) errorNode.hidden = true;
    if (retry) retry.hidden = true;
    const poll = async () => {
        if (!current()) { if (DR.watcher === watcher) demonstratedRepairStopTracking(); return; }
        try {
            const candidate = await post(DR_API + '/' + encodeURIComponent(tracking.candidate_id) + '/trial', {job_id:tracking.job_id});
            if (!current()) return;
            if (!demonstratedRepairTrackingMatches(tracking, candidate) || candidate.trial?.job_id !== tracking.job_id
                || !['pending', 'clean', 'not_clean'].includes(candidate.trial?.state)) throw Error('Ответ проверки не совпадает с этой пробой.');
            DR.candidate = candidate;
            demonstratedRepairRemember();
            $('drTrialStatus').textContent = demonstratedRepairTrialMessage(candidate);
            const reason = $('drTrialReason');
            reason.textContent = candidate.trial.reason || ''; reason.hidden = !candidate.trial.reason;
            $('drVerifiedCopy').hidden = candidate.trial.state !== 'clean';
            if ($('drOutcomeArt')) $('drOutcomeArt').hidden = candidate.trial.state !== 'clean';
            if ($('drEditCopy')) $('drEditCopy').hidden = candidate.trial.state !== 'not_clean';
            if (candidate.trial.state === 'pending') watcher.timer = setTimeout(poll, 3000);
            else demonstratedRepairStopTracking();
        } catch (error) {
            if (!current()) return;
            errorNode.textContent = 'Не удалось обновить проверку. Новый запуск не нужен: ' + error.message;
            errorNode.hidden = false; retry.hidden = false;
            demonstratedRepairStopTracking();
        } finally {
            if (!current() && DR.watcher === watcher) demonstratedRepairStopTracking();
        }
    };
    void poll();
}

function demonstratedRepairSameParams(a, b) {
    if (a === b) return true;
    if (!a || !b || typeof a !== 'object' || typeof b !== 'object' || Array.isArray(a) !== Array.isArray(b)) return false;
    const keys = Object.keys(a);
    return keys.length === Object.keys(b).length
        && keys.every(key => Object.prototype.hasOwnProperty.call(b, key) && demonstratedRepairSameParams(a[key], b[key]));
}

function demonstratedRepairAccepted(candidate, options, receipt, scope, owner) {
    if (scope.scenario !== options.scenario || scope.repeat !== 1
        || scope.serials.length !== 1 || scope.serials[0] !== candidate.source_serial
        || !demonstratedRepairSameParams(scope.params, options.params)
        || receipt?.ok !== true || !receipt.batch || receipt.jobs?.length !== 1) return false;
    const job = receipt.jobs[0];
    if (typeof job.id !== 'string' || !job.id || job.batch !== receipt.batch
        || job.scenario_key !== options.scenario || job.serial !== candidate.source_serial
        || !demonstratedRepairSameParams(job.params, options.params)) return false;
    const tracking = {candidate_id:candidate.id, job_id:job.id, copy:{...candidate.copy}};
    const saved = store.get(DR_KEY, null);
    const currentCandidate = demonstratedRepairTrackingMatches(tracking, DR.candidate);
    if (!currentCandidate) {
        // A different open candidate must not lose its form/state. The previous
        // saved draft may still own this accepted receipt, though.
        if (saved?.candidate_id === candidate.id && (!saved.tracking || saved.tracking.job_id === job.id)) {
            store.set(DR_KEY, {...saved, tracking});
        }
        return false;
    }
    // Never replace a later accepted trial with an earlier slow response.
    if ((DR.tracking && DR.tracking.job_id !== job.id)
        || (saved?.candidate_id && saved.candidate_id !== candidate.id)) return false;
    DR.tracking = tracking;
    DR.candidate.trial = {state:'pending', status:job.status, job_id:job.id};
    DR.error = ''; DR.trials = [];
    demonstratedRepairRemember();
    if (!owner?.isCurrent()) {
        if (demonstratedRepairTrackingStatus()) demonstratedRepairTrack();
        return false;
    }
    demonstratedRepairPaint();
    return true;
}
async function demonstratedRepairRecord() {
    if (DR.busy || DR.capture || !DR.source) return;
    if (REC.steps.length || REC.on || REC.teach || REC.edit) {
        return toast('Сначала сохраните или очистите текущую запись в редакторе. Она не будет заменена автоматически.', 'bad');
    }
    try {
        if (localStorage.getItem('farm.recorder.draft')) {
            return toast('Есть сохранённый черновик записи. Откройте редактор, восстановите и сохраните его либо явно удалите перед показом.', 'bad');
        }
    } catch (error) {
        return toast('Не удалось проверить сохранённый черновик. Показ не начат, чтобы не потерять запись.', 'bad');
    }
    const source = DR.source;
    const capture = {source, owner:REC.steps, minId:REC.nextId, id:crypto.randomUUID().replaceAll('-', '')};
    DR.capture = capture;
    closeModal(); openDevice(source.source_serial); recOpen(true);
    demonstratedRepairRecordingBar();
    await recStart();
}
function demonstratedRepairRecordingBar() {
    if (!DR.capture) return;
    $('drRecording')?.remove();
    const toolbar = document.createElement('div'); toolbar.id = 'drRecording'; toolbar.className = 'warn';
    toolbar.innerHTML = '<div class="dr-recording-copy"><strong>Записываем исправление шага</strong>'
        + '<details><summary>Как закончить показ</summary><p>Выполните только действия вместо одного упавшего шага: до 12 шагов записи. Не удаляйте и не переставляйте шаги до завершения показа. Если ошиблись, отмените показ и начните заново.</p></details></div>'
        + '<div class="dr-recording-actions"><button type="button" class="primary" onclick="demonstratedRepairFinish()">Показ закончен</button>'
        + '<button type="button" onclick="demonstratedRepairCancelRecording()">Отменить показ</button></div>';
    $('recBanner').insertAdjacentElement('beforebegin', toolbar);
}
function demonstratedRepairPending() {
    const capture = DR.capture;
    if (!capture) return;
    const source = capture.source, owned = capture.owner === REC.steps;
    $('mTitle').textContent = t('demonstration.pending_title');
    $('mBody').innerHTML = `<section id="drPending" class="dr-pending"><svg class="ic" aria-hidden="true"><use href="#i-phone"/></svg><div><strong>${esc(source.device_name || source.source_serial)}</strong><p>${esc(source.scenario_name || '')}</p><p>${esc(owned ? t('demonstration.pending_hint') : t('demonstration.stale_hint'))}</p></div></section>`;
    $('drPending')._capture = capture;
    $('mActs').innerHTML = `<button type="button" class="danger" onclick="demonstratedRepairPendingAction('cancel')">${esc(t('demonstration.cancel'))}</button><span class="sp"></span>${owned ? `<button type="button" class="primary" onclick="demonstratedRepairPendingAction('return')">${esc(t('demonstration.return'))}</button>` : ''}`;
    modalSheet('wide', 'repair-rollout-sheet'); openModal();
}
function demonstratedRepairPendingAction(action) {
    if (!$('drPending') || $('drPending')._capture !== DR.capture || !$('modal')?.classList.contains('on')) return;
    if (action === 'cancel') { demonstratedRepairCancelRecording(); closeModal(); return; }
    if (action !== 'return' || DR.capture.owner !== REC.steps) return;
    const serial = DR.capture.source.source_serial;
    closeModal(); openDevice(serial); recOpen(true);
    demonstratedRepairRecordingBar();
    $('drRecording')?.scrollIntoView({block:'nearest'});
    $('drRecording')?.querySelector('button')?.focus();
}
function demonstratedRepairCancelRecording() {
    if (!DR.capture) return;
    if (REC.on && DR.capture.owner === REC.steps) recPause();
    DR.capture = null;
    $('drRecording')?.remove();
    toast('Показ отменён. Записанные шаги остались в редакторе.');
}
function demonstratedRepairFinish() {
    if (!DR.capture) return;
    try {
        const payload = demonstratedRepairPayload(DR.capture, REC, recPayload({name:'Показ исправления'}));
        if (REC.on) recPause();
        DR.payload = payload;
        DR.source = DR.capture.source; DR.capture = null; DR.candidate = null; DR.submitted = false; DR.error = '';
        $('drRecording')?.remove();
        demonstratedRepairRemember(); demonstratedRepairPaint();
    } catch (error) { demonstratedRepairError(error); }
}
async function demonstratedRepairSave() {
    if (DR.busy || !DR.payload || DR.candidate) return;
    if (!DR.submitted) {
        DR.payload.expected.text = ($('drText')?.value || DR.payload.expected.text || '').trim();
        if (!DR.payload.expected.text) return toast('Укажите текст результата на экране.', 'bad');
        DR.submitted = true; if ($('drText')) $('drText').disabled = true; demonstratedRepairRemember();
    }
    const payload = JSON.parse(JSON.stringify(DR.payload)), panel = $('drPanel');
    DR.busy = true; DR.error = '';
    try {
        DR.candidate = await post(DR_API, payload);
        demonstratedRepairRemember();
    } catch (error) { DR.error = 'Не удалось подтвердить сохранение. Повтор отправит тот же показ: ' + error.message; }
    finally { DR.busy = false; if (demonstratedRepairAlive(panel)) demonstratedRepairPaint(); }
}
async function demonstratedRepairAction(action, data = {}) {
    if (DR.busy || !DR.candidate) return;
    if (action === 'trial' && demonstratedRepairTrackingMatches(DR.tracking, DR.candidate)) return;
    const panel = $('drPanel'), id = DR.candidate.id;
    let paint = true;
    DR.busy = true; DR.error = '';
    try {
        const candidate = await post(DR_API + '/' + encodeURIComponent(id) + '/' + action, data);
        if (DR.candidate?.id !== id || (action === 'trial' && demonstratedRepairTrackingMatches(DR.tracking, DR.candidate))) {
            paint = false;
            return;
        }
        DR.candidate = candidate;
        demonstratedRepairRemember();
    } catch (error) { DR.error = error.message; }
    finally { DR.busy = false; if (paint && demonstratedRepairAlive(panel)) demonstratedRepairPaint(); }
}
async function demonstratedRepairTrials() {
    if (DR.busy || !DR.candidate?.copy) return;
    if (demonstratedRepairTrackingMatches(DR.tracking, DR.candidate)) return;
    const panel = $('drPanel'); DR.busy = true;
    try {
        const result = await api(DR_API + '/' + encodeURIComponent(DR.candidate.id) + '/trial-options');
        DR.trials = result.jobs;
        DR.error = result.jobs.length ? '' : 'Запусков этой копии на исходном телефоне пока нет.';
    } catch (error) { DR.error = error.message; }
    finally { DR.busy = false; if (demonstratedRepairAlive(panel)) demonstratedRepairPaint(); }
}
function demonstratedRepairCheckTrial() {
    if (demonstratedRepairTrackingMatches(DR.tracking, DR.candidate)) return;
    const id = $('drTrial')?.value;
    if (id) return demonstratedRepairAction('trial', {job_id:id});
}
async function demonstratedRepairLaunch() {
    if (DR.busy || !DR.candidate?.copy) return;
    if (demonstratedRepairTrackingMatches(DR.tracking, DR.candidate)) {
        demonstratedRepairTrackingStatus();
        return;
    }
    if (!$('drReplayAck')?.checked) return toast('Подтвердите проверку прежних действий перед полным новым запуском.', 'bad');
    const panel = $('drPanel'), candidate = DR.candidate; DR.busy = true;
    try {
        const options = await post(DR_API + '/' + encodeURIComponent(candidate.id) + '/launch', {replay_acknowledged:true});
        await loadScenarios(true);
        if (!demonstratedRepairAlive(panel) || DR.candidate !== candidate) return;
        const expected = JSON.parse(JSON.stringify(options));
        openRunDialog({...options, onAccepted:(receipt, scope, owner) => demonstratedRepairAccepted(candidate, expected, receipt, scope, owner)});
        $('mBody').insertAdjacentHTML('afterbegin', '<p class="rro-warning">Для этой пробы выбран один исходный телефон. Оставьте его и один повтор: изменение устройств создаст обычный запуск и не подтвердит исправление на исходном телефоне. Сценарий начнётся заново; прежний сбой останется в истории.</p>');
    } catch (error) { DR.error = error.message; if (demonstratedRepairAlive(panel)) demonstratedRepairPaint(); }
    finally { DR.busy = false; }
}
