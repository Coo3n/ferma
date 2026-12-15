'use strict';
/* Follow-ups own their snapshots. They never update a task's launch readiness. */
const DF_API='/api/diagnostic-followups';
let DF_VIEW=null,dfNextId=0;
function dfValue(value) {
    if(value==null || typeof value==='object')return 'неизвестно';
    return ({physical_only:'только физические',allow:'разрешены',hints_found:'признаки эмулятора',not_observed:'тип не подтверждён',unknown:'неизвестно'})[value] || String(value);
}
function dfLabel(id) {
    return id==='min_api'?'Минимальный API':id==='emulator_policy'?'Эмуляторы':String(id || '').startsWith('app:')?id.slice(4)+' · versionCode':'Условие';
}
function dfStatus(status) {
    return ({matched:'Условия совпали',mismatch:'Есть расхождения',unknown:'Не хватает данных',not_configured:'Условия не заданы'})[status] || 'Не хватает данных';
}
function dfTime(value) {return typeof tpReadinessTime==='function'?tpReadinessTime(value):String(value || 'Время неизвестно');}
function dfNextStepHtml(check) {
    return ['mismatch','unknown'].includes(check?.status) && typeof check.action==='string' && check.action.trim()
        ? `<p class="df-next-step"><strong>Дальше:</strong> ${esc(check.action)}</p>` : '';
}
function dfObservationHtml(observation,compact=false) {
    return (observation?.requirements_check?.checks || []).map(check=>`<div class="df-check"><strong>${esc(dfLabel(check.id))}</strong><p>Ожидалось: ${esc(dfValue(check.expected))} · Измерено: ${esc(dfValue(check.observed))}</p><small>${esc(dfStatus(check.status))}${compact?'':` · ${esc(dfTime(check.observed_at))} · ${esc(check.method || 'Способ неизвестен')}`}</small>${compact?dfNextStepHtml(check):''}</div>`).join('') || '<p>Сравнение условий недоступно.</p>';
}
function dfChangesHtml(check,current=true) {
    return (check.changes || []).map(change=>{
        const matched=change.after?.status==='matched',nextStep=current?dfNextStepHtml(change.after):'';
        const label=matched && change.status==='resolved' && change.before?.status==='mismatch'?'Расхождение устранено':matched && ['resolved','confirmed'].includes(change.status) && change.before?.status==='unknown'?'Теперь подтверждено':change.status==='remaining'?'Расхождение сохраняется':change.status==='unknown'?'Не хватает данных':'Без изменений';
        return `<div class="df-check"><strong>${esc(dfLabel(change.id || change.after?.id))}</strong><p class="df-comparison">${esc(dfValue(change.before?.observed))} → ${esc(dfValue(change.after?.observed))}</p><p class="df-assessment">${label}</p>${nextStep}<details><summary>Когда и как проверено</summary><p>Ожидается: ${esc(dfValue(change.after?.expected))}</p><p>Было: ${esc(dfTime(change.before?.observed_at))} · ${esc(change.before?.method || 'Способ неизвестен')}</p><p>Измерено: ${esc(dfTime(change.after?.observed_at))} · ${esc(change.after?.method || 'Способ неизвестен')}</p>${!nextStep && change.after?.action?`<p>${esc(change.after.action)}</p>`:''}</details></div>`;
    }).join('') || '<p>Не хватает данных для сравнения.</p>';
}
function dfCardHtml(card) {
    const checks=card.rechecks || [],latest=checks.at(-1);
    return `<div class="df-card"><div class="df-card-heading"><strong>${esc(card.device_name || card.serial)}</strong><span class="df-meta">Исторические измерения</span></div>
      ${latest?`${latest.observation?.error?`<p class="tp-error">${esc(latest.observation.error.message || 'Измерение недоступно')}</p>`:''}${dfChangesHtml(latest)}`:dfObservationHtml(card.baseline,true)}
      <details class="df-reference"><summary>Исходная проверка и условия</summary><p class="df-meta">Телефон: ${esc(card.serial)}. Исходная проверка: ${esc(dfTime(card.baseline?.checked_at))}.${latest?` Перепроверено: ${esc(dfTime(latest.checked_at))}.`:''}</p><p class="df-meta">Условия сохранены; это не новая проверка перед запуском.</p>${dfObservationHtml(card.baseline)}<p class="df-meta">Версия условий: ${esc(card.requirements_revision || 'неизвестна')}</p></details>
      ${checks.length>1?`<details><summary>Предыдущие перепроверки · ${checks.length-1}</summary>${checks.slice(0,-1).reverse().map(check=>`<section><p>${esc(dfTime(check.checked_at))}</p>${dfChangesHtml(check,false)}</section>`).join('')}</details>`:''}</div>`;
}
function dfRestorePending(entry,fromGet=false) {
    if(!entry.card)return;
    const requestId=sessionStorage.getItem('farm.diagnostic-followup.'+entry.card.id);
    if(requestId){
        if((entry.card.rechecks || []).some(check=>check.request_id===requestId))sessionStorage.removeItem('farm.diagnostic-followup.'+entry.card.id);
        else {entry.requestId=requestId;entry.uncertain=true;entry.missingConfirmed=fromGet;}
    }
}
function dfEntryHtml(entry,inline=false) {
    const handler=inline?'dfInlineRecheck(this.dataset.slot)':'dfRecheck()',attr=inline?` data-slot="${esc(entry.id)}"`:'';
    return `${entry.card?dfCardHtml(entry.card):''}${entry.error?`<p class="tp-error" role="alert">${esc(entry.error)}</p>`:''}<div class="df-actions" aria-busy="${!!entry.busy}">
      ${entry.card?`<button type="button" class="sm primary"${attr} onclick="${handler}"${entry.busy?' disabled':''}>${entry.busy?'Проверяю…':entry.uncertain?'Получить результат':'Перепроверить телефон'}</button>`:`<button type="button" class="sm primary" data-slot="${esc(entry.id)}" onclick="dfInlineSave(this.dataset.slot)"${entry.busy?' disabled':''}>${entry.busy?'Сохраняю…':'Сохранить для перепроверки'}</button>`}
      ${entry.uncertain && entry.missingConfirmed?`<button type="button" class="sm"${attr} onclick="${inline?'dfInlineRecheck(this.dataset.slot,true)':'dfRecheck(true)'}"${entry.busy?' disabled':''}>Повторить запрос</button>`:''}
      ${entry.busy?'<span role="status">Задания не запускаются.</span>':''}</div>`;
}
function dfInlineHtml(owner,source,device) {
    if(!owner || !source.serial || (!source.receipt_id && !(source.package_id && source.command_id)) || !['mismatch','unknown'].includes(device?.requirements_check?.status))return '';
    owner.diagnosticFollowups ||= new Map();
    const key=JSON.stringify(source);let entry=owner.diagnosticFollowups.get(key);
    if(!entry){entry={id:'dfInline'+(++dfNextId),source:{...source},owner,busy:false,card:null,error:''};owner.diagnosticFollowups.set(key,entry);}
    return `<div id="${entry.id}" class="df-inline" data-tp-key="${entry.id}">${dfEntryHtml(entry,true)}</div>`;
}
function dfInlineEntry(id) {return [...(TP?.diagnosticFollowups?.values() || [])].find(entry=>entry.id===id);}
function dfInlineCurrent(entry) {return entry && tpCurrent(entry.owner) && !!$(entry.id);}
function dfInlinePaint(entry) {
    if(!dfInlineCurrent(entry))return;
    const node=$(entry.id),focused=typeof document!=='undefined' && node.contains(document.activeElement);
    entry.restoreFocus ||= focused;
    node.innerHTML=dfEntryHtml(entry,true);
    if(entry.restoreFocus && !entry.busy){node.querySelector('button:not([disabled])')?.focus();entry.restoreFocus=false;}
}
async function dfInlineSave(id) {
    const entry=dfInlineEntry(id);if(!dfInlineCurrent(entry) || entry.busy || entry.card)return;
    entry.busy=true;entry.error='';dfInlinePaint(entry);
    try {entry.card=await post(DF_API,{...entry.source});dfRestorePending(entry);}
    catch(e){entry.error=e.message || 'Не удалось сохранить проверку.';}
    finally {entry.busy=false;dfInlinePaint(entry);}
}
async function dfRunRecheck(entry,paint,retry=false) {
    if(entry.busy || !entry.card || (retry && !(entry.uncertain && entry.missingConfirmed)))return;
    entry.busy=true;entry.error='';entry.missingConfirmed=false;paint();
    const url=DF_API+'/'+encodeURIComponent(entry.card.id);
    // Never automatically replay an uncertain POST. Manual replay keeps its ID.
    const pendingKey='farm.diagnostic-followup.'+entry.card.id;
    const recover=async()=>{
        entry.card=await api(url);
        entry.uncertain=!(entry.card.rechecks || []).some(check=>check.request_id===entry.requestId);
        entry.missingConfirmed=entry.uncertain;
    };
    try {
        if(!entry.uncertain){
            entry.requestId=crypto.randomUUID();
            sessionStorage.setItem(pendingKey,entry.requestId);
            if(sessionStorage.getItem(pendingKey)!==entry.requestId)throw Error('Браузер не сохранил идентификатор проверки. Запрос не отправлен.');
        }
        if(entry.uncertain && !retry)await recover();
        else {
            try {
                entry.card=await post(url+'/recheck',{request_id:entry.requestId});
                entry.uncertain=false;
            } catch(e) {
                if(e.status && e.status<500){
                    if(!retry)sessionStorage.removeItem(pendingKey);
                    throw e;
                }
                entry.uncertain=true;
                await recover();
            }
        }
        if(!entry.uncertain)sessionStorage.removeItem(pendingKey);
        if(entry.uncertain)entry.error='Сохранённый результат пока не найден. Получите результат ещё раз или повторите тот же запрос. Автоматически проверка не повторяется.';
    } catch(e) {entry.error=e.message || 'Проверка недоступна.';}
    finally {entry.busy=false;paint();}
}
function dfInlineRecheck(id,retry=false) {
    const entry=dfInlineEntry(id);if(!dfInlineCurrent(entry))return;
    return dfRunRecheck(entry,()=>dfInlinePaint(entry),retry);
}
function dfCurrent(view) {return DF_VIEW===view && !!view.root && $('dfRoot')===view.root && $('modal').classList.contains('on');}
function dfOpen() {
    const view=DF_VIEW={root:null,seq:0,items:[],query:'',entry:null,loading:false,error:''};
    $('mTitle').textContent='Сохранённые проверки';$('mBody').innerHTML='<div id="dfRoot" class="diagnostic-followups"></div>';$('mActs').innerHTML='';
    view.root=$('dfRoot');modalSheet('');openModal();return dfLoad();
}
function dfFilterSaved(value){
    const view=DF_VIEW;
    if(!dfCurrent(view)||view.entry)return;
    view.query=value;
    const query=value.trim().toLowerCase().replace(/\s+/g,' ');
    let count=0;
    for(const node of view.root.querySelectorAll('.df-list-item')){
        node.hidden=!!query&&![...node.children].some(child=>child.textContent.toLowerCase().replace(/\s+/g,' ').includes(query));
        if(!node.hidden)count++;
    }
    const label=$('dfFound');
    label.textContent=count?`${count} из ${view.items.length}`:t('diagnostics.no_match');
    $('mBody').scrollTop=0;
}
function dfRender(view) {
    if(!dfCurrent(view))return;
    view.root.innerHTML=view.entry?`<button class="sm df-back" type="button" onclick="dfLoad()">К списку проверок</button>${dfEntryHtml(view.entry)}`:
        `${view.loading?'<p role="status">Загружаю проверки…</p>':''}${view.error?`<p class="tp-error" role="alert">${esc(view.error)}</p><button class="sm" type="button" onclick="dfLoad()">Повторить загрузку</button>`:''}
        ${!view.loading && !view.error && !view.items.length?`<p>Сохранённых проверок пока нет.</p><p>Выберите сценарий и подготовьте таблицу с телефонами. Укажите условие, например минимальную версию Android. Если проверка покажет расхождение или не хватит данных, нажмите «Сохранить для перепроверки».</p>
         <button type="button" class="primary" onclick="openRunDialog({dataMode:true})">Выбрать сценарий для проверки</button>`:''}
        ${view.items.length?'<p class="df-meta">Исторические измерения по сохранённым условиям.</p>':''}
        ${view.items.length>5||view.query?`<div class="df-filter"><input type="search" autocomplete="off" placeholder="${esc(t('diagnostics.saved_search'))}" aria-label="${esc(t('diagnostics.saved_search'))}" value="${esc(view.query)}" oninput="dfFilterSaved(this.value)"><span id="dfFound" role="status"></span></div>`:''}
        <div class="df-list">${view.items.map(card=>`<button type="button" class="df-list-item" data-card="${esc(card.id)}" onclick="dfShow(this.dataset.card)"><strong>${esc(card.device_name || card.serial)}</strong><span>${card.device_name&&card.serial&&card.device_name!==card.serial?esc(card.serial)+' · ':''}${esc(dfStatus(card.latest_status))} · ${esc(dfTime(card.updated_at))}</span></button>`).join('')}</div>`;
    if(!view.entry&&$('dfFound'))dfFilterSaved(view.query);
}
async function dfLoad() {
    const view=DF_VIEW;if(!dfCurrent(view))return;
    const seq=++view.seq,back=view.entry?.card?.id;
    view.entry=null;view.loading=true;view.error='';
    if(!back||!view.items.length)dfRender(view);
    try {const result=await api(DF_API);if(dfCurrent(view) && seq===view.seq)view.items=result.items || [];}
    catch(e){if(dfCurrent(view) && seq===view.seq)view.error=e.message || 'Не удалось загрузить проверки.';}
    finally {
        if(dfCurrent(view)&&seq===view.seq){
            view.loading=false;dfRender(view);
            if(back){
                const current=Array.from(view.root.querySelectorAll?.('.df-list-item')||[]).find(el=>el.dataset.card===back&&!el.hidden);
                if(current){
                    $('mBody').scrollTop=view.savedScroll||0;
                    current.focus({preventScroll:true});
                    current.scrollIntoView({block:'nearest'});
                }else view.root.querySelector?.('input')?.focus();
            }
        }
    }
}
async function dfShow(id) {
    const view=DF_VIEW;if(!dfCurrent(view))return;
    const seq=++view.seq;view.loading=true;view.error='';
    view.savedScroll=$('mBody').scrollTop;
    view.root.setAttribute?.('aria-busy','true');
    try {const card=await api(DF_API+'/'+encodeURIComponent(id));if(dfCurrent(view) && seq===view.seq){view.entry={card,busy:false,error:''};dfRestorePending(view.entry,true);}}
    catch(e){if(dfCurrent(view) && seq===view.seq)view.error=e.message || 'Не удалось открыть проверку.';}
    finally {
        if(dfCurrent(view)&&seq===view.seq){
            view.root.removeAttribute?.('aria-busy');view.loading=false;dfRender(view);
            $('mBody').scrollTop=0;view.root.querySelector?.('.df-back')?.focus({preventScroll:true});
        }
    }
}
function dfRecheck(retry=false) {
    const view=DF_VIEW,entry=view?.entry;if(!dfCurrent(view) || !entry)return;
    const focused=typeof document!=='undefined' && view.root.contains(document.activeElement);
    return dfRunRecheck(entry,()=>{
        if(dfCurrent(view) && view.entry===entry){
            dfRender(view);
            if(focused && !entry.busy)view.root.querySelector('.df-actions button')?.focus();
        }
    },retry);
}
