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
      <div class="dd-filter-bar"><label class="dd-search">${ddIcon('search')}<input type="search" placeholder="Найти проверку" aria-label="Найти проверку" oninput="ddFilter(this)"></label><select aria-label="Статус проверки" onchange="ddFilter(this)"><option value="all">Все статусы</option>${Object.entries(DD_STATUS).map(([k,v])=>`<option value="${k}">${v} · ${count(k)}</option>`).join('')}</select></div><p class="dd-filter-result" role="status" hidden></p>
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
    if(!box||box.hidden||box._serial!==S.active||!$('modal').classList.contains('on'))return;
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
        box.innerHTML=items.length?`<div class="dd-history"><p class="dd-context">Последние ${items.length} событий. Старые измерения не подтверждают текущее состояние телефона.</p>${items.map((item,index)=>`<details class="dd-history-event"><summary>${esc(devCapabilityTime(item.checked_at))}<span>${item.report?`${item.report.summary?.measured||0} измерений`:item.error_code==='offline'?'Телефон был не в сети':'Измерение не удалось'}</span></summary>${item.report?ddReportHtml(item.report,index,true):'<p>Предыдущие измерения сохранены отдельно. Ошибка не означает отсутствие признаков.</p>'}</details>`).join('')}</div>`:'<div class="dd-empty"><h3>Проверок пока нет</h3><p>Запустите «Проверку устройства», чтобы сохранить первый результат и затем видеть изменения.</p></div>';
    } catch(error) {
        if(current()&&box===$('devCapabilityReport')){
            box.innerHTML=`<div class="dd-error" role="alert"><h3>${history?'История недоступна':'Не удалось проверить устройство'}</h3><p>${esc(error.message||'Проверьте подключение и повторите.')}</p><p>Повторите действие кнопкой выше. Неизвестный результат не считается успешной проверкой.</p></div>`;
        }
        throw error;
    }
}
function showDeviceDiagnostics(){return ddRequest(false);}
function showDeviceDiagnosticHistory(){return ddRequest(true);}

let DD_VIEW=null;
const DD_TABS={overview:['Обзор','system'],session:['Сессия','input'],history:['История','history'],lab:['Device Lab','lab']};
function ddViewCurrent(view){return DD_VIEW===view && view?.serial===S.active && view.root===$('ddRoot') && $('modal').classList.contains('on');}
function deviceDiagnosticsOpen(){
    if(!S.active){toast('Сначала откройте телефон','bad');return;}
    const device=(S.devices||[]).find(d=>d.serial===S.active);
    const view=DD_VIEW={serial:S.active,name:device?.name||'Телефон',root:null,tab:'overview',report:null,items:[],busy:false,loading:true,error:'',retryAction:'history',sequence:0,labResult:null,labNotice:'',labError:''};
    $('mTitle').textContent='Диагностика устройства';$('mBody').innerHTML='<div id="ddRoot"></div>';$('mActs').innerHTML='';
    view.root=$('ddRoot');modalSheet('wide','device-diagnostics-sheet');openModal();ddViewRender(view);return ddViewHistory(view);
}
function ddLabHtml(view){
    return `<section class="dd-lab"><div class="dd-lab-heading">${ddIcon('lab')}<div><h3>Измерьте то, что видит приложение</h3><p>Касания, датчики, VPN и свойства тестового ключа — на выбранном телефоне.</p></div></div>
      <p class="dd-context">Для ADB-проверок установка не нужна. Device Lab — отдельная отладочная сборка с доступом к Google и вашему настроенному HTTPS-зонду; разрешение на геолокацию запрашивается на телефоне.</p>
      <ol class="dd-lab-steps"><li><div><b>Установите Device Lab</b><p>APK из комплекта фермы. Подпись существующего приложения должна совпадать; данные автоматически не удаляются.</p></div><button type="button" class="sm" onclick="ddLabAction('install')" ${view.busy?'disabled':''}>${ddIcon('download')} Установить</button></li>
      <li><div><b>Выполните измерения на телефоне</b><p>Открытие переключит экран на Device Lab. Коснитесь панели, запишите датчики, запустите пробу Keystore и нажмите «Сохранить отчёт текущей сессии».</p></div><button type="button" class="sm" onclick="ddLabAction('open')" ${view.busy?'disabled':''}>${ddIcon('phone')} Открыть</button></li>
      <li><div><b>Прочитайте сохранённый результат</b><p>Импортируются только счётчики и диагностические признаки, без координат и сырых событий касания.</p></div><button type="button" class="sm" onclick="ddLabAction('report')" ${view.busy?'disabled':''}>${ddIcon('refresh')} Прочитать</button></li></ol>
      ${view.labNotice?`<p class="dd-progress" role="status">${esc(view.labNotice)}</p>`:''}${view.labError?`<p class="dd-error" role="alert">${esc(view.labError)}</p>`:''}
      ${view.labResult?`<div class="dd-lab-result"><h4>Сохранённые измерения Device Lab</h4><p class="dd-context">${esc(view.labResult.notice)}</p>${(view.labResult.checks||[]).map(ddCheckHtml).join('')}</div>`:''}
      <p class="dd-footnote">Для свежей сессии с серверной проверкой откройте вкладку «Сессия». Google Play Integrity требует Cloud-настройки. Отладочная сборка сама видна средствам диагностики.</p></section>`;
}
function ddViewRender(view){
    if(!ddViewCurrent(view))return;
    const report=view.report;
    let content='';
    if(view.tab==='session')content=ddVerificationHtml(view);
    else if(view.tab==='lab')content=ddLabHtml(view);
    else if(view.tab==='history')content=view.items.length?`<div class="dd-history">${view.items.map((item,index)=>`<details class="dd-history-event"><summary><span>${ddIcon('history')} ${esc(devCapabilityTime(item.checked_at))}</span><b>${item.report?`${item.report.summary?.measured||0} измерений`:item.error_code==='offline'?'Телефон был не в сети':'Замер не получен'}</b></summary>${item.report?ddReportHtml({...item.report,history:{changes:item.changes||[]}},index,true):'<p>Это не результат успешной проверки. Предыдущие измерения сохранены отдельно.</p>'}</details>`).join('')}</div>`:!view.loading?'<div class="dd-empty"><h3>История пока пуста</h3><p>После первого замера здесь появятся результаты этого телефона.</p></div>':'';
    else content=report?ddReportHtml(report,0,!report.history?.saved):!view.loading?`<div class="dd-empty">${ddIcon('system')}<h3>Начните с проверки устройства</h3><p>Состояние Android, оборудование, сеть и готовность к аттестации — в одном отчёте. Следующие замеры покажут изменения.</p><p>Нажмите «Проверить окружение». Установка приложения не нужна.</p></div>`:'';
    view.root.innerHTML=`<div class="dd-device-header"><div class="dd-device-identity"><span class="dd-device-symbol">${ddIcon('phone')}</span><div><strong>${esc(view.name)}</strong><p>Окружение и подлинность данных</p></div></div><button type="button" class="primary" onclick="ddViewRun()" ${view.busy||view.loading?'disabled':''}>${ddIcon('refresh')}${view.busy?'Выполняется…':'Проверить окружение'}</button></div>
      <div class="dd-view-tabs" role="tablist" aria-label="Раздел диагностики" onkeydown="ddViewTabKey(event)">${Object.entries(DD_TABS).map(([id,[label,icon]])=>`<button type="button" class="${view.tab===id?'is-active':''}" role="tab" id="ddTab-${id}" aria-controls="devCapabilityReport" aria-selected="${view.tab===id}" tabindex="${view.tab===id?0:-1}" onclick="ddViewTab('${id}')">${ddIcon(icon)}${label}</button>`).join('')}</div>
      ${view.busy&&!['lab','session'].includes(view.tab)?'<p class="dd-progress" role="status">Собираю данные телефона. Обычно до 20 секунд. Настройки не меняются.</p>':''}
      ${view.loading?'<p class="dd-progress" role="status">Загружаю последний сохранённый результат…</p>':''}
      ${view.error?`<div class="dd-error" role="alert"><b>Не удалось получить данные</b><p>${esc(view.error)}</p>${view.report?'<p>Ниже — предыдущий результат с прежним временем замера.</p>':''}<button class="sm" type="button" onclick="ddViewRetry()">Повторить</button></div>`:''}
      <div id="devCapabilityReport" class="dev-capability-report" role="tabpanel" aria-labelledby="ddTab-${view.tab}">${content}</div>`;
    const box=$('devCapabilityReport');box._serial=view.serial;box._diagnosticReports=view.tab==='overview'?[view.report]:view.items.map(i=>i.report);
}
async function ddViewHistory(view){
    const seq=++view.sequence;view.loading=true;view.error='';view.retryAction='history';ddViewRender(view);
    try{const data=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/history?limit=20');if(!ddViewCurrent(view)||seq!==view.sequence)return;
        view.items=data.items||[];view.report=view.items.find(i=>i.report)?.report||null;
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence)view.error=error.message||'История недоступна.';}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.loading=false;ddViewRender(view);if(view.tab==='session'&&!view.verificationLoaded)ddVerificationLoad(view);}}
}
function ddViewTab(name){const view=DD_VIEW;if(!ddViewCurrent(view)||!Object.hasOwn(DD_TABS,name))return;view.tab=name;ddViewRender(view);$('ddTab-'+name)?.focus();if(name==='session'&&!view.verificationLoaded)ddVerificationLoad(view);}
function ddViewTabKey(event){if(!['ArrowLeft','ArrowRight','Home','End'].includes(event.key))return;event.preventDefault();const tabs=Object.keys(DD_TABS),i=tabs.indexOf(DD_VIEW?.tab);ddViewTab(tabs[event.key==='Home'?0:event.key==='End'?tabs.length-1:(i+(event.key==='ArrowRight'?1:-1)+tabs.length)%tabs.length]);}
function ddViewRetry(){const view=DD_VIEW;if(ddViewCurrent(view)&&!view.busy)return view.retryAction==='run'?ddViewRun():ddViewHistory(view);}
async function ddViewRun(){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.busy||view.loading)return;
    const seq=++view.sequence;view.busy=true;view.error='';view.retryAction='run';view.tab='overview';ddViewRender(view);
    try{const report=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics');if(!ddViewCurrent(view)||seq!==view.sequence)return;
        view.report=report;
        if(report.history?.saved)view.items.unshift({id:report.history.report_id,checked_at:report.checked_at,report,changes:report.history.changes});
        view.items=view.items.slice(0,20);
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence)view.error=error.message||'Проверка недоступна.';}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.busy=false;ddViewRender(view);view.root.querySelector('.dd-device-header button')?.focus();}}
}
async function ddLabAction(action){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.busy||view.loading||!['install','open','report'].includes(action))return;
    const seq=++view.sequence;view.busy=true;view.labError='';view.labNotice={install:'Устанавливаю APK. Это может занять до 90 секунд…',open:'Открываю Device Lab на телефоне…',report:'Читаю сохранённые измерения…'}[action];ddViewRender(view);
    try{const result=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/lab/'+action,{method:'POST'});if(!ddViewCurrent(view)||seq!==view.sequence)return;
        if(action==='report')view.labResult=result;
        view.labNotice={install:'Device Lab установлен. Теперь откройте его и выполните измерения.',open:'Приложение открыто на телефоне. Выполните измерения и сохраните отчёт.',report:'Сохранённый отчёт прочитан. Его давность не подтверждена.'}[action];
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence){view.labNotice='';view.labError=error.message||'Действие не выполнено.';}}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.busy=false;ddViewRender(view);view.root.querySelector('.dd-lab button')?.focus();}}
}
