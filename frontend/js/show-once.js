/* One workflow over the recorder and the ordinary strict run engine. */
const SHOW_ONCE_KEY = 'farm.show-once.v1';
const SO = {draft: null, busy: false, timer: null, error: '', local: null, generation: 0};

function showOnceLocked(draft = SO.draft) {
    return ['running', 'verified', 'unknown'].includes(draft?.proof?.state);
}

function showOnceSource(steps) {
    const sources = [...new Set(steps.map(step => step.recordedSerial).filter(Boolean))];
    return sources.length === 1 && !steps.some(step => step.adopted) ? sources[0] : '';
}
function showOnceRemember() {
    if (!SO.draft) return;
    try {
        localStorage.setItem(SHOW_ONCE_KEY, JSON.stringify({id: SO.draft.id,
            expected: SO.draft.expected, target_serial: SO.draft.target_serial, name: SO.draft.name}));
    } catch (_) {
        SO.error = 'Браузер не сохранил последние поля. Оставьте окно открытым и запустите проверку, чтобы сохранить их на сервере.';
    }
}
function showOnceLocal() {
    try { return JSON.parse(localStorage.getItem(SHOW_ONCE_KEY) || 'null'); } catch (_) { return null; }
}
function showOncePhone(serial) {
    const device = S.devices.find(d => d.serial === serial);
    return device ? (device.name || device.model || serial) : serial;
}
function showOnceError(error) {
    SO.error = showOnceErrorMessage(error);
    const el = $('soError');
    if (el) { el.textContent = SO.error; el.hidden = false; }
    else toast(SO.error, 'bad');
}
function showOnceCapacityRefusal(error) {
    let detail = error.body?.detail;
    if (!detail) try { detail = JSON.parse(error.message); } catch (_) {}
    return error.status === 429 && detail?.code === 'queue_capacity_exceeded'
        && detail.submission_state === 'not_enqueued' && !detail.command_consumed && !error.command_consumed;
}
function showOnceErrorMessage(error) {
    if (typeof rdCommandErrorMessage === 'function') return rdCommandErrorMessage(error);
    return showOnceCapacityRefusal(error)
        ? 'Очередь заполнена. Проверка не запущена. Дождитесь завершения задач и повторите проверку.'
        : error.message || String(error);
}
function showOnceStart() {
    if (REC.steps.length) return showOnceOpen();
    pickPhone('На каком телефоне показать действия?', serial => {
        closeModal(); openDevice(serial); recOpen(true); recStart();
        recBanner('Покажите действия на этом телефоне. Затем нажмите «Проверить на другом телефоне».');
    }, true);
}
async function showOnceOpen(resume = false) {
    if (SO.busy) return;
    ++SO.generation;
    clearTimeout(SO.timer);
    const owner = $('mBody')?.firstElementChild, modal = $('modal');
    const wasOpen = modal?.classList.contains('on');
    SO.busy = true; SO.error = '';
    try {
        const remembered = showOnceLocal();
        if (resume || !REC.steps.length) {
            if (!remembered?.id) throw Error('Сначала запишите действия на телефоне. Затем нажмите «Проверить на другом телефоне».');
            SO.draft = await api('/api/show-once/' + remembered.id);
            if (!showOnceLocked()) {
                Object.assign(SO.draft, {expected: remembered.expected || SO.draft.expected,
                    target_serial: remembered.target_serial || SO.draft.target_serial, name: remembered.name || SO.draft.name});
            }
        } else {
            if (REC.teach) throw Error('Сначала завершите обучение автозакрытию.');
            const source = showOnceSource(REC.steps);
            if (!source) throw Error('Телефон исходной записи неизвестен или действия записаны на разных телефонах. Сделайте новую запись на одном телефоне.');
            if (REC.on) recPause();
            if (typeof blockEmptyCheck === 'function' && !blockEmptyCheck()) return;
            const recipe = recPayload(REC.edit?.meta || {name: 'Записанный сценарий', watch_popups: true, human: true});
            const old = remembered?.id ? await api('/api/show-once/' + remembered.id) : null;
            if (old && old.source_serial === source && JSON.stringify(old.recipe) === JSON.stringify(recipe)) {
                SO.draft = old;
                if (!showOnceLocked(old)) Object.assign(SO.draft,
                    {expected: remembered.expected || old.expected, target_serial: remembered.target_serial || old.target_serial, name: remembered.name || old.name});
            } else {
                SO.draft = await post('/api/show-once', {source_serial: source, recipe, name: recipe.meta.name});
                SO.draft.expected.package = REC.steps.find(step => ['launch_app', 'ensure_app'].includes(step.kind))?.args?.package || '';
            }
        }
        showOnceRemember();
        if ($('mBody')?.firstElementChild === owner && modal?.classList.contains('on') === wasOpen) {
            showOnceRender(); openModal();
        }
        showOncePoll();
    } catch (error) { showOnceError(error); }
    finally { SO.busy = false; }
}
function showOnceInput(field, value) {
    if (SO.busy || !SO.draft || showOnceLocked()) return;
    if (['text', 'package', 'mode'].includes(field)) SO.draft.expected[field] = value;
    else if (field === 'before_step') {
        if (value === '') delete SO.draft.expected.before_step;
        else SO.draft.expected.before_step = Number(value);
    }
    else SO.draft[field] = value;
    if (field === 'mode' && value !== 'appears') delete SO.draft.expected.before_step;
    SO.draft.proof = {state: 'draft', verified: false};
    showOnceRemember();
    if (field === 'mode' || field === 'package') {
        const boundary = $('soBoundary');
        if (boundary) { boundary.hidden = SO.draft.expected.mode !== 'appears'; boundary.innerHTML = showOnceBoundary(SO.draft); }
    }
}
function showOnceAppearanceAvailable(draft) {
    return !draft.recipe.steps.some(step => ['loop', 'chance', 'until', 'if_seen', 'if_phone', 'branch', 'call', 'finish', 'budget'].includes(step.kind));
}
function showOnceBoundary(draft) {
    const actions = ['click', 'tap', 'double_tap', 'long_tap', 'swipe', 'type', 'key'];
    const choices = draft.recipe.steps.map((step, index) => ({step, index})).filter(({step, index}) =>
        actions.includes(step.kind) && draft.recipe.steps.slice(0, index).some(prior =>
            prior.kind === 'launch_app' && !prior.param && prior.args?.package === draft.expected.package.trim()));
    return `<label for="soBeforeStep">Перед каким действием текста ещё нет?</label>
      <select id="soBeforeStep" ${draft.expected.mode === 'appears' ? 'required' : ''} aria-describedby="soBoundaryHint" onchange="showOnceInput('before_step',this.value)">
        <option value="">Выберите действие</option>${choices.map(({step, index}) => `<option value="${index}" ${draft.expected.before_step === index ? 'selected' : ''}>${index + 1}. ${esc(typeof recLabel === 'function' ? recLabel(step) : step.note || step.kind)}</option>`).join('')}
      </select><small id="soBoundaryHint">Перед действием проверим отсутствие текста в приложении, в конце — его наличие.${choices.length ? '' : ' Добавьте в запись открытие этого приложения и действие после него.'}</small>`;
}
function showOnceRender() {
    const d = SO.draft;
    if (!d) return;
    const running = d.proof?.state === 'running', verified = d.proof?.verified;
    const unknown = d.proof?.state === 'unknown';
    const locked = running || verified || unknown;
    const tone = verified ? 'verified' : running ? 'running'
        : ['failed', 'unverified'].includes(d.proof?.state) ? 'failed'
        : ['changed', 'unknown'].includes(d.proof?.state) ? 'warning' : 'neutral';
    const mode = (locked ? d.result_contract?.mode || d.proof?.result_check : d.expected.mode) || 'present';
    const beforeStep = locked ? d.result_contract?.before_step ?? d.expected.before_step : d.expected.before_step;
    const phones = S.devices.filter(p => p.serial !== d.source_serial && p.online && !S.hidden?.has(p.serial));
    $('mTitle').textContent = 'Покажи один раз';
    $('mBody').innerHTML = `<div id="showOnce" class="show-once">
      <div class="so-route"><div><span>Записано на</span> <strong>${esc(showOncePhone(d.source_serial))}</strong></div>
      <div><span>${esc(verified ? t('so.checked_on') : t('so.check_on'))}</span> <strong>${esc(d.target_serial ? showOncePhone(d.target_serial) : 'другом телефоне')}</strong></div>
      <small>Полный запуск без вмешательства</small></div>
      <div id="soStatus" role="status" class="so-status so-${tone}">${esc(d.proof?.message || (verified ? 'Наличие текста в конце записи проверено. Новое появление не проверялось.' : t('so.ready')))}</div>
      ${locked ? `<dl class="so-result"><div><dt>${esc(t('so.scenario'))}</dt><dd>${esc(d.name)}</dd></div><div><dt>${esc(t('so.expected'))}</dt><dd>${esc(d.expected.text)}</dd></div><div><dt>${esc(t('so.application'))}</dt><dd>${esc(d.expected.package)}</dd></div><div><dt>Что проверяем</dt><dd>${mode === 'appears' ? `Перед действием ${Number(beforeStep) + 1} текста нет; в конце записи он есть` : 'Наличие текста в конце записи'}</dd></div></dl>` : `<form id="showOnceForm" onsubmit="event.preventDefault();showOnceRun()">
        <label for="soName">Название сценария</label><input id="soName" maxlength="120" value="${esc(d.name)}" ${locked ? 'disabled' : ''} oninput="showOnceInput('name',this.value)">
        <label for="soText">Текст ожидаемого результата на экране</label><input id="soText" required maxlength="500" value="${esc(d.expected.text)}" ${locked ? 'disabled' : ''} placeholder="Например, Изменения сохранены" oninput="showOnceInput('text',this.value)">
        <label for="soPackage">Приложение результата</label><input id="soPackage" required maxlength="500" value="${esc(d.expected.package)}" ${locked ? 'disabled' : ''} placeholder="com.example.app" spellcheck="false" aria-describedby="soPackageHint" oninput="showOnceInput('package',this.value)">
        <small id="soPackageHint">Пакет приложения, где проверяем текст.</small>
        <label for="soMode">Что проверяем</label><select id="soMode" aria-describedby="soModeHint" onchange="showOnceInput('mode',this.value)">
          <option value="present" ${mode === 'present' ? 'selected' : ''}>Текст есть в конце записи</option>
          <option value="appears" ${mode === 'appears' ? 'selected' : ''} ${showOnceAppearanceAvailable(d) ? '' : 'disabled'}>Появление текста после действия</option>
        </select><small id="soModeHint">Наличие допускает уже существующий текст.${showOnceAppearanceAvailable(d) ? '' : ' Появление доступно только для линейной записи.'}</small>
        <div id="soBoundary" ${mode === 'appears' ? '' : 'hidden'}>${showOnceBoundary(d)}</div>
        <label for="soTarget">Второй телефон</label><select id="soTarget" required ${locked ? 'disabled' : ''} onchange="showOnceInput('target_serial',this.value)">
          <option value="">Выберите другой телефон</option>${d.target_serial && !phones.some(p => p.serial === d.target_serial) ? `<option value="${esc(d.target_serial)}" selected>${esc(showOncePhone(d.target_serial))} · не в сети</option>` : ''}${phones.map(p => `<option value="${esc(p.serial)}" ${d.target_serial === p.serial ? 'selected' : ''}>${esc(showOncePhone(p.serial))}</option>`).join('')}</select>
        ${!phones.length && !locked ? '<p class="so-notice">Нужен второй телефон. Черновик сохранён.</p>' : ''}
      </form>`}
      <small>Проверка экрана не подтверждает операцию на сервере приложения.</small>
      ${d.proof?.job?.error ? `<details class="so-error-details"><summary>Подробности остановки</summary><p>${esc(d.proof.job.error)}</p></details>` : ''}
      ${d.job_id ? `<p><a href="/api/jobs/${encodeURIComponent(d.job_id)}/report.html" target="_blank" rel="noopener">Открыть отчёт проверки</a></p>` : ''}
      <p id="soError" role="alert" ${SO.error ? '' : 'hidden'}>${esc(SO.error)}</p>
      ${running ? `<small>${esc(t('so.close_hint'))}</small>` : ''}
    </div>`;
    $('mActs').innerHTML = '<button type="button" class="sm" onclick="closeModal()">Закрыть</button><span class="sp"></span>' +
      (verified ? '<button type="button" class="primary" onclick="showOnceFinish()">Открыть проверенный сценарий</button>'
      : unknown ? '<button type="button" class="primary" onclick="showOnceOpen(true)">Обновить статус</button>'
      : running ? '<button type="button" class="primary" disabled>Проверка идёт…</button>'
      : !phones.length ? '<button type="button" class="primary" onclick="showOnceRefreshPhones()">Обновить телефоны</button>'
      : '<button type="submit" form="showOnceForm" id="soRun" class="primary">Проверить на другом телефоне</button>');
}
async function showOnceRefreshPhones() {
    try { if (typeof pollDevices === 'function') await pollDevices(); showOnceRender(); }
    catch (error) { showOnceError(error); }
}
async function showOnceRun() {
    if (SO.busy || !SO.draft || showOnceLocked()) return;
    if (!SO.draft.expected.text.trim() || !SO.draft.expected.package.trim() || !SO.draft.target_serial)
        return showOnceError(Error('Укажите ожидаемый текст, приложение и второй телефон.'));
    if (SO.draft.target_serial === SO.draft.source_serial) return showOnceError(Error('Выберите другой телефон, не телефон записи.'));
    if (SO.draft.expected.mode === 'appears' && !Number.isInteger(SO.draft.expected.before_step))
        return showOnceError(Error('Выберите действие, перед которым проверяется отсутствие текста.'));
    SO.busy = true; SO.error = '';
    const id = SO.draft.id, generation = SO.generation;
    const panel = $('showOnce');
    const edits = {expected: {...SO.draft.expected}, target_serial: SO.draft.target_serial, name: SO.draft.name};
    const fields = [...($('showOnceForm')?.querySelectorAll('input,select') || [])];
    fields.forEach(field => { field.disabled = true; });
    const button = $('soRun'); if (button) { button.disabled = true; button.textContent = 'Сохраняем и проверяем готовность…'; }
    try {
        const saved = await api('/api/show-once/' + id, {method: 'PUT', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({revision: SO.draft.revision, expected: SO.draft.expected,
                target_serial: SO.draft.target_serial, name: SO.draft.name})});
        if (SO.draft?.id !== id || SO.generation !== generation) return;
        SO.draft = saved;
        showOnceRemember();
        const started = await post('/api/show-once/' + id + '/run', {});
        if (SO.draft?.id !== id || SO.generation !== generation) return;
        SO.draft = started;
        showOnceRemember();
        if (panel && $('showOnce') === panel) showOnceRender();
        showOncePoll();
        if (window.pollJobs) pollJobs();
    } catch (error) {
        if (SO.draft?.id !== id || SO.generation !== generation) return;
        SO.error = showOnceErrorMessage(error);
        if (showOnceCapacityRefusal(error)) {
            Object.assign(SO.draft, edits);
            showOnceRemember();
            if (panel && $('showOnce') === panel) showOnceRender();
            return;
        }
        try {
            const current = await api('/api/show-once/' + id);
            if (SO.draft?.id !== id || SO.generation !== generation) return;
            SO.draft = showOnceLocked(current) ? current : Object.assign(current, edits);
        } catch (_) {
            if (SO.draft?.id !== id || SO.generation !== generation) return;
            SO.draft.proof = {state: 'unknown', verified: false, message: t('so.status_unknown')};
        }
        showOnceRemember();
        if (panel && $('showOnce') === panel) showOnceRender();
        showOncePoll();
    }
    finally { SO.busy = false; fields.forEach(field => { if (field.isConnected) field.disabled = showOnceLocked(); }); if (button?.isConnected) { button.disabled = showOnceLocked(); button.textContent = 'Проверить на другом телефоне'; } }
}
function showOncePoll() {
    clearTimeout(SO.timer);
    if (!SO.draft || SO.draft.proof?.state !== 'running') return;
    const id = SO.draft.id, generation = SO.generation;
    SO.timer = setTimeout(async () => {
        if (!SO.draft || SO.draft.id !== id) return;
        try {
            const draft = await api('/api/show-once/' + id);
            if (SO.draft?.id !== id || SO.generation !== generation) return;
            SO.draft = draft;
            showOnceRemember();
            if ($('showOnce')) showOnceRender();
        } catch (error) { if (SO.draft?.id !== id || SO.generation !== generation) return; if ($('showOnce')) showOnceError(Error('Не удалось обновить проверку. Повторяем запрос; черновик сохранён.')); }
        showOncePoll();
    }, 1800);
}
async function showOnceFinish() {
    closeModal();
    await loadScenarios(true);
    showView('scen'); pickScenario(SO.draft.scenario_key);
}
