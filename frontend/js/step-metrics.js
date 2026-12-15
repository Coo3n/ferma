/* One observation per finished run and step, including steps in loops. */
function stepMetricsSummarize(jobs) {
    const rows = new Map(), covered = new Set();
    for (const job of jobs) {
        if (!['passed', 'failed'].includes(job.status) || covered.has(job.id)) continue;
        const seen = new Set();
        for (const step of job.timeline || []) {
            if ('open' in step || !Number.isInteger(step.i) || step.i < 0 || seen.has(step.i)
                || !['ok','retried','failed','skipped','blind'].includes(step.status)) continue;
            seen.add(step.i);
            covered.add(job.id);
            const revision = job.execution_bundle_revision || job.execution_revision || '';
            const scenario = job.scenario_key || job.scenario_name || job.id;
            const key = JSON.stringify([scenario, revision, step.i, step.uid || '', step.label || '']);
            if (!rows.has(key)) rows.set(key, {
                scenario, name:job.scenario_name || scenario, revision, i:step.i, label:step.label || 'Без названия',
                ok:0, failed:0, retried:0, skipped:0, blind:0, fallback:0, seconds:0, timed:0,
            });
            const r = rows.get(key);
            r[step.status]++;
            if (step.status === 'failed' && !r.failure) r.failure = job.id;
            if (step.degraded) r.fallback++;
            if (Number.isFinite(step.secs) && step.secs >= 0) {
                r.seconds += step.secs;
                r.timed++;
            }
        }
    }
    const items = [...rows.values()];
    for (const r of items) {
        r.passed = r.ok + r.retried;
        r.total = r.passed + r.failed;
        r.rate = r.total ? r.passed / r.total : null;
    }
    items.sort((a,b) => b.failed-a.failed || b.blind-a.blind || b.retried-a.retried
        || a.name.localeCompare(b.name) || a.i-b.i);
    return {items, covered:covered.size};
}

async function stepMetricsLoad(selection, active) {
    const jobs = [];
    let limit = selection.length;
    for (let n=0; n<limit && active(); n+=100) {
        const batch = selection.slice(n,n+100);
        let result;
        try {
            result = await api('/api/jobs/metrics/steps?ids=' + encodeURIComponent(batch.map(j=>j.id).join(',')));
        } catch (e) {
            // Earlier servers only expose full reports. Bound work and show the sample size.
            if (n || ![404,405,501].includes(e.status)) throw e;
            limit = Math.min(25, selection.length);
            for (let i=0; i<limit && active(); i+=4) {
                const reports = await Promise.all(selection.slice(i, Math.min(i+4,limit)).map(async j => {
                    try {
                        const report = await api('/api/jobs/' + encodeURIComponent(j.id));
                        if (report.id === j.id) return {...j, timeline:report.timeline};
                    } catch (err) {
                        if (err.status !== 404) throw err;
                    }
                }));
                jobs.push(...reports.filter(Boolean));
            }
            break;
        }
        const reports = new Map(result.jobs.map(j=>[j.id,j.timeline]));
        for (const j of batch) jobs.push({...j, timeline:reports.get(j.id)});
    }
    return {...stepMetricsSummarize(jobs), limit, jobs};
}

function stepMetricsRow(r) {
    const title = window.jobLabelWords ? jobLabelWords(r.label) : r.label;
    const percent = r.rate === null ? '—' : (r.rate*100).toLocaleString('ru-RU',{maximumFractionDigits:2}) + '%';
    const details = [r.total && ('Успешно ' + r.passed + ' из ' + r.total),
        r.failed && ('Ошибок ' + r.failed), r.retried && ('С повтором ' + r.retried),
        r.fallback && ('Запасной способ ' + r.fallback), r.skipped && ('Пропущено ' + r.skipped),
        r.blind && ('Вслепую ' + r.blind), r.timed && ('В среднем ' + (r.seconds/r.timed).toLocaleString('ru-RU',{maximumFractionDigits:2}) + ' с')];
    return `<article>
        <small class="metric-name">${esc(r.name)}${r.revision ? ' · ' + esc(r.revision.slice(0,8)) : ''}</small>
        <strong><span>Шаг ${r.i+1}</span> ${esc(title)}</strong>
        <b class="${r.failed ? 'warn' : ''}">${percent}</b>
        ${r.total ? `<div aria-hidden="true"><i style="width:${100*r.rate}%"></i></div>` : ''}
        <small class="metric-facts">${details.filter(Boolean).map(fact=>`<span>${esc(fact)}</span>`).join('')}</small>
        ${r.failure ? `<button type="button" class="sm ghost" data-job="${esc(r.failure)}" onclick="stepMetricsReport(this.dataset.job)">Открыть последний сбой <svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>` : ''}
    </article>`;
}

function stepMetricsReport(id) {
    if (!S.jobs.some(j=>j.id === id)) return toast('Запуск больше не доступен. Обновите сводку.');
    closeModal();
    pickJob(id);
}

async function stepMetricsOpen(mapState = null) {
    const selection = filteredJobs((S.jobs || []).filter(j=>!S.runBatch || j.batch === S.runBatch), true)
        .filter(j=>['passed','failed'].includes(j.status)).sort((a,b)=>b.created_at-a.created_at);
    $('mTitle').textContent = 'Успешность шагов';
    $('mActs').innerHTML = '<button type="button" onclick="stepMetricsOpen()">Обновить</button>';
    $('mBody').innerHTML = '<div id="stepMetrics" role="status">Собираем результаты шагов…</div>';
    modalSheet('wide');
    openModal();
    const box = $('stepMetrics');
    const active = ()=>box === $('stepMetrics') && $('modal').classList.contains('on');
    if (!selection.length) {
        box.textContent = 'Нет завершённых запусков с итогом «Успех» или «Ошибка». Проверьте фильтры журнала.';
        return;
    }
    try {
        const {items, covered, limit, jobs} = await stepMetricsLoad(selection, active);
        if (!active()) return;
        if (!covered) {
            box.textContent = 'В выбранных запусках нет записанных результатов шагов. Попробуйте снять фильтры.';
            return;
        }
        const filter = [JOB_FILTER.query.trim(), JOB_FILTER.status && jobStatusWord(JOB_FILTER.status), S.runBatch && 'В группе'].filter(Boolean);
        box.removeAttribute('role');
        box.innerHTML = `<p><strong>${covered} из ${selection.length}</strong> запусков с данными о шагах${filter.length ? ' · ' + esc(filter.join(' · ')) : ''}
            ${limit < selection.length ? '<br>Сервер показывает последние ' + limit + ' завершённых запусков.' : ''}</p>
            <details><summary>Как считаем успех</summary>
            Из журнала берём только точные совпадения с фильтрами. Один шаг учитывается один раз за запуск по худшему результату цикла.
            Повтор с успехом засчитываем. Пропуски и действия вслепую исключаем из процента.
            Для времени учитываем все записанные длительности. Если версия неизвестна, объединяем шаги одного сценария по номеру, названию и идентификатору.</details>
            <div class="metrics-controls"><input type="search" placeholder="Сценарий или шаг" aria-label="Сценарий или шаг">
            <select aria-label="Результаты"><option value="">Все шаги</option><option value="failed">Ошибки</option><option value="retried">Повторы</option><option value="check">Нужна проверка</option></select></div>
            <div class="metrics-list"></div><button class="sm" type="button">Показать ещё</button>`;
        const search = box.querySelector('input'), status = box.querySelector('select');
        const list = box.querySelector('.metrics-list'), more = box.lastElementChild;
        function render(count=12) {
            const terms = jobSearchTerms(search.value);
            const rows = items.filter(r => (!status.value || (status.value === 'check' ? r.blind || r.skipped || r.fallback : r[status.value]))
                && terms.every(term=>[r.scenario,r.name,r.label,r.i+1].join(' ').toLocaleLowerCase().includes(term)));
            list.innerHTML = rows.slice(0,count).map(stepMetricsRow).join('') || '<p role="status">Совпадений нет. Измените запрос или выберите «Все шаги».</p>';
            more.hidden = rows.length <= count;
            more.textContent = 'Показать ещё · ' + Math.max(0, rows.length-count);
            more.onclick = ()=>render(count+12);
        }
        search.oninput = status.onchange = ()=>render();
        render();
        const showingMap = stepMapMount(box, jobs, mapState);
        if (!showingMap && !window.matchMedia('(pointer:coarse)').matches) search.focus({preventScroll:true});
    } catch (e) {
        if (active()) box.textContent = 'Не удалось прочитать отчёты. Нажмите «Обновить», чтобы попробовать снова.';
    }
}

// Compare only the latest finished run per phone from the existing journal selection.
// A missing result is not a skipped step, a failure, or a confirmed difference.
const STEP_MAP_STATES = {
    ok:['check','Успех'], retried:['repeat','С повтором'], failed:['x','Ошибка'],
    blind:['eye-off','Без проверки'], skipped:['right','Пропуск'], fallback:['branch','Запасной способ'],
    missing:['','Нет данных']
};

function stepMapGroups(jobs) {
    const groups = new Map();
    for (const j of jobs) {
        if (!j.serial || !j.scenario_key || !['passed','failed'].includes(j.status)) continue;
        const rev = j.execution_bundle_revision || j.execution_revision || '';
        const key = JSON.stringify([j.scenario_key, rev]);
        if (!groups.has(key)) groups.set(key, {key, rev, name:j.scenario_name || j.scenario_key, phones:new Map()});
        const group = groups.get(key);
        const old = group.phones.get(j.serial);
        if (!old || old.created_at < j.created_at) group.phones.set(j.serial,j);
    }
    return [...groups.values()].sort((a,b)=>b.phones.size-a.phones.size);
}

function stepMapCompare(group) {
    const steps = new Map(), rows = [];
    for (const j of group.phones.values()) {
        const cells = new Map();
        for (const s of j.timeline || []) {
            if ('open' in s || !Number.isInteger(s.i) || s.i < 0 ||
                !['ok','failed','retried','skipped','blind'].includes(s.status)) continue;
            const key = JSON.stringify([s.i,s.uid||'',s.label||'']);
            if (cells.has(key)) continue;
            const state = s.status === 'ok' && s.degraded ? 'fallback' : s.status;
            cells.set(key,state);
            if (!steps.has(key)) steps.set(key,{key,index:s.i+1,label:s.label || 'Без названия',
                seen:new Set(),failed:0,recorded:0});
            const step = steps.get(key);
            step.seen.add(state);
            step.recorded++;
            if (state==='failed') step.failed++;
        }
        rows.push({id:j.id,name:j.device_name || j.serial,serial:j.serial,failed:j.status==='failed',cells});
    }
    const columns = [...steps.values()].sort((a,b)=>a.index-b.index);
    const differences = columns.filter(c=>c.seen.size>1);
    const problem = columns.find(c=>c.failed) || differences[0];
    rows.sort((a,b)=>Number(b.failed)-Number(a.failed)||a.name.localeCompare(b.name,'ru',{numeric:true}));
    return {columns,differences,problem,rows};
}

function stepMapMount(box,jobs,prior) {
    const groups = stepMapGroups(jobs);
    if (!groups.length) return false;
    const tabs = document.createElement('div'), panel = document.createElement('section');
    tabs.className = 'metric-switch';
    tabs.innerHTML = '<button type="button" class="sm">По шагам</button><button type="button" class="sm">Карта телефонов</button>';
    panel.className = 'metric-map';
    panel.innerHTML = `<div class="map-filters">
        <select aria-label="Сценарий и версия">${groups.map((g,i)=>`<option value="${i}">${esc(g.name)} · ${g.phones.size} тел.${g.rev?' · '+esc(g.rev.slice(0,8)):''}</option>`).join('')}</select>
        <label><input type="checkbox">Только отличия</label></div>
        <p class="map-note"></p><div class="map-grid"></div>`;
    const normal = [...box.children].slice(1);
    let hideMore = normal.at(-1).hidden;
    normal[0].before(tabs);
    box.append(panel);
    const [summary,map] = tabs.children, select=panel.querySelector('select'), diff=panel.querySelector('input');
    const grid=panel.querySelector('.map-grid');
    let group, data, page=0, size=12;
    const icon = id=>`<svg class="ic" aria-hidden="true"><use href="#i-${id}"/></svg>`;
    const title = c=>esc(window.jobLabelWords ? jobLabelWords(c.label) : c.label);
    function paint() {
        const columns = diff.checked ? data.differences : data.columns;
        const slice = columns.slice(page*4,page*4+4);
        const problem = diff.checked ? data.differences[0] : data.problem;
        const rows = data.rows.slice(0,size);
        if (!slice.length) {
            grid.innerHTML = '<p role="status">'+(!data.columns.length?'Последние запуски не содержат записанных шагов.':
                'Различий в записанных результатах нет. Шаги без данных не сравниваются.')+'</p>';
            return;
        }
        const states = new Set();
        const lines=rows.map(row=>{
            const cells=slice.map(c=>{
                const state=row.cells.get(c.key)||'missing';
                states.add(state);
                const [id,label]=STEP_MAP_STATES[state];
                const hint=`Шаг ${c.index} · ${title(c)} · ${label}`;
                return `<span class="map-cell ${state}" title="${hint}" aria-label="${hint}">${id?icon(id):'—'}</span>`;
            }).join('');
            return `<button class="map-row" type="button" data-job="${esc(row.id)}" title="Открыть отчёт · ${esc(row.serial)}">
                <span>${esc(row.name)}${row.failed?' <small>Ошибка</small>':''}</span>${cells}</button>`;
        }).join('');
        grid.style.setProperty('--map-cols',String(slice.length));
        grid.innerHTML = `${problem?`<strong>Шаг ${problem.index} · ${title(problem)}<small>${problem.failed?'Телефоны с ошибкой на шаге · '+problem.failed+' из '+problem.recorded:'Первое отличие в результатах'}</small></strong>`:''}
            ${columns.length>4?`<div class="map-pages"><button type="button" class="sm" aria-label="Предыдущие шаги" ${page?'':'disabled'}>${icon('left')}</button>
            <span>${page*4+1}–${page*4+slice.length} из ${columns.length}</span>
            <button type="button" class="sm" aria-label="Следующие шаги" ${page*4+4>=columns.length?'disabled':''}>${icon('right')}</button></div>`:''}
            <div class="map-head"><span>Телефон</span>${slice.map(c=>`<span title="${title(c)}">№${c.index}</span>`).join('')}</div>
            <div class="map-rows">${lines}</div>
            ${size<data.rows.length?`<button type="button" class="sm map-more">Ещё телефоны · ${data.rows.length-size}</button>`:''}
            <div class="map-legend">${[...states].map(state=>{
                const [id,label]=STEP_MAP_STATES[state];
                return `<span class="${state}">${id?icon(id):'—'} ${label}</span>`;
            }).join('')}</div>
            <details><summary>Названия шагов</summary>${slice.map(c=>`<p>№${c.index} · ${title(c)}</p>`).join('')}</details>`;
        grid.querySelectorAll('.map-pages button').forEach((b,i)=>b.onclick=()=>{page+=i?1:-1;paint();});
        const more=grid.querySelector('.map-more');
        if(more) more.onclick=()=>{size+=12;paint();};
        grid.querySelectorAll('.map-row').forEach(b=>b.onclick=()=>stepMetricsReport(b.dataset.job));
    }
    function choose(){
        group=groups[Number(select.value)];
        data=stepMapCompare(group);
        size=12;
        page=Math.max(0,Math.floor(data.columns.indexOf(data.problem)/4));
        diff.disabled=data.rows.length<2;
        diff.checked=false;
        panel.querySelector('.map-note').textContent='Последний запуск с итогом по каждому телефону. Нажмите строку для отчёта.'+
            (!group.rev?' Версия неизвестна. Сверяем номер, название и ID шага.':'')+
            (diff.disabled?' Для сравнения нужны два телефона.':'');
        paint();
    }
    select.onchange=choose;
    diff.onchange=()=>{page=0;paint();};
    function show(on){
        if (on && panel.hidden) hideMore=normal.at(-1).hidden;
        normal.forEach(el=>{el.hidden=on;});
        if (!on) normal.at(-1).hidden=hideMore;
        panel.hidden=!on;
        summary.setAttribute('aria-pressed',String(!on));
        map.setAttribute('aria-pressed',String(on));
        if (on && !group) choose();
    }
    const previous=prior ? groups.findIndex(g=>g.key===prior.key) : -1;
    select.selectedIndex=Math.max(0,previous);
    summary.onclick=()=>show(false);
    map.onclick=()=>show(true);
    show(!!prior);
    if (previous>=0 && prior.diff && !diff.disabled){diff.checked=true;diff.onchange();}
    $('mActs').querySelector('button').onclick=()=>stepMetricsOpen(panel.hidden?null:{key:group.key,diff:diff.checked});
    return !!prior;
}
