'use strict';

const PREP_FIELDS = {
    window_animation_scale:'Анимация окон', transition_animation_scale:'Переходы',
    animator_duration_scale:'Эффекты', stay_on_while_plugged_in:'Питание',
    screen_off_timeout:'Гашение экрана',
};
const PREP_ERRORS = {
    change:'Нужны настройки', conflict:'Изменено вручную', failed:'Не применено', unknown:'Нет подтверждения',
    same:'Совпадает', applied:'Применено', restored:'Возвращено',
};
function prepValue(key,v) {
    if (v == null) return 'Нет данных';
    if (key === 'show_touches') return v==='null'?t('prep.record_default'):v==='1'?t('prep.capture_on'):t('prep.capture_off');
    if (key === 'screen_off_timeout') return Number(v) % 60000 === 0 ? Number(v)/60000+' мин' : Number(v)/1000+' с';
    if (key === 'stay_on_while_plugged_in') return ['Сон разрешён','Сеть','USB','Сеть и USB'][Number(v)&3];
    return Number(v) ? Number(v)+'×' : 'Выкл.';
}
function prepState(result) {
    if (result?.error) return 'error';
    if (!result?.rows?.length) return 'pending';
    if (result.rows.some(r => !['same','applied','restored','change'].includes(r.status))) return 'error';
    if (result.rows.some(r => r.status === 'change')) return 'change';
    return result.action === 'restore' ? 'restored' : 'ready';
}
function prepBlocked(device) {
    if (!device?.online) return 'Нет связи с телефоном';
    if (device.busy_job || device.busy_action) return 'Телефон занят. Дождитесь окончания работы.';
    if (device.enabled === false || device.rest || device.start_block_reason)
        return device.start_block_reason || 'Телефон выведен из работы.';
    return '';
}

function prepRecordingHtml(facts, name) {
    const unknown=t('prep.capture_unknown');
    const flag=(value,yes,no)=>value===true ? yes : value===false ? no : unknown;
    const free=Number.isFinite(facts.free_gb) && facts.free_gb>=0;
    const size=Number.isInteger(facts.width) && Number.isInteger(facts.height);
    const rows=[
        [t('prep.capture_cli'),flag(facts.recorder,t('prep.capture_available'),t('prep.capture_absent'))],
        [t('prep.capture_touches'),flag(facts.show_touches,t('prep.capture_on'),t('prep.capture_off'))],
        [t('prep.capture_storage'),free?t('prep.capture_gb',{n:facts.free_gb.toLocaleString('ru-RU',{maximumFractionDigits:2})}):unknown],
        [t('prep.capture_size'),size?facts.width+' × '+facts.height:unknown],
        [t('prep.capture_user'),flag(facts.shell_root,t('prep.capture_root'),t('prep.capture_normal'))],
    ];
    const tips=[];
    if(free && facts.free_gb<1) tips.push(t('prep.capture_low'));
    if(facts.recorder===false) tips.push(t('prep.capture_other'));
    if(facts.show_touches===false) tips.push(t('prep.capture_tip'));
    return `<strong>${esc(name)}${window.FARM_LAB_DEMO===true?' · '+esc(t('prep.capture_demo')):''}</strong>
       <dl>${rows.map(([label,value])=>`<div><dt>${esc(label)}</dt><dd>${esc(value)}</dd></div>`).join('')}</dl>
       <p>${esc(tips.join(' ') || t('prep.capture_check'))}</p>
       <small>${esc(t('prep.capture_scope'))}</small>`;
}

function prepRecordingMount(host, serial, active, isBusy) {
    if (!host) return;
    host.innerHTML=`<summary>${esc(t('prep.capture_title'))}</summary><div role="status"></div>`;
    const output=host.querySelector('div');
    let revision=0;
    const refresh=async()=>{
        const own=++revision;
        if(!active())return;
        if(!host.open){output.textContent=''; return;}
        if(isBusy()){output.textContent='Дождитесь проверки настроек телефона.';return;}
        const current=()=>active() && host.open && own===revision;
        const device=S.devices.find(d=>d.serial===serial);
        const blocked=prepBlocked(device);
        if(blocked){output.textContent=blocked;return;}
        if(!output.querySelector?.('dl'))output.textContent=t('prep.capture_loading');
        try {
            const facts=await api('/api/devices/'+encodeURIComponent(serial)+'/recording-check',{cache:'no-store'});
            if(!current())return;
            if(!facts || !['recorder','shell_root','free_gb','width','show_touches'].some(k=>facts[k]!=null))
                throw Error();
            if(!S.devices.some(d=>d.serial===serial && d.online))throw Error();
            const first=!output.querySelector?.('dl');
            output.innerHTML=prepRecordingHtml(facts, device.name || serial);
            if(first && host.contains?.(document.activeElement))host.scrollIntoView({block:'nearest'});
        } catch {
            if(current())output.textContent=t('prep.capture_offline');
        }
    };
    host.ontoggle=refresh;
    return refresh;
}

// A self-contained rehearsal. No device, request or stored preparation state.
function prepLabMount(host,active) {
    if (window.FARM_LAB_DEMO!==true || !host) return;
    host.innerHTML=`<summary>Демо · Расширенные права</summary>
      <div class="prep-lab-body">
        <p>Учебный телефон · 12 файлов. Симуляция root не меняет права или данные на устройствах.</p>
        <label><input id="labAvailable" type="checkbox" checked>Модель поддерживается</label>
        <label><input id="labBackup" type="checkbox" checked>Сделать резервную копию</label>
        <progress id="labProgress" value="0" max="4" aria-label="Этапы симуляции"></progress>
        <p role="status" id="labResult"></p>
        <details id="labReport"><summary>Системный журнал</summary>
          <p role="status" id="labAccess"></p></details>
        <div><button id="labStart" class="primary">Начать симуляцию</button><button id="labReset">Сбросить</button></div>
      </div>`;
    const available=$('labAvailable'),backup=$('labBackup'),progress=$('labProgress');
    const start=$('labStart'),reset=$('labReset'),result=$('labResult');
    const report=$('labReport'),access=$('labAccess');
    let timer;
    function updateAccess(granted) {
        access.textContent=granted?
            'Демо · Доступ открыт. Последнее событие — перезапуск. Запущено системных служб · 24. Ошибок · 0.':
            'Демо · Доступ закрыт. Для просмотра нужен root.';
    }
    function describe() {
        result.textContent=!available.checked?'Проверим, что произойдёт при отказе.':
            backup.checked?'После сброса вернём файлы из копии.':'Без копии при сбросе все 12 файлов будут потеряны.';
        result.classList.toggle('warn',available.checked && !backup.checked);
    }
    function clear() {
        clearTimeout(timer);
        available.disabled=backup.disabled=start.disabled=false;
        available.checked=backup.checked=true;
        progress.value=0;
        progress.max=4;
        report.open=false;
        updateAccess(false);
        reset.disabled=true;
        describe();
    }
    start.onclick=()=>{
        if (!active() || !host.open || start.disabled || window.FARM_LAB_DEMO!==true) return;
        available.disabled=backup.disabled=start.disabled=true;
        reset.disabled=false;
        const steps=available.checked?[
            'Проверяем совместимость…',
            backup.checked?'Сохранено в копии 12 из 12 файлов.':'Копия пропущена.',
            'Виртуальный сброс. Файлов на телефоне · 0.',
            backup.checked?'Демо завершено. Права доступны, из копии возвращены все 12 файлов.':
                'Демо завершено. Права доступны. Потеряно 12 файлов, копии нет.'
        ]:['Проверяем совместимость…','Права недоступны на этой модели. Сброс отменён, все 12 файлов на месте.'];
        progress.max=steps.length;
        function tick() {
            if (!active() || !host.open || window.FARM_LAB_DEMO!==true) return;
            result.textContent=steps[progress.value];
            progress.value++;
            if (progress.value===steps.length) updateAccess(available.checked);
            if (progress.value<steps.length) timer=setTimeout(tick,850);
        }
        tick();
    };
    available.onchange=backup.onchange=()=>{reset.disabled=false;describe();};
    reset.onclick=clear;
    host.ontoggle=()=>{
        if (!active()) return;
        $('prepSession').classList.toggle('lab-open',host.open);
        if (!host.open) clear();
    };
    clear();
}

function prepareSession(serials, {handoff=false}={}) {
    const devices = new Map(S.devices.map(d => [d.serial,d]));
    const targets = [...new Set(serials)].map(serial=>({serial,name:devices.get(serial)?.name || serial}));
    let profile='shoot', busy=false, page=0, onlyProblems=false, query='';
    const results=new Map(), expanded=new Map();
    $('mTitle').textContent=targets.length===1?'Подготовить телефон':'Подготовить телефоны';
    modalSheet('prep-sheet');
    $('mBody').innerHTML=`<div id="prepSession">
      <label class="prep-mode"><span id="prepModeTitle"></span>
        <select id="prepMode">
          <option value="shoot">Съёмка</option>
          <option id="prepRecord" value="record"></option>
          <option value="run">Прогон</option>
        </select>
      </label>
      <p id="prepHint"></p>
      <p id="prepProgress" role="status"></p>
      <div class="prep-filter" ${targets.length<9?'hidden':''}>
      <input id="prepFind" type="search" aria-label="Найти телефон" placeholder="Найти телефон">
      <label><input id="prepOnly" type="checkbox">Требуют внимания</label></div>
      <div id="prepRows"></div>
      <div class="prep-pages"><button class="sm" id="prepPrev" aria-label="Назад">${recIcon('left')}</button>
      <small id="prepRange"></small><button class="sm" id="prepNext" aria-label="Вперёд">${recIcon('right')}</button></div>
      <small id="prepUndoHint" hidden>Вернуть настройки можно до переподключения или перезапуска сервера.</small>
      ${targets.length===1?'<details id="prepRecording"></details>':''}
      ${window.FARM_LAB_DEMO===true?'<details id="prepLab"></details>':''}
      </div>`;
    $('mActs').innerHTML=`<button id="prepRestore" hidden>Вернуть</button><button id="prepRead" class="primary">Проверить</button>
      <button class="primary" id="prepApply" hidden>Применить</button><button id="prepNextStep" class="primary" hidden></button>`;
    const box=$('prepSession');
    const active=()=>box===$('prepSession') && $('modal').classList.contains('on');
    const mode=box.querySelector?.('#prepMode');
    if(mode){
        $('prepModeTitle').textContent=t('prep.profile');
        $('prepRecord').textContent=t('prep.record');
    }
    const recording=box.querySelector?.('#prepRecording');
    const refreshRecording=recording && prepRecordingMount(recording,targets[0].serial,active,()=>busy);
    if(window.FARM_LAB_DEMO===true)prepLabMount($('prepLab'),active);
    const eligible=(action)=>targets.filter(t=>{
        const result=results.get(t.serial);
        if(action==='restore')return !!result?.restore;
        if(action==='apply')return prepState(result)==='change' && !!result.token;
        return true;
    });
    function ready() {
        return targets.filter(t=>prepState(results.get(t.serial))==='ready').map(t=>t.serial);
    }
    function fieldName(key){
        return key==='show_touches'?t('prep.capture_touches'):PREP_FIELDS[key]||key;
    }
    function renderRows() {
        const list=targets.filter(t=>(!onlyProblems || ['error','change'].includes(prepState(results.get(t.serial)))) &&
            (!query || [t.name,t.serial].some(x=>x.toLowerCase().includes(query))));
        const size=10;
        page=Math.min(Math.max(0,page),Math.max(0,Math.ceil(list.length/size)-1));
        const start=page*size;
        $('prepPrev').parentElement.hidden=list.length<=size;
        $('prepPrev').disabled=!page;
        $('prepNext').disabled=start+size>=list.length;
        $('prepRange').textContent=(start+1)+'–'+Math.min(start+size,list.length)+' из '+list.length;
        const rows=$('prepRows');
        // Remember each device independently across filters, pagination and refresh.
        for(const row of rows.querySelectorAll('details[data-prep-key]'))expanded.set(row.dataset.prepKey,row.open);
        const html=list.slice(start,start+size).map(t=>{
            const result=results.get(t.serial),state=prepState(result);
            const labels={change:'Не настроен',error:'Пропущен',pending:'Не проверен',ready:'Совпадает',restored:'Возвращено'};
            if(state==='ready' && result.action==='apply')labels.ready='Применено';
            const status=state==='error' && !result?.error?'Нужна проверка':labels[state];
            const oneSetting=profile==='record' && state!=='error';
            const title=`<strong>${esc(t.name)}</strong>${targets.length===1 && result ? '' : `<small>${status}</small>`}`;
            if (!result) return `<div class="prep-row">${title}</div>`;
            const open=expanded.get(t.serial) ?? (targets.length===1);
            return `<details ${open?'open':''} data-prep-key="${esc(t.serial)}" data-state="${state}"><summary>${title}</summary>
              ${targets.length>1?'<small>'+esc(t.serial)+'</small>':''}
              ${result.error?`<p>${esc(result.error)}</p>`:result.rows.map(r=>`<div class="prep-field" data-status="${oneSetting?'single':esc(r.status)}">
                <span>${esc(fieldName(r.key))}</span><span>${esc(prepValue(r.key,r.before))}${r.status!=='same' && r.status!=='unknown'?' → '+esc(prepValue(r.key,r.after)):''}</span>
                ${oneSetting||r.status==='change'?'':'<small>'+esc(PREP_ERRORS[r.status]||'Уточните')+'</small>'}</div>`).join('')}
              ${result.restore&&targets.length>1?'<small>Доступен возврат настроек.</small>':''}</details>`;
        }).join('') || '<p>Совпадений нет. Измените поиск или снимите фильтр.</p>';
        if(rows._prepHtml===html)return;
        const focused=rows.querySelector?.('summary:focus')?.parentElement?.dataset.prepKey;
        const top=$('mBody').scrollTop;
        rows.innerHTML=html;
        rows._prepHtml=html;
        if(focused)for(const row of rows.querySelectorAll('details[data-prep-key]')){
            if(row.dataset.prepKey===focused)row.querySelector('summary').focus({preventScroll:true});
        }
        $('mBody').scrollTop=top;
    }
    function render() {
        const changes=eligible('apply').length,restore=eligible('restore').length;
        const errors=targets.filter(t=>prepState(results.get(t.serial))==='error').length;
        if(mode)mode.disabled=busy;
        const record=profile==='record';
        if($('prepLab')) $('prepLab').hidden=record;
        $('prepHint').textContent=record?t('prep.record_hint'):'Экран активен 30 минут, на зарядке постоянно.'+
            (profile==='run'?' Отключим анимации.':'');
        $('prepUndoHint').hidden=!changes&&!restore;
        const configured=ready().length;
        const proceed=!record && handoff && !busy && !changes && configured>0;
        const restored=targets.filter(t=>prepState(results.get(t.serial))==='restored').length;
        let text=results.size ? [
            configured||!restored?'Подготовлено '+configured+' из '+targets.length:'',
            restored?'Настройки возвращены · '+restored:'',
            changes ? 'Нужны изменения · '+changes:'',
            errors ? 'С замечаниями · '+errors:''].filter(Boolean).join(' · ')
            : 'Выбрано телефонов · '+targets.length+'. Проверка не меняет настройки.';
        if(targets.length===1 && results.size) {
            const result=results.get(targets[0].serial);
            if(changes) text='Изменения · '+result.rows.filter(r=>r.status==='change').length;
            else if(restored) text='Исходные настройки возвращены';
            else if(configured) text=record?(restore?t('prep.record_ready'):t('prep.already')):profile==='shoot'?'Телефон готов к съёмке':'Телефон готов к прогону';
            else if(errors) text=record&&!result.error?t('prep.record_check'):'Проверьте телефон перед продолжением';
        }
        $('prepProgress').textContent=text;
        $('prepNextStep').hidden=!proceed;
        $('prepNextStep').textContent=targets.length===1 && profile==='shoot'
            ? (window.REC?.edit || window.REC?.teach ? 'К редактору':'Записать сценарий')
            : S.scenarios.length ? 'К запуску · '+configured : 'К шаблонам';
        $('prepRead').hidden=record&&!errors&&(!!restore || targets.length===1&&!!changes);
        $('prepRead').className=changes||proceed?'':'primary';
        $('prepRead').textContent=results.size?'Обновить':'Проверить';
        $('prepApply').hidden=!changes;
        $('prepApply').textContent=record?t('prep.record_apply')+(targets.length>1?' · '+changes:''):targets.length===1?'Применить':'Применить · '+changes;
        $('prepRestore').hidden=!restore;
        $('prepRestore').className=record&&restore&&!changes&&!errors?'primary':'';
        $('prepRestore').textContent=targets.length===1?(record?t('prep.record_restore'):'Вернуть настройки'):'Вернуть · '+restore;
        renderRows();
    }
    async function run(action) {
        if (busy || !active()) return;
        const batch=eligible(action);
        if (!batch.length) return;
        const names=action==='preview'?'':batch.slice(0,4).map(t=>t.name).join(', ')+(batch.length>4?' и ещё '+(batch.length-4):'');
        if (action!=='preview' && !confirm((action==='restore'
            ?profile==='record'?t('prep.record_undo'):t('prep.record_settings')
            :profile==='record'?t('prep.record_confirmation'):'Применить профиль «'+(profile==='run'?'Прогон':'Съёмка')+'»?')+'\n'+names+((query||onlyProblems)?'\nПоиск не ограничивает группу.':'')))return;
        // Leave the previous preview visible while the next one is pending.
        busy=true;
        render();
        $('mActs').querySelectorAll('button').forEach(b=>b.disabled=true);
        let done=0,next=0;
        const progress=()=>$('prepProgress').textContent=batch.length===1?
            ({preview:'Проверяем настройки…',apply:'Применяем настройки…',restore:'Возвращаем настройки…'})[action]:
            ({preview:'Проверено',apply:'Обработано',restore:'Обработано'})[action]+
            ' — '+done+' из '+batch.length+'. Закройте окно, чтобы остановить очередь.';
        progress();
        async function worker(){
            while(active() && next<batch.length){
                const t=batch[next++],old=results.get(t.serial);
                try {
                    const blocked=prepBlocked(S.devices.find(d=>d.serial===t.serial));
                    if(blocked)throw Error(blocked);
                    const path='/api/devices/'+encodeURIComponent(t.serial)+'/preparation';
                    const reply=action==='preview'?await api(path+'?profile='+profile,{cache:'no-store'}):
                        await post(path,{action,profile,token:action==='restore'?old.restore:old.token});
                    if(!Array.isArray(reply?.rows)||!reply.rows.length)throw Error('Нет данных. Обновите сервер фермы.');
                    results.set(t.serial,{...reply,action});
                } catch(e) {results.set(t.serial,{error:e.message||'Нет ответа.'});}
                if(!active())return;
                done++;
                progress();
            }
        }
        await Promise.all(Array.from({length:Math.min(3,batch.length)},worker));
        if(!active())return;
        busy=false;
        if(recording?.open)refreshRecording();
        $('mActs').querySelectorAll('button').forEach(b=>b.disabled=false);
        render();
    }
    if(mode)mode.onchange=()=>{
        if(busy||profile===mode.value)return;
        profile=mode.value; results.clear(); page=0;onlyProblems=$('prepOnly').checked=false;render();
        if ((handoff||profile==='record') && targets.length===1) run('preview');
    };
    $('prepOnly').onchange=e=>{onlyProblems=e.target.checked; page=0;renderRows();};
    $('prepFind').oninput=e=>{query=e.target.value.toLowerCase().trim();page=0;renderRows();};
    $('prepPrev').onclick=()=>{page--;renderRows();};
    $('prepNext').onclick=()=>{page++;renderRows();};
    $('prepRead').onclick=()=>run('preview');
    $('prepApply').onclick=()=>run('apply');
    $('prepRestore').onclick=()=>run('restore');
    $('prepNextStep').onclick=()=>{
        if(!active() || busy || !handoff || profile==='record')return;
        const serials=ready();
        if(!serials.length || eligible('apply').length || serials.some(serial=>prepBlocked(S.devices.find(d=>d.serial===serial)))){
            toast('Состояние телефонов изменилось. Повторите проверку.', 'bad');
            return;
        }
        closeModal();
        if(targets.length===1 && profile==='shoot'){
            openDevice(serials[0]);
            if(S.view==='device' && S.active===serials[0] && !$('modal').classList.contains('on'))recBegin();
        } else if (S.scenarios.length) {
            openRunDialog({serials});
        } else showView('gallery');
    };
    render();openModal();
    if (handoff && targets.length===1) run('preview');
}
