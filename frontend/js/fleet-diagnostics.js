'use strict';
/* Fleet ownership is independent of the selected phone and single-device reports. */
let FD_VIEW=null;
const FD_STATES={queued:'В очереди',running:'Читаю данные',completed:'Отчёт получен',error:'Ошибка чтения',skipped:'Пропущен · не в сети',cancelled:'Отменён'};
function fdActive(job){return job&&['running','cancelling'].includes(job.status);}
function fdCurrent(view){return !!view&&FD_VIEW===view&&view.root===$('fdRoot')&&$('modal').classList.contains('on');}
function fleetDiagnosticsOpen(){
    if(FD_VIEW)clearTimeout(FD_VIEW.timer);
    const view=FD_VIEW={root:null,scope:null,job:null,loading:true,busy:false,error:'',sequence:0,timer:null,detail:null,mode:'devices',resilience:null};
    $('mTitle').textContent='Диагностика фермы';$('mBody').innerHTML='<div id="fdRoot"></div>';$('mActs').innerHTML='';
    view.root=$('fdRoot');modalSheet('wide','fleet-diagnostics-sheet');openModal();fdRender(view);return fdRefresh(view);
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
      ${detail.report?`<div class="fd-detail-facts"><span><b>${count('observed')+count('attention')} / ${checks.length}</b> измерено</span><span class="${count('attention')?'dd-warning':''}"><b>${count('attention')}</b> требуют внимания</span><span><b>${count('unknown')+count('setup_required')}</b> без измерений</span></div><p class="dd-timestamp">${esc(devCapabilityTime(detail.report.checked_at))} · сохранённый отчёт</p><div class="fd-checks dd-groups">${fdCheckGroups(checks)}</div><p class="dd-footnote">Наблюдения описывают окружение. Они не подтверждают участие человека.</p>`:''}</section>`;
}
function fdRowsHtml(job){
    return `<ul class="fd-rows" aria-label="Результаты по телефонам">${job.devices.map((row,index)=>{
        const state=Object.hasOwn(FD_STATES,row.status)?row.status:'error',summary=row.summary;
        const warning=summary?.attention>0;
        return `<li class="fd-row fd-${state}"><span class="fd-phone">${ddIcon('phone')}</span><div class="fd-device"><strong>${esc(row.name)}</strong><small>${esc(row.serial)}</small>
          ${summary?`<div class="fd-signals"><span class="${warning?'fd-attention':''}">${ddIcon(warning?'attention':'system')}${warning?'Требуют внимания: '+esc(summary.attention):'Замечаний в измеренных данных нет'}</span><span>${esc((summary.unknown||0)+(summary.setup_required||0))} без измерений</span></div>`:''}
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
    const next=flagged?`Замечания на ${flagged} ${flagged===1?'телефоне':'телефонах'} требуют разбора.`
        :reported.length?'В измеренных данных замечаний нет.':'Отчётов по телефонам нет.';
    return `<section class="fd-evidence-brief" aria-label="Итог диагностики перед запуском"><strong>Перед массовым запуском</strong>
      <p>${next}${unknownChecks?` Проверок без измерений: ${unknownChecks}.`:''}${unreportedPhones?` Телефонов без отчёта: ${unreportedPhones}.`:''} При этом допуск вашим сервисом не проверен: выполните пробу на одном телефоне.</p></section>`;
}
function fdRender(view){
    if(!fdCurrent(view))return;
    if(view.mode==='resilience'){view.root.innerHTML=fdResilienceHtml(view);return;}
    const focused=view.root.contains(document.activeElement)?document.activeElement?.id:null;
    const previousDetail=view.root.querySelector('#fdDetail');
    const keepDetail=previousDetail&&view._renderedDetail===view.detail&&view._renderedReport===view.detail?.report&&view._renderedError===view.detail?.error;
    const scope=view.scope,job=view.job,active=fdActive(job),counts=job?.counts;
    const disabled=view.loading||view.busy||!scope||!scope.online||scope.total>scope.limit;
    const title=job?.status==='cancelled'?'Очередь остановлена':job?.status==='completed'?'Проверка завершена':job?.status==='cancelling'?'Завершаю текущее чтение':'Проверяем телефоны';
    const flagged=(job?.devices||[]).filter(row=>row.summary?.attention>0).length;
    const finished=job&&!active;
    view.root.innerHTML=`${fdModeNav(view)}${view.detail?fdDetailHtml(view.detail):`
      <header class="fd-top"><div><h3>${job?'Результаты устройств':'Проверка телефонов'}</h3><p>${scope?`${esc(scope.online)} в сети${scope.offline?' · '+esc(scope.offline)+' не в сети':''}`:'Загружаю устройства…'} · только чтение данных</p></div>
      <div class="fd-actions">${active?`<button id="fdCancel" type="button" class="sm" onclick="fdCancel()" ${view.busy||job.status==='cancelling'?'disabled':''}>Остановить очередь</button>`:`<button id="fdStart" type="button" class="primary" onclick="fdStart()" ${disabled?'disabled':''}>${ddIcon('refresh')}${job?'Проверить заново':'Начать проверку'}</button>`}</div></header>
      ${scope&&!scope.online&&!active?'<div class="fd-empty">'+ddIcon('phone')+'<h4>Нет телефонов в сети</h4><p>Подключите телефон по USB или Wi-Fi.</p><button id="fdRefresh" class="sm ghost" type="button" onclick="fdRefresh(FD_VIEW)">Обновить список</button></div>':''}

      ${scope&&scope.total>scope.limit?`<p class="dd-error">В списке больше ${esc(scope.limit)} телефонов. Пакет не запущен.</p>`:''}
      ${job?`<section class="fd-progress ${finished?'fd-finished':''}"><div class="fd-progress-title" role="status" aria-live="polite"><span class="fd-batch-state">${ddIcon(active?'refresh':'history')}${title}</span><span>${esc(job.finished)} из ${esc(job.total)}</span></div>${active?`<progress aria-label="Обработано телефонов" value="${esc(job.finished)}" max="${esc(job.total||1)}"></progress>`:''}
        <div class="fd-batch-facts"><span>Отчётов: ${esc(counts.completed)}</span>${flagged?`<span class="dd-warning">${flagged} с замечаниями</span>`:''}${counts.error?`<span class="dd-warning">Ошибок: ${esc(counts.error)}</span>`:''}${counts.skipped?`<span>Пропущено: ${esc(counts.skipped)}</span>`:''}${counts.cancelled?`<span>Отменено: ${esc(counts.cancelled)}</span>`:''}<time>${esc(devCapabilityTime(job.created_at))}</time></div>${active?'<p class="fd-running-note">Начатая проверка завершится; отмена остановит оставшуюся очередь.</p>':''}</section>${fdEvidenceBrief(job)}${fdRowsHtml(job)}`:''}`}
      ${view.loading?'<p class="dd-progress" role="status">Загружаю состояние проверок…</p>':''}
      ${view.error?`<div class="dd-error" role="alert"><p>${esc(view.error)}</p><p>Показанный прогресс может быть устаревшим.</p><button id="fdRetry" class="sm" type="button" onclick="fdRefresh(FD_VIEW)">Обновить состояние</button></div>`:''}
`;
    if(keepDetail)view.root.querySelector('#fdDetail')?.replaceWith(previousDetail);
    view._renderedDetail=view.detail;view._renderedReport=view.detail?.report;view._renderedError=view.detail?.error;
    if(focused)$(focused)?.focus({preventScroll:true});
}
async function fdRefresh(view=FD_VIEW){
    if(!fdCurrent(view)||view.busy)return;
    clearTimeout(view.timer);view.timer=null;
    const sequence=++view.sequence;
    try{
        const data=await api('/api/diagnostics/fleet');
        if(!fdCurrent(view)||sequence!==view.sequence)return;
        if(view.job?.id!==data.job?.id)view.detail=null;
        view.scope=data.scope;view.job=data.job;view.error='';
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
        if(view.job?.id!==job.id)view.detail=null;
        view.job=job;
    }catch(error){if(fdCurrent(view)&&sequence===view.sequence)view.error=error.message||'Не удалось выполнить действие.';}
    finally{if(fdCurrent(view)&&sequence===view.sequence){view.busy=false;fdRender(view);fdSchedule(view);}}
}
function fdStart(){return fdAction('start');}
function fdCancel(){return fdAction('cancel');}
async function fdDetails(index){
    const view=FD_VIEW,row=view?.job?.devices?.[index];
    if(!fdCurrent(view)||!row?.report_id)return;
    const detail=view.detail={serial:row.serial,name:row.name,report_id:row.report_id,loading:true,report:null,error:''};fdRender(view);$('fdDetail')?.focus();
    try{
        const data=await api('/api/devices/'+encodeURIComponent(row.serial)+'/diagnostics/history?limit=100');
        if(!fdCurrent(view)||view.detail!==detail)return;
        const item=(data.items||[]).find(x=>x.id===detail.report_id);
        if(!item?.report)throw new Error('Отчёт этого пакета не найден в истории. Возможно, он уже удалён по лимиту хранения.');
        detail.report=item.report;
    }catch(error){if(fdCurrent(view)&&view.detail===detail)detail.error=error.message||'Не удалось загрузить отчёт.';}
    finally{if(fdCurrent(view)&&view.detail===detail){detail.loading=false;fdRender(view);$('fdDetail')?.focus();}}
}
function fdCloseDetails(){if(fdCurrent(FD_VIEW)){const index=FD_VIEW.job.devices.findIndex(row=>row.serial===FD_VIEW.detail?.serial);FD_VIEW.detail=null;fdRender(FD_VIEW);$('fdReport-'+index)?.focus();}}

function fdModeNav(view){
    return `<div class="fd-modes" role="group" aria-label="Режим диагностики"><button id="fdModeDevices" type="button" class="ghost" aria-pressed="${view.mode!=='resilience'}" onclick="fdMode('devices')">${ddIcon('phone')}Телефоны</button><button id="fdModeResilience" type="button" class="ghost" aria-pressed="${view.mode==='resilience'}" onclick="fdMode('resilience')">${ddIcon('system')}Устойчивость проверок</button></div>`;
}
function fdMode(mode){
    const view=FD_VIEW;if(!fdCurrent(view)||!['devices','resilience'].includes(mode))return;
    view.mode=mode;clearTimeout(view.timer);view.timer=null;fdRender(view);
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
    const filter=Object.hasOwn(filters,state.filter)?state.filter:sum.missed?'missed':'detected';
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
    const group=state.group||'';
    const filtered=history?matching:matching.filter(r=>!group||r.group===group);
    const page=Math.min(state.page||0,Math.max(0,Math.ceil(filtered.length/6)-1)),offset=page*6;
    return `<nav class="fr-filters" aria-label="Результаты прогона">${Object.entries(filters).map(([id,[label,count]])=>`<button id="frFilter-${id}" class="ghost" type="button" aria-pressed="${filter===id}" onclick="fdResilienceFilter('${id}')">${ddIcon(id==='missed'||id==='error'?'attention':id==='history'?'history':'observed')}<span>${label}: ${esc(count)}</span></button>`).join('')}</nav>
      ${!history?`<div class="fr-list-tools">${categories.length>1?`<label>Категория <select aria-label="Категория" onchange="fdResilienceGroup(this.value)"><option value="">Все</option>${categories.map(id=>`<option value="${esc(id)}" ${group===id?'selected':''}>${esc(FD_RESILIENCE_GROUPS[id]||'Контроль')}</option>`).join('')}</select></label>`:`<span>${esc(FD_RESILIENCE_GROUPS[categories[0]]||'Контрольные примеры')}</span>`}${filter==='missed'?'<span>Прошли локальный анализ</span>':''}</div>`:''}
      <ul class="fr-result-list">${filtered.slice(offset,offset+6).map(row=>{
        if(history){const index=state.items.indexOf(row);return `<li><button type="button" class="ghost" onclick="fdResilienceSelect(${index})"><span class="fr-list-icon">${ddIcon('history')}</span><span class="fr-list-copy"><strong>${esc(devCapabilityTime(row.checked_at))}</strong><small>${row.requires_recheck?'Архив':row.summary?.missed?'Подмена прошла: '+esc(row.summary.missed):'Защита сработала'}</small></span>${ddIcon('arrow')}</button></li>`;}
        const status=fdResilienceStatus(row),index=rows.indexOf(row);
        return `<li><button type="button" class="ghost" onclick="fdResilienceCaseOpen(${index})"><span class="fr-list-icon fr-verdict-${status}">${ddIcon(fdResilienceIcon(status))}</span><span class="fr-list-copy"><strong>${esc(row.title)}</strong>${categories.length>1?`<small>${esc(FD_RESILIENCE_GROUPS[row.group]||'Контроль')}</small>`:''}</span>${ddIcon('arrow')}</button></li>`;
      }).join('')||'<li class="fr-no-results">Сценариев с таким результатом нет.</li>'}</ul>
      ${filtered.length>6?`<div class="fr-pagination"><span>${offset+1}–${Math.min(offset+6,filtered.length)} из ${filtered.length}</span><button class="sm ghost" onclick="fdResiliencePage(-1)" ${page===0?'disabled':''}>Назад</button><button class="sm ghost" onclick="fdResiliencePage(1)" ${offset+6>=filtered.length?'disabled':''}>Далее</button></div>`:''}`;
}
function fdResilienceHtml(view){
    const state=view.resilience||{},report=fdResilienceReport(state),sum=report?.summary||{};
    return `${fdModeNav(view)}<section class="fr-panel" aria-label="Проверка устойчивости"><header class="fd-top"><div><h3>Устойчивость проверок</h3><p>Локальные тесты отчётов · без Google и аппаратной аттестации</p></div><div class="fd-actions"><button id="frRun" class="primary" type="button" onclick="fdResilienceRun()" ${state.busy||state.loading?'disabled':''}>${ddIcon('lab')}${state.busy?'Проверяем…':report?'Повторить прогон':'Запустить подмены'}</button></div></header>
      ${state.loading?'<p role="status" class="dd-progress">Загружаю результаты…</p>':''}${state.busy?'<p role="status" class="dd-progress">Проверяем сценарии…</p>':''}
      ${state.error?`<div class="dd-error" role="alert"><p>${esc(state.error)}</p><button class="sm ghost" onclick="fdResilienceLoad()" ${state.busy||state.loading?'disabled':''}>Обновить</button></div>`:''}
      ${report?`<section class="fr-workspace" id="frResult" tabindex="-1">${report.requires_recheck?'<p class="fr-archive">Архив. Повторите прогон по текущим правилам.</p>':`<p class="fr-run-stamp">${esc(devCapabilityTime(report.checked_at))}${sum.error?' · Есть ошибки тестов':''}</p>`}${fdResilienceResults(state,report)}</section>`:!state.loading?'<p class="fr-empty">Запустите тесты — покажем, какие подмены распознаёт обработчик.</p>':''}</section>`;
}
function fdResilienceFilter(filter){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.filter=filter;state.caseId=null;state.group='';state.page=0;fdRender(FD_VIEW);$('frFilter-'+filter)?.focus();}}
function fdResilienceGroup(group){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.group=group;state.page=0;fdRender(FD_VIEW);}}
function fdResiliencePage(delta){const state=FD_VIEW?.resilience;if(fdCurrent(FD_VIEW)&&state){state.page=Math.max(0,(state.page||0)+delta);fdRender(FD_VIEW);}}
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
    finally{if(fdCurrent(view)&&seq===state.sequence){state.busy=false;state.loading=false;if(view.mode==='resilience'){fdRender(view);$('frRun')?.focus();}}}
}
function fdResilienceLoad(){return fdResilienceRequest(false);}
function fdResilienceRun(){return fdResilienceRequest(true);}
