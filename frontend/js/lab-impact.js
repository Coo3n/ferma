'use strict';

const labImpactRequests = new WeakMap();

// Mirrors schedule.target_serials. Assignment is independent of online/readiness state.
function labImpactMatches(schedule, device) {
    if (schedule.enabled === false) return false;
    if (schedule.enabled !== true) throw Error();
    const {kind, value} = schedule.target;
    if (kind === 'all') return true;
    if (kind === 'serials' && Array.isArray(value)) return value.includes(device.serial);
    if (kind === 'group' && value) return device.group === value;
    if (kind === 'tag' && value) return (device.tags || []).includes(value);
    throw Error();
}

async function labImpactMount(container, d) {
    const request = {};
    labImpactRequests.set(container, request);
    container.textContent = 'Проверяем расписания…';
    let schedules = null;
    try {
        const rows = await api('/api/schedules');
        schedules = rows.filter(s => labImpactMatches(s,d));
    } catch { /* Keep the missing-data state distinct from no matches. */ }
    if (!container.isConnected || labImpactRequests.get(container) !== request) return;

    if(schedules?.length===0){
        container.innerHTML='<small class="lab-no-plans">'+esc(t('center.no_schedule'))+'</small>';
        return;
    }
    const weekdays = ['Пн','Вт','Ср','Чт','Пт','Сб','Вс'];
    const list = rows => rows.length ? '<ul>' + rows.map(row => '<li>' + esc(row) + '</li>').join('') + '</ul>' : '';
    const impact = d.lab_only ? 'После возврата возможны запуски по расписанию.' :
        'В лаборатории запуск сценариев на этом телефоне заблокирован.';
    const scheduleText = schedules ? '<p>' + impact + '</p>' + list(schedules.map(s => {
        const label = s.scenario_name || s.scenario;
        const days = s.days?.length === 7 ? 'Ежедневно' : s.days?.map(i => weekdays[i]).join(', ');
        return [label, s.name !== label && s.name, days, s.scenario_missing && 'Сценарий удалён'].filter(Boolean).join(' · ');
    })) : '<p class="lab-impact-error">Не удалось проверить расписания. Откройте телефон заново.</p>';
    container.innerHTML = `<details class="lab-impact">
        <summary>Включено расписаний — ${schedules?.length ?? 'нет данных'}</summary>
        <div class="lab-impact-body">${scheduleText}</div></details>`;
}
