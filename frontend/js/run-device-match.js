'use strict';
/* Pure recipient proposals. Inventory/preflight availability is not task fitness. */
const RD_MATCH_TTL_MS = 30000;
function rdMatchCopy(value) { return JSON.parse(JSON.stringify(value)); }
function rdMatchScope({who, group = '', tag = '', picked = [], devices = [], hidden = new Set()}) {
    const kind = who === 'phones' ? 'picked' : who;
    const label = kind === 'group' ? `Из группы «${group}»` : kind === 'tag' ? `С тегом «${tag}»` : 'Из отмеченных телефонов';
    const error = !['picked', 'group', 'tag'].includes(kind) ? 'Выберите группу, тег или отметьте телефоны.' : '';
    const members = kind === 'picked' ? [...picked] : devices.filter(device =>
        kind === 'group' ? group && device.group === group : kind === 'tag' && tag && (device.tags || []).includes(tag)).map(device => device.serial);
    const serials = [...new Set(members.filter(serial => typeof serial === 'string' && serial && !hidden.has(serial)))].sort();
    return {kind, label, serials, error, key: JSON.stringify([kind, kind === 'group' ? group : kind === 'tag' ? tag : '', serials])};
}
function rdMatchRequirements(draft = {}) {
    const min = String(draft.min_api ?? '').trim(), name = String(draft.package ?? '').trim(), version = String(draft.version_code ?? '').trim();
    if (min && (!/^\d{1,3}$/.test(min) || Number(min) < 1 || Number(min) > 999))
        return {value: null, error: 'Минимальный API: целое число от 1 до 999.'};
    if (name || version) {
        if (name.length > 200 || !/^[A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+$/.test(name))
            return {value: null, error: 'Укажите package приложения, например com.example.app.'};
        if (!/^\d{1,24}$/.test(version)) return {value: null, error: 'Укажите точный versionCode: от 1 до 24 цифр.'};
    }
    return {value: min || name ? {schema: 1, ...(min ? {min_api: Number(min)} : {}),
        apps: name ? [{package: name, version_code: version.replace(/^0+(?=\d)/, '')}] : [], emulator_policy: 'unspecified'} : null, error: ''};
}
function rdMatchRequirementsKey(rules) {
    if (!rules) return 'null';
    return JSON.stringify([rules.schema, rules.min_api ?? null, rules.emulator_policy || 'unspecified',
        Array.isArray(rules.apps) ? rules.apps.map(app => [app.package, app.version_code]).sort((a, b) => a[0] < b[0] ? -1 : a[0] > b[0] ? 1 : 0) : null]);
}
function rdMatchScenarioIssue(scenario) {
    return !scenario || scenario.error || scenario.accounts_complete !== true
        || !Array.isArray(scenario.needs_accounts) || scenario.needs_accounts.some(p => typeof p !== 'string' || !p)
        || typeof scenario.bundle_revision !== 'string' || !scenario.bundle_revision
        ? 'Требования сценария и его действий известны не полностью. Выберите телефоны вручную.' : '';
}
/* The endpoint owns comparisons; still reject stale, unrelated or malformed evidence. */
function rdMatchEvidence(serial, requirements, readiness, nowMs) {
    if (!requirements) return {status: 'not_configured', reasons: ['Условия API и версии не заданы — соответствие приложению неизвестно.']};
    const unknown = {status: 'unknown', reasons: ['Соответствие условиям неизвестно — нужна проверка.']};
    const data = readiness?.data, item = data?.devices?.[serial], check = item?.requirements_check;
    const elapsed = nowMs - readiness?.receivedAt;
    if (!Number.isFinite(elapsed) || elapsed < 0 || !Number.isFinite(item?.age_ms) || item.age_ms < 0
        || elapsed + item.age_ms >= RD_MATCH_TTL_MS || !['measured', 'partial'].includes(item.status)
        || !data.requirements_revision || check?.requirements_revision !== data.requirements_revision
        || rdMatchRequirementsKey(data.requirements) !== rdMatchRequirementsKey(requirements)
        || !Array.isArray(check?.checks)) return unknown;
    const expected = [];
    if (requirements.min_api != null) expected.push({id: 'min_api', value: requirements.min_api});
    for (const app of requirements.apps || []) expected.push({id: 'app:' + app.package, value: app.version_code});
    if (!expected.length || !['unspecified', 'allow'].includes(requirements.emulator_policy || 'unspecified')) return unknown;
    const results = expected.map(rule => {
        const checks = check.checks.filter(row => row?.id === rule.id), row = checks[0];
        const stamp = typeof row?.observed_at === 'string' ? Date.parse(row.observed_at) : NaN;
        if (checks.length !== 1 || row.expected !== rule.value || !Number.isFinite(stamp)
            || nowMs < stamp || nowMs - stamp >= RD_MATCH_TTL_MS) return unknown;
        const api = rule.id === 'min_api';
        const valid = api ? Number.isInteger(row.observed) && row.observed > 0 && row.observed < 1000
            : typeof row.observed === 'string' && /^\d{1,24}$/.test(row.observed);
        if (!valid) return unknown;
        const matches = api ? row.observed >= rule.value : row.observed.replace(/^0+(?=\d)/, '') === rule.value;
        if (row.status !== (matches ? 'matched' : 'mismatch')) return unknown;
        return {status: matches ? 'matched' : 'mismatch', reasons: [api
            ? matches ? `API ${row.observed} ≥ ${rule.value}.` : `API ${row.observed} ниже ${rule.value}.`
            : matches ? `Версия совпала: ${rule.id.slice(4)} · ${row.observed}.` : `Другая версия ${rule.id.slice(4)}: ${row.observed}, нужна ${rule.value}.`]};
    });
    return {status: results.some(row => row.status === 'mismatch') ? 'mismatch' : results.some(row => row.status === 'unknown') ? 'unknown' : 'matched',
        reasons: [...new Set(results.flatMap(row => row.reasons))]};
}
function rdMatchBuild({scope, count, scenario, devices = [], preflight, readiness, requirements = null, nowMs}) {
    const result = {status: 'proposal', key: '', scope: rdMatchCopy(scope), count, serials: [], rows: [], unknown: [], excluded: [],
        shortfall: count, error: '', requirements: rdMatchCopy(requirements), scenarioRevision: scenario?.bundle_revision || ''};
    const blocked = message => ({...result, status: 'blocked', error: message});
    if (scope.error) return blocked(scope.error);
    if (!Number.isInteger(count) || count < 1 || count > 200) return blocked('Количество телефонов: целое число от 1 до 200.');
    if (scope.serials.length > 200) return blocked('В подборе не более 200 телефонов. Сузьте группу, тег или отметки.');
    if (!scope.serials.length) return {...result, status: 'empty', error: 'Отметьте телефоны или выберите непустую группу или тег.'};
    const issue = rdMatchScenarioIssue(scenario);
    if (issue) return blocked(issue);
    result.key = JSON.stringify([scope.key, scenario.key, scenario.bundle_revision, count, rdMatchRequirementsKey(requirements)]);
    const bySerial = new Map(devices.map(device => [device.serial, device]));
    const statuses = {offline: 'Не в сети.', disabled: 'Отключён в ферме.', resting: 'Отдыхает.',
        no_account: 'Нет необходимой привязки аккаунта.', banned: 'Аккаунт заблокирован.'};
    const candidates = [];
    for (const serial of scope.serials) {
        const device = bySerial.get(serial), status = preflight?.devices?.[serial]?.status;
        const row = {serial, name: device?.name || serial, evidence: 'unknown', reasons: []};
        const exclusion = !device || !device.online ? statuses.offline : device.enabled === false ? statuses.disabled
            : device.rest ? `Отдыхает: ${device.rest}` : !['ready', 'busy', 'login'].includes(status)
                ? statuses[status] || 'Нет актуальной проверки сценария для этого телефона.' : '';
        if (exclusion) { row.reasons.push(exclusion); result.excluded.push(row); continue; }
        let bindingIssue = '';
        for (const platform of scenario.needs_accounts) {
            // Same first binding per platform as existing preflight; never choose an account.
            const account = (device.accounts || []).find(item => item.platform === platform);
            if (!account || !['new', 'active', 'login'].includes(account.status)) {
                bindingIssue = `${platform}: привязка с допустимым статусом не подтверждена.`; break;
            }
            row.reasons.push(`${platform}: привязка есть, сессия не проверена${account.status === 'login' ? '; нужен вход' : ''}.`);
        }
        if (bindingIssue) { row.reasons = [bindingIssue]; result.excluded.push(row); continue; }
        if (status === 'login' && !scenario.needs_accounts.length) {
            row.reasons = ['Проверка аккаунтов расходится с требованиями сценария. Повторите подбор.']; result.excluded.push(row); continue;
        }
        const busy = status === 'busy' || !!device.busy_job || !!device.busy_action;
        row.reasons.unshift(busy ? 'Занят — запуск использует очередь.' : 'Не занят по текущим данным.');
        const evidence = rdMatchEvidence(serial, requirements, readiness, nowMs);
        row.evidence = evidence.status; row.reasons.push(...evidence.reasons);
        if (evidence.status === 'mismatch') result.excluded.push(row);
        else if (evidence.status === 'unknown') result.unknown.push(row);
        else candidates.push({row, busy});
    }
    candidates.sort((a, b) => Number(a.busy) - Number(b.busy) || (a.row.serial < b.row.serial ? -1 : a.row.serial > b.row.serial ? 1 : 0));
    result.rows = candidates.slice(0, count).map(candidate => candidate.row);
    result.serials = result.rows.map(row => row.serial); result.shortfall = count - result.serials.length;
    return result;
}
