'use strict';
/* Owner-bound, explicit read-only proposal flow. Integration calls reset/render/change. */
let RD_MATCH = null;
function rdMatchReset(owner, preparedApp) {
    const scope = rdMatchScope({...RD, devices: S.devices, hidden: S.hidden});
    const prepared = preparedApp?.package ? rdMatchCopy(preparedApp) : null;
    const required = prepared ? rdMatchRequirements({package: prepared.package, version_code: prepared.version}).value : null;
    RD_MATCH = {owner, prepared, required, seq: 0, open: false, count: String(Math.max(1, Math.min(3, scope.serials.length))),
        requirementsDraft: {min_api: '', package: preparedApp?.version?preparedApp.package:'', version_code: preparedApp?.version || ''}, busy: false, error: '', warning: '',
        proposal: null, context: null, facts: null, accepted: null};
}
function rdMatchOwn(state = RD_MATCH) {
    return !!state && RD_MATCH === state && $('rdScen') === state.owner
        && $('modal')?.classList.contains('on') && RD.mode !== 'groups';
}
function rdMatchCapture() {
    const scope = rdMatchScope({...RD, devices: S.devices, hidden: S.hidden});
    const rules = rdMatchRequirements(RD_MATCH.requirementsDraft), scenario = rdScenario();
    const count = /^\d+$/.test(RD_MATCH.count) ? Number(RD_MATCH.count) : NaN;
    const error = rules.error || scope.error || (!Number.isInteger(count) || count < 1 || count > 200 ? 'Количество телефонов: целое число от 1 до 200.' : '')
        || (scope.serials.length > 200 ? 'В подборе не более 200 телефонов. Сузьте группу, тег или отметки.' : '')
        || (!scope.serials.length ? 'Отметьте телефоны или выберите непустую группу или тег.' : '')
        || (!scenario ? 'Выберите сценарий.' : '');
    return {scope, count, requirements: rules.value, scenario: scenario?.key, error,
        key: JSON.stringify([scenario?.key, scope.key, RD_MATCH.count, RD_MATCH.requirementsDraft,
            typeof rdParams === 'function' ? rdParams() : null])};
}
function rdMatchChanged(reason) {
    if (!rdMatchOwn()) return;
    ++RD_MATCH.seq; RD_MATCH.busy = false; RD_MATCH.proposal = null; RD_MATCH.context = null;
    RD_MATCH.facts = null;
    if (!['proposal', 'parameters'].includes(reason)) RD_MATCH.accepted = null;
    RD_MATCH.error = ''; RD_MATCH.warning = '';
    rdMatchPaint();
}
function rdMatchInput(field, value) {
    if (!rdMatchOwn() || RD.submitting) return;
    if (field === 'count') RD_MATCH.count = String(value);
    else if (['min_api', 'package', 'version_code'].includes(field)) RD_MATCH.requirementsDraft[field] = String(value);
    else return;
    rdMatchChanged('proposal');
}
function rdMatchToggle(open) {
    if (!rdMatchOwn()) return;
    RD_MATCH.open = open === true;
    const panel = $('rdMatchDisclosure');
    if (open && panel?.contains?.(document.activeElement)) panel.scrollIntoView({block:'nearest'});
}
function rdMatchRowsHtml(rows, compact = false) {
    return `<ul class="rd-match-list" tabindex="0" aria-label="Телефоны и основания выбора">${rows.map(row => `<li><strong>${esc(row.name)}</strong><small>${esc(row.serial)}</small><p>${row.reasons.filter(reason => !compact || row.evidence !== 'not_configured' || !reason.startsWith('Условия API')).map(esc).join(' ')}</p></li>`).join('')}</ul>`;
}
function rdMatchResultsHtml() {
    const state = RD_MATCH, proposal = state?.proposal;
    if (!state) return '';
    if (state.busy) return '<p role="status">Проверяю состав… Если заданы условия Android, проверка займёт до 20 секунд. Запуск не выполняется.</p>';
    const error = state.error ? `<p class="rd-match-error" role="alert">${esc(state.error)}</p>` : '';
    const warning = state.warning ? `<p class="rd-match-warning" role="status">${esc(state.warning)}</p>` : '';
    if (!proposal) return error + warning;
    if (proposal.status !== 'proposal') return error + warning + `<p role="status">${esc(proposal.error)}</p>`;
    const stale = state.context?.key !== rdMatchCapture().key;
    return `${error}${warning}<p class="rd-match-result-title" role="status">Предложено ${proposal.serials.length} из ${proposal.count}${proposal.requirements ? ' по измеренным условиям' : ''}.</p>
      ${proposal.requirements ? '<p>Измерены только заданные API и версия. Условия могут измениться до выполнения; сессия и допуск приложения не проверены.</p>' : '<p>Условия API и версии не заданы — соответствие приложению неизвестно.</p>'}
      ${rdMatchRowsHtml(proposal.rows, true)}
      ${proposal.unknown.length ? `<details><summary>Не хватает данных: ${proposal.unknown.length}</summary><p>Эти телефоны не добавлены в предложение. Повторите проверку или выберите их вручную.</p>${rdMatchRowsHtml(proposal.unknown)}</details>` : ''}
      ${proposal.excluded.length ? `<details><summary>Не предложены: ${proposal.excluded.length}</summary>${rdMatchRowsHtml(proposal.excluded)}</details>` : ''}
      ${stale ? '<p class="rd-match-warning">Состав или задача изменились. Подберите заново.</p>' : ''}
      ${proposal.serials.length ? `<button type="button" class="sm accent" onclick="rdMatchApply()"${stale || RD.submitting ? ' disabled' : ''}>Применить ${proposal.serials.length}</button>` : '<p>В текущем составе нет подтверждённых кандидатов. Группа и отметки не расширены.</p>'}`;
}
function rdMatchHtml() {
    if (!rdMatchOwn()) return '';
    const state = RD_MATCH, scope = rdMatchScope({...RD, devices: S.devices, hidden: S.hidden}), disabled = RD.submitting ? ' disabled' : '';
    return `<details id="rdMatchDisclosure" class="rd-match rd-flow-options"${scope.serials.length ? '' : ' hidden'}${state.open ? ' open' : ''} ontoggle="rdMatchToggle(this.open)"><summary>Условия приложения</summary>
      <p class="rd-match-scope">${esc(scope.label)} · ${scope.serials.length}</p>
      <div class="rd-match-conditions"><label for="rdMatchApi">Android API от<input id="rdMatchApi" type="text" inputmode="numeric" maxlength="3" value="${esc(state.requirementsDraft.min_api)}" oninput="rdMatchInput('min_api',this.value)" aria-describedby="rdMatchConditionsHint rdMatchResults"${disabled}></label>
        <label for="rdMatchPackage">ID приложения<input id="rdMatchPackage" type="text" maxlength="200" spellcheck="false" autocomplete="off" placeholder="com.example.app" value="${esc(state.requirementsDraft.package)}" oninput="rdMatchInput('package',this.value)" aria-describedby="rdMatchConditionsHint rdMatchResults"${disabled}></label>
        <label for="rdMatchVersion">Номер сборки<input id="rdMatchVersion" type="text" inputmode="numeric" maxlength="24" value="${esc(state.requirementsDraft.version_code)}" oninput="rdMatchInput('version_code',this.value)" aria-describedby="rdMatchConditionsHint rdMatchResults"${disabled}></label></div>
      <p id="rdMatchConditionsHint">Поля необязательны. Для проверки приложения заполните ID и номер сборки (versionCode).</p>
      <div class="rd-match-controls"><label for="rdMatchCount">Телефонов<input id="rdMatchCount" type="number" min="1" max="200" step="1" value="${esc(state.count)}" oninput="rdMatchInput('count',this.value)" aria-describedby="rdMatchResults"${disabled}></label>
        <button id="rdMatchPropose" type="button" class="sm" onclick="rdMatchPropose()" aria-busy="${state.busy}"${state.busy || RD.submitting || !scope.serials.length ? ' disabled' : ''}>${state.busy ? 'Проверяю…' : 'Подобрать'}</button></div>
      <div id="rdMatchResults" class="rd-match-results" aria-live="polite">${rdMatchResultsHtml()}</div></details>`;
}
function rdMatchPaint() {
    if (!rdMatchOwn()) return;
    const result = $('rdMatchResults');
    if (result) result.innerHTML = rdMatchResultsHtml();
    const button = $('rdMatchPropose');
    if (button) { button.disabled = RD_MATCH.busy || RD.submitting || !rdMatchScope({...RD, devices: S.devices, hidden: S.hidden}).serials.length; button.textContent = RD_MATCH.busy ? 'Проверяю…' : 'Подобрать'; button.setAttribute('aria-busy', String(RD_MATCH.busy)); }
}
async function rdMatchPropose() {
    const state = RD_MATCH;
    if (!rdMatchOwn(state) || state.busy || RD.submitting) return;
    const context = rdMatchCapture();
    state.error = context.error; state.warning = ''; state.proposal = null; state.facts = null; state.context = null;
    if (context.error) { rdMatchPaint(); return; }
    const seq = ++state.seq;
    const current = () => rdMatchOwn(state) && state.seq === seq && context.key === rdMatchCapture().key;
    state.busy = true; rdMatchPaint();
    try {
        const catalog = await api('/api/scenarios/blocks');
        if (!current()) return;
        const scenario = Array.isArray(catalog?.blocks) ? catalog.blocks.find(row => row?.key === context.scenario) : null;
        const issue = rdMatchScenarioIssue(scenario);
        if (issue) { state.error = issue; return; }
        // These requests are independent. One explicit proposal makes at most one
        // bounded readiness request, for exactly the captured scope, never a poll.
        const observed = promise => promise.then(data => ({data, receivedAt: Date.now()}));
        const checks = await Promise.allSettled([
            observed(post('/api/run/preflight', {scenario: context.scenario, serials: context.scope.serials})),
            context.requirements ? observed(post('/api/devices/readiness', {serials: context.scope.serials, force: false, requirements: context.requirements})) : Promise.resolve(null),
        ]);
        if (!current()) return;
        if (checks[0].status === 'rejected') throw checks[0].reason;
        const preflight = checks[0].value;
        const readiness = checks[1].status === 'fulfilled' ? checks[1].value : null;
        if (checks[1].status === 'rejected') state.warning = 'Не удалось проверить условия: ' + (checks[1].reason?.message || 'повторите подбор.');
        state.context = context;
        state.facts = {scenario: rdMatchCopy(scenario), preflight: preflight.data, preflightReceivedAt: preflight.receivedAt, readiness};
        state.proposal = rdMatchBuild({...context, scenario, devices: S.devices, preflight: preflight.data, readiness, nowMs: Date.now()});
    } catch (error) {
        if (current()) state.error = error?.message || 'Подбор недоступен. Повторите проверку.';
    } finally {
        if (rdMatchOwn(state) && state.seq === seq) {
            state.busy = false;
            if (!current()) { state.proposal = null; state.facts = null; state.context = null; state.error = 'Состав или задача изменились. Подберите заново.'; }
            rdMatchPaint();
        }
    }
}
function rdMatchCanApply(state) {
    const elapsed = Date.now() - state.facts.preflightReceivedAt;
    if (state.context?.key !== rdMatchCapture().key || !Number.isFinite(elapsed) || elapsed < 0 || elapsed >= RD_MATCH_TTL_MS) return false;
    // Revalidate the displayed IDs, not a freshly ranked top N.
    const refreshed = rdMatchBuild({...state.context, count: state.context.scope.serials.length,
        scenario: state.facts.scenario, devices: S.devices, preflight: state.facts.preflight,
        readiness: state.facts.readiness, nowMs: Date.now()});
    return state.proposal.serials.every(serial => refreshed.serials.includes(serial));
}
async function rdMatchApply() {
    const state = RD_MATCH, proposal = state?.proposal, facts = state?.facts;
    if (!rdMatchOwn(state) || state.busy || RD.submitting || !proposal?.serials.length || !facts) return;
    if (!rdMatchCanApply(state)) {
        state.error = 'Условия или доступность изменились. Подберите заново; состав не заменён.'; rdMatchPaint(); return;
    }
    const seq = ++state.seq, contextKey = state.context.key;
    const current = () => rdMatchOwn(state) && state.seq === seq && contextKey === rdMatchCapture().key;
    state.busy = true; state.error = ''; rdMatchPaint();
    try {
        // Preflight has no revision contract. Re-read the catalog once on this
        // explicit acceptance; this is not an atomic guarantee for /api/run.
        const catalog = await api('/api/scenarios/blocks');
        if (!current()) return;
        const scenario = Array.isArray(catalog?.blocks) ? catalog.blocks.find(row => row?.key === state.context.scenario) : null;
        if (rdMatchScenarioIssue(scenario) || scenario.bundle_revision !== proposal.scenarioRevision
            || JSON.stringify([...scenario.needs_accounts].sort()) !== JSON.stringify([...facts.scenario.needs_accounts].sort())) {
            state.error = 'Сценарий изменился после подбора или его требования неизвестны. Подберите заново.'; return;
        }
        if (!rdMatchCanApply(state)) {
            state.error = 'Условия или доступность изменились. Подберите заново; состав не заменён.'; return;
        }
        const serials = [...proposal.serials];
        state.accepted = {scenario: state.context.scenario, scenarioRevision: proposal.scenarioRevision,
            serials, requiredAccounts: [...facts.scenario.needs_accounts], requirements: rdMatchCopy(proposal.requirements), sourceScope: rdMatchCopy(proposal.scope)};
        state.proposal = null; state.context = null; state.facts = null; state.error = ''; state.warning = ''; state.busy = false;
        RD.picked = new Set(serials); RD.who = 'phones'; RD.recipientEditor = false;
        rdRenderWho(); rdRefresh(); $('rdRecipientsToggle')?.focus();
    } catch (error) {
        if (current()) state.error = error?.message || 'Не удалось сверить сценарий. Повторите принятие выбора.';
    } finally {
        if (rdMatchOwn(state) && state.seq === seq) {
            state.busy = false;
            if (state.proposal && !current()) state.error = 'Состав или задача изменились. Подберите заново.';
            rdMatchPaint();
        }
    }
}

function rdMatchAccepted() {
    const accepted = RD_MATCH?.accepted;
    if (!rdMatchOwn() || !accepted || accepted.scenario !== rdScenario()?.key || RD.who !== 'phones') return null;
    const serials = [...RD.picked].sort();
    if (JSON.stringify(serials) !== JSON.stringify([...accepted.serials].sort())) return null;
    return rdMatchCopy(accepted);
}
// The selected app is an operator requirement, independent of scenario metadata.
// Never reuse the inventory from preparation as evidence for dispatch.
function rdPreparedNote(targets) {
    const note = $('rdPrepNote');
    if (!note || !rdMatchOwn() || !RD_MATCH.prepared) return;
    const original = new Set(RD_MATCH.prepared.serials);
    const changed = original.size !== targets.length || targets.some(serial => !original.has(serial));
    note.textContent = !RD_MATCH.required ? t('runflow.version_missing') : changed ? t('runflow.changed') : '';
    note.hidden = !note.textContent;
}
function rdMatchAcceptedRequirements() {
    const rules = rdMatchAccepted()?.requirements || null;
    if (!rdMatchOwn() || !RD_MATCH.required || rules?.apps?.length) return rules;
    return rdMatchCopy({...RD_MATCH.required, ...(rules?.min_api ? {min_api:rules.min_api} : {})});
}
function rdPreparedConflict() {
    if (!rdMatchOwn() || !RD_MATCH.prepared) return '';
    if (!RD_MATCH.required) return t('runflow.version_missing');
    const app = rdMatchAccepted()?.requirements?.apps?.[0], wanted = RD_MATCH.required.apps[0];
    return app && (app.package !== wanted.package || app.version_code !== wanted.version_code)
        ? t('runflow.version_conflict') : '';
}
/* Integration passes the current exact readiness response, never proposal evidence. */
function rdMatchAcceptedIssue(readiness) {
    const conflict = rdPreparedConflict();
    if (conflict) return conflict;
    const accepted = rdMatchAccepted();
    if (rdMatchOwn() && RD_MATCH.required) {
        const rules = rdMatchAcceptedRequirements();
        const checks = (accepted?.serials || rdTargets()).map(serial => rdMatchEvidence(serial, rules, readiness, Date.now()));
        if (checks.some(check => check.status === 'mismatch')) return t('runflow.version_mismatch');
        if (!checks.length || checks.some(check => check.status !== 'matched')) return t('runflow.version_unknown');
    }
    if (!accepted) return '';
    const unavailable = accepted.serials.filter(serial => {
        const device = S.devices.find(row => row.serial === serial);
        return !device?.online || device.enabled === false || device.rest || S.hidden.has(serial)
            || (accepted.requiredAccounts || []).some(platform => !['new', 'active', 'login'].includes(
                (device.accounts || []).find(account => account.platform === platform)?.status));
    });
    if (unavailable.length) return 'Принятый состав недоступен целиком. Измените телефоны явно или восстановите доступность; автоматической замены нет.';
    if (typeof rdSelectionKey === 'function') {
        if (RD.checkKey !== rdSelectionKey()) return 'Проверка принятого состава ещё не завершена.';
        if (accepted.serials.some(serial => !['ready', 'busy', 'login'].includes(RD.check?.devices?.[serial]?.status)))
            return 'Не все телефоны принятого состава могут запуститься. Проверьте причины и измените состав явно.';
    }
    if (!accepted.requirements || RD_MATCH.required) return '';
    const checks = accepted.serials.map(serial => rdMatchEvidence(serial, accepted.requirements, readiness, Date.now()));
    return checks.some(check => check.status === 'mismatch') ? 'Выбранные телефоны не соответствуют условиям подбора. Измените выбор и проверьте снова.'
        : checks.some(check => check.status !== 'matched') ? 'Соответствие условиям подбора не подтверждено. Повторите проверку выбранных телефонов.' : '';
}
