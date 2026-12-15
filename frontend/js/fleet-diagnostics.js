'use strict';
/* Fleet ownership is independent of the selected phone and single-device reports. */
let FD_VIEW=null;
const FD_STATES={queued:'В очереди',running:'Читаю данные',completed:'Отчёт получен',error:'Ошибка чтения',skipped:'Пропущен · не в сети',cancelled:'Отменён'};
function fdActive(job){return job&&['running','cancelling'].includes(job.status);}
function fdCurrent(view){return !!view&&FD_VIEW===view&&view.root===$('fdRoot')&&$('modal').classList.contains('on');}
function fleetDiagnosticsOpen(){
    if(FD_VIEW)clearTimeout(FD_VIEW.timer);
    const view=FD_VIEW={root:null,scope:null,job:null,loading:true,busy:false,error:'',sequence:0,timer:null,detail:null,mode:'devices',resilience:null,query:'',filter:'all',page:0};
    $('mTitle').textContent='Диагностика фермы';$('mBody').innerHTML='<div id="fdRoot"></div>';$('mActs').innerHTML='';
    view.root=$('fdRoot');modalSheet('wide','fleet-diagnostics-sheet');openModal();fdRender(view);
    $('fdModeDevices')?.focus({preventScroll:true});
    return fdRefresh(view);
}
function fdSchedule(view){
    clearTimeout(view.timer);view.timer=null;
    if(fdCurrent(view)&&view.mode!=='resilience'&&fdActive(view.job)&&!view.error&&!view.busy)
        view.timer=setTimeout(()=>{if(fdCurrent(view))return fdRefresh(view);},1500);
}
function fdCheckGroups(checks){
    const known=typeof DD_GROUPS==='object'?DD_GROUPS:{};
    const groups=new Map();
    for(const check of checks){const id=Object.hasOwn(known,check.group)?check.group:'other';if(!groups.has(id))groups.set(id,[]);groups.get(id).push(check);}
    return [...groups].map(([id,rows])=>{
        const attention=rows.filter(c=>c.status==='attention').length;
        return `<details class="dd-group" data-fd-group="${id}"><summary><span class="dd-group-icon">${ddIcon(id==='other'?'system':id)}</span><span class="dd-group-title">${esc(known[id]||'Другие наблюдения')}<small>Проверок: ${rows.length}</small></span><span class="dd-group-count ${attention?'dd-warning':''}">${attention?attention+' · внимание':rows.filter(c=>['observed','attention'].includes(c.status)).length+' / '+rows.length}</span><span class="dd-chevron chev">${ddIcon('arrow')}</span></summary><div class="dd-group-content">${rows.map(ddCheckHtml).join('')}</div></details>`;
    }).join('');
}
function fdDetailHtml(detail){
    if(!detail)return '';
    const checks=detail.report?.checks||[],count=status=>checks.filter(c=>c.status===status).length;
    return `<section class="fd-detail" id="fdDetail" tabindex="-1" aria-label="Отчёт выбранного телефона"><button id="fdCloseDetail" class="sm ghost fd-back" type="button" onclick="fdCloseDetails()">${ddIcon('arrow')}Ко всем телефонам</button>
      <header class="fd-detail-heading"><span class="fd-phone">${ddIcon('phone')}</span><div><h3>${esc(detail.name)}</h3><p>${esc(detail.serial)}</p></div></header>
      ${detail.loading?'<p class="dd-progress" role="status">Загружаю отчёт…</p>':''}${detail.error?`<p class="dd-error" role="alert">${esc(detail.error)}</p>`:''}
      ${detail.report?`<div class="fd-detail-facts"><span><b>${count('observed')+count('attention')} / ${checks.length}</b> измерено</span><span class="${count('attention')?'dd-warning':''}"><b>${count('attention')}</b> требуют внимания</span><span><b>${count('unknown')+count('setup_required')}</b> без измерений</span></div><p class="dd-timestamp">${esc(devCapabilityTime(detail.report.checked_at))} · сохранённый отчёт</p>
        <div class="device-diagnostics">${typeof ddFiltersHtml==='function'?ddFiltersHtml(count):''}<div class="fd-checks dd-groups">${fdCheckGroups(checks)}</div></div><p class="dd-footnote">Наблюдения описывают окружение. Они не подтверждают участие человека.</p>`:''}</section>`;
}
// Keep job indices when filtering. A position on the page is not a report id.
const FD_PAGE_SIZE=20;
function fdSlice(view){
    const rows=view.job.devices, query=(view.query||'').trim().toLowerCase().replace(/\s+/g,' ');
    const filters={
        all:t('diagnostics.all_results'),attention:t('diagnostics.attention'),
        error:FD_STATES.error,partial:t('diagnostics.incomplete'),missing:t('diagnostics.no_report'),
        waiting:t('diagnostics.in_queue')
    };
    const counts=Object.fromEntries(Object.keys(filters).map(key=>[key,0]));
    const hits=[];
    rows.forEach((row,index)=>{
        const pending=['queued','running'].includes(row.status);
        const summary=row.summary;
        const matches={
            all:true,attention:summary?.attention>0,error:row.status==='error',
            partial:!!summary && (!summary.measured || summary.unknown>0 || summary.setup_required>0),
            missing:!pending&&!summary,waiting:pending
        };
        if(query&&![row.name,row.serial].some(value=>String(value||'').toLowerCase().replace(/\s+/g,' ').includes(query)))return;
        for(const key of Object.keys(matches))if(matches[key])counts[key]++;
        if(matches[view.filter||'all'])hits.push(index);
    });
    const page=Math.min(view.page||0,Math.max(0,Math.ceil(hits.length/FD_PAGE_SIZE)-1));
    const offset=page*FD_PAGE_SIZE,indices=hits.slice(offset,offset+FD_PAGE_SIZE);
    return {filters,counts,indices,page,offset,total:hits.length};
}
function fdFilterHtml(view,slice){
    const {filters,counts}=slice;
    return `<div class="fd-tools" id="fdTools">
      <label>${ddIcon('search')}<input type="search" id="fdQuery" autocomplete="off" aria-label="${esc(t('diagnostics.search_phone'))}" placeholder="${esc(t('diagnostics.search_phone'))}" value="${esc(view.query||'')}" oninput="fdFilter(this.value,'query')"></label>
      <select id="fdFilter" aria-label="${esc(t('diagnostics.filter_status'))}" onchange="fdFilter(this.value,'filter')">
        ${Object.entries(filters).map(([key,title])=>`<option value="${key}" ${view.filter===key?'selected':''}>${esc(title)} · ${counts[key]}</option>`).join('')}
      </select>
      <button class="ghost sm" id="fdReset" type="button" onclick="fdFilter('','reset')" ${!view.query&&view.filter==='all'?'disabled':''}>${esc(t('diagnostics.reset'))}</button>
    </div>`;
}
function fdPageHtml(view,slice){
    const {indices,offset,total}=slice;
    if(!indices.length)return `<p class="fd-not-found" role="status">${esc(t('diagnostics.no_match'))}</p>`;
    const pager=top=>total>FD_PAGE_SIZE?`<div class="fd-pager">
      <button class="sm" ${top?'id="fdPrev"':''} type="button" aria-label="${esc(t('diagnostics.earlier'))}" onclick="fdPage(-1)" ${!offset?'disabled':''}>${ddIcon('arrow')}</button>
      <button class="sm" ${top?'id="fdNext"':''} type="button" aria-label="${esc(t('diagnostics.later'))}" onclick="fdPage(1)" ${offset+indices.length>=total?'disabled':''}>${ddIcon('arrow')}</button></div>`:'';
    return `<div class="fd-range"><span role="status">${offset+1}–${offset+indices.length} из ${total}</span>${pager(true)}</div>${fdRowsHtml(view.job,indices)}${pager(false)}`;
}
function fdFilter(value,key){
    const view=FD_VIEW;
    if(!fdCurrent(view)||view.detail||!view.job)return;
    if(key==='reset'){view.query='';view.filter='all';}
    else if(key==='query'||key==='filter')view[key]=value;
    view.page=0;
    fdRender(view);
    if(key==='reset')$('fdQuery')?.focus({preventScroll:true});
    fdShowResults();
}
function fdPage(delta){
    const view=FD_VIEW;
    if(!fdCurrent(view)||view.detail||!view.job)return;
    view.page=Math.max(0,view.page+delta);
    fdRender(view);
    const button=$(delta>0?'fdNext':'fdPrev');
    (button?.disabled?$(delta>0?'fdPrev':'fdNext'):button)?.focus({preventScroll:true});
    fdShowResults(true);
}
function fdShowResults(pageChanged=false){
    const body=$('mBody'),tools=$('fdTools');
    if(!tools)return;
    // Keep the search and first matches together, even on a short screen.
    const top=$('fdOverview').getBoundingClientRect().bottom-body.getBoundingClientRect().top;
    if(pageChanged || body.scrollTop>0 || top>body.clientHeight-320)body.scrollTop+=top;
}
function fdRowsHtml(job,indices=job.devices.map((_,index)=>index)){
    return `<ul class="fd-rows" aria-label="Результаты по телефонам">${indices.map(index=>{
        const row=job.devices[index];
        const state=Object.hasOwn(FD_STATES,row.status)?row.status:'error',summary=row.summary;
        const warning=summary?.attention>0, unmeasured=!summary?.measured;
        return `<li class="fd-row fd-${state}"><span class="fd-phone">${ddIcon('phone')}</span><div class="fd-device"><strong>${esc(row.name)}</strong><small>${esc(row.serial)}</small>
          ${summary?`<div class="fd-signals"><span class="${warning?'fd-attention':''}">${ddIcon(warning?'attention':unmeasured?'unknown':'system')}${warning?'Требуют внимания: '+esc(summary.attention):unmeasured?esc(t('diagnostics.no_data')):'Замечаний в измеренных данных нет'}</span>${!unmeasured&&(summary.unknown>0||summary.setup_required>0)?`<span>${esc(Number(summary.unknown||0)+Number(summary.setup_required||0))} без измерений</span>`:''}</div>`:''}
          ${row.error?`<p class="fd-row-error">${esc(row.error)}</p>`:''}${row.history_saved===false?'<p class="fd-row-error">История не сохранилась. Повторите проверку телефона.</p>':''}</div>
          <div class="fd-row-actions">${summary?`<span class="fd-measured"><b>${esc(summary.measured||0)}</b><span> / ${esc(summary.total||0)}</span><small>измерено</small></span>`:`<span class="fd-state">${FD_STATES[state]}</span>`}${row.report_id?`<button id="fdReport-${index}" class="sm ghost" type="button" onclick="fdDetails(${index})">Отчёт ${ddIcon('arrow')}</button>`:''}</div></li>`;
    }).join('')}</ul>`;
}
function fdEvidenceBrief(job){
    if(!job||!['completed','cancelled'].includes(job.status))return '';
    const rows=Array.isArray(job.devices)?job.devices:[];
    const reported=rows.filter(row=>row.summary);
    const flagged=reported.filter(row=>Number(row.summary.attention)>0).length;
    const unreportedPhones=rows.length-reported.length;
    const unknownChecks=reported.reduce((n,row)=>n+
        Number(row.summary.unknown||0)+Number(row.summary.setup_required||0),0);
    const next=flagged?`Замечания на ${flagged} ${flagged%10===1&&flagged%100!==11?'телефоне':'телефонах'} требуют разбора.`
        :reported.some(row=>row.summary.measured>0)?'В измеренных данных замечаний нет.':reported.length?esc(t('diagnostics.no_results')):'Отчётов по телефонам нет.';
    return `<section class="fd-evidence-brief" aria-label="Итог диагностики перед запуском"><strong>Перед массовым запуском</strong>
      <p>${next}${unknownChecks?` Проверок без измерений: ${unknownChecks}.`:''}${unreportedPhones?` Телефонов без отчёта: ${unreportedPhones}.`:''} При этом допуск вашим сервисом не проверен: выполните пробу на одном телефоне.</p></section>`;
}
function fdOverview(view){
    const scope=view.scope,job=view.job,active=fdActive(job),counts=job?.counts;
    const disabled=view.loading||view.busy||!scope||!scope.online||scope.total>scope.limit;
    const title=job?.status==='cancelled'?'Очередь остановлена':job?.status==='completed'?'Проверка завершена':job?.status==='cancelling'?'Завершаю текущее чтение':'Проверяем телефоны';
    const flagged=(job?.devices||[]).filter(row=>row.summary?.attention>0).length;
    const finished=job&&!active;
    if(view.loading)return `<p class="dd-progress" role="status">${esc(t('diagnostics.loading_saved'))}</p>`;
    if(!scope&&!job)return '';
    return `<header class="fd-top"><div><h3>${job?'Результаты проверки':'Проверка телефонов'}</h3><p>${scope?`${esc(scope.online)} в сети${scope.offline?' · '+esc(scope.offline)+' не в сети':''}`:'Загружаю устройства…'} · только чтение данных</p>
        ${scope?.online&&!job?'<p class="fd-what">Покажем замечания и незавершённые проверки по каждому телефону.</p>':''}</div>
      <div class="fd-actions" ${scope&&!scope.online&&!active?'hidden':''}>${active?`<button id="fdCancel" type="button" class="sm" onclick="fdCancel()" ${view.busy||job.status==='cancelling'?'disabled':''}>Остановить очередь</button>`:`<button id="fdStart" type="button" class="primary" onclick="fdStart()" ${disabled?'disabled':''}>${ddIcon('refresh')}${job?'Проверить заново':'Начать проверку'}${scope?.online?' · '+esc(scope.online):''}</button>`}</div></header>
      ${scope?.online&&!active?`<p class="fd-scope">${esc(t('diagnostics.scope_hint'))}</p>`:''}
      ${scope&&!scope.online&&!active?'<div class="fd-empty"><img class="dialog-art" src="assets/illustrations/farm-connect.png" alt="" width="120" height="120"><h4>Нет телефонов в сети</h4><p>Подключите телефон по USB или Wi‑Fi.</p><button id="fdRefresh" class="sm ghost" type="button" onclick="fdRefresh(FD_VIEW)">Обновить список</button></div>':''}

      ${scope&&scope.total>scope.limit?`<p class="dd-error">В списке больше ${esc(scope.limit)} телефонов. Пакет не запущен.</p>`:''}
      ${job?`<section class="fd-progress ${finished?'fd-finished':''}"><div class="fd-progress-title" role="status" aria-live="polite"><span class="fd-batch-state">${ddIcon(active?'refresh':'history')}${title}</span><span>${esc(job.finished)} из ${esc(job.total)}</span></div>${active?`<progress aria-label="Обработано телефонов" value="${esc(job.finished)}" max="${esc(job.total||1)}"></progress>`:''}
        <div class="fd-batch-facts"><span>Отчётов: ${esc(counts.completed)}</span>${flagged?`<span class="dd-warning">${flagged} с замечаниями</span>`:''}${counts.error?`<span class="dd-warning">Ошибок: ${esc(counts.error)}</span>`:''}${counts.skipped?`<span>Пропущено: ${esc(counts.skipped)}</span>`:''}${counts.cancelled?`<span>Отменено: ${esc(counts.cancelled)}</span>`:''}<time>${esc(devCapabilityTime(job.created_at))}</time></div>${active?'<p class="fd-running-note">Начатая проверка завершится; отмена остановит оставшуюся очередь.</p>':''}</section>${fdEvidenceBrief(job)}`:''}`;
}
function fdSet(node,html){
    if(node._fdHtml===html)return;
    node.innerHTML=html;
    node._fdHtml=html;
}
function fdRender(view){
    if(!fdCurrent(view))return;
    const root=view.root,focused=root.contains(document.activeElement)?document.activeElement?.id:null;
    const body=$('mBody'),top=body.scrollTop;
    const resilience=view.mode==='resilience';
    const kind=resilience?'tests':view.detail?'detail':view.job?'results':'start';
    const changed=view._kind!==kind;
    view._kind=kind;
    const help=root.querySelector('.fd-footer');
    if(help)view.helpOpen=help.open;
    if(view.detail&&root.querySelector('#fdDetail')){
        view.detail.expanded=new Set(Array.from(root.querySelectorAll?.('details[data-fd-group][open]')||[],el=>el.dataset.fdGroup));
    }
    const alert=`${view.error?`<div class="dd-error" role="alert"><p>${esc(view.error)}</p><p>Показанный прогресс может быть устаревшим.</p><button id="fdRetry" class="sm" type="button" onclick="fdRefresh(FD_VIEW)">Обновить состояние</button></div>`:''}`;
    if(resilience){
        fdSet(root,fdResilienceHtml(view));
        if(view.helpOpen&&root.querySelector('.fd-footer'))root.querySelector('.fd-footer').open=true;
    }else if(view.detail){
        fdSet(root,fdModeNav(view)+fdDetailHtml(view.detail)+alert);
        if(view.detail.expanded?.size)for(const row of root.querySelectorAll('details[data-fd-group]')){
            if(view.detail.expanded.has(row.dataset.fdGroup))row.open=true;
        }
    }else{
        const overview=fdOverview(view)+alert;
        const slice=view.job?fdSlice(view):null;
        const tools=slice?fdFilterHtml(view,slice):'';
        const page=slice?fdPageHtml(view,slice):'';
        if(slice)view.page=slice.page;
        const existing=root.querySelector('#fdOverview');
        if(!changed&&existing){
            // Polling must never detach a live query field or reset the cursor.
            fdSet(existing,overview);
            if(slice){
                const query=$('fdQuery'),select=$('fdFilter');
                if(query.value!==view.query)query.value=view.query;
                for(const option of select.options){
                    const label=slice.filters[option.value]+' · '+slice.counts[option.value];
                    if(option.textContent!==label)option.textContent=label;
                }
                if(select.value!==view.filter)select.value=view.filter;
                $('fdReset').disabled=!view.query&&view.filter==='all';
                fdSet($('fdResults'),page);
            }
        }else{
            root._fdHtml=null;
            root.innerHTML=`${fdModeNav(view)}<div id="fdOverview">${overview}</div>${tools}<div id="fdResults">${page}</div>`;
            const head=root.querySelector('#fdOverview'),results=root.querySelector('#fdResults');
            if(head)head._fdHtml=overview;
            if(results)results._fdHtml=page;
        }
    }
    if(!changed)body.scrollTop=top;
    if(focused&&document.activeElement?.id!==focused)$(focused)?.focus({preventScroll:true});
}
function fdJob(view,job){
    if(view.job?.id!==job?.id){
        view.detail=null;
        view.page=0;
        view.filter='all';
        view.query='';
    }
    view.job=job;
}
async function fdRefresh(view=FD_VIEW){
    if(!fdCurrent(view)||view.busy)return;
    clearTimeout(view.timer);view.timer=null;
    const sequence=++view.sequence;
    try{
        const data=await api('/api/diagnostics/fleet');
        if(!fdCurrent(view)||sequence!==view.sequence)return;
        view.scope=data.scope;fdJob(view,data.job);view.error='';
    }catch(error){if(fdCurrent(view)&&sequence===view.sequence)view.error=error.message||'Не удалось загрузить состояние.';}
    finally{if(fdCurrent(view)&&sequence===view.sequence){view.loading=false;fdRender(view);fdSchedule(view);}}
}
async function fdAction(kind){
    const view=FD_VIEW;
    if(!fdCurrent(view)||view.busy||view.loading)return;
    if(kind==='start'&&(fdActive(view.job)||!view.scope?.online||view.scope.total>view.scope.limit))return;
    if(kind==='cancel'&&!fdActive(view.job))return;
    clearTimeout(view.timer);view.timer=null;
    const sequence=++view.sequence;view.busy=true;view.error='';fdRender(view);
    const path='/api/diagnostics/fleet'+(kind==='cancel'?'/'+encodeURIComponent(view.job.id)+'/cancel':'');
    try{
        const job=await api(path,{method:'POST'});
        if(!fdCurrent(view)||sequence!==view.sequence)return;
        fdJob(view,job);
    }catch(error){if(fdCurrent(view)&&sequence===view.sequence)view.error=error.message||'Не удалось выполнить действие.';}
    finally{if(fdCurrent(view)&&sequence===view.sequence){view.busy=false;fdRender(view);fdSchedule(view);}}
}
function fdStart(){return fdAction('start');}
function fdCancel(){return fdAction('cancel');}
async function fdDetails(index){
    const view=FD_VIEW,row=view?.job?.devices?.[index];
    if(!fdCurrent(view)||!row?.report_id)return;
    view.resultsScroll=$('mBody').scrollTop;
    const detail=view.detail={serial:row.serial,name:row.name,report_id:row.report_id,loading:true,report:null,error:''};fdRender(view);$('mBody').scrollTop=0;$('fdDetail')?.focus({preventScroll:true});
    try{
        const data=await api('/api/devices/'+encodeURIComponent(row.serial)+'/diagnostics/history?limit=100');
        if(!fdCurrent(view)||view.detail!==detail)return;
        const item=(data.items||[]).find(x=>x.id===detail.report_id);
        if(!item?.report)throw new Error('Отчёт этого пакета не найден в истории. Возможно, он уже удалён по лимиту хранения.');
        detail.report=item.report;
    }catch(error){if(fdCurrent(view)&&view.detail===detail)detail.error=error.message||'Не удалось загрузить отчёт.';}
    finally{if(fdCurrent(view)&&view.detail===detail){detail.loading=false;if(view.mode==='devices')fdRender(view);}}
}
function fdCloseDetails(){if(fdCurrent(FD_VIEW)){const index=FD_VIEW.job.devices.findIndex(row=>row.serial===FD_VIEW.detail?.serial);FD_VIEW.detail=null;fdRender(FD_VIEW);
    $('mBody').scrollTop=FD_VIEW.resultsScroll||0;
    const report=$('fdReport-'+index);
    if(report){report.focus({preventScroll:true});report.scrollIntoView?.({block:'nearest'});}
    else $('fdQuery')?.focus({preventScroll:true});}}

function fdModeNav(view){
    return `<div class="fd-modes" role="group" aria-label="Режим диагностики"><button id="fdModeDevices" type="button" class="ghost" aria-pressed="${view.mode!=='resilience'}" onclick="fdMode('devices')">${ddIcon('phone')}${esc(t('diagnostics.devices_tab'))}</button><button id="fdModeResilience" type="button" class="ghost" aria-pressed="${view.mode==='resilience'}" onclick="fdMode('resilience')">${ddIcon('system')}${esc(t('diagnostics.resilience_tab'))}</button></div>`;
}
function fdMode(mode){
    const view=FD_VIEW;if(!fdCurrent(view)||!['devices','resilience'].includes(mode))return;
    if(mode===view.mode)return;
    view.scrollByMode ||= {};
    view.scrollByMode[view.mode]=$('mBody').scrollTop;
    view.mode=mode;clearTimeout(view.timer);view.timer=null;
    fdRender(view);
    $('mBody').scrollTop=view.scrollByMode[mode]||0;
    $(mode==='devices'?'fdModeDevices':'fdModeResilience')?.focus({preventScroll:true});
    if(mode==='resilience'&&!view.resilience?.loaded)return fdResilienceLoad();
    if(mode==='devices')return fdRefresh(view);
}
const FD_RESILIENCE_STATUS={detected:'Защита сработала',missed:'Подмена прошла',error:'Тест не выполнен',control_passed:'Данные приняты',control_failed:'Ложное срабатывание',not_tested:'Не проверено'};
const FD_RESILIENCE_GROUPS={mutations:'Комбинированные подмены',telemetry:'Касания и сенсоры',parser:'Формат отчёта',session:'Привязка и повтор сессии',network:'Сетевая квитанция'};
function fdResilienceReport(state){return (state.items||[]).find(r=>r.id===state.selected)||state.items?.[0];}
function fdResilienceStatus(row){return Object.hasOwn(FD_RESILIENCE_STATUS,row.status)?row.status:'error';}
function fdResilienceIcon(status){return status==='detected'||status==='control_passed'?'observed':status==='not_tested'?'unknown':'attention';}
function fdResilienceResults(state,report){
    const rows=report.cases||[],sum=report.summary||{};
    const filters={missed:['Подмена прошла',(sum.missed||0)],detected:['Защита сработала',sum.detected||0],control:['Контроль',(sum.control_passed||0)+(sum.control_failed||0)],history:['История',(state.items||[]).length]};
    if(sum.error)filters.error=['Тест не выполнен',sum.error];
    if(sum.not_tested)filters.not_tested=[FD_RESILIENCE_STATUS.not_tested,sum.not_tested];
    const filter=Object.hasOwn(filters,state.filter)?state.filter:
        sum.missed?'missed':sum.error?'error':sum.control_failed?'control':sum.detected?'detected':sum.not_tested?'not_tested':'control';
    const selected=rows.find(r=>r.id===state.caseId);
    if(selected){
        const status=fdResilienceStatus(selected);
        return `<section class="fr-inspect" id="frInspect" tabindex="-1"><button class="ghost sm fr-back" onclick="fdResilienceCaseClose()">${ddIcon('arrow')}К результатам</button>
          <p class="fr-meta">${esc(FD_RESILIENCE_GROUPS[selected.group]||'Контрольный пример')}</p><h4>${esc(selected.title)}</h4>
          <p class="fr-verdict fr-verdict-${status}">${ddIcon(fdResilienceIcon(status))}${FD_RESILIENCE_STATUS[status]}</p>
          <p class="fr-explanation">${esc(selected.actual)}</p>${selected.action?`<div class="fr-next"><h5>Что проверить дальше</h5><p>${esc(selected.action)}</p></div>`:''}
          ${selected.scope==='telemetry_only'?'<p class="fr-meta">Только анализ телеметрии. Подпись и аттестация не проверялись.</p>':''}</section>`;
    }
    const history=filter==='history';
    const matching=history?(state.items||[]):rows.filter(r=>filter==='control'?['control_passed','control_failed'].includes(r.status):r.status===filter);
    const categories=[...new Set(matching.map(r=>r.group))];
    const group=categories.includes(state.group)?state.group:'';
    const filtered=history?matching:matching.filter(r=>!group||r.group===group);
    const page=Math.min(state.page||0,Math.max(0,Math.ceil(filtered.length/6)-1)),offset=page*6;
    return `<nav class="fr-filters" aria-label="Результаты прогона">${Object.entries(filters).map(([id,[label,count]])=>`<button id="frFilter-${id}" class="ghost" type="button" aria-pressed="${filter===id}" onclick="fdResilienceFilter('${id}')">${ddIcon(id==='missed'||id==='error'?'attention':id==='history'?'history':id==='not_tested'?'unknown':'observed')}<span>${label}: ${esc(count)}</span></button>`).join('')}</nav>
      ${!history?`<div class="fr-list-tools">${categories.length>1?`<label>Категория <select id="frCategory" aria-label="Категория" onchange="fdResilienceGroup(this.value)"><option value="">Все</option>${categories.map(id=>`<option value="${esc(id)}" ${group===id?'selected':''}>${esc(FD_RESILIENCE_GROUPS[id]||'Контроль')}</option>`).join('')}</select></label>`:`<span>${esc(FD_RESILIENCE_GROUPS[categories[0]]||'Контрольные примеры')}</span>`}${filter==='missed'?'<span>Прошли локальный анализ</span>':''}</div>`:''}
      <ul class="fr-result-list">${filtered.slice(offset,offset+6).map(row=>{
        if(history){const index=state.items.indexOf(row);return `<li><button type="button" class="ghost" onclick="fdResilienceSelect(${index})"><span class="fr-list-icon">${ddIcon('history')}</span><span class="fr-list-copy"><strong>${esc(devCapabilityTime(row.checked_at))}</strong><small>${row.requires_recheck?'Архив':row.summary?.missed?'Подмена прошла: '+esc(row.summary.missed):row.summary?.error?'Есть ошибки тестов':row.summary?.control_failed?'Ложное срабатывание':row.summary?.not_tested?'Есть непроверенные примеры':row.summary?.detected?'Защита сработала':'Контрольные примеры'}</small></span>${ddIcon('arrow')}</button></li>`;}
        const status=fdResilienceStatus(row),index=rows.indexOf(row);
        return `<li><button type="button" class="ghost" onclick="fdResilienceCaseOpen(${index})"><span class="fr-list-icon fr-verdict-${status}">${ddIcon(fdResilienceIcon(status))}</span><span class="fr-list-copy"><strong>${esc(row.title)}</strong>${categories.length>1?`<small>${esc(FD_RESILIENCE_GROUPS[row.group]||'Контроль')}</small>`:''}</span>${ddIcon('arrow')}</button></li>`;
      }).join('')||'<li class="fr-no-results">Сценариев с таким результатом нет.</li>'}</ul>
      ${filtered.length>6?`<div class="fr-pagination"><span>${offset+1}–${Math.min(offset+6,filtered.length)} из ${filtered.length}</span><button class="sm ghost" onclick="fdResiliencePage(-1)" ${page===0?'disabled':''}>Назад</button><button class="sm ghost" onclick="fdResiliencePage(1)" ${offset+6>=filtered.length?'disabled':''}>Далее</button></div>`:''}`;
}
function fdResilienceHtml(view){
    const state=view.resilience||{loading:true},report=fdResilienceReport(state),sum=report?.summary||{};
    return `${fdModeNav(view)}<section class="fr-panel" aria-label="Проверка устойчивости"><header class="fd-top"><div><h3>${esc(t('diagnostics.resilience_tab'))}</h3><p>${esc(t('diagnostics.resilience_intro'))}</p><p class="fd-what">На учебных данных, без подключения к телефонам.</p></div><div class="fd-actions"><button id="frRun" class="primary" ${report?'':'title="Запустить подмены"'} type="button" onclick="fdResilienceRun()" ${state.busy||state.loading?'disabled':''}>${ddIcon('lab')}${state.busy?'Проверяем…':report?'Повторить прогон':esc(t('diagnostics.start_test'))}</button></div></header>
      <details class="fd-footer"><summary>${esc(t('diagnostics.resilience_details'))}</summary><p>Сверяем ответы системы с ожидаемыми на исправных и изменённых отчётах. Отдельно покажем пропущенные ошибки и ложные срабатывания. Тесты выполняются локально, без Google и аппаратной аттестации.</p></details>
      ${state.loading?'<p role="status" class="dd-progress">Загружаю результаты…</p>':''}${state.busy?'<p role="status" class="dd-progress">Проверяем сценарии…</p>':''}
      ${state.error?`<div class="dd-error" role="alert"><p>${esc(state.error)}</p><button class="sm ghost" onclick="fdResilienceLoad()" ${state.busy||state.loading?'disabled':''}>Обновить</button></div>`:''}
      ${report?`<section class="fr-workspace" id="frResult" tabindex="-1">${report.requires_recheck?'<p class="fr-archive">Архив. Повторите прогон по текущим правилам.</p>':`<p class="fr-run-stamp">${esc(devCapabilityTime(report.checked_at))}${sum.error?' · Есть ошибки тестов':''}</p>`}${fdResilienceResults(state,report)}</section>`:''}</section>`;
}
function fdResilienceFilter(filter){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.filter=filter;state.caseId=null;state.group='';state.page=0;fdRender(FD_VIEW);$('frFilter-'+filter)?.focus();}}
function fdResilienceGroup(group){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.group=group;state.page=0;fdRender(FD_VIEW);$('frCategory')?.focus({preventScroll:true});}}
function fdResiliencePage(delta){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.page=Math.max(0,(state.page||0)+delta);fdRender(FD_VIEW);$('frResult')?.focus();}}
function fdResilienceCaseOpen(index){const state=FD_VIEW?.resilience,row=state&&fdResilienceReport(state)?.cases?.[index];if(fdCurrent(FD_VIEW)&&row){state.caseId=row.id;fdRender(FD_VIEW);$('frInspect')?.focus();}}
function fdResilienceCaseClose(){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.caseId=null;fdRender(FD_VIEW);$('frResult')?.focus();}}
function fdResilienceSelect(index){const view=FD_VIEW,state=view?.resilience;if(fdCurrent(view)&&state?.items?.[index]){state.selected=state.items[index].id;state.filter=null;state.caseId=null;state.group='';state.page=0;fdRender(view);$('frResult')?.focus();}}
async function fdResilienceRequest(run){
    const view=FD_VIEW;if(!fdCurrent(view))return;
    const state=view.resilience||(view.resilience={items:[],loaded:false,loading:false,busy:false,error:'',sequence:0});
    if(state.busy||state.loading)return;
    const seq=++state.sequence;state.error='';state[run?'busy':'loading']=true;fdRender(view);
    try{
        const data=await api('/api/diagnostics/fleet/resilience',run?{method:'POST'}:undefined);
        if(!fdCurrent(view)||seq!==state.sequence)return;
        if(run){state.items=[data,...state.items.filter(r=>r.id!==data.id)].slice(0,20);state.selected=data.id;state.filter=null;state.caseId=null;state.group='';state.page=0;}
        else{state.items=data.items||[];if(!state.items.some(r=>r.id===state.selected))state.selected=state.items[0]?.id;}
        state.loaded=true;
    }catch(error){if(fdCurrent(view)&&seq===state.sequence)state.error=error.message||'Не удалось выполнить проверку. Повторите запуск.';}
    finally{if(fdCurrent(view)&&seq===state.sequence){state.busy=false;state.loading=false;if(view.mode==='resilience'){fdRender(view);if(run)$('frRun')?.focus({preventScroll:true});}}}
}
function fdResilienceLoad(){return fdResilienceRequest(false);}
function fdResilienceRun(){return fdResilienceRequest(true);}
