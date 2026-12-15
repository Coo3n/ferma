/* Единые настройки ИИ: подключение модели, помощник по экрану и его лимиты.
   Грузится ПОСЛЕ ai-wizard.js и подменяет aiSetPaint / aiServerCard (присваиванием в window,
   поэтому вызовы внутри ai-wizard.js попадают сюда) и оборачивает aiSetClick.
   Рекомендация Ollama использует те же задачи загрузки, что и ручная настройка.
   Ключ в браузер не приходит (только маска) и уходит лишь вместе с формой подключения. */

const AP = {list: null, loading: false, err: '', sel: null, changing: false, key: '', model: '', url: '',
    region: '', models: null, mErr: '', mseq: 0, mBusy: false, manualModel: false, modelTimer: null,
    selectionSeq: 0, editSeq: 0, busy: false, status: null, auto: null,
    edits: {}, advancedOpen: false, clearKey: false, usage: null, usageErr: '',
    usageBusy: false, usageLoaded: false, usageOpen: false, usageSeq: 0};

function apDialogOwner() {
    const panel = $('aiSet'), seq = AP.selectionSeq;
    return () => !!panel && panel.isConnected && $('aiSet') === panel
        && !!$('modal')?.classList.contains('on') && AP.selectionSeq === seq;
}

function apDialogReset() {
    if (typeof aiRecoveryReset === 'function') aiRecoveryReset();
    if (AP.modelTimer) clearTimeout(AP.modelTimer);
    apStopWaiting(AP.auto);
    AP.selectionSeq++; AP.mseq++; AP.usageSeq++;
    if ($('apKey')) $('apKey').value = '';
    Object.assign(AP, {sel: null, changing: false, key: '', model: '', url: '', region: '',
        models: null, mErr: '', mBusy: false, manualModel: false, modelTimer: null,
        busy: false, status: null, auto: null, edits: {}, advancedOpen: false, clearKey: false,
        usage: null, usageErr: '', usageBusy: false, usageLoaded: false, usageOpen: false});
    AP.advancedOpen = !!$('aiBackToAgent');
    W.probe = null; W.pullAsk = null;
}

const apLocked = (d, field) => (d.locked || []).includes(field);
const apDisabled = (d, field) => AP.busy || apLocked(d, field) ? ' disabled' : '';
const apLockNote = (d, field) => apLocked(d, field) ? `<small class="ap-locked">${esc(t('vlm.locked_field'))}</small>` : '';

function apLocalBlocked(d, model) {
    const url = 'http://127.0.0.1:11434/v1';
    return (apLocked(d, 'url') && d.url !== url) || (apLocked(d, 'model') && d.model !== model)
        || (apLocked(d, 'key') && !!d.key && d.url !== url);
}

function apApplySettings(data) {
    W.set = data; W.setErr = ''; AP.edits = {};
    if (typeof aiConnectionApply === 'function') aiConnectionApply(data);
    if (typeof vlmChipSet === 'function') vlmChipSet(data);
}

function apReadEdits() {
    for (const [id, field] of [['apEnabled', 'enabled'], ['apJob', 'max_per_job'], ['apDay', 'max_per_day']]) {
        const input = $(id);
        if (input && !input.disabled) AP.edits[field] = field === 'enabled' ? input.checked : Number(input.value);
    }
}

function apEdited() {
    AP.editSeq++;
    if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
    AP.status = null;
    if ($('apStatus')) $('apStatus').hidden = true;
    apActionsRefresh();
}

const AP_NAMES = {
    openai: ['OpenAI', 'ChatGPT'], claude: ['Claude', 'Anthropic'], gemini: ['Gemini', 'Google'],
    qwen: ['Qwen', 'Alibaba'], glm: ['GLM', 'Zhipu'], kimi: ['Kimi', 'Moonshot'], deepseek: ['DeepSeek', 'DeepSeek'],
    local: ['Этот компьютер', 'Ollama'], custom: ['Свой сервер', 'LM Studio, vLLM'],
};
const AP_ICON = {
    local: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>',
    custom: '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="4" y="4" width="16" height="6" rx="1.5"/><rect x="4" y="14" width="16" height="6" rx="1.5"/><path d="M8 7h.01M8 17h.01"/></svg>',
};
const AP_MONO = {openai: 'Ai', claude: 'Cl', gemini: 'Ge', qwen: 'Qw', glm: 'GL', kimi: 'Ki', deepseek: 'DS'};
const AP_OLLAMA = /^https?:\/\/(127\.0\.0\.1|localhost):11434\b/;
const apNorm = u => String(u || '').trim().replace(/\/+$/, '');

function apPreset(id) { return (AP.list || []).find(p => p.id === id) || null; }

/* Какой плитке соответствует сохранённый адрес. */
function apProvOf(d) {
    if (!d || !d.url) return null;
    const u = apNorm(d.url);
    if (AP_OLLAMA.test(u)) return {id: 'local'};
    for (const p of AP.list || []) {
        if (apNorm(p.base_url) === u) return {id: p.id};
        const r = (p.regions || []).find(x => apNorm(x.base_url) === u);
        if (r) return {id: p.id, region: r.id};
    }
    return {id: 'custom'};
}

function apHuman(t) {
    t = String(t || '');
    if (/\b40[13]\b/.test(t)) return 'Неверный ключ';
    if (/\b404\b/.test(t)) return 'Модель не найдена';
    if (/\b429\b/.test(t)) return 'Лимит запросов или не хватает средств на счёте';
    if (/\b400\b/.test(t)) return 'Запрос отклонён — проверьте модель';
    if (/недоступна|никто не отвечает|адреса нет|такого адреса|не дождались|не достать/.test(t))
        return 'Нет соединения — ' + t.replace(/^нейросеть недоступна:\s*/, '');
    return t || 'Не получилось подключиться';
}

/* Строка итога по реальной пробе: про картинки — только то, что показала проба. */
function apProbeStatus(r) {
    if (!r || !r.reachable || !r.text_ok)
        return {kind: 'bad', text: apHuman(r && r.detail) || 'Не получилось подключиться'};
    const tail = r.vision === 'yes' ? 'понимает картинки' : r.vision === 'no' ? 'только текст' : 'картинки не удалось проверить';
    return {kind: r.vision === 'yes' ? 'ok' : 'warn', text: 'Подключено · ' + tail};
}

async function apLoad() {
    AP.loading = true;
    try {
        AP.list = (await aiGet('/providers')).providers || [];
        AP.err = '';
    } catch (e) {
        AP.list = null;
        AP.err = e.message;
    }
    AP.loading = false;
    aiSetPaint();
}

function apUrl() {
    if (AP.sel === 'custom') return AP.url.trim();
    const p = apPreset(AP.sel);
    if (!p) return '';
    const r = (p.regions || []).find(x => x.id === AP.region);
    return r ? r.base_url : p.base_url;
}

const apSavedKey = (d, url) => !!(d && d.key && String(d.url || '').trim() === String(url || '').trim());

function apModelsInvalidate() {
    if (AP.modelTimer) clearTimeout(AP.modelTimer);
    AP.modelTimer = null; AP.mseq++; AP.mBusy = false;
    AP.models = null; AP.mErr = ''; AP.manualModel = false;
}

async function apFetchModels() {
    const url = apUrl(), provider = AP.sel, key = AP.key;
    const panel = $('aiSet'), modal = $('modal');
    const d = W.set || {};
    if (AP.modelTimer) clearTimeout(AP.modelTimer);
    AP.modelTimer = null;
    if (!url || AP.clearKey || AP.busy || !panel || !modal?.classList.contains('on')
        || (apLocked(d, 'url') && url !== d.url)) return;
    const tok = ++AP.mseq;
    // A reply belongs to this selection, connection and instance of the dialog.
    const current = () => tok === AP.mseq && AP.sel === provider && apUrl() === url && AP.key === key
        && panel.isConnected && $('aiSet') === panel && modal.classList.contains('on');
    AP.mErr = ''; AP.mBusy = true; apModelsPaint();
    const body = {url};
    if (key) body.key = key;
    try {
        const r = await aiPost('/models', body);
        if (!current()) return;
        AP.models = [...new Set((r.models || []).filter(m => typeof m?.id === 'string' && m.id.trim()).map(m => m.id))];
        AP.mErr = r.error ? (/\b40[13]\b/.test(r.error) ? 'Ключ не принят. Проверьте его и повторите.' : 'Не удалось получить список моделей.')
            : AP.models.length ? '' : 'Сервер вернул пустой список моделей.';
        if (!AP.model && !AP.manualModel && !apLocked(W.set || {}, 'model') && AP.models.length) AP.model = AP.models[0];
    } catch (e) {
        if (!current()) return;
        AP.models = null;
        AP.mErr = 'Не удалось получить список моделей. Проверьте соединение и повторите.';
    }
    if (current()) { AP.mBusy = false; apModelsPaint(); apActionsRefresh(); }
}

function apPick(id) {
    if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
    const d = W.set;
    const was = apProvOf(d);
    apReadEdits();
    apModelsInvalidate(); AP.selectionSeq++; AP.busy = false;
    AP.sel = id; AP.changing = true; AP.key = ''; AP.clearKey = false; AP.model = ''; AP.models = null; AP.mErr = ''; AP.status = null;
    AP.region = ''; AP.url = '';
    const p = apPreset(id);
    if (p && p.regions) AP.region = was && was.id === id && was.region ? was.region : p.regions[0].id;
    if (was && was.id === id && d) {
        AP.model = d.model || '';
        if (id === 'custom') AP.url = d.url || '';
    }
    if (apLocked(d || {}, 'model')) AP.model = d.model || '';
    aiSetPaint();
    if (id !== 'local' && (apSavedKey(d, apUrl()) || (id === 'custom' && apUrl()))) apFetchModels();
}

function apBody() {
    const d = W.set || {};
    apReadEdits();
    const editing = AP.sel && AP.sel !== 'local';
    const values = Object.assign({enabled: !!d.enabled, max_per_job: d.max_per_job, max_per_day: d.max_per_day,
        url: editing ? apUrl() : d.url || '', model: editing ? AP.model.trim() : d.model || ''}, AP.edits);
    for (const field of d.locked || []) if (field in values) values[field] = d[field];
    const key = AP.key.trim();
    if (editing && !values.url) throw Error('Укажите адрес сервера');
    if (editing && !values.model) throw Error('Выберите или введите модель');
    if (editing && AP.sel !== 'custom' && !key && !apSavedKey(d, values.url)) throw Error('Вставьте ключ');
    const body = Object.fromEntries(Object.entries(values).filter(([field]) => !apLocked(d, field)));
    // Не отправляем пустой ключ: сервер сохраняет его только для прежнего URL.
    if (editing && !apLocked(d, 'key')) {
        if (AP.clearKey && apSavedKey(d, values.url)) body.key = '';
        else if (key) body.key = key;
    }
    return {body, url: values.url, model: values.model};
}

async function apConnect(check = true) {
    const ownsDialog = apDialogOwner(), editSeq = AP.editSeq;
    const current = () => ownsDialog() && AP.editSeq === editSeq;
    if (AP.busy || !current() || !W.set) return;
    if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
    let form;
    try { form = apBody(); } catch (e) { AP.status = {kind: 'bad', text: e.message}; return aiSetPaint(); }
    AP.busy = true; AP.mseq++; AP.mBusy = false;
    AP.status = {kind: '', text: 'Сохраняю настройки…'};
    aiSetPaint();
    let saved = false;
    try {
        const data = await api('/api/vlm', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(form.body)});
        if (!current()) return;
        saved = true;
        apApplySettings(data); AP.key = ''; AP.clearKey = false; AP.sel = null; AP.changing = false;
        AP.status = {kind: 'ok', text: t('vlm.saved')};
        aiSetPaint();
        if (check && data.url && data.model) {
            AP.status = {kind: '', text: 'Настройки сохранены. Проверяю связь и картинки…'};
            aiSetPaint();
            const r = await aiPost('/probe', {url: data.url, model: data.model});
            if (!current()) return;
            W.probe = r;
            AP.status = apProbeStatus(r);
            if (AP.status.kind === 'bad') AP.status.text = t('vlm.saved_check_failed', {text: AP.status.text});
            // Проба может обновить vision. Только сервер знает итоговый конфиг.
            const fresh = await api('/api/vlm');
            if (!current()) return;
            apApplySettings(fresh);
            if (fresh.url !== data.url || fresh.model !== data.model) {
                W.probe = null;
                AP.status = {kind: 'warn', text: 'Подключение изменилось на сервере. Проверьте связь ещё раз.'};
            } else if (typeof aiRecoveryConfirm === 'function') {
                aiRecoveryConfirm(r, data, fresh);
            }
        }
    } catch (e) {
        if (!current()) return;
        AP.status = {kind: 'bad', text: saved ? t('vlm.saved_check_failed', {text: apHuman(e.message)}) : apHuman(e.message)};
    } finally {
        if (current()) { AP.busy = false; aiSetPaint(); if (check) apUsageLoad(true); }
    }
}

/* Проверка несохранённой формы остаётся отдельным действием и не меняет настройки. */
async function apTest() {
    const current = apDialogOwner();
    if (AP.busy || !current() || !W.set) return;
    if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
    let form;
    try { form = apBody(); } catch (e) { AP.status = {kind: 'bad', text: e.message}; return aiSetPaint(); }
    AP.busy = true; AP.status = {kind: '', text: t('vlm.proveryayu')}; aiSetPaint();
    try {
        const r = await api('/api/vlm/test', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(form.body)});
        if (!current()) return;
        AP.status = {kind: r.ok ? 'ok' : 'bad', text: r.ok ? t('vlm.svyaz_ok', {text: r.reply}) : t('vlm.svyaz_ploho', {text: r.error})};
    } catch (e) { if (current()) AP.status = {kind: 'bad', text: apHuman(e.message)}; }
    finally { if (current()) { AP.busy = false; aiSetPaint(); apUsageLoad(true); } }
}

/* ------------------------------------------------------------------- разметка */

function apConnection(d, choosing) {
    const id = AP.sel || apProvOf(d)?.id;
    const name = (AP_NAMES[id] || [id || 'Свой сервер'])[0];
    const title = choosing ? 'Как подключить ИИ?' : name;
    const vision = d.vision === 'yes' ? 'Понимает картинки' : d.vision === 'no' ? 'Только текст' : 'Картинки не проверены';
    const description = choosing ? 'Для работы со снимками выберите модель с поддержкой изображений.'
        : AP.sel ? AP.sel === 'local' ? 'Через Ollama на компьютере фермы' : AP.sel === 'custom' ? 'Нужны адрес и название модели' : 'Нужен ключ этого сервиса'
        : d.model || 'Модель не выбрана';
    const icon = AP_ICON[id] || `<span>${esc(AP_MONO[id] || name.slice(0, 2))}</span>`;
    return `<section class="ap-connection" aria-label="Подключение ИИ">
      <i class="ap-connection-icon" aria-hidden="true">${choosing ? AP_ICON.custom : icon}</i>
      <div class="ap-connection-body"><h3>${esc(title)}</h3>${description ? `<p class="ap-connection-model">${esc(description)}</p>` : ''}
        ${!choosing && !AP.sel && d.model ? `<span class="ap-connection-capability">${esc(vision)}</span>` : ''}</div>
        ${!choosing || d.url ? `<div class="ap-connection-actions">
          ${!choosing && !AP.sel && d.url ? `<button class="ap-configure" data-pact="edit"${AP.busy ? ' disabled' : ''}>Настроить</button>` : ''}
          ${!choosing && !AP.sel && d.url && d.model ? `<button class="sm ghost" data-pact="test"${AP.busy ? ' disabled' : ''}>${esc(t('vlm.proverit'))}</button>` : ''}
          <button class="sm ghost" data-pact="change"${AP.busy || (!choosing && !AP.sel && apLocked(d,'url')) ? ' disabled' : ''}>${choosing ? 'Вернуться к подключению' : AP.sel ? 'Другой способ' : 'Сменить ИИ'}</button>
        </div>` : ''}
      </section>`;
}

function apHelper(d) {
    const v = Object.assign({}, d, AP.edits);
    return `<section class="ap-helper" aria-label="${esc(t('vlm.helper'))}">
      <label class="vlm-switch ap-switch"><input id="apEnabled" type="checkbox" role="switch" aria-describedby="apHelperHint"${v.enabled ? ' checked' : ''}${apDisabled(d, 'enabled')}>
        <span><b>${esc(t('vlm.helper'))}</b><small id="apHelperHint">${esc(t('vlm.helper_hint'))}</small>${apLockNote(d, 'enabled')}</span></label>
      <div class="ap-limits" id="apLimits">
        <p>${esc(t('vlm.gruppa_limity'))}${Number.isFinite(d.used_today) && Number.isFinite(d.max_per_day)
            ? `<span>${esc(t('vlm.segodnya', {n: d.used_today, m: d.max_per_day}))}</span>` : ''}</p>
        <div class="ap-limit-fields">
          <label>${esc(t('vlm.na_zadachu'))}<input id="apJob" type="number" min="0" max="50" value="${esc(v.max_per_job ?? 3)}"${apDisabled(d, 'max_per_job')}>${apLockNote(d, 'max_per_job')}</label>
          <label>${esc(t('vlm.v_sutki'))}<input id="apDay" type="number" min="0" max="100000" value="${esc(v.max_per_day ?? 80)}"${apDisabled(d, 'max_per_day')}>${apLockNote(d, 'max_per_day')}</label>
        </div><p class="ai-note">${esc(t('vlm.limits_hint'))}</p>
      </div></section>`;
}

/* Actual requests are independent of the screen-assistant quota and provider selection.
   Patch only this region after loading so typing in connection settings keeps focus. */
const AP_PURPOSE = {draft: 'Черновик сценария', plan: 'План по экрану', review: 'Проверка шагов',
    analyze: 'Разбор запуска', locate: 'Поиск на экране', advise: 'Подсказка', agent: 'Управление телефоном',
    probe: 'Проверка подключения', connection_test: 'Проверка подключения', unknown: 'Запрос к ИИ'};
const apUsageNumber = n => Number.isSafeInteger(n) && n >= 0 ? n.toLocaleString('ru-RU') : 'Неизвестно';

function apUsageHTML() {
    const u = AP.usage, d = u?.today;
    const warning = AP.usageErr ? `<div class="ap-usage-warning" role="alert"><svg class="ic" aria-hidden="true"><use href="#i-alert-circle"/></svg><span>${esc(t('ai.usage_load_error'))}</span><button class="sm" data-usage-refresh${AP.usageBusy ? ' disabled' : ''}>${esc(t('common.retry'))}</button></div>` : '';
    if (!u || !d || (!(d.calls > 0) && !(u.recent?.length) && u.complete !== false)) return warning;
    const tokens = u.complete === false ? null : d.tokens?.total;
    const known = d.reported_tokens?.total;
    const partial = tokens == null && known > 0 ? `<small>Известно не менее ${apUsageNumber(known)}</small>` : '';
    const rows = (u.recent || []).slice(0, 5).map(r => `<li><span><b>${esc(AP_PURPOSE[r.purpose] || AP_PURPOSE.unknown)}</b><small>${esc(r.model || 'Модель не указана')} · ${esc(r.day || '')}</small></span>
        <span>${r.status === 'error' ? '<small class="ap-usage-error">Ошибка</small>' : ''}${apUsageNumber(r.tokens?.total)}<small>токенов</small></span></li>`).join('');
    return `${warning}<section class="ap-usage" aria-label="Расход ИИ">
      <h3>Расход сегодня</h3>
      <dl class="ap-usage-totals"><div><dt>Запросы</dt><dd>${apUsageNumber(d.calls)}</dd></div><div><dt>Токены</dt><dd${tokens == null ? ' class="ap-usage-unknown"' : ''}>${apUsageNumber(tokens)}</dd>${partial}</div></dl>
      <details class="ap-usage-details" id="apUsageDetails"${AP.usageOpen ? ' open' : ''}>
      <summary>История и подробности</summary>
      <p class="ai-note">Все модели · ${esc(u.day || '')}. Отдельно от лимита помощи по экрану.</p>
      ${d.retry_count || d.errors ? `<p class="ai-note">${d.retry_count ? `Повторных попыток: ${apUsageNumber(d.retry_count)}` : ''}${d.retry_count && d.errors ? ' · ' : ''}${d.errors ? `Запросов с ошибкой: ${apUsageNumber(d.errors)}` : ''}</p>` : ''}
      ${u.complete === false ? '<p class="ap-usage-error">Учёт неполный: часть данных недоступна.</p>' : tokens == null ? '<p class="ai-note">Не все ответы содержат число токенов.</p>' : ''}
      ${rows ? `<ul class="ap-usage-list" aria-label="Последние запросы">${rows}</ul>` : ''}
      <button class="sm" data-usage-refresh${AP.usageBusy ? ' disabled' : ''}>${AP.usageBusy ? 'Обновляю…' : 'Обновить расход'}</button>
    </details></section>`;
}

function apUsagePaint() {
    const host = $('apUsage');
    if (!host) return;
    host.innerHTML = apUsageHTML();
    host.querySelectorAll('[data-usage-refresh]').forEach(b => b.addEventListener('click', apUsageLoad));
    const details = $('apUsageDetails');
    if (details) details.addEventListener('toggle', () => { if ($('apUsageDetails') === details) AP.usageOpen = details.open; });
}

async function apUsageLoad(force = false) {
    const panel = $('aiSet');
    if ((AP.usageBusy && force !== true) || !aiSetAlive() || !panel) return;
    const seq = ++AP.usageSeq;
    const current = () => AP.usageSeq === seq && $('aiSet') === panel && panel.isConnected && aiSetAlive();
    AP.usageBusy = true; AP.usageLoaded = true; AP.usageErr = ''; apUsagePaint();
    try {
        const data = await api('/api/vlm/usage');
        if (!current()) return;
        if (!data?.actual?.today) throw new Error('Usage unavailable');
        AP.usage = data.actual;
    } catch (e) {
        if (current()) AP.usageErr = 'unavailable';
    } finally {
        if (current()) { AP.usageBusy = false; apUsagePaint(); }
    }
}

function apLockedSummary(d) {
    const names = {enabled: 'помощь по экрану', url: 'адрес', key: 'ключ', model: 'модель',
        max_per_job: 'лимит на запуск', max_per_day: 'лимит в сутки'};
    return (d.locked || []).length ? `<p class="ai-note">${esc(t('vlm.ot_servera', {list: d.locked.map(f => names[f] || f).join(', ')}))}</p>` : '';
}

function apActions(d) {
    const editing = AP.sel && AP.sel !== 'local';
    const defaults = {enabled:false,max_per_job:3,max_per_day:80};
    const dirty = Object.entries(AP.edits).some(([field,value]) =>
        !apLocked(d,field) && value !== (d[field] ?? defaults[field]));
    const ready = editing && apUrl() && AP.model.trim() && (AP.sel === 'custom' || AP.key.trim() || apSavedKey(d,apUrl()));
    const canSave = editing ? ready : !AP.sel && dirty;
    const back = !AP.sel && !dirty && W.open && !$('aiBackToAgent') && W.connectionState === 'ready' && AP.status?.kind === 'ok';
    if (!AP.busy && typeof aiRecoveryReady === 'function' && aiRecoveryReady()) {
        return `<div class="ap-actions" id="apActions"><p class="ai-msg" data-kind="ok" role="status">Подключение готово. Можно продолжить задачу.</p>
          <button class="primary" data-pact="draft-continue">${W.settingsRecovery.failure.withAnswers ? 'Продолжить с ответами' : 'Составить шаги'}</button></div>`;
    }
    return `<div class="ap-actions" id="apActions">
      ${AP.status ? `<p id="apStatus" class="ai-msg" data-kind="${AP.status.kind}" role="status" aria-live="polite">${esc(AP.status.text)}</p>` : ''}
      ${ready ? `<button class="ap-test" data-pact="test"${AP.busy ? ' disabled' : ''}>Проверить без сохранения</button>` : ''}
      ${canSave ? `<button class="primary" data-pact="${editing ? 'connect' : 'save'}"${AP.busy ? ' disabled' : ''}>${editing ? 'Сохранить и проверить' : esc(t('vlm.sohranit'))}</button>` : ''}
      ${back ? '<button class="primary" data-pact="return">Вернуться к задаче</button>' : ''}
      </div>`;
}

function apActionsRefresh() {
    const host = $('apActions');
    if (!host || !W.set) return;
    const html = apActions(W.set);
    if (host.outerHTML === html) return;
    host.outerHTML = html;
    $('apActions')?.querySelectorAll('[data-pact]').forEach(b => b.addEventListener('click', apClick));
}

const AP_LOCAL_URL = 'http://127.0.0.1:11434/v1';
function apStopWaiting(run) {
    if (!run) return;
    clearTimeout(run.timer);
    clearTimeout(run.timeout);
}

function apPreserve(d) {
    return !!(d.key || d.model || (d.url && d.url !== AP_LOCAL_URL));
}

function apRecommendation(d) {
    const local = W.local;
    const app = local?.ollama;
    if (!app || (!app.running && apPreserve(d)) || ['queued','running'].includes(W.task2?.state)) return null;
    if (apLocked(d,'vision') && d.vision !== 'yes') return null;
    const suitable = (local.recommended || []).filter(r => r.fits === true && r.vision === true && r.id
        && Number.isFinite(r.download_gb) && r.download_gb > 0 && !apLocalBlocked(d, r.id));
    const installed = app.running && suitable.find(r => local.models?.some(m => m.name === r.id));
    const rec = installed || suitable[0];
    if (!rec || (!installed && !local.install_path)) return null;
    return {rec, installed:!!installed, path:local.install_path, needsApp:!app.running && !app.installed,
        needsStart:!app.running && !!app.installed};
}

function apAutoCard(d, candidate) {
    const active = AP.auto, item = active || candidate;
    if (!item) return '';
    const {rec, installed, path, needsApp, needsStart} = item;
    const keep = apPreserve(d);
    if (keep && installed) return '';
    const downloading = active?.phase === 'pull';
    const task = downloading && active.taskId === W.task2?.id ? W.task2 : null;
    const percent = Number.isFinite(task?.percent) ? Math.min(100, Math.max(0, Math.round(task.percent))) : null;
    const bytes = task?.completed_bytes;
    const size = value => value >= 1e9 ? (value / 1e9).toFixed(2) + ' ГБ' : (value / 1e6).toFixed(1) + ' МБ';
    const progress = Number.isFinite(bytes) && task.total_bytes > 0
        ? `${size(bytes)} / ${size(task.total_bytes)}` : '';
    const waiting = active?.phase === 'wait';
    const hint = waiting ? (active.startSent ? t('ai.local_starting') : t('ai.local_wait_install'))
        : active ? (downloading ? t('ai.local_wait') : t('ai.local_testing'))
        : needsApp ? t('ai.local_after_install') : keep ? '' : t('ai.local_check');
    const label = needsStart ? t('ai.local_start') : keep ? t('ai.local_download_only')
        : installed ? t('ai.local_use') : t('ai.local_install');
    return `<section class="ap-auto">
      <header><i class="ap-ico">${AP_ICON.local}</i><div><small>${esc(t('ai.local_first'))}</small>
        <h3>${esc(rec.title || rec.id)}</h3></div></header>
      <p>${installed ? esc(t('ai.local_installed')) : esc(t('ai.local_space',{size:rec.download_gb,ram:rec.ram_gb_est}))}</p>
      ${!installed ? `<small>${esc(path)}</small>` : ''}
      ${hint ? `<p role="status">${esc(hint)}${percent !== null ? ' '+percent+'%' : ''}</p>` : ''}
      ${active ? `<progress max="100"${percent !== null ? ' value="'+percent+'"' : ''}></progress>
        ${progress ? `<small>${esc(progress)}</small>` : ''}
        ${waiting || task?.can_cancel ? `<button data-pact="stop-local">${esc(waiting ? t('ai.local_stop_wait') : t('ai.local_cancel'))}</button>` : ''}`
        : needsApp ? `<a class="btn primary" data-pact="auto-local" data-id="${esc(rec.id)}" href="https://ollama.com/download" target="_blank" rel="noopener noreferrer">${esc(t('ai.local_download_app'))}</a>`
        : `<button class="primary" data-pact="auto-local" data-id="${esc(rec.id)}"${AP.busy ? ' disabled' : ''}>${esc(label)}</button>`}
    </section>`;
}

async function apAutoLocal(id) {
    const d = W.set, candidate = d && apRecommendation(d);
    if (AP.busy || !candidate || candidate.rec.id !== id || (AP.sel && AP.sel !== 'local')) return;
    const keep = apPreserve(d);
    if (keep && (AP.sel !== 'local' || candidate.installed)) return;
    if (AP.sel !== 'local') apPick('local');
    const owns = apDialogOwner();
    if (!owns()) return;
    const run = {...candidate, phase:'pull'};
    const current = () => owns() && AP.auto === run;
    const fail = message => {
        if (!current()) return;
        apStopWaiting(run);
        AP.busy = false; AP.auto = null; W.task2 = null;
        AP.status = {kind:'bad', text:message || t('ai.local_bad')};
        aiSetPaint();
    };
    const finish = async task => {
        if (!current()) return;
        if (task && task.state !== 'done') return fail(aiProgress(task).text);
        W.task2 = null;
        if (keep) {
            AP.busy = false; AP.auto = null;
            return aiLocalLoad();
        }
        run.phase = 'test'; aiSetPaint();
        try {
            const result = await aiPost('/local/connect', {model:id, auto_setup:true});
            if (!current()) return;
            const probe = result?.probe;
            if (result?.url !== AP_LOCAL_URL || result.model !== id || probe?.reachable !== true
                || probe?.text_ok !== true || probe.vision !== 'yes') return fail(t('ai.local_bad'));
            const fresh = await api('/api/vlm');
            if (!current()) return;
            if (fresh?.url !== AP_LOCAL_URL || fresh.model !== id || fresh.key) return fail(t('ai.local_changed'));
            apApplySettings(fresh);
            AP.busy = false; AP.auto = null; AP.sel = null; AP.changing = false;
            W.probe = probe; AP.status = apProbeStatus(probe);
            aiRecoveryConfirm(probe, result, fresh);
            aiSetPaint(); apUsageLoad(true);
        } catch (e) { fail(e.message); }
    };
    aiRecoveryInvalidate();
    AP.auto = run; AP.busy = true; AP.status = null;
    W.task2 = null; W.pullAsk = null; W.localMsg = ''; W.probe = null;
    const pull = async () => {
        run.phase = 'pull'; aiSetPaint();
        try {
            const reply = await aiPost('/local/pull', {model:id, confirm:true, download_gb:candidate.rec.download_gb,
                install_path:candidate.path});
            if (!current()) return;
            if (!reply?.task_id || reply.model !== id) return fail(t('ai.local_bad'));
            run.taskId = reply.task_id; W.pullModel = id;
            W.task2 = {id:run.taskId, model:id, state:'queued', can_cancel:true};
            aiSetPaint();
            return aiTaskPoll(finish);
        } catch (e) { fail(e.message); }
    };
    if (candidate.installed) return finish();
    if (!candidate.needsStart && !candidate.needsApp) return pull();

    run.phase = 'wait';
    const deadline = ms => {
        clearTimeout(run.timeout);
        run.deadline = Date.now() + ms;
        run.timeout = setTimeout(() => fail(t('ai.local_timeout')), ms);
    };
    deadline(candidate.needsApp ? 600000 : 60000);
    aiSetPaint();
    const poll = async () => {
        if (!current()) return;
        if (Date.now() >= run.deadline) return fail(t('ai.local_timeout'));
        try {
            if (W.local.ollama.installed && !W.local.ollama.running && !run.startSent) {
                run.startSent = true;
                deadline(60000);
                aiSetPaint();
                await aiCall('POST', '/local/start', {});
                if (!current()) return;
            }
            const status = await aiGet('/local/status');
            if (!current()) return;
            if (Date.now() >= run.deadline) return fail(t('ai.local_timeout'));
            if (!status?.ollama) return fail(t('ai.local_bad'));
            W.local = status;
            if (!status.ollama.running) {
                run.timer = setTimeout(poll, 2000);
                return;
            }
            apStopWaiting(run);
            // A new recommendation order never authorises a different download.
            if (apPreserve(W.set) || apLocalBlocked(W.set, id)) return fail(t('ai.local_changed'));
            if (status.models?.some(model => model.name === id)) return finish();
            const same = status.recommended?.find(r => r.id === id);
            if (same?.fits !== true || same.vision !== true || same.download_gb !== candidate.rec.download_gb
                || status.install_path !== candidate.path) return fail(t('ai.local_review'));
            return pull();
        } catch (e) { fail(e.message); }
    };
    return poll();
}

function apTiles() {
    const cloud = (AP.list || []).filter(p => !['local', 'custom'].includes(p.id));
    const provider = ({id}) => {
        const [name, detail] = AP_NAMES[id] || [id, ''];
        return `<button class="ap-tile" data-pact="pick" data-id="${esc(id)}">
          <i class="ap-ico" aria-hidden="true">${esc(AP_MONO[id] || name.slice(0, 2))}</i>
          <b>${esc(name)}</b><small>${esc(detail)}</small></button>`;
    };
    return `<section class="ap-paths" aria-label="Где будет работать ИИ">
      <button type="button" class="ap-path" data-pact="pick" data-id="local">
        <i class="ap-ico">${AP_ICON.local}</i><span><b>${!W.set?.url&&!W.local?.ollama?.running?esc(t('ai.local_first')):'На этом компьютере'}</b><small>${!W.local?.ollama?.running?esc(t('ai.local_first_hint')):esc(t('ai.local_other'))}</small></span></button>
      ${cloud.length ? `<details class="ap-cloud">
        <summary class="ap-path"><i class="ap-ico">${AP_ICON.custom}</i><span><b>Облачный сервис</b>
          <small>Понадобится ключ API. Сервис получит шаги и снимки.</small></span>
          <svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary>
        <div class="ap-tiles" role="group" aria-label="Облачные сервисы">${cloud.map(provider).join('')}</div>
      </details>` : ''}
      <button type="button" class="ap-path" data-pact="pick" data-id="custom">
        <i class="ap-ico">${AP_ICON.custom}</i><span><b>Свой сервер</b><small>Укажите адрес сервера для отправки шагов и снимков.</small></span></button>
    </section>`;
}

function apModelsHTML(d) {
    const ms = AP.models || [], selected = AP.model;
    const unlisted = selected && !ms.includes(selected);
    const ready = !!apUrl() && !AP.clearKey && (AP.sel === 'custom' || AP.key.trim() || apSavedKey(d, apUrl()));
    if (!ready && !AP.clearKey && !selected && !AP.manualModel) {
        return `<p class="ai-note ap-wait" role="status">${AP.sel === 'custom'
            ? 'Укажите адрес сервера. Затем выберите модель из списка или введите название.'
            : 'Вставьте ключ API. Список доступных моделей загрузится автоматически.'}</p>`;
    }
    const hint = AP.mBusy ? 'Получаю доступные модели…' : AP.mErr || (ms.length ? 'Список получен от сервиса. Поддержку картинок проверим при подключении.'
        : ready ? 'Загрузите модели, доступные для этого подключения.'
        : AP.sel === 'custom' ? 'Укажите адрес сервера для загрузки списка или введите имя модели вручную.'
        : 'Вставьте ключ, чтобы получить доступные модели.');
    return `<label class="ap-lbl" for="${AP.manualModel ? 'apModelTxt' : 'apModel'}">Модель</label>
      ${AP.manualModel ? `<input id="apModelTxt" value="${esc(selected)}" placeholder="Точное имя модели" autocomplete="off" aria-describedby="apModelHint"${apDisabled(d, 'model')}>`
        : `<select id="apModel" aria-describedby="apModelHint"${apDisabled(d, 'model')}>
          ${!selected ? '<option value="">Выберите модель</option>' : ''}
          ${unlisted ? `<option value="${esc(selected)}" selected>${esc(selected)} · выбрана ранее</option>` : ''}
          ${ms.map(m => `<option value="${esc(m)}"${m === selected ? ' selected' : ''}>${esc(m)}</option>`).join('')}</select>`}
      ${apLockNote(d, 'model')}
      <p class="ai-note" id="apModelHint" role="status"${AP.mErr ? ' data-kind="warn"' : ''}>${esc(hint)}</p>
      <div class="ap-model-actions">
        <button class="sm" data-pact="models"${AP.busy || AP.mBusy || !ready ? ' disabled' : ''}>${AP.mBusy ? 'Загружаю…' : ms.length ? 'Обновить список' : 'Получить модели'}</button>
        <button class="sm" data-pact="model-manual"${apDisabled(d, 'model')}>${AP.manualModel ? 'Выбрать из списка' : 'Ввести имя вручную'}</button>
      </div>`;
}

function apModelsBind() {
    const m = $('apModel'), input = $('apModelTxt');
    if (m) m.addEventListener('change', () => { AP.model = m.value; apEdited(); });
    if (input) input.addEventListener('input', () => { AP.model = input.value; apEdited(); });
}

function apModelsPaint() {
    const host = $('apModelsHost');
    if (!host) return aiSetPaint();
    const active = typeof document !== 'undefined' && host.contains(document.activeElement) ? document.activeElement : null;
    const focus = active?.id, start = active?.selectionStart, end = active?.selectionEnd;
    host.innerHTML = apModelsHTML(W.set || {});
    host.querySelectorAll('[data-pact]').forEach(b => b.addEventListener('click', apClick));
    apModelsBind();
    if (focus && $(focus)) {
        $(focus).focus({preventScroll: true});
        if (start != null) $(focus).setSelectionRange?.(start, end);
    }
}

function apPanel(d) {
    const id = AP.sel, custom = id === 'custom';
    const p = apPreset(id) || {};
    const url = apUrl();
    const saved = apSavedKey(d, url);
    const presets = custom && typeof vlmPresets === 'function' ? `<details class="ap-presets"><summary>Подставить имя модели из примеров</summary>
        <label>Пример<select id="apPreset" aria-label="${esc(t('vlm.preset'))}"${apDisabled(d, 'model')}>
          <button type="button"><selectedcontent></selectedcontent></button>
          ${vlmPresets().map(x => `<option value="${esc(x.id)}" data-model="${esc(x.model || '')}"${x.id === vlmPresetOf(AP.model).id ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}
        </select></label><p class="ai-note">${esc(vlmPresetOf(AP.model).hint)}</p></details>` : '';
    return `<div class="ap-panel">
      ${custom ? `<label>Адрес<input id="apUrl" value="${esc(AP.url)}" placeholder="http://127.0.0.1:1234/v1" autocomplete="off"${apDisabled(d, 'url')}>${apLockNote(d, 'url')}</label>` : ''}
      ${p.regions ? `<label>Регион<select id="apRegion"${apDisabled(d, 'url')}>${p.regions.map(r => `<option value="${esc(r.id)}"${r.id === AP.region ? ' selected' : ''}>${esc(r.title)}</option>`).join('')}</select>${apLockNote(d, 'url')}</label>` : ''}
      <label><span class="ap-lbl">Ключ${custom ? ' (если нужен)' : ''}${!custom && p.key_url ? `<a class="ai-link" href="${esc(p.key_url)}" target="_blank" rel="noopener">Где взять ключ</a>` : ''}</span>
        <input id="apKey" type="password" value="${esc(AP.key)}" autocomplete="off" placeholder="${AP.clearKey && saved ? esc(t('vlm.key_will_delete')) : saved ? 'ключ сохранён — менять не нужно' : custom ? 'для локальных не нужен' : 'вставьте ключ'}"${AP.clearKey && saved ? ' disabled' : apDisabled(d, 'key')}>${apLockNote(d, 'key')}</label>
      ${saved ? `<div class="ap-key-action"><button class="sm ap-key-delete" data-pact="key-clear" aria-pressed="${AP.clearKey}"${apDisabled(d, 'key')}>${esc(AP.clearKey ? t('vlm.keep_key') : t('vlm.delete_key'))}</button></div>` : ''}
      <div class="ap-field" id="apModelsHost">${apModelsHTML(d)}</div>
      ${presets}
      ${p.note ? `<p class="ai-note">${esc(p.note)}</p>` : ''}
      <p class="ai-dim">${custom ? 'Этот сервер получит шаги и снимки экрана.' : 'Сервис получит шаги и снимки экрана.'}</p></div>`;
}

window.aiServerCard = function (d) {
    if (!d) return `${aiErr(W.setErr || 'Настройки не загрузились')}<button data-sact="reload">Повторить</button>`;
    if (AP.list === null) return AP.err
        ? `${aiErr(AP.err)}<button data-pact="reload">Повторить</button>` : '<p class="ai-note">Загружаю…</p>';
    const choosing = !AP.sel && (AP.changing || !d.url || !d.model);
    const candidate = apRecommendation(d);
    const card = apAutoCard(d, candidate);
    if (AP.auto) return card;
    if (choosing && !apPreserve(d) && card) return `${card}<details class="ap-other">
        <summary>${esc(t('ai.local_other_paths'))}</summary>${apTiles()}</details>`;
    if (choosing) return `${apConnection(d, true)}${apTiles()}`;
    const local = AP.sel === 'local';
    const manual = local ? aiLocalCard() : '';
    const fold = card && !W.task2 && !W.pullAsk && !W.localMsg;
    return `${apConnection(d, choosing)}
      ${local ? apActions(d) : ''}
      ${AP.sel && AP.sel !== 'local' ? apPanel(d) : ''}
      ${local ? `<section class="ai-card ap-local" aria-label="Локальная модель">
          ${apPreserve(d) ? `<p class="ai-msg" data-kind="warn">${esc(t('ai.local_preserve'))}</p>` : ''}
          ${card}
          ${W.local?.ollama?.running && !candidate && !W.task2 ? `<p class="ai-note">${esc(t('ai.local_no_fit'))}</p>` : ''}
          ${fold ? `<details class="ap-other"><summary>${esc(t('ai.local_other'))}</summary>${manual}</details>` : manual}
          <p class="ai-dim">${esc(t('ai.local_glm'))}</p>
        </section>` : ''}
      ${AP.sel === 'local' && W.local?.ollama?.running === false ? '' : `<details class="ap-advanced" id="apAdvanced"${AP.advancedOpen ? ' open' : ''}><summary>${esc(t('ai.advanced_settings'))}</summary>${apHelper(d)}${apLockedSummary(d)}</details>`}
      ${!AP.sel ? '<div id="apUsage"></div>' : ''}${local ? '' : apActions(d)}`;
};

window.aiSetPaint = function () {
    if (!aiSetAlive()) return;
    if (AP.list === null && !AP.loading && !AP.err) apLoad();
    const box = $('aiSet');
    if ($('mTitle')) $('mTitle').textContent = 'Настройки ИИ';
    if (W.set && typeof vlmChipSet === 'function' && VLM.data !== W.set) vlmChipSet(W.set);
    box.innerHTML = `<div class="ap">${aiServerCard(W.set)}</div>`;
    apUsagePaint();
    $('apAdvanced')?.addEventListener('toggle', e => { AP.advancedOpen = e.currentTarget.open; });
    if (W.set && !AP.usageLoaded) apUsageLoad();
    box.querySelectorAll('[data-sact]').forEach(b => b.addEventListener('click', aiSetClick));
    box.querySelectorAll('[data-pact]').forEach(b => b.addEventListener('click', apClick));
    box.querySelectorAll('[data-sact="connect"]').forEach(b => {
        if (W.set && apPreserve(W.set)) b.textContent = t('ai.local_replace');
        if (AP.busy || apLocalBlocked(W.set || {}, b.dataset.m)) b.disabled = true;
    });
    const k = $('apKey'), u = $('apUrl'), r = $('apRegion');
    apModelsBind();
    if (k) {
        k.addEventListener('input', () => {
            AP.key = k.value.trim(); AP.clearKey = false; apModelsInvalidate(); apEdited(); apModelsPaint();
            if (AP.key.trim()) AP.modelTimer = setTimeout(apFetchModels, 500);
        });
        k.addEventListener('change', () => {
            AP.key = k.value.trim();
            if (AP.key && !AP.mBusy && AP.models === null) apFetchModels();
        });
    }
    if (u) {
        u.addEventListener('input', () => {
            AP.url = u.value; AP.key = ''; AP.clearKey = false;
            if ($('apKey')) $('apKey').value = '';
            apModelsInvalidate(); apEdited(); apModelsPaint();
        });
        u.addEventListener('change', () => { aiSetPaint(); if (AP.url.trim()) apFetchModels(); });
    }
    if (r) r.addEventListener('change', () => {
        AP.region = r.value; AP.key = ''; AP.clearKey = false; AP.model = '';
        apModelsInvalidate(); apEdited(); aiSetPaint();
        if (apSavedKey(W.set, apUrl())) apFetchModels();
    });
    for (const [id, field] of [['apEnabled', 'enabled'], ['apJob', 'max_per_job'], ['apDay', 'max_per_day']]) {
        const input = $(id);
        if (input) input.addEventListener(field === 'enabled' ? 'change' : 'input', () => {
            AP.edits[field] = field === 'enabled' ? input.checked : Number(input.value);
            apEdited();
        });
    }
    if ($('apPreset')) $('apPreset').addEventListener('change', () => {
        const preset = vlmPresets().find(p => p.id === $('apPreset').value);
        if (preset?.model) AP.model = preset.model;
        apEdited();
        aiSetPaint();
    });
};

function apClick(e) {
    const b = e.currentTarget, a = b.dataset.pact;
    if (b.disabled) return;
    if (a === 'auto-local') return apAutoLocal(b.dataset.id);
    if (a === 'stop-local' && AP.auto?.phase === 'wait') {
        apStopWaiting(AP.auto);
        AP.auto = null; AP.busy = false; AP.sel = null; AP.changing = false;
        return aiSetPaint();
    }
    if (a === 'stop-local' && AP.auto?.taskId && AP.auto.taskId === W.task2?.id && AP.auto.phase === 'pull') {
        AP.auto = null; AP.busy = false;
        aiSetPaint();
        return aiSetClick({currentTarget:{dataset:{sact:'cancel'}}});
    }
    if (a === 'return') return aiSettingsClose();
    if (a === 'draft-continue') return aiRecoveryContinue();
    if (a === 'reload') { AP.err = ''; return apLoad(); }
    if (a === 'edit') return apPick(apProvOf(W.set)?.id || 'custom');
    if (a === 'change') {
        if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
        apReadEdits(); AP.selectionSeq++; apModelsInvalidate(); AP.busy = false;
        AP.changing = !AP.changing || !!AP.sel; AP.sel = null; AP.key = ''; AP.clearKey = false; AP.status = null;
        return aiSetPaint();
    }
    if (a === 'pick') return apPick(b.dataset.id);
    if (a === 'models') return apFetchModels();
    if (a === 'model-manual' && !apLocked(W.set || {}, 'model')) {
        AP.manualModel = !AP.manualModel; apModelsPaint();
        if (AP.manualModel) $('apModelTxt')?.focus();
        return;
    }
    if (a === 'key-clear' && !apLocked(W.set || {}, 'key')) {
        AP.clearKey = !AP.clearKey; AP.key = ''; apModelsInvalidate();
        apEdited(); return aiSetPaint();
    }
    if (a === 'hint') { AP.model = b.dataset.m; apEdited(); return aiSetPaint(); }
    if (a === 'connect') return apConnect();
    if (a === 'save') return apConnect(false);
    if (a === 'test') return apTest();
}

/* Локальная модель подключается старым обработчиком; после успеха схлопываем окно до строки «сейчас». */
(function () {
    const old = aiSetClick;
    window.aiSetClick = async function (e) {
        const a = e.currentTarget.dataset.sact, model = e.currentTarget.dataset.m;
        const ownsDialog = apDialogOwner(), editSeq = AP.editSeq;
        const current = () => ownsDialog() && AP.editSeq === editSeq;
        if (a === 'connect') {
            if (AP.busy || !current() || apLocalBlocked(W.set || {}, model)) return;
            if (typeof aiRecoveryInvalidate === 'function') aiRecoveryInvalidate();
            apReadEdits(); AP.busy = true; AP.status = null; aiSetPaint();
        }
        await old.call(this, e);
        if (a === 'connect' && current()) {
            apUsageLoad(true);
            AP.busy = false;
            if (!W.localMsg && W.set && apProvOf(W.set)?.id === 'local' && W.set.model === model) {
                const probe = W.probe, connected = {url: W.set.url, model: W.set.model};
                // Подключение не включает помощника само: применяем именно состояние формы.
                if (Object.keys(AP.edits).length) {
                    await apConnect(false);
                    if (!current()) return;
                    if (AP.status?.kind === 'bad') return;
                }
                AP.status = probe ? apProbeStatus(probe) : {kind: 'warn', text: 'Модель подключена. Связь не проверена.'};
                if (AP.status.kind === 'bad') AP.status.text = t('vlm.saved_check_failed', {text: AP.status.text});
                AP.sel = null; AP.changing = false; AP.key = ''; AP.clearKey = false;
                if (typeof aiRecoveryConfirm === 'function') aiRecoveryConfirm(probe, connected, W.set);
            }
            aiSetPaint();
        }
    };
})();
