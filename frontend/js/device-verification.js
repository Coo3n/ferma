'use strict';
const DD_LAYER_STATUS={verified:'Подтверждено',observed:'Данные получены',rejected:'Не подтверждено',unavailable:'Не хватает данных',setup_required:'Нужна настройка'};
function ddVerificationHtml(view){
    const data=view.verification,s=data?.session,cfg=data?.configuration,result=s?.result;
    const pending=s?.state==='pending',expired=pending&&Date.now()>=s.expires_at*1000;
    const stateLabel={pending:'Ожидает измерений',processing:'Проверяется',completed:'Завершена',expired:'Срок истёк',superseded:'Заменена новой',failed:'Не выполнена'}[expired?'expired':s?.state]
        ||(view.verificationError?'Статус сессии неизвестен':view.verificationLoaded?'Ещё не запускалась':'Получаем статус сессии…');
    return `<section class="dd-verification"><h3>Проверка сессии</h3><p class="dd-context">Подпись отчёта, касания, датчики и сеть. Новая сессия откроет Device Lab и начнёт запись с чистого листа.</p>
      <div class="dd-session-actions"><button class="primary" type="button" onclick="ddVerificationAction('start')" ${view.busy||view.loading?'disabled':''}>${ddIcon('phone')}${pending&&!expired?'Начать заново':'Начать сессию'}</button><button type="button" onclick="ddVerificationAction('finish')" ${view.busy||view.loading||!pending||expired?'disabled':''}>${ddIcon('system')}Проверить отчёт</button></div>
      <p class="dd-session-stamp"><b>${stateLabel}</b>${s?` · ${esc(devCapabilityTime(new Date(s.issued_at*1000).toISOString()))}`:''}${pending?`<br>Срок: до ${esc(devCapabilityTime(new Date(s.expires_at*1000).toISOString()))}`:''}</p>
      ${pending&&!expired?'<ol class="dd-session-instructions"><li>На телефоне включите запись датчиков, выполните несколько касаний и свайпов. Для проверки согласованности осторожно поверните телефон.</li><li>При необходимости разрешите геолокацию отдельной кнопкой. Дождитесь окончания подготовки.</li><li>Нажмите «Сохранить отчёт текущей сессии» на телефоне, затем «Проверить отчёт» здесь.</li></ol>':''}
      ${view.busy?'<p class="dd-progress" role="status">'+(view.verificationAction==='start'?'Открываю новую сессию на телефоне…':view.verificationAction==='finish'?'Проверяю привязку, подпись и измерения. Это может занять до минуты…':'Загружаю состояние сессии…')+'</p>':''}
      ${view.verificationError?ddErrorHtml(view.verificationError,"ddVerificationAction('load')",view.busy):''}
      ${result?ddVerificationResult(result):!pending?'<p class="dd-context">Для этой проверки нужен Device Lab 0.2. Установите его во вкладке Device Lab. Если телефон занят сценарием, дождитесь завершения задания.</p>':''}
      <details class="dd-setup dd-verification-setup"><summary>${ddIcon('setup_required')}<span class="dd-setup-copy"><b>Подключение внешних проверок</b><small>${cfg?[cfg.play_configured?'Google настроен':'Нужен Google Cloud',cfg.network_configured?'Сетевой зонд настроен':'Нужен HTTPS-зонд'].join(' · '):'Состояние конфигурации пока не получено'}</small></span><span class="dd-setup-label">Настройка</span></summary>
      ${(cfg?.setup_steps||[]).map(step=>`<div class="dd-setup-step"><h4>${esc(step.title)} <span>${step.configured?'Указано в конфигурации':'Не настроено'}</span></h4><p>${esc(step.detail)}</p></div>`).join('')}
      <p>Настройки задаются на сервере. Секреты и Google credentials не вводятся в браузере.</p><a href="https://developer.android.com/google/play/integrity/setup" target="_blank" rel="noopener noreferrer">Документация Play Integrity</a></details>
      <p class="dd-footnote">Ни один итог не означает «точно не бот». Автоматизация возможна и на подлинном устройстве.</p></section>`;
}
function ddVerificationResult(result){
    const stale=result.requires_recheck===true;
    const title=stale?'Нужно повторить проверку':{risks_observed:'Есть признаки, требующие проверки',insufficient_evidence:'Данных для вывода недостаточно',no_obvious_anomalies:'Явных противоречий в проверенных данных нет'}[result.decision]||'Результат требует проверки';
    return `<section class="dd-session-result"><h3>${title}</h3><p class="dd-context">${stale?'Этот отчёт создан до обновления правил проверки. Начните новую сессию; сохранённые наблюдения доступны ниже.':result.authenticated_telemetry?'Подпись отчёта и аппаратное доверие подтверждены.':'Аппаратное доверие к телеметрии не подтверждено; показания приложения рассматриваются как неподтверждённые.'}</p>
      <p class="dd-session-coverage">${stale?'Архив не оценивается по новым правилам.':`Слоёв с данными: <b>${esc(result.coverage?.completed_layers??0)} из ${esc(result.coverage?.total_layers??0)}</b>.`} Участие человека не установлено.</p>
      <div class="dd-groups">${(result.layers||[]).map(layer=>`<details class="dd-group"><summary><span class="dd-group-icon">${ddIcon({keystore:'system',play:'google',network:'network',interaction:'input',sensors:'input',geo:'network'}[layer.id])}</span><span class="dd-group-title">${esc(layer.title)}</span><span class="dd-group-count ${layer.status==='rejected'?'dd-warning':''}">${stale?'Архив':esc(DD_LAYER_STATUS[layer.status]||'Нет данных')}</span><span class="dd-chevron chev">${ddIcon('arrow')}</span></summary><div class="dd-group-content">${layer.reason?`<p class="dd-method">${layer.reason==='TELEMETRY_NOT_AUTHENTICATED'?'Источник измерений не подтверждён подписью отчёта.':'Код проверки: '+esc(layer.reason)}</p>`:''}${layer.checks?.length?layer.checks.map(ddCheckHtml).join(''):'<p class="dd-context">Данные не получены. Проверьте настройку этого слоя и выполните новую сессию.</p>'}</div></details>`).join('')}</div>
      <details class="dd-changes"><summary>Ограничения результата</summary><ul>${(result.limitations||[]).map(x=>`<li>${esc(x)}</li>`).join('')}</ul></details><button class="sm ghost dd-session-download" onclick="ddVerificationDownload()">${ddIcon('download')}Скачать итог сессии</button></section>`;
}
function ddVerificationLoad(view){if(ddViewCurrent(view)&&!view.busy&&!view.loading)return ddVerificationAction('load');}
async function ddVerificationAction(action){
    const view=DD_VIEW;if(!ddViewCurrent(view)||view.busy||view.loading||!['load','start','finish'].includes(action))return;
    const s=view.verification?.session;if(action==='finish'&&(!s||s.state!=='pending'))return;
    const seq=++view.sequence;view.busy=true;view.verificationAction=action;view.verificationError='';ddViewRender(view);
    const suffix=action==='start'?'/start':action==='finish'?'/'+encodeURIComponent(s.id)+'/finish':'';
    try{const data=await api('/api/devices/'+encodeURIComponent(view.serial)+'/diagnostics/verification'+suffix,action==='load'?undefined:{method:'POST'});
        if(!ddViewCurrent(view)||seq!==view.sequence)return;view.verification=data;view.verificationLoaded=true;
    }catch(error){if(ddViewCurrent(view)&&seq===view.sequence)view.verificationError=error.message||'Не удалось выполнить проверку.';}
    finally{if(ddViewCurrent(view)&&seq===view.sequence){view.busy=false;ddViewRender(view);if(action!=='load'&&view.tab==='session')view.root.querySelector('.dd-session-actions button')?.focus({preventScroll:true});}}
}
function ddVerificationDownload(){
    const view=DD_VIEW;if(!ddViewCurrent(view)||!view.verification?.session?.result)return;
    const url=URL.createObjectURL(new Blob([JSON.stringify(view.verification.session.result,null,2)],{type:'application/json'}));
    const a=document.createElement('a');a.href=url;a.download='device-session-verification.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),1000);
}
