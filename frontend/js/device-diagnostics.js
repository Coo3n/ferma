'use strict';
/* Each result belongs to one device, dialog and request. Unknown is never a pass. */
const DD_GROUPS = {system:'Система и безопасность',instrumentation:'Признаки вмешательства',input:'Касания и датчики',network:'Сеть и геолокация',google:'Google и аттестация',health:'Состояние телефона',lab:'Тестовое приложение'};
const DD_STATUS = {observed:'Измерено',attention:'Обратите внимание',unknown:'Нет данных',setup_required:'Нужна настройка'};

const DD_PATHS={
 system:'M12 3 4 6v6c0 5 8 9 8 9s8-4 8-9V6l-8-3Z M9 12l2 2 4-4',
 instrumentation:'M8 3v3m8-3v3M5 10H2m3 5H2m20-5h-3m3 5h-3M8 21v-3m8 3v-3 M5 6h14v12H5z M9 10h6v4H9z',
 input:'M3 12h4l3-7 4 14 3-7h4',network:'M3 8a15 15 0 0 1 18 0 M6 12a10 10 0 0 1 12 0 M9 16a5 5 0 0 1 6 0 M12 20h.01',
 google:'M4 5h16v14H4z M8 10l3 3 5-5',health:'M8 4h8v3h3v14H5V7h3V4Z M9 13h6m-3-3v6',
 lab:'M9 3h6 M10 3v7L4 20h16l-6-10V3 M8 15h8',
 phone:'M7 2h10a1 1 0 0 1 1 1v18a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V3a1 1 0 0 1 1-1Z M11 18h2',
 search:'M16 16l5 5 M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0',
 arrow:'m9 5 7 7-7 7',download:'M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5',
 refresh:'M20 7v5h-5 M4 17v-5h5 M6 6a8 8 0 0 1 14 6M4 12a8 8 0 0 0 14 6',
 attention:'M12 3 2 21h20L12 3Z M12 9v5m0 3h.01',observed:'M4 12l5 5L20 6',
 unknown:'M9 8a3 3 0 1 1 5 2c-2 1-2 2-2 3m0 4h.01',setup_required:'M4 7h16M4 17h16 M8 4v6m8 4v6',
 history:'M3 5v5h5 M3 10a9 9 0 1 1 1 7 M12 7v5l3 2'};
function ddIcon(name){return `<svg class="dd-icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${DD_PATHS[name]||DD_PATHS.system}"/></svg>`;}

function ddErrorHtml(message, retry, disabled=false, previous=false){
    return `<div class="dd-error" role="alert"><div class="dd-error-line">${ddIcon('attention')}<b>${esc(t('diagnostics.error_title'))}</b><button type="button" class="sm" onclick="${retry}" ${disabled?'disabled':''}>${esc(t('common.retry'))}</button></div><details class="dd-error-details"><summary>${esc(t('diagnostics.error_details'))}</summary><p>${esc(message)}</p>${previous?`<p>${esc(t('diagnostics.error_previous'))}</p>`:''}</details></div>`;
}

function ddCheckCount(n){const k=n%100;return `${n} ${k>=11&&k<=14?'проверок':n%10===1?'проверка':n%10>=2&&n%10<=4?'проверки':'проверок'}`;}
function ddValue(value) {
    if (value === true) return 'Да';
    if (value === false) return 'Нет';
    if (value == null) return 'Не измерено';
    if (typeof value === 'object') return 'Неизвестный формат';
    return ({encrypted:'Включено',unencrypted:'Выключено',enforcing:'Enforcing',permissive:'Permissive',green:'Green',orange:'Orange',yellow:'Yellow'})[value] || String(value);
}
function ddCheckHtml(check) {
    const state=Object.hasOwn(DD_STATUS,check.status)?check.status:'unknown';
    return `<details class="dd-check dd-${state}" data-dd-state="${state}" data-dd-search="${esc([check.title,check.id,check.method].join(' ').toLocaleLowerCase())}"><summary>${ddIcon(state)}<span class="dd-check-name">${esc(check.title)}</span><span class="dd-check-result">${esc(state==='observed'||state==='attention'?ddValue(check.value):DD_STATUS[state])}</span></summary>
      <div class="dd-check-detail"><span class="dd-status">${DD_STATUS[state]}</span><p>${esc(check.detail || 'Наблюдение текущего состояния устройства.')}</p>
      <p class="dd-method">Способ: ${esc(check.method || 'Не указан')}</p>${check.action?`<p>${esc(check.action)}</p>`:''}</div></details>`;
}
function ddReportHtml(report, index=0, historical=false) {
    const checks=Array.isArray(report.checks)?report.checks:[], count=state=>checks.filter(c=>c.status===state).length;
    const measured=count('observed')+count('attention'),saved=report.history?.saved;
    const attention=checks.filter(c=>c.status==='attention'),changes=report.history?.changes || [];
    const labels=Object.fromEntries(checks.map(c=>[c.id,c.title]));
    const headline=attention.length?`Требуют внимания: ${attention.length}`:measured?'Измерения получены':'Измерения пока недоступны';
    return `<div class="device-diagnostics"><header class="dd-overview"><h3>${headline}</h3><p class="dd-timestamp">${historical?'Сохранённый результат':'Результат проверки'} · ${esc(devCapabilityTime(report.checked_at))}</p>
      <p class="dd-context">${attention.length?'Сверьте эти признаки с требованиями вашего приложения.':'Результат описывает окружение телефона, а не допуск вашим сервисом.'}</p>
      <div class="dd-counts"><span><b>${measured}</b> измерено из ${checks.length}</span><span><b>${count('unknown')}</b> нет данных</span><span><b>${count('setup_required')}</b> нужна настройка</span></div>
      <span class="dd-a11y-count">Измерено ${measured} из ${checks.length}</span></header>
      ${attention.length?`<section class="dd-attention-list" aria-label="Сигналы, требующие внимания">${attention.map(c=>`<div><span class="dd-attention-mark">${ddIcon('attention')}</span><span>${esc(c.title)}</span><b>${esc(ddValue(c.value))}</b></div>`).join('')}</section>`:''}
      ${!historical&&!saved?'<p class="dd-storage-error" role="status">История не сохранена. Скачайте JSON, чтобы не потерять измерения.</p>':''}
      <div class="dd-section-heading"><h4>Каталог проверок <span class="dd-total">${checks.length}</span></h4><span>Наблюдения и доступность интеграций</span></div>
      ${ddFiltersHtml(count)}
      <div class="dd-groups">${Object.entries(DD_GROUPS).map(([id,title])=>{
        const rows=checks.filter(c=>c.group===id);if(!rows.length)return '';
        const warnings=rows.filter(c=>c.status==='attention').length,observed=rows.filter(c=>['observed','attention'].includes(c.status)).length;
        const caption=warnings?`${warnings} · внимание`:observed===rows.length?'Данные получены':`${observed} из ${rows.length} измерено`;
        return `<details class="dd-group"><summary><span class="dd-group-icon">${ddIcon(id)}</span><span class="dd-group-title">${title}<small>${ddCheckCount(rows.length)}</small></span><span class="dd-group-count ${warnings?'dd-warning':''}">${caption}</span><span class="dd-chevron chev">${ddIcon('arrow')}</span></summary><div class="dd-group-content">${rows.map(ddCheckHtml).join('')}</div></details>`;
      }).join('')}</div>
      <details class="dd-setup"><summary><span class="dd-setup-icon">${ddIcon('google')}</span><span class="dd-setup-copy"><b>Google Play Integrity</b><small>Подключите приложение, чтобы получать вердикт Google</small></span><span class="dd-setup-label">Настроить</span></summary>
      <p>Пока не настроено. Наличие Google Play и заблокированного загрузчика не заменяет вердикт.</p><ol>${(report.integrity_setup?.steps||[]).map(step=>`<li>${esc(step)}</li>`).join('')}</ol>
      <p>Потребуются ваше Android-приложение, Google Cloud проект и серверная проверка. Секреты и ключи в браузер не вводятся.</p>
      <a href="https://developer.android.com/google/play/integrity/setup" target="_blank" rel="noopener noreferrer">Инструкция Google по подключению ↗</a>
      <a href="https://developer.android.com/google/play/integrity/verdicts" target="_blank" rel="noopener noreferrer">Проверка подлинности вердикта ↗</a></details>
      ${changes.length?`<details class="dd-changes"><summary>Что изменилось · ${changes.length}</summary>${changes.map(c=>`<p><b>${esc(labels[c.signal_id]||c.signal_id)}</b>: ${esc(c.before_status==='unknown'?'Не измерено':ddValue(c.before))} → ${esc(c.after_status==='unknown'?'Не измерено':ddValue(c.after))}</p>`).join('')}<p class="dd-context">Потеря наблюдения не означает исчезновение признака.</p></details>`:''}
      <footer class="dd-report-footer"><span>${historical?'Исторический снимок':saved?'Сохранено в истории телефона':'Снимок текущей проверки'}</span><button type="button" class="sm ghost" data-dd-index="${index}" onclick="ddDownload(Number(this.dataset.ddIndex))">${ddIcon('download')} Скачать JSON</button></footer>
      <p class="dd-footnote">Отсутствие признаков вмешательства не доказывает участие человека или допуск сервисом.</p></div>`;
}
function ddFiltersHtml(count){
    return `<div class="dd-filter-bar"><label class="dd-search">${ddIcon('search')}<input type="search" placeholder="Найти проверку" aria-label="Найти проверку" oninput="ddFilter(this)"></label><select aria-label="Статус проверки" onchange="ddFilter(this)"><option value="all">Все статусы</option>${Object.entries(DD_STATUS).map(([k,v])=>`<option value="${k}">${v} · ${count(k)}</option>`).join('')}</select></div><p class="dd-filter-result" role="status" hidden></p>`;
}
function ddFilter(control){
    const root=control.closest('.device-diagnostics'),query=root.querySelector('input[type="search"]').value.trim().toLocaleLowerCase(),state=root.querySelector('select').value;
    let visible=0;const active=!!query||state!=='all';
    root.querySelectorAll('.dd-group').forEach(group=>{
        let count=0;if(active&&group.dataset.ddWasOpen===undefined)group.dataset.ddWasOpen=String(group.open);
        group.querySelectorAll('.dd-check').forEach(row=>{row.hidden=!(row.dataset.ddSearch.includes(query)&&(state==='all'||row.dataset.ddState===state));if(!row.hidden)count++;});
        group.hidden=!count;if(active&&count)group.open=true;else if(!active&&group.dataset.ddWasOpen!==undefined){group.open=group.dataset.ddWasOpen==='true';delete group.dataset.ddWasOpen;}visible+=count;
    });
    const message=root.querySelector('.dd-filter-result');message.hidden=!active;message.textContent=visible?`Найдено проверок: ${visible}`:'Нет совпадений. Измените запрос или статус.';
}
function ddDownload(index) {
    const box=$('devCapabilityReport');
    if(!box||box.hidden||(box._serial!==S.active && !(DD_VIEW?.scoped && ddViewCurrent(DD_VIEW) && box._serial===DD_VIEW.serial))||!$('modal').classList.contains('on'))return;
    const report=box._diagnosticReports?.[index];if(!report)return;
    const exported={checked_at:report.checked_at,status:report.status,checks:report.checks,summary:report.summary};
    const url=URL.createObjectURL(new Blob([JSON.stringify(exported,null,2)],{type:'application/json'}));
    const link=document.createElement('a');link.href=url;link.download='device-diagnostics.json';document.body.appendChild(link);link.click();link.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
function ddOpenHistory() {
    if($('devTools')?._actionPending)return;
    $('devDiagnosticKind').value='diagnostic_history';devToolsDiagnosticChanged();return devToolsDiagnostic();
}
async function ddRequest(history) {
    const box=$('devCapabilityReport'),serial=S.active;if(!box||!serial)return;
    const current=devOutOwner();
    box.innerHTML='<p role="status">'+(history?'Загружаю историю…':'Проверяю устройство. Настройки телефона не меняются…')+'</p>';
    box.hidden=false;box._diagnosticReports=[];box._serial=serial;
    $('devOut').hidden=true;$('devOutput').hidden=false;
    try {
        const result=await api('/api/devices/'+encodeURIComponent(serial)+'/diagnostics'+(history?'/history?limit=20':''));
        if(!current()||box!==$('devCapabilityReport'))return;
        if(!history){box._diagnosticReports=[result];box.innerHTML=ddReportHtml(result);return;}
        const items=result.items||[];box._diagnosticReports=items.map(x=>x.report);
        box.innerHTML=items.length?`<div class="dd-history"><p class="dd-context">Последние ${items.length} событий. Старые измерения не подтверждают текущее состояние телефона.</p>${items.map((item,index)=>`<details class="dd-history-event"><summary>${esc(devCapabilityTime(item.checked_at))}<span>${item.report?`${item.report.summary?.measured||0} измерений`:item.error_code==='offline'?'Телефон был не в сети':'Измерение не удалось'}</span></summary>${item.report?ddReportHtml(item.report,index,true):'<p>Предыдущие измерения сохранены отдельно. Ошибка не означает отсутствие признаков.</p>'}</details>`).join('')}</div>`:`<div class="dd-empty">${ddIcon('history')}<div><h3>Проверок пока нет</h3><p>Запустите «Проверку устройства», чтобы сохранить первый результат и затем видеть изменения.</p></div></div>`;
    } catch(error) {
        if(current()&&box===$('devCapabilityReport')){
            box.innerHTML=ddErrorHtml(error.message||t('diagnostics.error_title'),`ddRequest(${history}).catch(()=>{})`);
        }
        throw error;
    }
}
function showDeviceDiagnostics(){return ddRequest(false);}
function showDeviceDiagnosticHistory(){return ddRequest(true);}

let DD_VIEW=null;
const DD_TABS={overview:['Обзор','system'],session:['Сессия','input'],history:['История','history'],lab:['Device Lab','lab']};
function ddViewCurrent(view){return !!view && DD_VIEW===view && (view.scoped || view.serial===S.active) && view.root===$('ddRoot') && $('modal').classList.contains('on');}
function deviceDiagnosticsOpen(target=null){
    const serial=target || S.active;
    if(!serial){toast('Сначала откройте телефон','bad');return;}
    const device=(S.devices||[]).find(d=>d.serial===serial);
    const view=DD_VIEW={serial,scoped:!!target,name:device?.name||'Телефон',root:null,tab:'overview',report:null,items:[],busy:false,loading:true,error:'',retryAction:'history',sequence:0,labResult:null,labNotice:'',labError:'',outcomeReport:null,outcomeLoading:false,outcomeBusy:false,outcomeError:'',outcomeSequence:0,outcomeDraft:{outcome:'allow',decided_at:ddOutcomeLocalNow()}};
    $('mTitle').textContent='Диагностика устройства';$('mBody').innerHTML='<div id="ddRoot"></div>';$('mActs').innerHTML='';
    view.root=$('ddRoot');modalSheet('wide','device-diagnostics-sheet');openModal();ddViewRender(view);return ddViewHistory(view);
}
function ddLabHtml(view){
    return `<section class="dd-lab"><div class="dd-lab-heading">${ddIcon('lab')}<div><h3>${esc(t('diagnostics.lab_title'))}</h3><p>${esc(t('diagnostics.lab_intro'))}</p></div></div>
      <ol class="dd-lab-steps">${[['install','download',t('diagnostics.lab_install'),t('diagnostics.lab_install_hint')],['open','phone',t('diagnostics.lab_open'),t('diagnostics.lab_open_hint')],['report','refresh',t('diagnostics.lab_read'),t('diagnostics.lab_read_hint')]].map(([action,icon,label,hint])=>`<li>${ddIcon(icon)}<p>${esc(hint)}</p><button type="button" class="sm" onclick="ddLabAction('${action}')" ${view.busy||view.loading?'disabled':''}>${esc(label)}</button></li>`).join('')}</ol>
      <details class="dd-lab-details"><summary>${esc(t('diagnostics.lab_details'))}</summary><p>${esc(t('diagnostics.lab_signature'))}</p><p>${esc(t('diagnostics.lab_boundary'))}</p><p>${esc(t('diagnostics.lab_steps'))}</p><p>${esc(t('diagnostics.lab_import'))}</p><p>${esc(t('diagnostics.lab_limitations'))}</p></details>
      ${view.labNotice?`<p class="dd-progress" role="status">${esc(view.labNotice)}</p>`:''}${view.labError?ddErrorHtml(view.labError,`ddLabAction('${view.labRetryAction||'report'}')`,view.busy):''}
      ${view.labResult?`<div class="dd-lab-result"><h4>Сохранённые измерения Device Lab</h4><p class="dd-context">${esc(view.labResult.notice)}</p>${(view.labResult.checks||[]).map(ddCheckHtml).join('')}</div>`:''}</section>`;
}
function ddOutcomeLocalNow(){
    const now=new Date();return new Date(now.getTime()-now.getTimezoneOffset()*60000).toISOString().slice(0,16);
}
function ddOutcomeDraftInput(form){
    const view=DD_VIEW;
    if(!ddViewCurrent(view)||view.outcomeBusy||!view.root.contains(form))return;
    view.outcomeDraft={outcome:form.elements.outcome.value,decided_at:form.elements.decided_at.value,
      job_id:form.elements.job_id?.value||''};
}
function ddOutcomeRender(view){
    if(ddViewCurrent(view)&&view.tab==='history')ddViewRender(view);
}
async function ddOutcomeJobsLoad(view){
    if(!ddViewCurrent(view))return;
    const seq=view.outcomeJobsSequence=(view.outcomeJobsSequence||0)+1;
    view.outcomeJobsLoading=true;view.outcomeJobsLoaded=false;view.outcomeJobsError='';
    view.outcomeJobs=[];view.outcomeJobsSerial='';ddOutcomeRender(view);
    try{
        const data=await api('/api/jobs?serial='+encodeURIComponent(view.serial)+'&limit=20');
        if(!ddViewCurrent(view)||seq!==view.outcomeJobsSequence)return;
        if(!Array.isArray(data))throw Error('Не удалось прочитать список запусков.');
        const candidates=data.slice(0,20).filter(job=>job&&job.serial===view.serial&&
          typeof job.id==='string'&&/^[A-Za-z0-9_-]{1,128}$/.test(job.id)&&
          ['passed','failed','cancelled'].includes(job.status)&&Number.isFinite(job.finished_at)&&job.finished_at>0);
        const counts=new Map();for(const job of candidates)counts.set(job.id,(counts.get(job.id)||0)+1);
        // Keep only display/identity fields; params and logs never enter this form's cache.
        view.outcomeJobs=candidates.filter(job=>counts.get(job.id)===1).map(job=>({id:job.id,serial:job.serial,
          status:job.status,finished_at:job.finished_at,scenario_name:String(job.scenario_name||'Запуск').slice(0,80)}));
        view.outcomeJobsSerial=view.serial;view.outcomeJobsLoaded=true;
    }catch(error){if(ddViewCurrent(view)&&seq===view.outcomeJobsSequence)view.outcomeJobsError=error.message||'Запуски недоступны.';}
    finally{if(seq===view.outcomeJobsSequence){view.outcomeJobsLoading=false;ddOutcomeRender(view);}}
}
function ddOutcomeCount(n,one,few,many){
    const value=Number(n);if(!Number.isFinite(value)||value<0)return '';
    const last=value%10,lastTwo=value%100;
    return `${value} ${last===1&&lastTwo!==11?one:last>=2&&last<=4&&!(lastTwo>=12&&lastTwo<=14)?few:many}`;
}
function ddOutcomeRunHtml(fact){
    const binding=fact.run_binding;
    if(!binding||binding.state==='not_provided')return '';
    const messages={not_retained:'Указанный запуск не найден в сохранённой истории. Она ограничена по объёму.',
      unavailable:'История запусков недоступна. Обновите историю позже.',
      device_mismatch:'Указанный запуск принадлежит другому телефону.',
      ambiguous:'Указанный запуск нельзя определить однозначно.',
      conflicting:'Сохранённые сведения о запуске противоречивы.',
      unversioned:'Запуск найден, версия не сохранена.'};
    if(binding.state!=='matched'||!binding.evidence){
        return `<small>${esc(messages[binding.state]||'Связь с запуском не подтверждена.')}</small>`;
    }
    const evidence=binding.evidence,environment=evidence.environment||{};
    const short=value=>{const text=String(value??'');return text.length>32?text.slice(0,32)+'…':text;};
    const versions=environment.state==='observed'&&Array.isArray(environment.apps)?environment.apps.map(app=>
      `${short(app.package)}: версия ${short(app.version_code)} · Android ${short(app.android)} · язык ${short(app.language)}`).join('; '):'';
    return `<small>Указанный запуск найден · версия сценария ${esc(String(evidence.bundle_revision||'').slice(0,12))}</small>
      <small>${versions?'Сохранённая среда запуска: '+esc(versions):'Среда этого запуска не подтверждена.'}</small>`;
}
function ddOutcomeHtml(view){
    const facts=Array.isArray(view.outcomeReport?.facts)?view.outcomeReport.facts:[];
    const draft=view.outcomeDraft||{outcome:'allow',decided_at:ddOutcomeLocalNow()};
    const labels={allow:'Допущен',challenge:'Запрошена проверка',deny:'Отклонён'};
    const jobs=view.outcomeJobsSerial===view.serial&&Array.isArray(view.outcomeJobs)?view.outcomeJobs:[];
    const selectedJob=draft.job_id||'',missingChoice=selectedJob&&!jobs.some(job=>job.id===selectedJob);
    const choices=jobs.map(job=>({job,label:`${job.scenario_name} · ${new Date(job.finished_at*1000).toLocaleString('ru-RU')}`}));
    const jobOptions=choices.map(({job,label})=>{
        const same=choices.filter(choice=>choice.label===label);
        if(same.length>1){
            let suffix=job.id.slice(-8);
            if(same.some(choice=>choice.job.id!==job.id&&choice.job.id.slice(-8)===suffix))suffix=job.id;
            label+=' · #'+suffix;
        }
        return `<option value="${esc(job.id)}"${job.id===selectedJob?' selected':''}>${esc(label)}</option>`;
    }).join('');
    const jobsStatus=view.outcomeJobsLoading?'Загружаю последние запуски…':view.outcomeJobsError?
      `Список запусков недоступен: ${esc(view.outcomeJobsError)} <button type="button" class="sm" onclick="ddOutcomeJobsLoad(DD_VIEW)">Повторить загрузку</button>`:
      view.outcomeJobsLoaded&&!jobs.length?'Завершённых запусков в текущем списке нет. Можно без привязки.':'';
    const rows=facts.slice(0,10).map(fact=>{
        const label=Object.hasOwn(labels,fact.outcome)?labels[fact.outcome]:'Неизвестный исход';
        const matched=fact.match_status==='fresh_prior_snapshot'&&fact.diagnostic;
        const summary=matched?fact.diagnostic.summary||{}:{};
        const counts=matched?[ddOutcomeCount(summary.measured,'измерение','измерения','измерений'),ddOutcomeCount(summary.attention,'замечание','замечания','замечаний'),ddOutcomeCount(summary.unknown,'без данных','без данных','без данных')].filter(Boolean).join(' · '):'';
        const age=Number(fact.diagnostic?.age_seconds);
        const detail=matched?`Замер до решения${Number.isFinite(age)?` за ${Math.max(0,Math.round(age/60))} мин`:''}${counts?` · ${counts}`:''}`:'Нет замера до решения за последние 24 часа';
        return `<li class="dd-outcome-row"><span class="dd-outcome-state dd-outcome-${Object.hasOwn(labels,fact.outcome)?fact.outcome:'unknown'}">Указано: ${esc(label)}</span><time>${esc(devCapabilityTime(fact.decided_at))}</time>${ddOutcomeRunHtml(fact)}<small>${esc(detail)}</small></li>`;
    }).join('');
    return `<section class="dd-outcomes" aria-labelledby="ddOutcomesTitle"><div class="dd-outcomes-head"><div><h3 id="ddOutcomesTitle">${esc(t('diagnostics.outcomes_title'))}</h3></div><button type="button" class="sm ${view.outcomeFormOpen?'ghost':'primary'}" aria-expanded="${!!view.outcomeFormOpen}" aria-controls="ddOutcomeEditor" onclick="ddOutcomeToggle()" ${view.outcomeBusy?'disabled':''}>${esc(view.outcomeFormOpen?t('diagnostics.outcome_close'):t('diagnostics.outcome_add'))}</button></div><div id="ddOutcomeEditor" ${view.outcomeFormOpen?'':'hidden'}>
      <form class="dd-outcome-form" onsubmit="ddOutcomeSave(event)" oninput="ddOutcomeDraftInput(this)" onchange="ddOutcomeDraftInput(this)"><label>Исход<select name="outcome" required ${view.outcomeBusy?'disabled':''}>${Object.entries(labels).map(([id,label])=>`<option value="${id}"${draft.outcome===id?' selected':''}>${label}</option>`).join('')}</select></label><label>Когда получен<input name="decided_at" type="datetime-local" value="${esc(draft.decided_at)}" required ${view.outcomeBusy?'disabled':''}></label>
      <label class="dd-outcome-job">Запуск (необязательно)<select name="job_id" aria-describedby="ddOutcomeJobsStatus" ${view.outcomeBusy?'disabled':''}><option value=""${!selectedJob?' selected':''}>Без привязки</option>${missingChoice?`<option value="${esc(selectedJob)}" selected disabled>Выбранный запуск недоступен</option>`:''}${jobOptions}</select></label>
      <button type="submit" class="sm primary" ${view.outcomeBusy?'disabled':''}>${view.outcomeBusy?'Сохраняю…':'Записать исход'}</button></form>
      <p class="dd-outcome-status" id="ddOutcomeJobsStatus" role="status" ${jobsStatus?'':'hidden'}>${jobsStatus}</p></div>
      ${view.outcomeLoading?'<p class="dd-outcome-status" role="status">Загружаю решения…</p>':''}${view.outcomeError?`<p class="dd-outcome-error" role="alert">${esc(view.outcomeError)}</p>`:''}
      ${rows?`<ul class="dd-outcome-list">${rows}</ul>`:!view.outcomeLoading&&!view.outcomeError?'<p class="dd-outcome-status">Решений пока нет.</p>':''}
      <details class="dd-outcome-caveat"><summary>${ddIcon('unknown')}${esc(t('diagnostics.outcome_limits'))}</summary><p>${esc(t('diagnostics.outcome_authenticity'))} ${esc(t('diagnostics.outcome_caveat'))}</p></details></section>`;
}
function ddOutcomeToggle(){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.outcomeBusy)return;
    view.outcomeFormOpen=!view.outcomeFormOpen;ddOutcomeRender(view);
    view.root.querySelector(view.outcomeFormOpen?'.dd-outcome-form select':'.dd-outcomes-head button')?.focus();
}

async function ddOutcomeLoad(view){
    if(!ddViewCurrent(view))return;
    const seq=++view.outcomeSequence;view.outcomeLoading=true;view.outcomeError='';ddOutcomeRender(view);
    try{
        const data=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/service-outcomes');
        if(ddViewCurrent(view)&&seq===view.outcomeSequence)view.outcomeReport=data;
    }catch(error){if(ddViewCurrent(view)&&seq===view.outcomeSequence)view.outcomeError=error.message||'Решения недоступны.';}
    finally{if(seq===view.outcomeSequence){view.outcomeLoading=false;ddOutcomeRender(view);}}
}
async function ddOutcomeSave(event){
    event.preventDefault();
    const view=DD_VIEW,form=event.currentTarget;
    if(!ddViewCurrent(view)||!view.root.contains(form)||view.outcomeBusy||!form.reportValidity())return;
    const outcome=form.elements.outcome.value,raw=form.elements.decided_at.value,jobId=form.elements.job_id?.value||'';
    view.outcomeFormOpen=true;view.outcomeDraft={outcome,decided_at:raw,job_id:jobId};
    const date=new Date(raw);
    if(!['allow','challenge','deny'].includes(outcome)||!raw||!Number.isFinite(date.getTime())){
        view.outcomeError='Укажите исход и точное время решения.';ddOutcomeRender(view);return;
    }
    if(jobId&&(!view.outcomeJobsLoaded||view.outcomeJobsLoading||view.outcomeJobsError||
      view.outcomeJobsSerial!==view.serial||!/^[A-Za-z0-9_-]{1,128}$/.test(jobId)||
      !view.outcomeJobs?.some(job=>job.id===jobId&&job.serial===view.serial&&['passed','failed','cancelled'].includes(job.status)))){
        view.outcomeError='Выберите доступный запуск этого телефона или «Без привязки».';ddOutcomeRender(view);return;
    }
    ++view.outcomeSequence;view.outcomeBusy=true;view.outcomeError='';ddOutcomeRender(view);
    try{
        await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/service-outcomes',{
            method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({events:[{outcome,decided_at:date.toISOString(),...(jobId?{job_id:jobId}:{})}]})});
        if(ddViewCurrent(view)){view.outcomeFormOpen=false;view.outcomeDraft={outcome:'allow',decided_at:ddOutcomeLocalNow(),job_id:''};await ddOutcomeLoad(view);}
    }catch(error){if(ddViewCurrent(view))view.outcomeError=error.message||'Исход не сохранён.';}
    finally{view.outcomeBusy=false;ddOutcomeRender(view);}
}
// Long history has many checks. Build each report only when its disclosure opens.
function ddHistoryExpand(details,index){
    const view=DD_VIEW;
    if(!ddViewCurrent(view)||view.tab!=='history'||!details.isConnected||!details.open)return;
    const target=details.querySelector('.dd-history-body'),item=view.items[index];
    if(!target||target.hasChildNodes()||!item?.report)return;
    target.innerHTML=ddReportHtml({...item.report,history:{changes:item.changes||[]}},index,true);
}
function ddViewRender(view){
    if(!ddViewCurrent(view))return;
    const report=view.report;
    let content='';
    if(view.tab==='session')content=ddVerificationHtml(view);
    else if(view.tab==='lab')content=ddLabHtml(view);
    else if(view.tab==='history')content=ddOutcomeHtml(view)+(view.items.length?`<div class="dd-history"><h3>Замеры телефона</h3>${view.items.map((item,index)=>`<details class="dd-history-event" ontoggle="ddHistoryExpand(this,${index})"><summary><span>${ddIcon('history')} ${esc(devCapabilityTime(item.checked_at))}</span><b>${item.report?`${item.report.summary?.measured||0} измерений`:item.error_code==='offline'?'Телефон был не в сети':'Замер не получен'}</b></summary>${item.report?'<div class="dd-history-body"></div>':'<p>Это не результат успешной проверки. Предыдущие измерения сохранены отдельно.</p>'}</details>`).join('')}</div>`:!view.loading&&!view.error?`<div class="dd-empty">${ddIcon('history')}<div><h3>Замеров пока нет</h3><p>После первого замера здесь появятся результаты этого телефона.</p></div></div>`:'');
    else content=report?ddReportHtml(report,0,!report.history?.saved):!view.loading&&!view.error?`<div class="dd-empty">${ddIcon('system')}<div><h3>Проверок пока нет</h3><p>Нажмите «Проверить окружение» — соберём данные Android, оборудования и сети без установки приложений.</p></div></div>`:'';
    const previous=view.tab==='history'&&view._items===view.items?view.root.querySelector('.dd-history'):null;
    const focus=view.root.querySelector(':focus')?.id;
    const html=`<div class="dd-device-header"><div class="dd-device-identity"><span class="dd-device-symbol">${ddIcon('phone')}</span><div><strong>${esc(view.name)}</strong></div></div></div>
      <div class="dd-view-tabs" role="tablist" aria-label="Раздел диагностики" onkeydown="ddViewTabKey(event)">${Object.entries(DD_TABS).map(([id,[label,icon]])=>`<button type="button" class="${view.tab===id?'is-active':''}" role="tab" id="ddTab-${id}" aria-controls="devCapabilityReport" aria-selected="${view.tab===id}" tabindex="${view.tab===id?0:-1}" onclick="ddViewTab('${id}')">${ddIcon(icon)}${label}</button>`).join('')}</div>
      ${view.tab==='overview'?`<button type="button" id="ddRun" class="primary" onclick="ddViewRun()" ${view.busy||view.loading?'disabled':''}>${ddIcon('refresh')}${view.busy?'Выполняется…':'Проверить окружение'}</button>`:''}
      ${view.busy&&!['lab','session'].includes(view.tab)?'<p class="dd-progress" role="status">Собираю данные телефона. Обычно до 20 секунд. Настройки не меняются.</p>':''}
      ${view.loading?'<p class="dd-progress" role="status">Загружаю последний сохранённый результат…</p>':''}
      ${view.error?ddErrorHtml(view.error,'ddViewRetry()',view.busy||view.loading,!!view.report):''}
      <div id="devCapabilityReport" class="dev-capability-report" role="tabpanel" aria-labelledby="ddTab-${view.tab}">${content}</div>`;
    if(view._html!==html){
        view._html=html;view.root.innerHTML=html;
        if(previous)view.root.querySelector('.dd-history')?.replaceWith(previous);
        if(focus)$(focus)?.focus({preventScroll:true});
    }
    view._items=view.items;
    const box=$('devCapabilityReport');box._serial=view.serial;box._diagnosticReports=view.tab==='overview'?[view.report]:view.items.map(i=>i.report);
}
async function ddViewHistory(view){
    const seq=++view.sequence;view.loading=true;view.error='';view.retryAction='history';ddViewRender(view);
    try{const data=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/history?limit=20');if(!ddViewCurrent(view)||seq!==view.sequence)return;
        view.items=data.items||[];view.report=view.items.find(i=>i.report)?.report||null;
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence)view.error=error.message||'История недоступна.';}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.loading=false;ddViewRender(view);if(view.tab==='session'&&!view.verificationLoaded)ddVerificationLoad(view);}}
}
function ddViewTab(name){const view=DD_VIEW;if(!ddViewCurrent(view)||!Object.hasOwn(DD_TABS,name)||name===view.tab)return;view.tab=name;ddViewRender(view);$('ddTab-'+name)?.focus({preventScroll:true});if(name==='session'&&!view.verificationLoaded)ddVerificationLoad(view);if(name==='history'){ddOutcomeLoad(view);if(!view.outcomeJobsLoaded&&!view.outcomeJobsLoading)ddOutcomeJobsLoad(view);}}
function ddViewTabKey(event){if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const tabs=Object.keys(DD_TABS),i=tabs.indexOf(DD_VIEW?.tab);ddViewTab(tabs[event.key==='Home'?0:event.key==='End'?tabs.length-1:(i+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length]);}
function ddViewRetry(){const view=DD_VIEW;if(ddViewCurrent(view)&&!view.busy)return view.retryAction==='run'?ddViewRun():ddViewHistory(view);}
async function ddViewRun(){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.busy||view.loading)return;
    const seq=++view.sequence;view.busy=true;view.error='';view.retryAction='run';view.tab='overview';ddViewRender(view);
    try{const report=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics');if(!ddViewCurrent(view)||seq!==view.sequence)return;
        view.report=report;
        if(report.history?.saved)view.items=[{id:report.history.report_id,checked_at:report.checked_at,report,changes:report.history.changes},...view.items];
        view.items=view.items.slice(0,20);
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence)view.error=error.message||'Проверка недоступна.';}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.busy=false;ddViewRender(view);view.root.querySelector('.dd-device-header button')?.focus();}}
}
async function ddLabAction(action){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.busy||view.loading||!['install','open','report'].includes(action))return;
    const seq=++view.sequence;view.busy=true;view.labError='';view.labRetryAction=action;view.labNotice={install:'Устанавливаю APK. Это может занять до 90 секунд…',open:'Открываю Device Lab на телефоне…',report:'Читаю сохранённые измерения…'}[action];ddViewRender(view);
    try{const result=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/lab/'+action,{method:'POST'});if(!ddViewCurrent(view)||seq!==view.sequence)return;
        if(action==='report')view.labResult=result;
        view.labNotice={install:'Device Lab установлен. Теперь откройте его и выполните измерения.',open:'Приложение открыто на телефоне. Выполните измерения и сохраните отчёт.',report:'Сохранённый отчёт прочитан. Его давность не подтверждена.'}[action];
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence){view.labNotice='';view.labError=error.message||'Действие не выполнено.';}}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.busy=false;ddViewRender(view);view.root.querySelector('.dd-lab button')?.focus();}}
}
