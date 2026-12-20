/* Окно запуска — единственная точка запуска сценария на ферме.

   Раньше запускали из трёх мест тремя кодами: панель фермы (select +
   «Повторов»), «Сценарии» (параметры + «Повторов») и «По группам». Здесь
   всё сразу: сценарий, параметры, кто запускает, и — главное — сводка
   готовности до нажатия: «38 готовы · 2 без аккаунта VK». Без неё о
   нехватке аккаунта узнавали по сорока упавшим задачам.

   Проверка в конструкторе (один телефон, с шага, медленно) — другая
   задача и живёт в steptools.js. */

const RD_LAST_KEY = 'farm.run.last';
const RD_COMMAND_KEY = 'farm.run.pending-command.v1';
const RD_PREFLIGHT_DEBOUNCE_MS = 150;
const RD_PARAMETER_SETS_KEY = 'farm.run.parameter-sets.v1:';

const RD_STATUS = {
    ready: ['готовы', 'ok'],
    login: ['нужен вход — запустятся', 'warn'],
    busy: ['заняты — встанут в очередь', 'busy'],
    no_account: ['без аккаунта', 'bad'],
    banned: ['аккаунт в бане', 'bad'],
    offline: ['не в сети', 'off'],
    resting: [t('run.device_resting'), 'warn'],
    disabled: [t('run.device_disabled'), 'off'],
    power_unknown: ['заряд и температура не проверены', 'warn'],
};
/* Кого запускаем: занятые встают в очередь, «нужен вход» — пробуем. */
const RD_RUNNABLE = new Set(['ready', 'busy', 'login']);

const RD = window.RD = {mode: 'devices', who: 'phones', picked: new Set(), query: '',
    group: '', tag: '', check: null, checkKey: null, submitting: false, timer: null, seq: 0,
    suggestion: null, suggestSeq: 0, suggestBusy: false, suggestChecking: false,
    recipientEditor: true, flowStartStep: 0,
    autobindRequests: new Set(), parameterSet: '', parameterSetReview: false,
    parameterSetSchema: '', parameterSetEditor: false, parameterSetName: ''};

function rdGroups() {
    return [...new Set(S.devices.map(d => d.group).filter(Boolean))].sort();
}

function rdTags() {
    return [...new Set(S.devices.flatMap(d => d.tags || []))].sort((a, b) => a.localeCompare(b, 'ru'));
}

function rdLabBlocked(device) {
    return !!(device?.lab_only || device?.lab_state_error);
}

function rdOnline(list) {
    return [...new Set(list.filter(d => d.online && !rdLabBlocked(d) && !S.hidden.has(d.serial)).map(d => d.serial))];
}

function rdTargets() {
    if (RD.who === 'phones') {
        const selected = rdOnline(S.devices.filter(d => RD.picked.has(d.serial)));
        if (RD.suggestion && RD.suggestion.serials.length === selected.length
            && RD.suggestion.serials.every(serial => selected.includes(serial))) return RD.suggestion.serials.slice();
        return selected;
    }
    if (RD.who === 'group') return rdOnline(S.devices.filter(d => d.group === RD.group));
    if (RD.who === 'tag') return rdOnline(S.devices.filter(d => (d.tags || []).includes(RD.tag)));
    return rdOnline(S.devices);
}

function rdScenario() {
    return S.scenarios.find(s => s.key === ($('rdScen') || {}).value);
}

/* Browser presets intentionally exclude unrestricted text and account data.
   This is schema compatibility, not a claim that scenario code is verified. */
function rdPresetHash(value) {
    const text = JSON.stringify(value);
    let hash = 2166136261;
    for (let i = 0; i < text.length; i++) hash = Math.imul(hash ^ text.charCodeAt(i), 16777619);
    return (hash >>> 0).toString(16);
}

function rdPresetSecretText(value) {
    return /(?:sk-(?:proj-)?[\w-]{12,}|bearer\s+\S+|eyJ[\w-]+\.[\w-]+\.[\w-]+|-----BEGIN[\s\S]*PRIVATE KEY|\{\{?\s*(?:account|accounts)\b|(?:password|token|secret|api[_-]?key)\s*[:=])/i.test(String(value));
}

function rdPresetFields(sc) {
    return Object.entries(sc?.params || {}).sort(([a], [b]) => a.localeCompare(b)).map(([name, raw]) => {
        const spec = raw && typeof raw === 'object' ? raw : {default: raw};
        const privateField = spec.secret || spec.sensitive || spec.private || spec.persist === false
            || /password|passwd|passphrase|secret|token|credential|api.?key|private.?key|cookie|session|auth|login|account|otp|парол|секрет|токен|ключ|аккаунт|логин|авторизац|(?:^|[\s_-])(?:pin|code|key|pass)(?:$|[\s_-])/i
                .test([name, spec.type, spec.label, spec.help].filter(Boolean).join(' '));
        const kind = privateField ? '' : Array.isArray(spec.options) ? 'option'
            : spec.type === 'bool' || typeof spec.default === 'boolean' ? 'bool'
            : spec.type === 'number' || typeof spec.default === 'number' ? 'number' : '';
        // No default value or unrestricted text is persisted, even as part of
        // the schema. Private fields contribute only their name and exclusion.
        const shape = kind ? {kind, label: spec.label || name, min: spec.min ?? null, max: spec.max ?? null,
            required: !!spec.required, options: kind === 'option' ? spec.options.filter(v =>
                ['number', 'boolean', 'string'].includes(typeof v) && !rdPresetSecretText(v)) : null} : {kind: 'excluded'};
        return {name, spec, kind, signature: rdPresetHash(shape)};
    });
}

function rdPresetSchema(sc) {
    return rdPresetHash(rdPresetFields(sc).map(field => [field.name, field.signature]));
}

function rdPresetValue(field, value) {
    if (!field.kind || value == null || rdPresetSecretText(value)) return undefined;
    if (field.kind === 'number') {
        if (value === '' || !['number', 'string'].includes(typeof value)) return undefined;
        const number = Number(value);
        if (!Number.isFinite(number) || (field.spec.min != null && number < field.spec.min)
            || (field.spec.max != null && number > field.spec.max)) return undefined;
        return number;
    }
    if (field.kind === 'bool') return typeof value === 'boolean' ? value : undefined;
    if (!['number', 'boolean', 'string'].includes(typeof value) || String(value).length > 120) return undefined;
    return field.spec.options.some(option => option === value) ? value : undefined;
}

function rdPresetCapture(sc, values) {
    const fields = Object.create(null);
    for (const field of rdPresetFields(sc)) {
        const value = rdPresetValue(field, values[field.name]);
        if (value !== undefined) fields[field.name] = {value, signature: field.signature};
    }
    return {schema: rdPresetSchema(sc), fields};
}

function rdPresetCompatibility(sc, preset) {
    const values = Object.create(null);
    for (const field of rdPresetFields(sc)) {
        const saved = preset.fields?.[field.name];
        if (!saved || saved.signature !== field.signature) continue;
        const value = rdPresetValue(field, saved.value);
        if (value !== undefined) values[field.name] = value;
    }
    return {stale: preset.schema !== rdPresetSchema(sc), values,
        ignored: Object.keys(preset.fields || {}).length - Object.keys(values).length};
}

function rdPresetKey(sc) {
    return RD_PARAMETER_SETS_KEY + encodeURIComponent(sc.key);
}

function rdPresetList(sc) {
    const list = store.get(rdPresetKey(sc), []);
    return Array.isArray(list) ? list.filter(p => p && typeof p.id === 'string' && typeof p.name === 'string'
        && p.name.length <= 48 && p.fields && typeof p.fields === 'object' && !Array.isArray(p.fields)).slice(0, 24) : [];
}

function rdPresetWrite(sc, list) {
    store.set(rdPresetKey(sc), list);
    return JSON.stringify(store.get(rdPresetKey(sc), null)) === JSON.stringify(list);
}

function rdPresetsRender(message = '', error = false) {
    const box = $('rdPresets'), sc = rdScenario();
    if (!box || !sc) return;
    const list = rdPresetList(sc), canSave = rdPresetFields(sc).some(field => field.kind);
    box.hidden = !list.length && !canSave;
    if ($('rdFlowPresets')) $('rdFlowPresets').hidden = box.hidden;
    if (box.hidden) { box.innerHTML = ''; return; }
    const selected = list.find(p => p.id === RD.parameterSet), check = selected && rdPresetCompatibility(sc, selected);
    box.innerHTML = `<div class="rd-presets-bar">
        ${list.length ? `<label for="rdPresetChoice">Набор параметров</label><select id="rdPresetChoice" onchange="rdPresetChoose(this.value)"><option value="">Текущие значения</option>${list.map(p =>
            `<option value="${esc(p.id)}" ${p.id === RD.parameterSet ? 'selected' : ''}>${esc(p.name)}${rdPresetCompatibility(sc, p).stale ? ' · проверить' : ''}</option>`).join('')}</select>` : '<span>Наборы параметров</span>'}
        ${canSave ? '<button type="button" class="sm ghost" onclick="rdPresetEditor()">Сохранить набор</button>' : ''}
        ${selected ? '<button type="button" class="sm ghost danger" onclick="rdPresetDelete()" aria-label="Удалить выбранный набор" title="Удалить набор"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg></button>' : ''}
      </div>
      ${selected && RD.parameterSetReview ? `<div class="rd-preset-review" role="status"><p>Поля сценария изменились. Совпадает: ${Object.keys(check.values).length}. Изменённые значения не подставлены.</p>
        ${Object.keys(check.values).length ? '<button type="button" class="sm" onclick="rdPresetApply()">Применить совпавшие поля</button>' : ''}
        <button type="button" class="sm ghost" onclick="rdPresetChoose('')">Оставить текущие значения</button></div>` : ''}
      ${RD.parameterSetEditor ? `<div class="rd-preset-save"><label for="rdPresetName">Название набора</label><div><input id="rdPresetName" maxlength="48" value="${esc(RD.parameterSetName || '')}" placeholder="Например, короткая проверка" oninput="RD.parameterSetName=this.value" onkeydown="if(event.key==='Enter'){event.preventDefault();rdPresetSave()}">
        <button type="button" class="sm" onclick="rdPresetSave()">Сохранить</button><button type="button" class="sm ghost" onclick="rdPresetEditor(false)">Отмена</button></div>
        <p>В этом браузере сохранятся числа, переключатели и варианты из списков. Текст и данные аккаунтов не сохраняются.</p></div>` : ''}
      ${message ? `<p class="rd-preset-message${error ? ' bad' : ''}" role="${error ? 'alert' : 'status'}">${esc(message)}</p>` : ''}`;
}

function rdPresetEditor(open = true) {
    if (RD.submitting) return;
    RD.parameterSetEditor = open;
    RD.parameterSetName = '';
    rdPresetsRender();
    if (open) $('rdPresetName')?.focus();
}

function rdPresetChoose(id) {
    if (RD.submitting) return;
    const sc = rdScenario(), preset = rdPresetList(sc).find(p => p.id === id);
    RD.parameterSet = preset ? id : '';
    RD.parameterSetReview = !!preset && rdPresetCompatibility(sc, preset).stale;
    RD.parameterSetSchema = rdPresetSchema(sc);
    RD.parameterSetEditor = false;
    if (preset && !RD.parameterSetReview) return rdPresetApply();
    rdPresetsRender();
    rdRenderCheck();
}

function rdPresetApply() {
    if (RD.submitting) return;
    const sc = rdScenario(), preset = rdPresetList(sc).find(p => p.id === RD.parameterSet);
    if (!preset) return;
    const check = rdPresetCompatibility(sc, preset);
    const current = paramsRead(sc, 'rd_');
    // paramsRead historically converts the literal strings "true" / "false"
    // everywhere. Selecting a numeric preset must not rewrite a text field.
    for (const [name, raw] of Object.entries(sc.params || {})) {
        const spec = raw && typeof raw === 'object' ? raw : {default: raw}, el = $('rd_' + name);
        if (el && !spec.options && !['bool', 'number'].includes(spec.type)
            && !['boolean', 'number'].includes(typeof spec.default)) current[name] = el.value;
    }
    $('rdParams').innerHTML = paramsFormHtml(sc, {...current, ...check.values}, 'rd_');
    RD.parameterSetReview = false;
    RD.parameterSetSchema = rdPresetSchema(sc);
    rdPresetsRender(`Применено полей: ${Object.keys(check.values).length}.${check.ignored ? ` Пропущено: ${check.ignored}.` : ''} Текстовые поля проверьте отдельно.`);
    rdReadinessChanged();
}

function rdPresetSave() {
    if (RD.submitting) return;
    const sc = rdScenario(), name = ($('rdPresetName')?.value || '').trim(), list = rdPresetList(sc);
    RD.parameterSetName = name;
    if (!name || name.length > 48 || rdPresetSecretText(name)) return rdPresetsRender('Введите короткое название без секретов.', true);
    if (list.some(p => p.name.toLocaleLowerCase() === name.toLocaleLowerCase())) return rdPresetsRender('Такое название уже есть. Выберите другое.', true);
    if (list.length >= 24) return rdPresetsRender('Сохранено 24 набора. Удалите ненужный перед добавлением.', true);
    const data = rdPresetCapture(sc, paramsRead(sc, 'rd_'));
    if (!Object.keys(data.fields).length) return rdPresetsRender('В форме нет значений, которые можно сохранить в набор.', true);
    const preset = {id: Date.now().toString(36) + Math.random().toString(36).slice(2, 8), name, ...data};
    if (!rdPresetWrite(sc, [...list, preset])) return rdPresetsRender('Браузер не сохранил набор. Проверьте доступ к локальному хранилищу.', true);
    RD.parameterSet = preset.id; RD.parameterSetSchema = data.schema;
    RD.parameterSetReview = false; RD.parameterSetEditor = false;
    rdPresetsRender('Набор сохранён в этом браузере. Текст и данные аккаунтов не сохранялись.');
    rdRenderCheck();
}

function rdPresetDelete() {
    if (RD.submitting) return;
    const sc = rdScenario(), list = rdPresetList(sc).filter(p => p.id !== RD.parameterSet);
    if (!rdPresetWrite(sc, list)) return rdPresetsRender('Не удалось удалить набор из хранилища.', true);
    RD.parameterSet = ''; RD.parameterSetReview = false;
    rdPresetsRender('Набор удалён. Значения в форме остались.');
    rdRenderCheck();
}

function rdPresetReady() {
    if (!RD.parameterSet) return true;
    const sc = rdScenario();
    if (RD.parameterSetSchema !== rdPresetSchema(sc)) {
        RD.parameterSetReview = true;
        RD.parameterSetSchema = rdPresetSchema(sc);
        $('rdParams').innerHTML = paramsFormHtml(sc, null, 'rd_');
        rdPresetsRender('Схема изменилась. Поля сброшены к текущим значениям по умолчанию; проверьте набор снова.', true);
    }
    if (RD.parameterSetReview) { rdRenderCheck(); return false; }
    return true;
}

/* ------------------------------------------------------------- открыть */

/* Presentation only: keep the original controls and their async owners alive. */
function rdFlowShow(step, focus = true) {
    if (!RD.flow || RD.submitting || !$('rdFlowPanel0')) return;
    if (rdUnconfirmedCommand() && !$('rdScen')?._rdRetryCommand) step = 2;
    step = Math.max(RD.flowStartStep || 0, Math.min(2, step));
    if (step !== 2) rdAdviceClose();
    if (RD.combined && step === 1) step = 0;
    RD.flowStep = step;
    for (let i = 0; i < 3; i++) {
        $('rdFlowPanel' + i).hidden = i !== step && !(RD.combined && i === 1 && step === 0);
        $('rdFlowMark' + i)?.setAttribute('aria-current', i === step ? 'step' : 'false');
    }
    const prepare = step === 0 && $('rdScen')?._rdOnPrepare;
    $('rdFlowBack').hidden = !prepare && step <= (RD.flowStartStep || 0);
    $('rdFlowBack').textContent = prepare ? t('runflow.prepare')
        : step === 1 && !Object.keys(rdScenario()?.params || {}).length ? t('runflow.change_scenario') : t('runflow.back');
    $('rdFlowNext').hidden = step === 2;
    $('rdGo').hidden = step !== 2;
    $('rdFlowNext').textContent = step === 0 && !RD.combined ? t('runflow.to_phones') : t('runflow.to_review');
    if (step === 2) rdFlowSummary();
    if (typeof runEstimateRefresh === 'function') runEstimateRefresh();
    if (focus) {
        if ($('mBody')) $('mBody').scrollTop = 0;
        $('rdFlowTitle' + step)?.focus({preventScroll: true});
    }
}

function rdFlowBack() {
    if (!RD.flow || RD.submitting) return;
    if (RD.flowStep > 0) return rdFlowShow(RD.flowStep - 1);
    const prepare = $('rdScen')?._rdOnPrepare;
    if (!prepare || rdUnconfirmedCommand()) return;
    clearTimeout(RD.timer); ++RD.seq;
    closeModal();
    prepare();
}

function rdFlowNext() {
    if (!RD.flow || RD.submitting || $('rdScen')?.hidden) return;
    if ((RD.flowStep === 1 || RD.combined) && !rdTargets().length) {
        rdRenderWho();
        const error = $('rdFlowChoiceError');
        if (error) { error.hidden = false; error.textContent = 'Выберите телефон для запуска.'; }
        ($('rdPickQ') || $('rdGroup') || $('rdTag') || $('rdWho')?.querySelector('button'))?.focus();
        return;
    }
    rdFlowShow(RD.combined ? 2 : (RD.flowStep || 0) + 1);
}

function rdScenarioTitle(scenario) {
    const steps = Number.isInteger(scenario?.steps)
        ? `<small class="rd-step-count">${esc(recStepsCount(scenario.steps))}</small>` : '';
    return `<strong class="rd-scenario-title">${esc(scenario?.name || '')}${steps}</strong>`;
}

function rdFlowSummary() {
    const box = $('rdFlowSummary');
    if (!RD.flow || !box) return;
    const scenario = rdScenario();
    const targets = rdTargets();
    const checked = RD.check && RD.checkKey === rdSelectionKey();
    const runnable = checked ? rdRunnable() : [];
    const trial = checked && $('rdTrial')?.checked
        ? rdTrialPlan(runnable, S.devices, RD.trialFirst, RD.check.devices) : null;
    const title = checked && runnable.length !== targets.length
        ? `К запуску · ${runnable.length} из ${targets.length}`
        : t('runflow.phones_count', {n: targets.length});
    const expanded = box.querySelector?.('.rd-review-phones')?.open;
    const recipients = targets.length > 1
        ? `<details class="rd-review-phones"${expanded ? ' open' : ''}><summary>${esc(title)}</summary>
            <ul>${targets.slice().sort((a,b) => Number(b === trial?.first) - Number(a === trial?.first)).map(serial => {
                const state = checked && RD.check.devices?.[serial]?.status;
                const role = !checked ? '' : !RD_RUNNABLE.has(state) ? 'Пропуск'
                    : trial?.first === serial ? 'Проба' : trial ? 'После пробы' : 'Запуск';
                const note = state === 'busy' ? ' · в очередь' : state === 'login' ? ' · нужен вход' : '';
                return `<li${trial?.first === serial ? ' class="first"' : ''}><span>${esc(rdName(serial))}</span><small>${role}${note}</small></li>`;
            }).join('')}</ul></details>`
        : `<span>${esc(targets.length ? rdName(targets[0]) : title)}</span>`;
    const tested = $('rdScen')?._rdTested;
    setHTML(box, `<div class="rd-flow-summary-main"><svg class="ic" aria-hidden="true"><use href="#i-play"/></svg><div>${rdScenarioTitle(scenario)}${recipients}</div></div>
        ${targets.length > 1 && runnable.length === 1 ? `<p class="rd-flow-only">Запустится только «${esc(rdName(runnable[0]))}».</p>` : ''}
        ${tested ? `<p class="rd-flow-proof">${tested.outcomeVerified
            ? 'Итоговый экран подтверждён на пробном телефоне.'
            : 'Итоговый результат не проверен: проба подтвердила только выполнение шагов.'}
            Результат нового запуска на выбранных телефонах ещё неизвестен.</p>` : ''}
        ${RD.parameterSetReview ? `<p class="rd-err" role="status">${esc(t('runflow.preset_review'))}</p>` : ''}`);
}

function openRunDialog(opts) {
    opts = opts || {};
    if (opts.expected_revision !== undefined && (!opts.scenario
        || typeof opts.expected_revision !== 'string' || !/^[0-9a-f]{64}$/.test(opts.expected_revision))) {
        return toast('Версия пробы неизвестна. Повторите проверку сценария.', 'bad');
    }
    const pending = rdPendingCommand();
    if (pending && !Array.isArray(opts.accountTargets) && !opts.dataMode
        && (!S.scenarios.length || opts.mode === 'groups' || pending.source)) return rdOpenCommandRecovery(pending);
    if (!S.scenarios.length) return toast('сценариев пока нет — запишите первый', 'bad');
    if (opts.scenario && !S.scenarios.some(s => s.key === opts.scenario)) {
        return toast(t('schedule.scenario_missing', {name: opts.scenario}), 'bad');
    }
    RD.mode = Array.isArray(opts.accountTargets) ? 'accounts' : opts.mode || 'devices';
    rdSuggestionInvalidate();
    RD.suggestBusy = false;
    RD.suggestChecking = false;
    RD.dataMode = opts.dataMode === true;
    RD.flow = RD.mode === 'devices' && !RD.dataMode;
    RD.combined = RD.flow && !pending && !opts.scenario && !opts.expected_revision && !opts.params;
    RD.trialFirst = '';
    RD.flowStep = 0;
    RD.flowStartStep = 0;
    clearTimeout(RD.timer); ++RD.seq;
    if (RD.mode === 'groups') return rdGroupsOpen();

    const platforms = RD.mode === 'accounts'
        ? [...new Set(opts.accountTargets.map(row => row.platform).filter(Boolean))] : [];
    if (platforms.length > 1) return toast('Подготовьте каждую платформу отдельно.', 'bad');
    const choices = platforms.length ? S.scenarios.filter(sc => sc.needs_accounts?.length === 1
        && sc.needs_accounts[0] === platforms[0]) : S.scenarios;
    if (!choices.length) return toast('Нужен сценарий для одной платформы «' + platforms[0] + '».', 'bad');
    const key = opts.scenario || store.get(RD_LAST_KEY, '') || S.scenario || choices[0].key;
    const pinnedScenario = S.scenarios.find(s => s.key === key);
    // The verified handoff already fixed the scenario and its revision. When
    // there are no parameters to enter, begin with recipient selection.
    RD.flowStartStep = RD.flow && opts.expected_revision && pinnedScenario
        && !Object.keys(pinnedScenario.params || {}).length && !opts.params ? 1 : 0;
    /* Сохраняем явный состав. Без него предлагаем открытый телефон или
       единственный в сети. Несколько телефонов — только явным выбором. */
    RD.who = 'phones';
    RD.query = '';
    const active = S.devices.find(d => d.serial === S.active && d.online && !rdLabBlocked(d));
    /* opts.serials/opts.params — «Перезапустить упавшие» (jobs.js): те же
       телефоны и параметры, но через это же окно — со сводкой готовности. */
    const supplied = RD.mode === 'accounts' || Object.hasOwn(opts, 'serials');
    if (RD.mode === 'accounts') opts = {...opts, serials: opts.accountTargets.map(row => row.serial).filter(Boolean)};
    const online = rdOnline(S.devices);
    // Недоступный прежний выбор не заменяем другим телефоном. Подстановка
    // только при открытии: снятие выбора или новый poll её не восстанавливают.
    const sole = !supplied && !S.selected.size && !S.active && online.length === 1 ? online : [];
    RD.picked = new Set(supplied ? opts.serials || []
        : S.selected.size ? S.selected : active ? [active.serial] : sole);
    RD.recipientEditor = !rdTargets().length;
    RD.preset = opts.params ? {key: opts.scenario, params: opts.params} : null;
    RD.group = rdGroups()[0] || '';
    RD.tag = FLEET.tag || rdTags()[0] || '';
    RD.check = null;
    RD.checkKey = null;
    RD.submitting = false;

    const searchable = RD.flow && choices.length > 8 && !opts.expected_revision;
    $('mTitle').textContent = RD.mode === 'accounts' ? 'Сценарий для выбранных аккаунтов' : RD.dataMode ? 'Запуск с разными данными' : 'Запуск сценария';
    $('mBody').innerHTML = `<div class="rd${RD.flow ? ' rd-flow' : ''}">
      ${RD.flow ? `<ol class="rd-flow-progress" id="rdFlowProgress" aria-label="${esc(t('runflow.progress'))}">
        <li id="rdFlowMark0"${RD.flowStartStep ? ' hidden' : ''}>1. ${esc(RD.combined ? t('runflow.setup') : t('runflow.scenario'))}</li>
        <li id="rdFlowMark1"${RD.combined ? ' hidden' : ''}>${RD.flowStartStep ? 1 : 2}. ${esc(t('runflow.phones'))}</li>
        <li id="rdFlowMark2">${RD.flowStartStep || RD.combined ? 2 : 3}. ${esc(t('runflow.review'))}</li></ol>
        ${opts.preparedApp?`<small class="prep-context" aria-label="${esc(t('center.choose_app'))}">${recIcon('phone')}${esc(t('prep.run_context',{app:opts.preparedApp.label}))}${opts.preparedApp.version?' · '+esc(t('prep.version',{n:opts.preparedApp.version})):''}<span id="rdBuildResult" hidden>${esc(t('center.version_ok'))}</span></small><small id="rdPrepNote" role="status" hidden></small>`:''}
        <section id="rdFlowPanel0" class="rd-flow-panel"><h3 id="rdFlowTitle0" tabindex="-1">${esc(t('runflow.scenario'))}</h3>` : ''}
      ${RD.mode === 'accounts' || RD.dataMode ? '<p class="rd-need">Подготовка ничего не запускает. Выберите сценарий и перейдите к данным для каждой строки.</p>' : ''}
      <div class="rd-scenario-choice" onkeydown="rdScenarioSearchKey(event)">${searchable ? '' : '<img src="assets/illustrations/farm-ready.png" width="64" height="64" alt="">'}<div class="bulk-row">
        <label for="rdScen">${esc(t('runflow.scenario'))}</label>
        ${searchable ? `<input type="search" id="rdQuery" placeholder="${esc(t('center.find_scenario'))}" aria-label="${esc(t('center.find_scenario'))}" aria-controls="rdScenarioResults" oninput="rdFilterScenarios(this)">
        <div id="rdScenarioResults" hidden></div>` : ''}
        <select id="rdScen" onchange="rdScenarioChanged()">${choices.map(s =>
            `<option value="${esc(s.key)}">${esc(s.name)}${Number.isInteger(s.steps) ? ' · ' + esc(recStepsCount(s.steps)) : ''}</option>`).join('')}</select></div></div>
      ${opts.expected_revision ? `<p class="rd-need">${opts.outcome_verified === true
        ? 'Итоговый экран подтверждён на пробном телефоне.'
        : 'Итоговый результат не проверен: проба подтвердила только выполнение шагов.'} Изменения потребуют новой пробы.</p>` : ''}
      <section id="rdParameters" class="rd-parameters" aria-labelledby="rdParametersTitle">
        <div class="rd-parameters-heading"><h3 id="rdParametersTitle">Параметры</h3>
          <button type="button" id="rdTableLink" class="sm ghost rd-table-link" onclick="rdOpenTable()"
            ${RD.mode === 'accounts' || RD.dataMode || opts.expected_revision ? 'hidden' : ''}>Данные по телефонам</button></div>
        ${RD.flow ? `<details id="rdFlowPresets" class="rd-flow-options"><summary>${esc(t('runflow.presets'))}</summary>` : ''}
        <div id="rdPresets" class="rd-presets" hidden></div>
        ${RD.flow ? '</details>' : ''}
        <div id="rdParams" oninput="rdReadinessChanged()" onchange="rdReadinessChanged()"></div>
      </section>
      ${RD.flow ? `</section><section id="rdFlowPanel1" class="rd-flow-panel" hidden><h3 id="rdFlowTitle1" tabindex="-1">${esc(t('runflow.phones'))}</h3>` : ''}
      ${RD.flow && !RD.combined ? '<div id="rdPhoneScenario" class="rd-phone-scenario"></div>' : ''}
      <section class="rd-recipients" aria-label="Телефоны для запуска">
        <div class="rd-who" id="rdWho"></div>
        <p id="rdFlowChoiceError" class="rd-err" role="alert" hidden></p></section>
      ${RD.flow ? `</section><section id="rdFlowPanel2" class="rd-flow-panel" hidden><h3 id="rdFlowTitle2" tabindex="-1">${esc(t('runflow.review'))}</h3>
        <div id="rdFlowSummary" class="rd-flow-summary"></div>` : ''}
      <div class="rd-check" id="rdCheck" role="status" aria-live="polite"></div>
      <div id="rdEstimate" class="rd-estimate" hidden></div>
      <div class="rd-trial-plan">
        <label class="rd-trial" id="rdTrialRow" hidden>
          <input type="checkbox" id="rdTrial" checked onchange="rdReadinessChanged()" aria-describedby="rdTrialHint">
          <b>${esc(t('run.proba'))}</b></label>
        <label id="rdTrialChoice" class="rd-trial-choice" hidden>Первый
          <select id="rdTrialFirst" aria-label="Первый телефон" onchange="RD.trialFirst=this.value;rdReadinessChanged()"></select></label>
        <small id="rdTrialHint"></small>
      </div>
      <label class="bulk-row rd-repeat">${esc(t('runflow.repeats_count'))}
        <input type="number" id="rdRepeat" value="1" min="1" max="200" oninput="rdReadinessChanged()"></label>
      ${RD.flow ? `<label class="rd-step-shots">
        <input type="checkbox" id="rdStepShots" autocomplete="off" aria-describedby="rdShotsHint">
        <span>${esc(t('rec.snimki_shagov'))}<small id="rdShotsHint">${esc(t('runflow.shots_hint'))}</small></span></label>` : ''}
      <div id="rdReadiness" class="rd-readiness" hidden></div>
      ${RD.flow ? `<details class="rd-advice" id="rdAdvice" ontoggle="rdAdviceOpen(this)" hidden>
        <summary>Совет ИИ</summary>
        <div id="rdAdviceBody" role="status" aria-live="polite"></div></details></section>` : ''}
      <p id="rdFormError" class="rd-err" role="alert" hidden></p>
    </div>`;
    $('mActs').innerHTML = `${RD.flow ? `<button id="rdFlowBack" onclick="rdFlowBack()" hidden>${esc(t('runflow.back'))}</button>` : ''}<span class="sp"></span>
      ${RD.flow ? `<button class="primary" id="rdFlowNext" onclick="rdFlowNext()">${esc(t('runflow.to_phones'))}</button>` : ''}
      ${RD.mode === 'accounts' || RD.dataMode ? '<button class="primary" id="rdAccountTable" onclick="rdOpenTable()">Подготовить данные</button>' : '<button class="primary" id="rdGo" onclick="rdGo()">Запустить</button>'}`;
    modalSheet('wide');
    const sel = $('rdScen');
    // The callback belongs to this DOM owner, never the next opened dialog.
    sel._rdOnAccepted = typeof opts.onAccepted === 'function' ? opts.onAccepted : null;
    sel._rdOnPrepare = typeof opts.onPrepare === 'function' ? opts.onPrepare : null;
    sel._rdAccepted = false;
    sel._rdTested = opts.expected_revision ? Object.freeze({scenario: key, revision: opts.expected_revision,
        outcomeVerified: opts.outcome_verified === true}) : null;
    sel.disabled = !!sel._rdTested;
    if (sel._rdTested) sel.title = 'Выбрана версия, прошедшая пробу. Для другого сценария закройте окно и выполните новую пробу.';
    sel._rdAccountTargets = RD.mode === 'accounts' ? tpDraftAccountTargets(opts.accountTargets) : null;
    sel.value = choices.some(s => s.key === key) ? key : choices[0].key;
    openModal();
    if (typeof rdMatchReset === 'function') rdMatchReset(sel,opts.preparedApp);
    rdScenarioChanged();
    // An explicit ready scenario needs no initial parameter page. Keep the
    // ordinary flow's lower bound at zero so Back can still change it.
    const readyScenario = RD.flow && opts.scenario && !opts.expected_revision && pinnedScenario
        && !Object.keys(pinnedScenario.params || {}).length;
    rdFlowShow(readyScenario ? 1 : RD.flowStartStep, !!readyScenario || RD.flowStartStep === 1);
}

function rdScenarioSearchKey(event) {
    const input = $('rdQuery');
    if (event.key !== 'Escape' || !input?.value || event.isComposing) return;
    // Cancel only the search before allowing a second Escape to close the form.
    event.preventDefault();
    event.stopPropagation();
    input.value = '';
    rdFilterScenarios(input);
    input.focus({preventScroll:true});
}

function rdFilterScenarios(input) {
    const sel = $('rdScen'), results = $('rdScenarioResults');
    if (!sel || !results || input !== $('rdQuery') || RD.submitting || sel.disabled) return;
    // Filtering must not change the live scenario, its parameters or its preflight.
    const query = input.value.toLowerCase().trim();
    results.hidden = !query;
    sel.hidden = $('rdFlowNext').disabled = !!query;
    if (!query) { results.innerHTML = ''; return; }
    const terms = query.split(/\s+/);
    const available = new Set(Array.from(sel.options, option => option.value));
    const matches = S.scenarios.filter(sc => available.has(sc.key)
        && terms.every(word => sc.name.toLowerCase().includes(word)));
    results.innerHTML = matches.map(sc => `<button type="button" class="ghost" data-key="${esc(sc.key)}"
        onclick="rdChooseScenario(this)" aria-pressed="${sel.value === sc.key}">${rdScenarioTitle(sc)}</button>`).join('')
        || `<small role="status">${esc(t('center.none'))}</small>`;
    results.scrollTop = 0;
}

function rdChooseScenario(button) {
    const sel = $('rdScen'), input = $('rdQuery'), key = button.dataset.key;
    if (!sel || !input || sel.disabled || RD.submitting || !$('rdScenarioResults')?.contains(button)
        || !S.scenarios.some(sc => sc.key === key) || !Array.from(sel.options).some(option => option.value === key)) return;
    input.value = '';
    rdFilterScenarios(input);
    if (sel.value !== key) {
        sel.value = key;
        rdScenarioChanged();
    }
    sel.focus({preventScroll: true});
}

function rdScenarioChanged() {
    const sc = rdScenario();
    if (!sc) return;
    if ($('rdPhoneScenario')) setHTML($('rdPhoneScenario'), rdScenarioTitle(sc));
    rdSuggestionInvalidate();
    if (typeof rdMatchChanged === 'function') rdMatchChanged('scenario');
    store.set(RD_LAST_KEY, sc.key);
    const hasInputs = !!Object.keys(sc.params || {}).length;
    const tableAvailable = RD.flow && (hasInputs || !RD.combined || rdTargets().length>1) && !$('rdScen')?._rdTested
        && typeof tpOpen === 'function' && typeof tpDraftBuild === 'function';
    if ($('rdParameters')) $('rdParameters').hidden = !hasInputs && !tableAvailable;
    if ($('rdParametersTitle')) $('rdParametersTitle').hidden = !hasInputs;
    if ($('rdTableLink')) $('rdTableLink').hidden = !tableAvailable;
    const preset = RD.preset && RD.preset.key === sc.key ? RD.preset.params : null;
    $('rdParams').innerHTML = paramsFormHtml(sc, preset, 'rd_');
    RD.parameterSet = ''; RD.parameterSetReview = false; RD.parameterSetEditor = false;
    rdPresetsRender();
    rdRenderWho();
    rdRefresh();
}

function rdOpenTable() {
    if (RD.submitting || $('rdScen')?._rdTested) return;
    const owner=$('rdScen');
    if (RD.mode === 'accounts' && (!owner?._rdAccountTargets || !$('modal')?.classList.contains('on'))) return;
    const sc=rdScenario();if(!sc)return;
    try {
        const serials=RD.who==='phones'?[...RD.picked]:rdTargets();
        const values=Object.create(null);
        for(const name of Object.keys(sc.params || {})) {
            const field=$('rd_'+name);
            if(!field)throw Error('Поле «'+name+'» недоступно. Откройте сценарий заново.');
            values[name]=field.value;
        }
        const handoff={scenario:sc.key,serials,devices:serials.map(serial=>({serial,name:S.devices.find(d=>d.serial===serial)?.name || serial})),
            values,schema:sc.params || {},repeat:Number($('rdRepeat')?.value || 1)};
        if (owner._rdAccountTargets) handoff.accountTargets = tpDraftAccountTargets(owner._rdAccountTargets);
        const conflict = typeof rdPreparedConflict === 'function' && rdPreparedConflict();
        if (conflict) throw Error(conflict);
        const requirements = typeof rdMatchAcceptedRequirements === 'function' ? rdMatchAcceptedRequirements() : null;
        if (requirements) handoff.requirements = requirements;
        tpDraftBuild(handoff); // Validate capacity/schema before leaving this form.
        clearTimeout(RD.timer);++RD.seq;
        tpOpen(sc.key,{handoff});
    } catch(error) {
        const node=$('rdFormError');if(node){node.textContent=error.message;node.hidden=false;}
    }
}

function rdToggleRecipients() {
    if (RD.submitting) return;
    RD.recipientEditor = !RD.recipientEditor || !rdTargets().length;
    rdRenderWho();
}

function rdRenderWho() {
    const root = $('rdWho');
    if (RD.mode === 'accounts') {
        const rows=$('rdScen')?._rdAccountTargets || [];
        root.innerHTML=`<div class="rd-recipient-summary"><div class="rd-recipient-copy"><h3>Выбрано аккаунтов: ${rows.length}</h3><p>Аккаунты и их телефоны уже выбраны, включая скрытые фильтром.</p></div></div>`;
        return;
    }
    const focused = root.contains(document.activeElement) ? document.activeElement : null;
    const focusAction = focused && focused.getAttribute('onclick');
    const focusId = focused?.id;
    const groups = rdGroups();
    const tags = rdTags();
    const targets = rdTargets();
    if (RD.combined && $('rdTableLink') && !Object.keys(rdScenario()?.params || {}).length) {
        const showTable = targets.length>1 && typeof tpOpen === 'function' && typeof tpDraftBuild === 'function';
        $('rdTableLink').hidden = !showTable;
        if ($('rdParameters')) $('rdParameters').hidden = !showTable;
    }
    if (typeof rdPreparedNote === 'function') rdPreparedNote(targets);
    const choiceError = $('rdFlowChoiceError');
    if (choiceError && targets.length) choiceError.hidden = true;
    if (!targets.length) RD.recipientEditor = true;
    const scope = RD.who === 'group' ? `Группа «${RD.group}»` : RD.who === 'tag' ? `Тег «${RD.tag}»`
        : RD.who === 'all' ? 'Все в сети' : 'Выбрано телефонов';
    const names = targets.slice(0, 3).map(serial => rdName(serial) || serial).join(', ');
    const unavailable = RD.who === 'phones' ? RD.picked.size - targets.length : 0;
    const matchedSelection = typeof rdMatchAccepted === 'function' && rdMatchAccepted();
    const btn = (who, label) => `<button type="button" class="sm${RD.who === who ? ' on' : ''}"
        aria-pressed="${RD.who === who}"
        onclick="rdSetWho('${who}')">${label}</button>`;
    const html = `<div class="rd-recipient-summary">
        <div class="rd-recipient-copy"><h3>${targets.length ? `${esc(scope)} · ${targets.length}` : 'Выберите телефоны'}</h3>
          ${targets.length ? `<p>${esc(names)}${targets.length > 3 ? ` и ещё ${targets.length - 3}` : ''}</p>` : ''}
          ${RD.suggestion && RD.suggestion.key === rdSelectionKey()
            ? `<small>Предложены телефоны · ${esc(RD.suggestion.message)}</small>` : ''}
          ${!RD.combined && targets.length === 1 && rdOnline(S.devices).length === 1 ? '<small>Единственный телефон в сети</small>' : ''}
          ${unavailable ? `<small>Недоступны: ${unavailable}. ${matchedSelection ? 'Проверьте принятый состав.' : 'Они не запустятся.'}</small>` : ''}</div>
        ${targets.length ? `<button type="button" id="rdRecipientsToggle" class="sm" onclick="rdToggleRecipients()"
          aria-expanded="${RD.recipientEditor}" aria-controls="rdRecipientEditor" aria-label="${RD.recipientEditor ? 'Скрыть выбор' : 'Изменить телефоны'}">${RD.recipientEditor ? 'Свернуть' : 'Изменить'}</button>` : ''}
      </div>
      <div id="rdRecipientEditor" class="rd-recipient-editor"${RD.recipientEditor ? '' : ' hidden'}>${RD.recipientEditor ? `<div class="seg"${!groups.length && !tags.length && RD.who==='phones' ? ' hidden' : ''}>
        ${btn('phones', esc(t('run.telefony')))}
        ${groups.length ? btn('group', 'Группа') : ''}
        ${tags.length ? btn('tag', 'По тегу') : ''}
        ${RD.who !== 'phones' ? `<button type="button" class="sm" onclick="rdSetWho('all')">Все ${rdOnline(S.devices).length} в сети</button>` : ''}
      </div>
      ${RD.who === 'phones' ? rdPickerHtml() : ''}
      ${RD.who === 'group' && groups.length ? `<select id="rdGroup" aria-label="${esc(t('fleet.gruppa'))}" onchange="rdSetScope('group',this.value)">${groups.map(g =>
        `<option value="${esc(g)}" ${g === RD.group ? 'selected' : ''}>${esc(g)}</option>`).join('')}</select>` : ''}
      ${RD.who === 'tag' && tags.length ? `<select id="rdTag" aria-label="Тег" onchange="rdSetScope('tag',this.value)">${tags.map(tg =>
        `<option value="${esc(tg)}" ${tg === RD.tag ? 'selected' : ''}>${esc(tg)}</option>`).join('')}</select>` : ''}
      ${rdAdvancedRecipients(groups)}` : ''}</div>`;
    if (!rdPatchRecipients(root, html)) root.innerHTML = html;
    if (focused && focused.isConnected) return;
    if (focusId && $(focusId)) $(focusId).focus({preventScroll:true});
    else if (focusAction) [...root.querySelectorAll('button[onclick]')]
        .find(b => b.getAttribute('onclick') === focusAction)?.focus();
}

function rdAdvancedRecipients(groups) {
    if (RD.dataMode || RD.mode !== 'devices') return '';
    const match = typeof rdMatchHtml === 'function' ? rdMatchHtml() : '';
    const shown = RD.who === 'phones' ? rdMatchingPhones() : [];
    if (!match && shown.length < 2 && groups.length < 2) return '';
    return `<div class="rd-advanced-actions">
      ${shown.length > 1 ? `<details class="rd-suggest rd-flow-options"><summary>Автоподбор</summary>
        <p>Заменит выбор. В приоритете свободные телефоны.</p>
        <div class="rd-suggest-controls"><label for="rdSuggestCount">Сколько нужно
          <input id="rdSuggestCount" type="number" oninput="rdSuggestionRequestChanged()" min="1" max="${Math.min(200, shown.length)}" value="${Math.min(3, shown.length)}"></label>
          <button type="button" class="sm" onclick="rdSuggest()">Выбрать</button></div></details>` : ''}
      ${match}
      ${groups.length > 1 && RD.who === 'group' ? `<button type="button" class="sm ghost rd-group-mode" onclick="openRunDialog({mode:'groups'})" title="Открыть все группы фермы и назначить каждой свой сценарий">Разные сценарии по группам</button>` : ''}
      </div>`;
}

/* Keep the search field and unchanged phone buttons mounted. Replacing the list
   after every click loses IME composition, keyboard focus and the scroll anchor. */
function rdPatchRecipients(root, html) {
    const current = root.querySelector?.('.rd-pick');
    if (!current || !RD.recipientEditor || RD.who !== 'phones') return false;
    const template = document.createElement('template');
    template.innerHTML = html;
    const next = template.content;
    for (const selector of ['.rd-recipient-summary', '.rd-recipient-editor > .seg',
            '.rd-pick-tools', '.rd-pick-count', '.rd-pick-outside']) {
        const a = root.querySelector(selector), b = next.querySelector(selector);
        if (!a || !b) return false;
        if (a.outerHTML !== b.outerHTML) a.replaceWith(b);
    }
    const match = root.querySelector('#rdMatchDisclosure'), matchNext = next.querySelector('#rdMatchDisclosure');
    if (!!match !== !!matchNext) return false;
    if (match && match.outerHTML !== matchNext.outerHTML) match.replaceWith(matchNext);
    const advanced = root.querySelector('.rd-advanced-actions');
    if (!!advanced !== !!next.querySelector('.rd-advanced-actions')) return false;
    const before = root.querySelector('.rd-suggest'), after = next.querySelector('.rd-suggest');
    if (before && after) {
        const amount = before.querySelector('input');
        amount.max = after.querySelector('input').max;
        if (Number(amount.value) > Number(amount.max)) amount.value = amount.max;
    } else if (before) before.remove();
    else if (after) advanced.prepend(after);
    const input = current.querySelector('#rdPickQ');
    if (input.value !== RD.query) input.value = RD.query;
    const list = current.querySelector('.rd-pick-list'), updated = next.querySelector('.rd-pick-list');
    const changedQuery = list.dataset.query !== RD.query;
    const buttons = [...list.children], fresh = updated.children;
    if (!changedQuery && buttons.length === fresh.length && buttons.every((btn,i) =>
            btn.dataset.serial && btn.dataset.serial === fresh[i].dataset.serial && btn.innerHTML === fresh[i].innerHTML)) {
        buttons.forEach((btn, i) => {
            if (btn.className === fresh[i].className) return;
            btn.className = fresh[i].className;
            btn.setAttribute('aria-pressed', fresh[i].getAttribute('aria-pressed'));
        });
    } else {
        const scroll = list.scrollTop;
        list.replaceWith(updated);
        if (!changedQuery) updated.scrollTop = scroll;
    }
    return true;
}

/* The visible set, bulk selection and recommendations must use the same search. */
function rdMatchingPhones() {
    const terms = RD.query.toLowerCase().split(/\s+/).filter(Boolean);
    return S.devices.filter(d => d.online && !S.hidden.has(d.serial) && terms.every(term =>
        [d.name, d.serial, d.group, ...(d.tags || [])].some(v => String(v || '').toLowerCase().includes(term))));
}
function rdPickerRank(device) {
    if (rdLabBlocked(device) || device.enabled === false || device.rest || device.start_block_reason) return 2;
    return device.busy_job || device.busy_action ? 1 : 0;
}

function rdPickerHtml() {
    // Surface free phones first without reordering the submitted selection.
    const shown = rdMatchingPhones().sort((a, b) => rdPickerRank(a) - rdPickerRank(b));
    const visible = new Set(shown.map(d => d.serial));
    const outside = [...RD.picked].filter(serial => !visible.has(serial));
    const names = new Map(S.devices.map(d => [d.serial, d.name || d.serial]));
    return `<div class="rd-pick">
      <div class="rd-pick-bar">
        <input type="search" id="rdPickQ" placeholder="${esc(t('runs.search_recipients'))}" value="${esc(RD.query)}"
               aria-label="${esc(t('run.poisk_telefona'))}" oninput="rdPickQuery(this.value)">
        <div class="rd-pick-tools">
        <button type="button" class="sm ghost" onclick="rdPickShown(true)" ${shown.some(d=>!rdLabBlocked(d) && !RD.picked.has(d.serial))?'':'disabled'}>${esc(RD.query.trim() ? t('runs.all_matched') : t('run.otmetit_vidimye'))}</button>
        <button type="button" class="sm ghost" onclick="rdPickShown(false)" ${shown.some(d => RD.picked.has(d.serial)) ? '' : 'disabled'}>${outside.length ? 'Снять с видимых' : esc(t('run.snyat'))}</button>
        </div>
      </div>
      <small class="rd-pick-count" role="status"${RD.query || outside.length ? '' : ' hidden'}>${esc(t('runs.pick_count', {n:shown.length, picked:RD.picked.size - outside.length}))}</small>
      <div class="rd-pick-outside">${outside.length ? `<div class="rd-outside">
        <details><summary>Выбрано ${RD.picked.size} · вне списка ${outside.length}</summary>
          <ul>${outside.map(serial => `<li>${esc(names.get(serial) || serial)}</li>`).join('')}</ul></details>
        <button type="button" class="sm" onclick="rdPickShown(false, true)">Снять со всех</button></div>` : ''}</div>
      <div class="rd-pick-list" data-query="${esc(RD.query)}" role="group" aria-label="${esc(t('run.telefony_dlya_zapuska'))}">${shown.length
        ? shown.map(d => `<button type="button" data-serial="${esc(d.serial)}" ${rdLabBlocked(d) && !RD.picked.has(d.serial) ? 'disabled' : ''} class="rd-ph${RD.picked.has(d.serial) ? ' on' : ''}" aria-pressed="${RD.picked.has(d.serial)}"
            onclick="rdPick('${esc(d.serial)}')"><span class="rd-ph-check" aria-hidden="true"><svg viewBox="0 0 16 16" focusable="false"><path d="m3 8 3 3 7-7"/></svg></span><span class="rd-ph-copy"><b>${esc(d.name || d.serial)}</b><span class="rd-ph-meta">${rdLabBlocked(d) ? `<i>${esc(t(d.lab_state_error ? 'zone.failure' : 'zone.isolated'))}</i>` : rdPickerRank(d) === 2 ? `<i title="${esc(d.rest || d.start_block_reason || t('run.device_disabled'))}">${esc(t('power.propusk'))}</i>` : rdPickerRank(d) === 1 ? `<i>${esc(t('run.zanyat'))}</i>` : ''}${
            [d.group, ...(d.tags || [])].filter(Boolean).map(v => `<small>${esc(v)}</small>`).join('')}</span></span></button>`).join('')
        : `<span class="dim">${esc(t('run.nikogo_ne_naydeno'))}</span>`}</div>
    </div>`;
}

function rdPick(serial) {
    if (RD.submitting) return;
    rdSuggestionInvalidate();
    if (typeof rdMatchChanged === 'function') rdMatchChanged('selection');
    if (RD.picked.has(serial)) RD.picked.delete(serial);
    else RD.picked.add(serial);
    rdRenderWho();
    rdRefresh();
}

function rdPickQuery(value) {
    rdSuggestionRequestChanged();
    const previous = $('rdPickQ');
    const start = previous?.selectionStart, end = previous?.selectionEnd;
    RD.query = value;
    rdRenderWho();
    const input = $('rdPickQ');
    if (input && input !== previous) {
        input.focus({preventScroll:true});
        input.setSelectionRange(start ?? value.length, end ?? value.length);
    }
}

function rdPickShown(on, clearAll = false) {
    if (RD.submitting) return;
    rdSuggestionInvalidate();
    if (typeof rdMatchChanged === 'function') rdMatchChanged('selection');
    if (!on && clearAll) RD.picked.clear();
    else rdMatchingPhones().filter(d => !on || !rdLabBlocked(d))
        .forEach(d => (on ? RD.picked.add(d.serial) : RD.picked.delete(d.serial)));
    rdRenderWho();
    rdRefresh();
}

function rdSetWho(who) {
    if (RD.submitting || !['phones', 'group', 'tag', 'all'].includes(who)
        || (who === 'group' && !rdGroups().length) || (who === 'tag' && !rdTags().length)) return;
    if (typeof rdMatchChanged === 'function') rdMatchChanged('selection');
    rdSuggestionInvalidate();
    if (who === 'all') {
        // Фиксируем именно эти телефоны: подключившиеся позже не входят в запуск.
        RD.picked = new Set(rdOnline(S.devices));
        RD.who = 'phones';
        RD.recipientEditor = false;
    } else RD.who = who;
    rdRenderWho();
    if (who === 'all') $('rdRecipientsToggle')?.focus();
    rdRefresh();
}

function rdSetScope(field, value) {
    if (RD.submitting || !['group', 'tag'].includes(field)) return;
    rdSuggestionInvalidate();
    if (typeof rdMatchChanged === 'function') rdMatchChanged('selection');
    RD[field] = value;
    rdRenderWho();
    rdRefresh();
}

function rdSuggestionRequestChanged() {
    // Search/count edits cancel only the proposal in flight, not an already
    // chosen set's fresh-preflight requirement.
    RD.suggestSeq++;
    RD.suggestBusy = false;
}

function rdSuggestionInvalidate() {
    rdSuggestionRequestChanged();
    RD.suggestion = null;
}

function rdSuggestionCandidates() {
    return rdOnline(rdMatchingPhones());
}

async function rdSuggest() {
    if (RD.mode !== 'devices' || RD.dataMode || RD.submitting || RD.suggestBusy) return;
    const owner = $('rdScen'), sc = rdScenario(), candidates = rdSuggestionCandidates();
    const count = Number($('rdSuggestCount')?.value);
    const error = $('rdFlowChoiceError');
    if (!sc || !Number.isInteger(count) || count < 1 || count > candidates.length || candidates.length > 200) {
        if (error) { error.hidden = false; error.textContent = candidates.length > 200
            ? 'Для подбора не более 200 телефонов. Сузьте поиск.' : 'Укажите нужное число телефонов.'; }
        return;
    }
    const generation = ++RD.suggestSeq, query = RD.query;
    RD.suggestBusy = generation;
    const current = () => generation === RD.suggestSeq && $('rdScen') === owner
        && $('modal')?.classList.contains('on') && rdScenario()?.key === sc.key
        && Number($('rdSuggestCount')?.value) === count && RD.query === query
        && JSON.stringify(rdSuggestionCandidates()) === JSON.stringify(candidates);
    try {
        const proposal = await post('/api/run/recommend', {scenario: sc.key, serials: candidates, count});
        if (!current()) return;
        const serials = proposal?.serials;
        if (!Array.isArray(serials) || !serials.length || serials.length > count
            || new Set(serials).size !== serials.length || serials.some(serial => !candidates.includes(serial))
            || !serials.every(serial => (proposal.devices || []).some(row => row.serial === serial && RD_RUNNABLE.has(row.status)))) {
            if (error) { error.hidden = false; error.textContent = 'Сейчас нет подходящих телефонов. Выберите вручную.'; }
            return;
        }
        if (typeof rdMatchChanged === 'function') rdMatchChanged('selection');
        RD.who = 'phones';
        RD.picked = new Set(serials);
        RD.recipientEditor = false;
        const chosen = (proposal.devices || []).filter(row => serials.includes(row.serial));
        const waiting = chosen.filter(row => ['busy', 'queued'].includes(row.queue_state)).length;
        const login = chosen.filter(row => row.status === 'login').length;
        RD.suggestion = {serials, statuses: Object.fromEntries((proposal.devices || []).map(row => [row.serial, row.status])),
            message: [waiting ? `В очереди: ${waiting}.` : '', login ? `Нужен вход: ${login}.` : '',
                proposal.message || 'Длительность нового запуска пока неизвестна.'].filter(Boolean).join(' ')};
        RD.suggestion.key = rdSelectionKey();
        if (error) error.hidden = true;
        rdRenderWho();
        rdRefresh();
    } catch (e) {
        if (current() && error) {
            error.hidden = false; error.textContent = e.message;
        }
    } finally {
        if (RD.suggestBusy === generation) RD.suggestBusy = false;
    }
}

async function rdSuggestionFresh(serials, owner) {
    const suggestion = RD.suggestion;
    if (!suggestion || suggestion.key !== rdSelectionKey()) return true;
    if (RD.suggestChecking) return false;
    const key = rdSelectionKey(), scenario = rdScenario()?.key, readiness = rdReadinessFor();
    const request = {};
    RD.suggestChecking = request;
    try {
        const fresh = await post('/api/run/preflight', {scenario, serials});
        if ($('rdScen') !== owner || !$('modal')?.classList.contains('on')
            || RD.suggestion !== suggestion || rdSelectionKey() !== key) return false;
        const currentReadiness = rdReadinessFor();
        if (!currentReadiness || currentReadiness !== readiness || currentReadiness.loading
            || (currentReadiness.hasErrors && !currentReadiness.acknowledged)) {
            const error = $('rdFormError');
            if (error) { error.hidden = false; error.textContent = 'Проверка телефонов изменилась. Просмотрите предупреждения и подтвердите запуск заново.'; }
            return false;
        }
        const changed = serials.some(serial => fresh?.devices?.[serial]?.status !== suggestion.statuses[serial]);
        RD.check = fresh;
        RD.checkKey = key;
        if (changed) {
            rdSuggestionInvalidate();
            rdRenderCheck();
            const error = $('rdFormError');
            if (error) { error.hidden = false; error.textContent = 'Изменилась готовность телефонов. Проверьте выбор и подтвердите запуск заново.'; }
            return false;
        }
        return true;
    } catch (e) {
        if ($('rdScen') === owner) {
            const error = $('rdFormError');
            if (error) { error.hidden = false; error.textContent = 'Не удалось повторно проверить телефоны: ' + e.message; }
        }
        return false;
    } finally {
        if (RD.suggestChecking === request) RD.suggestChecking = false;
    }
}

/* ------------------------------------------------- сводка готовности */

function rdRefresh() {
    if (RD.mode === 'accounts' || RD.dataMode) { clearTimeout(RD.timer); ++RD.seq; rdReadinessInvalidate(); return; }
    clearTimeout(RD.timer);
    ++RD.seq;  // invalidate in-flight requests now, not after the debounce
    RD.check = null;
    RD.checkKey = null;
    RD.trialFirst = '';
    rdReadinessInvalidate();
    if ($('rdGo')) rdRenderCheck();
    RD.timer = setTimeout(rdPreflight, RD_PREFLIGHT_DEBOUNCE_MS);
}

function rdSelectionKey() {
    const sc = rdScenario();
    const accepted = typeof rdMatchAccepted === 'function' ? rdMatchAccepted() : null;
    return JSON.stringify([sc && sc.key, (accepted?.serials || rdTargets()).slice().sort()]);
}

async function rdPreflight() {
    if (RD.mode === 'accounts' || RD.dataMode) return;
    const select = $('rdScen');
    if (!select || !$('modal').classList.contains('on')) return;
    const sc = rdScenario();
    const accepted = typeof rdMatchAccepted === 'function' ? rdMatchAccepted() : null;
    const serials = accepted?.serials || rdTargets();
    const seq = ++RD.seq;
    const key = rdSelectionKey();
    const current = () => seq === RD.seq && $('rdScen') === select
        && $('modal').classList.contains('on') && key === rdSelectionKey();
    if (!sc || !serials.length) {
        RD.check = {counts: {}, devices: {}};
        RD.checkKey = key;
        return rdRenderCheck();
    }
    try {
        const check = await post('/api/run/preflight', {scenario: sc.key, serials});
        if (!current()) return;
        if (Object.keys(check?.devices || {}).length !== serials.length
            || serials.some(serial => typeof check.devices?.[serial]?.status !== 'string')) {
            throw Error('Список проверенных телефонов не совпал с выбором. Повторите проверку.');
        }
        RD.check = check;
        RD.checkKey = key;
    } catch (e) {
        if (!current()) return;
        RD.check = null;
        RD.checkKey = null;
        setHTML($('rdCheck'), `<div class="rd-err">${esc(e.message)}</div>
            <button class="sm" onclick="rdRefresh()">${esc(t('common.retry'))}</button>`);
        $('rdGo').textContent = t('run.start');
        return disableWithReason($('rdGo'), true, e.message);
    }
    rdRenderCheck();
    rdReadinessQueue();
}

function rdRunnable() {
    if (RD.checkKey !== rdSelectionKey()) return [];
    const devs = (RD.check && RD.check.devices) || {};
    const selected = new Set((typeof rdMatchAccepted === 'function' && rdMatchAccepted()?.serials) || rdTargets());
    return Object.keys(devs).filter(s => selected.has(s) && RD_RUNNABLE.has(devs[s]?.status));
}

/* Operator-initiated advice. Keep the consent snapshot separate from the
   launch payload: no parameters, names, account IDs, steps or screen content. */
function rdAdviceFacts() {
    const scenario = rdScenario(), repeat = Number($('rdRepeat')?.value);
    if (!RD.flow || !scenario || !RD.check || RD.checkKey !== rdSelectionKey()
        || !Number.isInteger(repeat) || repeat < 1 || repeat > 200) return null;
    const {ready = 0, busy = 0, login = 0} = RD.check.counts || {};
    const total = Object.keys(RD.check.devices || {}).length;
    if (!total || total > 200) return null;
    const count = (value, fallback = 0) => Number.isSafeInteger(value) && value >= 0 ? value : fallback;
    return {ready: count(ready), busy: count(busy), login: count(login),
        skipped: total - count(ready) - count(busy) - count(login), repeat, trial: rdTrialOn(),
        steps: count(scenario.steps, null), branches: count(scenario.branches, null),
        passed: count(scenario.passed), failed: count(scenario.failed)};
}

function rdAdviceClose() {
    const box = $('rdAdvice');
    if (!box) return;
    box.open = false;
    box._advice = null;
}

function rdAdviceCurrent(box, state) {
    return $('rdAdvice') === box && box.open && box._advice === state
        && $('modal')?.classList.contains('on') && RD.flowStep === 2;
}

async function rdAdviceOpen(box) {
    if ($('rdAdvice') !== box) return;
    if (!box.open) { box._advice = null; return; }
    const body = $('rdAdviceBody'), facts = rdAdviceFacts();
    const state = box._advice = {facts};
    if (!facts) {
        body.textContent = 'Проверьте число повторов и дождитесь проверки телефонов.';
        return;
    }
    const attempts = (facts.ready + facts.login + facts.busy) * facts.repeat;
    const summary = `Запусков по плану — до ${attempts}. `
        + (facts.skipped ? `Пропустим телефонов — ${facts.skipped}. ` : '')
        + (facts.passed + facts.failed ? `В истории сценария без ошибок — ${facts.passed}, с ошибками — ${facts.failed}.`
            : 'По этому сценарию ещё нет результатов.');
    body.textContent = summary;
    try {
        const {url, model} = await api('/api/vlm');
        if (!rdAdviceCurrent(box, state)) return;
        const host = new URL(url).host;
        if (!host || !model) throw new Error();
        state.target = {url, model};
        setHTML(body, `<p>${summary}</p>
            <p>${esc(model)} · ${esc(host)}</p>
            <p>Передадим только счётчики готовности, шагов, развилок, прошлых запусков, число повторов и режим пробы. Имена, тексты и экраны останутся на ферме.</p>
            <button type="button" class="sm" onclick="rdAdviceSend()">Отправить сводку в ИИ</button>`);
    } catch {
        if (rdAdviceCurrent(box, state)) body.textContent = summary + ' Подключите модель в настройках ИИ для совета.';
    }
    if (rdAdviceCurrent(box, state)) box.scrollIntoView?.({block:'nearest'});
}

async function rdAdviceSend() {
    const box = $('rdAdvice'), state = box?._advice, body = $('rdAdviceBody');
    if (!state?.target || state.busy || RD.submitting || !rdAdviceCurrent(box, state)) return;
    const currentFacts = () => JSON.stringify(state.facts) === JSON.stringify(rdAdviceFacts());
    if (!currentFacts()) return rdAdviceOpen(box);
    state.busy = true;
    body.textContent = 'ИИ изучает сводку…';
    try {
        const {risk, check} = await post('/api/ai/run-advice', {...state.target, consent: true, facts: state.facts});
        if (!rdAdviceCurrent(box, state)) return;
        if (!currentFacts()) return rdAdviceOpen(box);
        if (!risk || !check) throw new Error();
        setHTML(body, `<p>${esc(risk)}</p><p><strong>${esc(check)}</strong></p><p>Совет ИИ может быть неточным. План не менялся.</p>`);
    } catch (error) {
        if (!rdAdviceCurrent(box, state)) return;
        body.textContent = error.status === 409
            ? 'Подключение изменилось. Снова откройте совет и проверьте адрес модели.'
            : 'Совет недоступен. Можно продолжить вручную или снова открыть этот раздел.';
    }
    if (rdAdviceCurrent(box, state)) box.scrollIntoView?.({block:'nearest'});
}

function rdRenderCheck() {
    rdFlowSummary();
    if (typeof runEstimateRefresh === 'function') runEstimateRefresh();
    if (RD.mode === 'accounts' || RD.dataMode) return;
    rdRenderShots();
    const advice = $('rdAdvice');
    if (advice) advice.hidden = !RD.check || !rdAdviceFacts() || !!rdUnconfirmedCommand() || !!$('rdScen')?._rdAccepted;
    if ($('rdScen')?._rdAccepted) {
        if ($('rdGo')) { $('rdGo').disabled = true; $('rdGo').textContent = 'Запуск принят'; }
        return;
    }
    if (rdCommandRender()) { rdFlowShow(2, false); return; }
    if ($('rdScen')?._rdRecoveryOnly) {
        if ($('rdGo')) { $('rdGo').disabled = true; $('rdGo').textContent = 'Проверка завершена'; }
        return;
    }
    if (!RD.check && rdTargets().length) {
        rdReadinessRender();
        setHTML($('rdCheck'), `<div class="rd-empty">${esc(t('run.checking'))}</div>`);
        const go = $('rdGo');
        go.textContent = t('run.checking_short');
        disableWithReason(go, true, t('run.checking'));
        if ($('rdTrialRow')) $('rdTrialRow').hidden = true;
        if ($('rdTrialChoice')) $('rdTrialChoice').hidden = true;
        return;
    }
    const {counts = {}, devices = {}} = RD.check || {};
    const sc = rdScenario();
    const compact = {ready: 'Свободно', busy: 'В очередь', login: 'Нужен вход'};
    const parts = Object.keys(RD_STATUS).filter(k => counts[k]).map(k =>
        `<span class="rd-c rd-c--${RD_STATUS[k][1]}">${esc(compact[k] || RD_STATUS[k][0])} <b>${esc(counts[k])}</b></span>`);
    const problems = Object.entries(devices).filter(([, d]) => !RD_RUNNABLE.has(d.status) || d.status === 'login');
    const missing = [...new Set(problems.filter(([, d]) => d.status === 'no_account').map(([, d]) => d.platform))];
    const name = s => (S.devices.find(d => d.serial === s) || {name: s}).name;

    /* setHTML: смена параметра не схлопывает раскрытый список «требуют
       внимания» и не пересобирает сводку, если она не изменилась. */
    setHTML($('rdCheck'), !Object.keys(devices).length
        ? '<div class="rd-empty">Выберите телефоны</div>'
        : `<div class="rd-counts">${parts.join('<span class="rd-sep">·</span>')}</div>
      ${sc && sc.needs_accounts && sc.needs_accounts.length
            ? `<div class="rd-need">нужен аккаунт: ${sc.needs_accounts.map(p => PLATFORM_NAMES[p] || p).join(', ')}</div>` : ''}
      ${missing.map(p => `<button class="sm" ${RD.autobindRequests.has(rdAutobindKey(p)) ? 'disabled aria-busy="true"' : ''} onclick="rdAutobind('${p}')">
          <svg class="ic"><use href="#i-phone"/></svg>Раздать аккаунты ${PLATFORM_NAMES[p] || p}</button>`).join(' ')}
      ${problems.length ? `<details class="rd-list"${problems.length <= 5 ? ' open' : ''}>
          <summary>Требуют внимания · ${problems.length}</summary>
          <ul>${problems.map(([s, d]) => `<li><span class="rd-c rd-c--${(RD_STATUS[d.status] || ['Статус не определён', 'warn'])[1]}">●</span>
            ${esc(name(s))} — ${d.reason ? esc(d.reason) : (RD_STATUS[d.status] || ['Статус не определён'])[0]}${d.platform ? ' ' + (PLATFORM_NAMES[d.platform] || d.platform) : ''}
            ${RD_RUNNABLE.has(d.status) ? '' : '<small>(пропустим)</small>'}</li>`).join('')}</ul></details>` : ''}`);

    const k = rdRunnable().length;
    const go = $('rdGo');
    rdRenderTrial(name);
    rdRenderShots();
    go.textContent = rdLaunchLabel(k);
    const binding = (sc?.needs_accounts || []).some(p => RD.autobindRequests.has(rdAutobindKey(p)));
    disableWithReason(go, !k || RD.submitting || binding || RD.parameterSetReview,
        RD.parameterSetReview ? 'Проверьте изменившийся набор параметров' : binding ? t('accounts.saving') : 'Нет готовых телефонов');
    rdReadinessRender();
}

/* Android observations share the existing bounded collector and evidence
   renderer. This is advisory evidence, never external-service admission. */
const RD_READINESS_TTL_MS = 30000;

function rdReadinessScope() {
    if (RD.mode === 'accounts' || RD.dataMode) return null;
    const repeat = $('rdRepeat')?.value;
    if (RD.mode === 'groups') {
        const groups = [...document.querySelectorAll('.grun select')].filter(sel => sel.value)
            .map(sel => ({group: sel.dataset.group, scenario: sel.value,
                serials: rdOnline(S.devices.filter(d => d.group === sel.dataset.group)).sort()}));
        const serials = [...new Set(groups.flatMap(g => g.serials))].sort();
        return serials.length ? {serials, groups, key: JSON.stringify(['groups', groups, repeat])} : null;
    }
    const accepted = typeof rdMatchAccepted === 'function' ? rdMatchAccepted() : null;
    const sc = rdScenario(), serials = (accepted?.serials || rdTargets()).slice().sort();
    const requirements = typeof rdMatchAcceptedRequirements === 'function'
        ? rdMatchAcceptedRequirements() : accepted?.requirements || null;
    return sc && serials.length ? {serials, ...(requirements ? {requirements} : {}),
        key: JSON.stringify(['devices', sc.key, serials, rdParams(), repeat, rdTrialOn(),
            ...(rdTrialOn() && RD.trialFirst ? [RD.trialFirst] : []), ...(requirements ? [requirements] : [])])} : null;
}

function rdReadinessFor() {
    if (!$('modal')?.classList.contains('on')) return null;
    const result = $('rdReadiness')?._readiness;
    if (!result || result.key !== rdReadinessScope()?.key) return null;
    const elapsed = Date.now() - result.receivedAt, age = elapsed + (result.observationAgeMs || 0);
    return result.loading || (Number.isFinite(age) && elapsed >= 0 && age >= 0 && age < RD_READINESS_TTL_MS)
        ? result : null;
}

function rdReadinessInvalidate() {
    rdAdviceClose();
    const box = $('rdReadiness');
    if (!box) return;
    clearTimeout(box._timer);
    clearTimeout(box._expires);
    box._readiness = null;
}

function rdReadinessUpdate() {
    if (RD.mode === 'groups') rdReadinessRender();
    else if ($('rdGo')) rdRenderCheck();
}

function rdReadinessChanged() {
    if (typeof rdMatchChanged === 'function') rdMatchChanged('parameters');
    rdReadinessInvalidate();
    rdReadinessUpdate();
    rdReadinessQueue();
}

function rdReadinessQueue() {
    if (RD.mode === 'accounts' || RD.dataMode) return;
    const box = $('rdReadiness');
    if (!box || !$('modal').classList.contains('on')) return;
    clearTimeout(box._timer);
    if (!rdReadinessFor()) clearTimeout(box._expires);
    // Account checks keep their own generation/owner protection. Read only
    // once the current selection has settled; never submit from this timer.
    box._timer = setTimeout(() => {
        if ($('rdReadiness') !== box || !$('modal').classList.contains('on')) return;
        if (RD.mode === 'groups') {
            if ([...document.querySelectorAll('.grun select')].some(sel => sel.value && sel._checking)) return;
        } else if (RD.checkKey !== rdSelectionKey()) return;
        if (!rdReadinessFor()) return rdCheckReadiness();
    }, RD_PREFLIGHT_DEBOUNCE_MS);
}

async function rdCheckReadiness(force = false) {
    const box = $('rdReadiness'), scope = rdReadinessScope();
    if (!box || !$('modal').classList.contains('on') || !scope || scope.serials.length > 200
        || RD.submitting || $('rdRepeat')?._groupSubmitting || rdReadinessFor()?.loading) return;
    clearTimeout(box._timer);
    const result = {...scope, loading: true, devices: [], error: '', hasErrors: false, acknowledged: false};
    box._readiness = result;
    const current = () => $('rdReadiness') === box && box._readiness === result
        && $('modal').classList.contains('on') && scope.key === rdReadinessScope()?.key;
    rdReadinessUpdate();
    const requestedAt = Date.now();
    try {
        const data = await post('/api/devices/readiness', {serials: scope.serials, force: force === true, ...(scope.requirements ? {requirements: scope.requirements} : {})});
        if (!current()) return;
        result.receivedAt = Date.now();
        result.raw = data;
        result.devices = scope.serials.map(serial => {
            const item = data?.devices?.[serial];
            const valid = item && ['measured', 'partial', 'offline', 'error'].includes(item.status)
                && (!['measured', 'partial'].includes(item.status) || (item.report && typeof item.report === 'object'));
            if (valid && ['measured', 'partial'].includes(item.status) && tpObservationAge(item) === null)
                return {serial, status: 'error', error: {message: 'Время измерения неизвестно. Проверьте телефон заново.'}};
            return {...(valid ? item : {status: 'error', error: {message: 'Нет результата проверки. Повторите проверку.'}}), serial};
        });
        result.observationAgeMs = Math.max(0, ...result.devices.map(d =>
            ['measured', 'partial'].includes(d.status) ? tpReadinessResponseAge(d, data, requestedAt, result.receivedAt) || 0 : 0));
        result.hasErrors = result.devices.some(d => ['offline', 'error'].includes(d.status));
    } catch (error) {
        if (current()) { result.error = error.message || 'Проверка недоступна. Повторите запрос.'; result.hasErrors = true; }
    } finally {
        if (current()) {
            if (result.receivedAt === undefined) result.receivedAt = Date.now();
            result.loading = false;
            rdReadinessUpdate();
            // Make stale evidence visible before the operator presses Launch.
            // Never auto-submit, silently renew acknowledgement or rescan devices.
            clearTimeout(box._expires);
            const left = RD_READINESS_TTL_MS - (result.observationAgeMs || 0) - (Date.now() - result.receivedAt);
            if (left > 0) box._expires = setTimeout(() => {
                if (current() && !RD.submitting && !$('rdRepeat')?._groupSubmitting && !rdReadinessFor()) rdReadinessUpdate();
            }, left + 1);
        }
    }
}

function rdReadinessAcknowledge(value) {
    if (RD.submitting || $('rdRepeat')?._groupSubmitting || !$('modal')?.classList.contains('on')) return;
    const result = rdReadinessFor();
    if (!result) {
        // A native checkbox can toggle after its evidence has expired. Replace
        // that stale view and read again; never carry this consent forward.
        rdReadinessUpdate();
        rdReadinessQueue();
        return;
    }
    if (result.loading) return;
    result.acknowledged = value === true;
    rdReadinessUpdate();
    $('rdReadinessConsent')?.focus();
}

function rdReadinessRender() {
    if (rdCommandRender()) return;
    const box = $('rdReadiness');
    if (!box) return;
    const scope = rdReadinessScope(), result = rdReadinessFor();
    const expired = !result && box._readiness && !box._readiness.loading && box._readiness.key === scope?.key;
    const busy = RD.mode === 'groups' ? !!$('rdRepeat')?._groupSubmitting : RD.submitting;
    const oversized = scope && scope.serials.length > 200;
    const names = {measured: 'Измерено', partial: 'Часть данных', offline: 'Не подключён', error: 'Ошибка проверки'};
    const devices = [...(result?.devices || [])].sort((a, b) => tpReadinessEvidencePriority(a) - tpReadinessEvidencePriority(b));
    const counts = devices.reduce((all, d) => { all[d.status] = (all[d.status] || 0) + 1; return all; }, {});
    const button = RD.mode === 'groups' ? $('rdGroupStart') : $('rdGo');
    const matchIssue = RD.mode !== 'groups' && typeof rdMatchAcceptedIssue === 'function'
        ? rdMatchAcceptedIssue(result && {data: result.raw, receivedAt: result.receivedAt}) : '';
    const build = $('rdBuildResult');
    if (build) build.hidden = !!(matchIssue || !scope?.requirements?.apps?.length || !result?.raw || result.loading);
    const matchNote = matchIssue && result && !result.loading
        ? `<div class="rd-readiness-line"><p class="tp-error" role="status">${esc(matchIssue)}</p>
           <button type="button" class="sm" onclick="rdCheckReadiness(true)"${busy ? ' disabled' : ''}>Проверить заново</button></div>` : '';
    if (RD.mode === 'groups' && button) button.disabled = busy || !scope
        || [...document.querySelectorAll('.grun select')].some(sel => sel.value && sel._checking);
    if (button && scope && (oversized || !result || result.loading || (result.hasErrors && !result.acknowledged))) {
        button.disabled = true;
        if (!busy) button.textContent = result?.loading || !result && !expired && !oversized ? 'Проверяю телефоны…'
            : RD.mode === 'groups' ? 'Запустить выбранные группы' : rdLaunchLabel(rdRunnable().length);
    } else if (button && RD.mode === 'groups' && !busy) button.textContent = 'Запустить выбранные группы';
    if (button && matchIssue) button.disabled = true;
    box.hidden = !scope;
    if (!scope) { setHTML(box, ''); return; }
    const retry = `<button type="button" class="sm ghost" onclick="rdCheckReadiness(true)"${busy ? ' disabled' : ''}>Проверить заново</button>`;
    if (oversized) return setHTML(box, '<p class="tp-error" role="alert">За один запуск можно проверить до 200 телефонов. Выберите меньше телефонов или групп и запустите их отдельными партиями.</p>');
    if (expired) return setHTML(box, `<div class="rd-readiness-line" role="status">Проверка телефонов устарела. ${retry}</div>`);
    if (!result) { box.hidden = !matchNote; return setHTML(box, matchNote); }
    if (result.loading) return setHTML(box, matchNote + `<p class="rd-readiness-loading" role="status"><i aria-hidden="true"></i>${esc(t('runflow.checking'))}</p>`);
    const summary = Object.keys(names).filter(status => counts[status]).map(status => `${names[status].toLowerCase()}: ${counts[status]}`).join(' · ');
    setHTML(box, `${matchNote}<details class="rd-readiness-details"><summary>${devices.length && counts.measured === devices.length ? 'Диагностика Android' : 'Android · ' + esc(summary || 'проверка недоступна')}</summary>
      <div class="tp-readiness">
        <div class="rd-readiness-line"><p class="tp-readiness-meta">Данные об Android не гарантируют доступ к приложению.</p>${retry}</div>
        ${scope.groups ? `<p class="tp-readiness-meta">${scope.groups.map(g => `${esc(g.group)}: ${g.serials.length}`).join(' · ')}</p>` : ''}
        ${devices.length ? `<div class="tp-readiness-details"><ul>${devices.map(d => tpReadinessEvidenceDevice(d, names, !!scope.requirements, rdName(d.serial) || d.serial)).join('')}</ul></div>` : ''}
      </div></details>
      ${result.error ? `<p class="tp-error" role="alert">Проверка не завершена: ${esc(result.error)}</p>` : ''}
      ${result.hasErrors && !scope.requirements ? `<label class="rd-readiness-consent"><input id="rdReadinessConsent" type="checkbox" onchange="rdReadinessAcknowledge(this.checked)"${result.acknowledged ? ' checked' : ''}${busy ? ' disabled' : ''}><span>Продолжить без полной диагностики. Недоступные телефоны могут не запуститься.</span></label>` : ''}`);
}

/* ------------------------------------------------------ пробный запуск

   Сорок телефонов с неработающим сценарием — сорок сбоев и, бывает, сорок
   подозрительных действий подряд. Поэтому при запуске на нескольких сначала
   один телефон: прошёл — остальные запускаются сами, упал — ждём решения.

   План живёт на сервере (/api/run с trial_serial): раньше он был только в
   этой вкладке, и F5 во время проверки молча оставлял остальных без запуска.
   Ход пробы приходит в каждой задаче запуска полем `trial`. */

function rdTrialOn() {
    const box = $('rdTrial');
    return !!(box && box.checked && !$('rdTrialRow').hidden);
}

function rdRenderShots() {
    const input = $('rdStepShots');
    if (!input) return;
    // The multi-device trial endpoint does not forward step_shots.
    const trial = rdTrialOn(), pending = rdUnconfirmedCommand();
    if (trial) input.checked = false;
    input.disabled = trial || RD.submitting || !!$('rdScen')?._rdAccepted
        || !!(pending && pending.command_id !== $('rdScen')?._rdRetryCommand);
    const hint = $('rdShotsHint');
    if (hint) hint.textContent = trial ? t('runflow.shots_trial') : t('runflow.shots_hint');
}

function rdLaunchLabel(count) {
    if (!count) return 'Запустить';
    if (count > 1 && rdTrialOn()) return t('runflow.start_trial');
    return count === 1 ? 'Запустить' : `Запустить на ${count}`;
}

function rdRenderTrial(name) {
    const row = $('rdTrialRow');
    if (!row) return;
    const serials = rdRunnable();
    const plan = rdTrialPlan(serials, S.devices, RD.trialFirst, RD.check?.devices);
    row.hidden = !plan;
    const enabled = plan && $('rdTrial').checked;
    const busy = new Set(S.devices.filter(d => d.busy_job || d.busy_action || RD.check?.devices?.[d.serial]?.status === 'busy').map(d => d.serial));
    $('rdTrialHint').textContent = !plan ? '' : enabled
        ? (busy.has(plan.first) ? 'Пробный телефон занят. Проба встанет в очередь. ' : '')
            + t('run.proba_hint', {n: plan.rest.length}) + (Number($('rdRepeat')?.value) > 1 ? ' Проба входит в число повторов.' : '')
        : 'Без пробы. Занятые встанут в очередь, остальные начнут сразу.';
    const choice = $('rdTrialChoice'), select = $('rdTrialFirst');
    if (!choice || !select) return;
    choice.hidden = !enabled;
    if (!enabled) return;
    setHTML(select, serials.map(serial => `<option value="${esc(serial)}">${esc(name(serial) || serial)}${busy.has(serial) ? ' · занят' : ''}</option>`).join(''));
    select.value = plan.first;
}

/* Кто пробует первым: свободный телефон — занятый поставил бы проверку в
   очередь за чужим запуском. Один телефон — пробовать не на ком. */
function rdTrialPlan(serials, devices, preferred, checks = {}) {
    if (!serials || serials.length < 2) return null;
    const busy = new Set((devices || []).filter(d => d.busy_job || d.busy_action).map(d => d.serial));
    const free = serial => !busy.has(serial) && checks[serial]?.status !== 'busy';
    const first = serials.includes(preferred) ? preferred
        : serials.find(s => free(s) && checks[s]?.status !== 'login') || serials.find(free) || serials[0];
    return {first, rest: serials.filter(s => s !== first)};
}

function rdName(serial) {
    return S.devices.find(d => d.serial === serial)?.name || serial;
}

/* Ещё не решено, что с остальными: у полосы свои кнопки, «Перезапустить
   упавшие» рядом с ними только путает. */
function rdTrialPending(trial) {
    return !!trial && (trial.state === 'running' || trial.state === 'failed');
}

/* Что показать в полосе пробы — чистая функция от trial и пробной задачи.
   tone: '' идёт, 'warn' ждёт человека, 'bad' не прошла, 'ok' решено. */
function rdTrialView(trial, job) {
    if (!trial) return null;
    const name = trial.device_name || trial.serial;
    const n = trial.rest;
    const note = [];
    if (trial.skipped) note.push(t('run.propuscheny_ne_v_seti', {n: trial.skipped}));
    if (trial.error) note.push(trial.review_required ? trial.error : t('run.ostalnye_oshibka', {err: trial.error}));
    if (trial.state === 'failed') {
        const where = job && window.jobWhereStopped ? jobWhereStopped(job) : '';
        return {tone: trial.review_required ? 'warn' : 'bad', title: (trial.review_required ? t('run.proba_review', {name, n}) : t('run.proba_ne_proshla_bar', {name, n})),
            now: where || (trial.job_status === 'cancelled' ? t('run.proba_otmenena') : ''),
            note, acts: ['release', 'drop']};
    }
    if (trial.state === 'started')
        return {tone: 'ok', title: t('run.proba_proshla_bar', {name, n: trial.started}), now: '', note, acts: []};
    if (trial.state === 'forced')
        return {tone: 'ok', title: t('run.zapuscheno_na_ostalnyh', {n: trial.started}), now: '', note, acts: []};
    if (trial.state === 'dropped')
        return {tone: 'ok', title: t('run.ostalnye_ne_zapuskali', {n}), now: '', note, acts: []};
    const st = trial.job_status || (job && job.status);
    const now = st === 'held' ? t('run.proba_zhdyot_bar')
        : job && job.step_total && job.step_index >= 0
            ? t('run.proba_shag', {n: job.step_index + 1, total: job.step_total}) : t('run.proba_idyot');
    note.unshift(t('run.esli_proydyot', {n}));
    return {tone: st === 'held' ? 'warn' : '', title: t('run.proba_na', {name}), now, note, acts: ['drop']};
}

/* Полоса пробы: в группе запуска и в полосе «только этот запуск» (jobs.js).
   jobs — задачи одного запуска; trial одинаков у каждой из них. */
function rdTrialBarHtml(jobs) {
    const any = (jobs || []).find(j => j.trial);
    if (!any) return '';
    const trial = any.trial;
    const view = rdTrialView(trial, jobs.find(j => j.id === trial.job));
    const batch = esc(any.batch);
    const btn = {
        release: `<button class="sm" onclick="event.stopPropagation();rdTrialRelease('${batch}', this)">${esc(t('run.vse_ravno_zapustit'))}</button>`,
        drop: `<button class="sm ghost" onclick="event.stopPropagation();rdTrialDrop('${batch}', this)">${esc(view.tone === 'bad' ? t('run.otmenit') : t('run.ne_zapuskat_ostalnye'))}</button>`,
    };
    return `<div class="rd-trialbar${view.tone ? ' ' + view.tone : ''}" role="${view.tone === 'bad' ? 'alert' : 'status'}">
      <b>${esc(view.title)}</b>
      ${view.now ? `<span>${esc(view.now)}</span>` : ''}
      ${view.note.map(x => `<span class="dim">${esc(x)}</span>`).join('')}
      ${view.acts.length ? `<span class="rd-trialacts">${view.acts.map(a => btn[a]).join('')}</span>` : ''}</div>`;
}

/* Кнопка гаснет до ответа: второй клик дал бы 409, а не второй запуск, но
   выглядел бы как «первый не сработал». */
async function rdTrialAct(batch, btn, what) {
    const pending = rdTrialAct.pending || (rdTrialAct.pending = new Set());
    if (pending.has(batch)) return;
    pending.add(batch);
    const acts = btn && btn.closest ? btn.closest('.rd-trialacts') : null;
    const buttons = acts ? Array.from(acts.querySelectorAll('button')) : btn ? [btn] : [];
    buttons.forEach(button => { button.disabled = true; });
    try {
        const res = await post(`/api/run/trial/${encodeURIComponent(batch)}/${what}`);
        const tr = res.trial || {};
        if (what === 'release') toast(t('run.zapuscheno_na_ostalnyh', {n: tr.started || 0}), 'ok');
        else toast(t('run.ostalnye_ne_zapuskali', {n: tr.rest || 0}));
    } catch (e) {
        toast(e.message, 'bad');
    } finally {
        try { await pollJobs(); }
        finally {
            pending.delete(batch);
            buttons.forEach(button => { button.disabled = false; });
        }
    }
}

const rdTrialRelease = (batch, btn) => rdTrialAct(batch, btn, 'release');
const rdTrialDrop = (batch, btn) => rdTrialAct(batch, btn, 'cancel');

/* Сообщить о повороте пробы, где бы человек ни был: журнал опрашивается и
   вне «Запусков». Первое появление запуска молчит — после F5 это старая
   новость, а не поворот. */
const RD_TRIAL_SEEN = new Map();

function rdTrialNotice(jobs) {
    for (const j of jobs || []) {
        const tr = j.trial;
        if (!tr || j.id !== tr.job) continue;
        const key = tr.state + '/' + tr.job_status;
        const was = RD_TRIAL_SEEN.get(j.batch);
        RD_TRIAL_SEEN.set(j.batch, key);
        if (was === undefined || was === key) continue;
        const name = tr.device_name || tr.serial;
        const show = {label: t('run.pokazat'), onClick: () => showRuns(j.batch)};
        if (tr.state === 'started') toast(t('run.proba_proshla', {n: tr.started}), 'ok', show);
        else if (tr.state === 'failed' && !was.startsWith('failed/'))
            toast((tr.review_required ? t('run.proba_review', {name, n: tr.rest}) : t('run.proba_ne_proshla', {name, n: tr.rest})), tr.review_required ? 'warn' : 'bad', show);
        else if (tr.state === 'running' && tr.job_status === 'held')
            toast(t('run.proba_zhdyot', {name}), '', show);
    }
}

function rdAutobindKey(platform, serials = rdTargets()) {
    return JSON.stringify([platform, serials.slice().sort()]);
}

async function rdAutobind(platform) {
    if (RD.mode === 'accounts' || RD.dataMode) return;
    const select = $('rdScen');
    if (!select || !$('modal').classList.contains('on') || RD.submitting) return;
    const serials = rdTargets();
    if (!serials.length) return toast(t('accounts.net_telefonov'), 'bad');
    const key = rdAutobindKey(platform, serials), selection = rdSelectionKey();
    if (RD.autobindRequests.has(key)) return;
    const current = () => $('rdScen') === select && $('modal').classList.contains('on')
        && rdSelectionKey() === selection;
    RD.autobindRequests.add(key);
    rdRenderCheck();
    try {
        const res = await post('/api/accounts/autobind', {platform, serials});
        if (!current()) return;
        toast(res.count ? `${PLATFORM_NAMES[platform]}: привязано ${res.count}`
            : `${PLATFORM_NAMES[platform]}: свободных аккаунтов нет — добавьте в «Аккаунтах»`,
            res.count ? 'ok' : 'bad');
    } catch (e) {
        if (current()) toast(e.message, 'bad');
    } finally {
        RD.autobindRequests.delete(key);
        // A reopened dialog for these phones also needs a fresh check after the
        // shared account mutation. Never copy the old response into its state.
        if ($('rdScen') && $('modal').classList.contains('on')
            && rdAutobindKey(platform) === key) rdRefresh();
    }
}

/* -------------------------------------------------------------- запуск */

function rdParams() {
    return paramsRead(rdScenario(), 'rd_');
}

/* Keep only identity, source and the capture flag: parameters may contain credentials.
   Web Locks serialize reservation across tabs; unavailable storage/locks fail
   closed instead of silently falling back to an unprotected submission. */
function rdPendingCommand() {
    return store.get(RD_COMMAND_KEY, null);
}

// Recovery must remain reachable even after the scenario was deleted.
function rdOpenCommandRecovery(pending) {
    clearTimeout(RD.timer); ++RD.seq;
    RD.mode = 'devices'; RD.dataMode = false; RD.submitting = false;
    $('mTitle').textContent = 'Проверка отправленного запуска';
    $('mBody').innerHTML = `<div class="rd"><input id="rdScen" type="hidden">
      <p>Проверяем только ранее отправленную команду. Новый запуск не отправляется.</p>
      ${pending.source === 'groups' ? '<p>Отправка остальных групп остановлена. После проверки выберите только оставшиеся группы для нового запуска.</p>' : ''}
      <p id="rdFormError" class="rd-err" role="alert"></p></div>`;
    $('mActs').innerHTML = `<button id="rdGo" class="primary" onclick="rdGo()">Проверить отправленный запуск</button>`;
    const select = $('rdScen');
    select._rdRecoveryOnly = true;
    select._rdRecoveryPending = {...pending};
    select._rdRecoveryCommand = pending.command_id;
    modalSheet('wide'); openModal(); rdCommandRender();
    return select;
}

// One shared reservation for ordinary UI entry points. No payload or secrets
// are persisted. Callers with an uncertain command can only recover it.
async function rdReserveCommand({isCurrent, pending = null, source = ''}) {
    if (typeof navigator === 'undefined' || !navigator.locks?.request
        || typeof crypto === 'undefined' || !crypto.randomUUID) {
        throw Error('Для безопасного запуска нужен браузер с Web Locks и защищённое соединение (HTTPS или localhost).');
    }
    return navigator.locks.request(RD_COMMAND_KEY, () => {
        if (!isCurrent()) return null;
        const existing = rdPendingCommand() || pending;
        if (existing) return {pending: existing};
        const commandId = crypto.randomUUID();
        store.set(RD_COMMAND_KEY, {command_id: commandId, ...(source ? {source} : {})});
        if (rdPendingCommand()?.command_id !== commandId) {
            throw Error('Не удалось сохранить ID запуска в браузере. Разрешите локальное хранилище и повторите. Задачи не отправлены.');
        }
        return {commandId};
    });
}

function rdUnconfirmedCommand() {
    const select = $('rdScen');
    const commandId = select?._rdCommandId || select?._rdRecoveryCommand;
    return rdPendingCommand() || (commandId && !select._rdAccepted
        ? {...select._rdRecoveryPending, command_id: commandId} : null);
}

async function rdCommandClear(commandId) {
    if (typeof navigator === 'undefined' || !navigator.locks?.request) return;
    await navigator.locks.request(RD_COMMAND_KEY, () => {
        if (rdPendingCommand()?.command_id === commandId) store.set(RD_COMMAND_KEY, null);
    });
}

function rdCommandErrorCode(error) {
    try { return JSON.parse(error.message).code || ''; } catch (_) { return ''; }
}

function rdCapacityRefusal(error) {
    try {
        const detail = JSON.parse(error.message);
        return error.status === 429 && detail.code === 'queue_capacity_exceeded'
            && detail.submission_state === 'not_enqueued' && !detail.command_consumed && !error.command_consumed;
    } catch (_) { return false; }
}

function rdCommandRejected(error) {
    return rdCapacityRefusal(error) || ([400, 409].includes(error.status)
        && rdCommandErrorCode(error) === 'run_command_rejected');
}

function rdCommandErrorMessage(error) {
    return rdCapacityRefusal(error)
        ? 'Очередь заполнена. Этот запуск не отправлен. Дождитесь завершения задач или отмените ожидающие запуски.'
        : error.message;
}

function rdCommandReceipt(res, commandId) {
    return res?.ok === true && res.command_id === commandId
        && typeof res.batch === 'string' && res.batch
        && Array.isArray(res.jobs) && res.jobs.length
        && res.jobs.every(job => typeof job?.id === 'string' && job.id && job.batch === res.batch);
}

function rdCommandRender() {
    if (RD.mode === 'groups') {
        const owner = $('rdRepeat'), button = $('rdGroupStart');
        if (!button || !(rdPendingCommand() || owner?._rdGroupPending)) return false;
        button.disabled = !!owner?._groupSubmitting;
        button.textContent = button.disabled ? 'Запускаю…' : 'Проверить отправленный запуск';
        return true;
    }
    if (RD.mode !== 'devices' || RD.dataMode) return false;
    const pending = rdUnconfirmedCommand(), select = $('rdScen'), go = $('rdGo');
    if (!pending || !select || !go || select._rdAccepted) return false;
    if (select._rdRetryCommand && select._rdRetryCommand === pending.command_id && !RD.submitting) return false;
    go.disabled = RD.submitting;
    go.textContent = RD.submitting ? 'Проверяю отправленный запуск…' : 'Проверить отправленный запуск';
    const error = $('rdFormError');
    if (error) {
        error.hidden = false;
        error.textContent = select._rdCommandMessage
            || 'Есть отправленный запуск без подтверждённого результата. Сначала проверьте его; новая команда не будет отправлена.';
    }
    return true;
}

async function rdRecoveredReceipt(res, select, isCurrent) {
    // The durable receipt contains identity only. A matching command ID does
    // not prove that this owner's payload won a race with another tab.
    // Fetch authoritative metadata only for the existing one-job consumer.
    const acceptReceipt = select._rdAcceptReceiptId === res.command_id ? select._rdAcceptReceipt : null;
    if (acceptReceipt && res.jobs.length === 1) {
        try {
            const identity = res.jobs[0];
            const job = await api('/api/jobs/' + encodeURIComponent(identity.id));
            if (job?.id === identity.id && job.batch === res.batch && job.serial === identity.serial
                && typeof job.scenario_key === 'string' && job.params && typeof job.params === 'object'
                && !Array.isArray(job.params)) {
                await acceptReceipt({...res, jobs: [job]}, true);
                return;
            }
        } catch (_) { /* The run is accepted; missing metadata cannot authorize a retry. */ }
    }
    if (isCurrent()) {
        toast('Запуск найден. Результат доступен в запусках.', 'ok');
        closeModal();
        showRuns(res.batch, res.jobs.length === 1 ? res.jobs[0].id : null);
    }
}

async function rdRecoverCommand(pending, select = $('rdScen')) {
    if (RD.mode !== 'devices' || RD.dataMode || RD.submitting || !select) return;
    const view = S.view;
    const current = () => $('rdScen') === select && $('modal').classList.contains('on') && S.view === view
        && (!select._rdRecoveryOwnerCurrent || select._rdRecoveryOwnerCurrent());
    RD.submitting = true;
    select._rdRetryCommand = null;
    select._rdRecoveryCommand = pending.command_id;
    select._rdRecoveryPending = {...pending};
    rdCommandRender();
    try {
        if (typeof pending.command_id !== 'string' || !pending.command_id) throw Error('Повреждена запись отправленного запуска. Проверьте журнал запусков.');
        const res = await api('/api/run/commands/' + encodeURIComponent(pending.command_id));
        if (!rdCommandReceipt(res, pending.command_id)) throw Error('Сервер не подтвердил результат запуска. Повторите проверку.');
        await rdCommandClear(pending.command_id);
        select._rdAccepted = true;
        // Reopened owners do not inherit callbacks or submitted parameters.
        await rdRecoveredReceipt(res, select, current);
    } catch (error) {
        if (!current()) return;
        if (error.status === 404 && !pending.source && !select._rdRecoveryOnly) {
            select._rdRetryCommand = pending.command_id;
            select._rdCommandMessage = 'Сервер пока не нашёл команду. Проверьте параметры и нажмите запуск для повторной отправки с тем же ID. Новая команда не создаётся.';
        } else if (rdCommandRejected(error)) {
            // The server retains a rejected receipt only when no job was queued.
            await rdCommandClear(pending.command_id);
            select._rdCommandId = null;
            select._rdRecoveryCommand = null;
            select._rdRecoveryPending = null;
            select._rdAcceptReceipt = null;
            select._rdAcceptReceiptId = null;
            if (!current()) return;
            select._rdCommandMessage = rdCapacityRefusal(error) ? rdCommandErrorMessage(error)
                : 'Сервер отклонил запуск до постановки задач. Исправьте данные и повторите запуск.';
        } else {
            select._rdCommandMessage = 'Исход отправки пока неизвестен. Повторная отправка заблокирована. Проверьте запуск ещё раз или откройте «Запуски».';
        }
        const node = $('rdFormError');
        if (node) { node.hidden = false; node.textContent = select._rdCommandMessage; }
    } finally {
        if ($('rdScen') === select) {
            RD.submitting = false;
            if (current()) rdRenderCheck();
        }
    }
}

async function rdGo() {
    if (RD.mode === 'accounts' || RD.dataMode) return;
    if (RD.submitting || RD.suggestChecking || $('rdScen')?._rdAccepted) return;
    const pending = rdUnconfirmedCommand();
    if (pending && (!$('rdScen')._rdRetryCommand || $('rdScen')._rdRetryCommand !== pending.command_id)) return rdRecoverCommand(pending);
    const sc = rdScenario();
    if (!sc || $('rdScen')?._rdRecoveryOnly) return;
    const tested = $('rdScen')._rdTested;
    if (tested && tested.scenario !== sc.key) {
        const error = $('rdFormError');
        if (error) { error.hidden = false; error.textContent = 'Выбран другой сценарий. Закройте окно и проверьте его перед запуском.'; }
        return;
    }
    if (!rdPresetReady()) return;
    if (RD.checkKey !== rdSelectionKey()) {
        rdRefresh();
        return;
    }
    const serials = rdRunnable();
    if (!serials.length) return;
    const go = $('rdGo');
    if (go.disabled || RD.submitting) return;
    const select = $('rdScen');
    const repeatInput = $('rdRepeat');
    const repeat = Number(repeatInput.value);
    const error = $('rdFormError');
    if (!Number.isInteger(repeat) || repeat < 1 || repeat > 200) {
        repeatInput.setAttribute('aria-invalid', 'true');
        repeatInput.setAttribute('aria-describedby', 'rdFormError');
        if (error) { error.hidden = false; error.textContent = t('run.repeat_invalid'); }
        const repeatDetails = repeatInput.closest?.('details');
        if (repeatDetails) repeatDetails.open = true;
        repeatInput.focus();
        return;
    }
    repeatInput.removeAttribute('aria-invalid');
    repeatInput.removeAttribute('aria-describedby');
    if (error) { error.hidden = true; error.textContent = ''; }
    const readiness = rdReadinessFor();
    if (!readiness) return rdCheckReadiness();
    if (readiness.loading || (readiness.hasErrors && !readiness.acknowledged)) return;
    const matchIssue = typeof rdMatchAcceptedIssue === 'function'
        ? rdMatchAcceptedIssue({data: readiness.raw, receivedAt: readiness.receivedAt}) : '';
    if (matchIssue) {
        if (error) { error.hidden = false; error.textContent = matchIssue; }
        rdRenderCheck();
        return;
    }
    if (RD.suggestion?.key === rdSelectionKey()
        && !await rdSuggestionFresh(serials, $('rdScen'))) return;
    const shots = RD.flow && !rdTrialOn() && !!$('rdStepShots')?.checked;
    if (pending && shots !== (pending.step_shots === true)) {
        if (error) {
            error.hidden = false;
            error.textContent = shots ? t('runflow.shots_retry_off') : t('runflow.shots_retry_on');
        }
        $('rdStepShots')?.focus();
        return;
    }
    RD.submitting = true;
    rdRenderShots();
    go.disabled = true;   // двойной клик давал два пакета по 40 задач
    go.textContent = 'Запускаю…';
    const params = rdParams();
    // Do not silently switch trial phones if a background poll changed busy flags.
    const trial = rdTrialOn() ? rdTrialPlan(serials, S.devices, $('rdTrialFirst')?.value || RD.trialFirst, RD.check?.devices) : null;
    const onAccepted = select._rdOnAccepted;
    const view = S.view;
    const isCurrent = () => $('rdScen') === select && $('modal').classList.contains('on') && S.view === view;
    const submitted = JSON.parse(JSON.stringify({scenario:sc.key, serials, params, repeat,
        ...(shots ? {step_shots:true} : {}),
        ...(trial ? {trial_serial:trial.first} : {}),
        ...(tested ? {expected_revision:tested.revision} : {})}));
    let callbackCommandId = null;
    const acceptReceipt = async (res, recovered = false) => {
        if (isCurrent()) {
            if (recovered) toast('Запуск найден. Результат доступен в запусках.', 'ok');
            else if (trial) toast(t('run.proba_poshla', {name: rdName(trial.first), n: trial.rest.length}), 'ok');
            else toast(`${sc.name}: запущено на ${serials.length} тел.`, 'ok');
        }
        // Receipt consumers cannot turn a successful submission into a retryable
        // form error. Keep ordinary navigation when they decline or cannot track it.
        if (onAccepted && callbackCommandId && callbackCommandId === res?.command_id && res?.ok === true && typeof res.batch === 'string' && res.batch
            && Array.isArray(res.jobs) && res.jobs.length
            && res.jobs.every(job => typeof job?.id === 'string' && job.id && job.batch === res.batch)) {
            try {
                // A closed caller can persist its receipt, but must not take
                // over the new UI. Use the captured callback, never RD state.
                if (await onAccepted(res, submitted, {isCurrent}) === true) return;
            } catch (error) {
                if (isCurrent()) toast('Запуск принят. Не удалось открыть его проверку; результат доступен в запусках.', 'warn');
            }
        }
        if (!isCurrent()) return;
        closeModal();
        showRuns(res.batch, res.jobs.length === 1 ? res.jobs[0].id : null);
    };
    try {
        if (typeof navigator === 'undefined' || !navigator.locks?.request
            || typeof crypto === 'undefined' || !crypto.randomUUID) {
            throw Error('Для безопасного запуска нужен браузер с Web Locks и защищённое соединение (HTTPS или localhost).');
        }
        const reservation = await navigator.locks.request(RD_COMMAND_KEY, () => {
            if (!isCurrent()) return null;
            const existing = rdUnconfirmedCommand();
            if (existing && (!select._rdRetryCommand || select._rdRetryCommand !== existing.command_id)) return {recover: existing};
            const commandId = existing?.command_id || crypto.randomUUID();
            select._rdRetryCommand = null;
            // A 404 retry uses the same ID. Omitting false keeps older fingerprints valid.
            store.set(RD_COMMAND_KEY, {command_id: commandId, ...(shots ? {step_shots:true} : {})});
            if (rdPendingCommand()?.command_id !== commandId) {
                throw Error('Не удалось сохранить ID запуска в браузере. Разрешите локальное хранилище и повторите. Задачи не отправлены.');
            }
            return {commandId, retry: !!existing};
        });
        if (!reservation) return;
        if (!isCurrent()) {
            // Only a fresh reservation is known not to have queued work.
            // A retry keeps the original uncertain command even before this POST.
            if (reservation.commandId && !reservation.retry) await rdCommandClear(reservation.commandId);
            return;
        }
        if (reservation.recover) {
            RD.submitting = false;
            return await rdRecoverCommand(reservation.recover, select);
        }
        submitted.command_id = reservation.commandId;
        // Freeze the first submitted scope/callback. A 404 retry may carry
        // edited fields, but cannot rewrite the original consumer's evidence.
        if (select._rdAcceptReceiptId !== reservation.commandId) {
            select._rdAcceptReceipt = null;
            select._rdAcceptReceiptId = null;
        }
        callbackCommandId = reservation.commandId;
        if (!reservation.retry && onAccepted) {
            select._rdAcceptReceipt = acceptReceipt;
            select._rdAcceptReceiptId = callbackCommandId;
        }
        select._rdCommandId = reservation.commandId;
        select._rdRecoveryPending = {command_id: reservation.commandId, ...(shots ? {step_shots:true} : {})};
        /* С пробой сервер сам запустит остальных, когда она пройдёт. */
        const res = await post('/api/run', submitted);
        if (!rdCommandReceipt(res, reservation.commandId)) throw Error('Сервер не подтвердил результат запуска. Проверьте отправленный запуск.');
        select._rdAccepted = true;
        await rdCommandClear(reservation.commandId);
        if (reservation.retry) await rdRecoveredReceipt(res, select, isCurrent);
        else await acceptReceipt(res);
    } catch (e) {
        if (!isCurrent()) return;
        if (submitted.command_id && rdCommandRejected(e)) {
            await rdCommandClear(submitted.command_id);
            select._rdCommandId = null;
            select._rdRecoveryCommand = null;
            select._rdRecoveryPending = null;
            select._rdAcceptReceipt = null;
            select._rdAcceptReceiptId = null;
            select._rdCommandMessage = '';
            if (!isCurrent()) return;
        }
        if (error) {
            error.hidden = false;
            error.textContent = rdCommandErrorMessage(e);
            if (rdPendingCommand()) select._rdCommandMessage = 'Ответ на отправку не получен или не подтверждён. Сначала проверьте отправленный запуск; повторной отправки не будет.';
        } else toast(e.message, 'bad');

    } finally {
        if ($('rdScen') === select) {
            RD.submitting = false;
            if (select._rdAccepted) { go.disabled = true; go.textContent = 'Запуск принят'; }
            else if ($('modal').classList.contains('on')) rdRenderCheck();
        }
    }
}

/* --------------------------------------------------------- по группам

   «VK-группа качает ленту, TG-группа пишет в чаты» — каждой группе свой
   сценарий одним нажатием. Готовность считается так же, как в основном
   окне, но коротко: сколько в группе запустится. */

function rdGroupsOpen() {
    RD.mode = 'groups';
    RD.submitting = false;
    const groups = rdGroups();
    if (!groups.length) return toast('сначала назначьте группы: выберите телефоны → Действия → Группа', 'bad');
    const opts = '<option value="">— не запускать —</option>'
        + S.scenarios.map(s => `<option value="${esc(s.key)}">${esc(s.name)}</option>`).join('');
    $('mTitle').textContent = 'Сценарии по группам';
    $('mBody').innerHTML = `<div class="rd-groups-intro">Выберите сценарий для нужных групп. Остальные телефоны останутся свободны.</div>
      <div class="grun">${groups.map((g, i) => {
        const online = rdOnline(S.devices.filter(d => d.group === g)).length;
        return `<div class="rd-group-row">
        <div class="rd-group-name"><svg class="ic" aria-hidden="true"><use href="#i-grid"/></svg><div><strong>${esc(g)}</strong><span>В сети: ${online}</span></div></div>
        <label for="rdGroupScenario${i}">Сценарий<select id="rdGroupScenario${i}" data-group="${esc(g)}" onchange="rdReadinessInvalidate();rdGroupCheck(this)" ${online ? '' : 'disabled'}>${online ? opts : '<option value="">Нет телефонов в сети</option>'}</select></label>
        <div class="rd-gc" data-gc="${esc(g)}" role="status"></div></div>`;
      }).join('')}</div>
      <div class="rd-group-options"><label class="bulk-row rd-repeat">Повторов на телефон
        <input type="number" id="rdRepeat" value="1" min="1" max="200" oninput="rdReadinessChanged()"></label>
      <p class="rd-need">Используются сохранённые параметры сценариев.</p></div>
      <div id="rdReadiness" class="rd-readiness" hidden></div>
      <p id="rdFormError" class="rd-err" role="alert" hidden></p>`;
    $('mActs').innerHTML = `<button onclick="closeModal()">Отмена</button>
      <button id="rdGroupStart" class="primary" onclick="rdGroupsGo(event)" disabled>Запустить выбранные группы</button>`;
    modalSheet('wide');
    openModal();
}

function rdGroupSelectionKey(sel) {
    return JSON.stringify([sel.value, rdOnline(S.devices.filter(d => d.group === sel.dataset.group)).sort()]);
}

async function rdGroupCheck(sel) {
    const start = $('rdGroupStart');
    if (start) start.disabled = Boolean($('rdRepeat')?._groupSubmitting)
        || ![...document.querySelectorAll('.grun select')].some(item => item.value);
    const cell = document.querySelector(`[data-gc="${CSS.escape(sel.dataset.group)}"]`);
    const seq = sel._seq = (sel._seq || 0) + 1;
    const key = rdGroupSelectionKey(sel);
    sel._check = null;
    sel._checkKey = null;
    sel._checking = !!sel.value;
    rdReadinessRender();
    if (!sel.value) { setText(cell, ''); rdReadinessQueue(); return; }
    setText(cell, '');
    const scenario = sel.value;
    const serials = rdOnline(S.devices.filter(d => d.group === sel.dataset.group));
    const owned = () => seq === sel._seq && $('modal').classList.contains('on')
        && [...document.querySelectorAll('.grun select')].includes(sel);
    const current = () => owned() && key === rdGroupSelectionKey(sel);
    try {
        const check = await post('/api/run/preflight', {scenario, serials});
        if (!current()) return;
        sel._check = check;
        sel._checkKey = key;
        const ok = Object.values(check.devices).filter(d => RD_RUNNABLE.has(d.status)).length;
        const skip = serials.length - ok;
        cell.innerHTML = `<span class="rd-c rd-c--ok"><b>${ok}</b> запустятся</span>`
            + (skip ? ` <span class="rd-c rd-c--bad">${skip} пропустим</span>` : '');
    } catch (e) {
        if (!current()) return;
        sel._check = null;
        sel._checkKey = null;
        setText(cell, e.message);
    } finally {
        if (owned()) {
            sel._checking = false;
            // Live device polling can change the scope without a select event.
            // Reject old facts, but do not strand this owner's pending flag.
            if (key !== rdGroupSelectionKey(sel)) {
                rdReadinessInvalidate();
                rdGroupCheck(sel);
            } else { rdReadinessRender(); rdReadinessQueue(); }
        }
    }
}

async function rdGroupsGo(ev) {
    const btn = ev && ev.currentTarget;
    if (btn && btn.disabled) return;
    const repeatInput = $('rdRepeat');
    if (!repeatInput || repeatInput._groupSubmitting) return;
    const pending = rdPendingCommand() || repeatInput._rdGroupPending;
    if (pending) return rdRecoverCommand(pending, rdOpenCommandRecovery(pending));
    const repeat = Number(repeatInput.value);
    const error = $('rdFormError');
    if (!Number.isInteger(repeat) || repeat < 1 || repeat > 200) {
        repeatInput.setAttribute('aria-invalid', 'true');
        repeatInput.setAttribute('aria-describedby', 'rdFormError');
        if (error) { error.hidden = false; error.textContent = t('run.repeat_invalid'); }
        repeatInput.focus();
        return;
    }
    repeatInput.removeAttribute('aria-invalid');
    repeatInput.removeAttribute('aria-describedby');
    if (error) { error.hidden = true; error.textContent = ''; }
    const plan = [...document.querySelectorAll('.grun select')].filter(sel => sel.value)
        .map(sel => ({sel, scenario: sel.value, key: rdGroupSelectionKey(sel)}));
    /* До блокировки кнопки: иначе она оставалась «Запускаю…» навсегда. */
    if (!plan.length) return toast('выберите сценарий хотя бы для одной группы', 'bad');
    /* Владение всем обработчиком, не только preflight: другой диалог нельзя
       закрывать или покидать после ответа старого запроса. */
    const view = S.view;
    const current = () => $('rdRepeat') === repeatInput && $('modal').classList.contains('on') && S.view === view
        && plan.every(({sel}) => [...document.querySelectorAll('.grun select')].includes(sel));
    if (!current()) return;
    const readiness = rdReadinessFor();
    if (!readiness) return rdCheckReadiness();
    if (readiness.loading || (readiness.hasErrors && !readiness.acknowledged)) return;
    // A reopened dialog owns a new input; stale completion cannot unlock it.
    repeatInput._groupSubmitting = true;
    if (btn) {
        btn.disabled = true;
        btn.textContent = 'Запускаю…';
    }
    let total = 0, phones = 0, acceptedGroups = 0;
    try {
        for (const {sel, scenario, key} of plan) {
            if (!current()) return;
            // Earlier requests may take time. A later group must never adopt a new
            // scenario or extra phones that were not in the submitted selection.
            if (key !== rdGroupSelectionKey(sel)) continue;
            if (!sel._check || sel._checkKey !== key) await rdGroupCheck(sel);
            if (!current()) return;
            if (!sel._check || sel._checkKey !== key || key !== rdGroupSelectionKey(sel)) continue;
            const devs = (sel._check && sel._check.devices) || {};
            const serials = Object.keys(devs).filter(s => RD_RUNNABLE.has(devs[s].status));
            if (!serials.length) continue;
            const submitted = JSON.parse(JSON.stringify({scenario, serials, repeat}));
            const reservation = await rdReserveCommand({isCurrent: current, source: 'groups', pending: repeatInput._rdGroupPending});
            if (!reservation) return;
            if (!current()) {
                // Release only our unused reservation, never another owner's ID.
                if (reservation.commandId) await rdCommandClear(reservation.commandId);
                return;
            }
            if (reservation.pending) {
                return await rdRecoverCommand(reservation.pending, rdOpenCommandRecovery(reservation.pending));
            }
            // The lock may have waited while the user changed this group's
            // scenario, recipients or repeat count. Recheck immediately before POST.
            const readyNow = Object.keys(sel._check?.devices || {}).filter(s => RD_RUNNABLE.has(sel._check.devices[s].status));
            if (key !== rdGroupSelectionKey(sel) || sel._checkKey !== key
                || Number(repeatInput.value) !== repeat
                || JSON.stringify(readyNow.sort()) !== JSON.stringify([...serials].sort())) {
                await rdCommandClear(reservation.commandId);
                throw Error('Выбор группы изменился во время подготовки. Проверьте состав и повторите запуск. Задачи этой группы не отправлены.');
            }
            submitted.command_id = reservation.commandId;
            repeatInput._rdGroupPending = {command_id: reservation.commandId, source: 'groups'};
            const res = await post('/api/run', submitted);
            if (!rdCommandReceipt(res, reservation.commandId)) throw Error('Сервер не подтвердил результат запуска.');
            await rdCommandClear(reservation.commandId);
            repeatInput._rdGroupPending = null;
            if (!current()) return;
            total += res.jobs.length;
            phones += serials.length;
            acceptedGroups++;
            // Accepted groups cannot be replayed by another click after a later
            // group fails. The remaining selection never resumes automatically.
            sel.value = '';
            sel._check = null; sel._checkKey = null;
        }
        if (!current()) return;
        closeModal();
        if (total) {
            toast(`запущено на ${phones} тел.`, 'ok');
            showRuns();
        } else {
            toast('в группах нет готовых телефонов', 'bad');
        }
    } catch (e) {
        if (!current()) return;
        if (repeatInput._rdGroupPending && rdCapacityRefusal(e)) {
            await rdCommandClear(repeatInput._rdGroupPending.command_id);
            repeatInput._rdGroupPending = null;
            if (!current()) return;
        }
        if (error) {
            error.hidden = false;
            error.textContent = repeatInput._rdGroupPending
                ? `Принято групп: ${acceptedGroups}. Исход последней отправки неизвестен. Остальные группы остановлены. Проверьте отправленный запуск; повторной отправки не будет.`
                : rdCommandErrorMessage(e);
        } else toast(e.message, 'bad');
    } finally {
        repeatInput._groupSubmitting = false;
        if (current() && btn) {
            btn.disabled = ![...document.querySelectorAll('.grun select')].some(sel => sel.value);
            btn.textContent = repeatInput._rdGroupPending ? 'Проверить отправленный запуск' : 'Запустить выбранные группы';
            rdReadinessInvalidate();
            rdReadinessRender();
        }
    }
}

window.openRunDialog = openRunDialog;
window.rdTrialBarHtml = rdTrialBarHtml;
window.rdTrialPending = rdTrialPending;
window.rdTrialNotice = rdTrialNotice;
