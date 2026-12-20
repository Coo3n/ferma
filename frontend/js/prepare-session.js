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
    if (v==='null') return t('prep.record_default');
    if (key === 'show_touches') return v==='1'?t('prep.capture_on'):t('prep.capture_off');
    if (key === 'screen_off_timeout' && Number(v)>86400000) return t('prep.no_timeout');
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

/* Each selection belongs to this preview, including on return from the lab. */
function prepAppState(info, pkg) {
    if (!pkg) return '';
    if (info?.versions && Object.hasOwn(info.versions,pkg)) return 'installed';
    return info?.complete === true && info.versions ? 'not_installed' : 'no_inventory';
}
function prepStatusText(status) {
    if(status==='installed')return t('prep.installed');
    if(status==='not_installed')return t('prep.not_installed');
    return t('prep.no_inventory');
}
function prepHubMount(host, targets, results, active, picked, back, refresh, center) {
    const apps=$('prepApps'), summary=$('prepOverview'), single=targets.length===1;
    const diagnostics=new Map();
    const label=pkg=>({'com.wildberries.ru.dev':'WB Dev','com.wildberries.ru':'Wildberries'}[pkg] || appLabel(pkg));
    const data=serial=>results.get(serial)?.inspection;
    let selected=picked, lastList='', checking=false, generation=0;
    function populate(){
        const names=new Set();
        for(const row of targets){
            const info=data(row.serial);
            for(const pkg of info?.visible || []) names.add(pkg);
            if(info?.current)names.add(info.current);
        }
        const current=data(targets[0]?.serial)?.current;
        const common=current && targets.every(row=>data(row.serial)?.current===current) ? current : '';
        if(selected==null && names.size)selected=common || '';
        if(selected)names.add(selected);
        const list=appDistinct([...names].map(pkg=>({package:pkg,label:label(pkg)})))
            .sort((a,b)=>a.package===common?-1:b.package===common?1:a.label.localeCompare(b.label,'ru'));
        const options='<option value="">'+esc(t('prep.any'))+'</option>'+list.map(row=>
            '<option value="'+esc(row.package)+'">'+esc(row.label)+(row.package===common?' · '+esc(t('prep.current')):'')+'</option>').join('');
        if(options!==lastList){apps.innerHTML=lastList=options;}
        apps.value=selected || '';
        apps.title=selected || '';
        apps.disabled=!list.length;
        $('prepNoApps').hidden=!!list.length || !results.size;
    }
    function issue(serial){
        const d=S.devices.find(row=>row.serial===serial);
        if(d?.lab_state_error)return t('zone.failure');
        if(d?.lab_only)return t('zone.isolated');
        if(!results.has(serial))return '';
        const status=prepAppState(data(serial),selected);
        return status && status!=='installed'?prepStatusText(status):'';
    }
    function version(serial){return data(serial)?.versions?.[selected];}
    function context(serials){
        if(!selected)return null;
        const versions=new Set(serials.map(version));
        return {serials:[...serials],package:selected,label:label(selected),version:versions.size===1?version(serials[0]):null};
    }
    function card(row){
        const d=S.devices.find(item=>item.serial===row.serial), info=data(row.serial), result=results.get(row.serial);
        if(!result || !d)return '';
        const status=prepAppState(info,selected), code=version(row.serial);
        const health=[Number.isFinite(d.battery)?d.battery+'%':'',Number.isFinite(d.temperature)?d.temperature+' °C':'',
            Number.isFinite(info?.free_gb)?t('prep.disk',{n:info.free_gb.toLocaleString('ru-RU',{maximumFractionDigits:1})}):''].filter(Boolean);
        const rights=info?.shell_root===true?t('zone.root'):info?.shell_root===false?t('prep.basic'):t('prep.no_root_info');
        const line=(icon,name,value,action='',warn=false)=>`<${action?'button type="button"':'div'} class="prep-line${warn?' prep-warn':''}" ${action?'data-prep-action="'+action+'"':''}>
           ${recIcon(icon)}<span>${esc(name)}</span><small>${esc(value)}</small>${action?recIcon('right'):''}</${action?'button':'div'}>`;
        if(center && single){
            if(!result.inspection)return '';
            if(typeof info?.shell_root==='boolean')center.access={serial:row.serial,rights};
            const summary=center.report?.serial===row.serial?center.report:null;
            const observation=summary && t('center.checks',{n:summary.measured,total:summary.total});
            return `<section class="prep-snapshot center-status" data-phone="${esc(row.serial)}">
                ${selected?line('phone',label(selected),[prepStatusText(status),code?t('prep.version',{n:code}):''].filter(Boolean).join(' · '),'',status!=='installed'):''}
                ${line('shield',rights,health.join(' · ') || t('prep.no_root_info'),'',d.lab_only || info?.free_gb<1)}
                ${summary?line('sliders',observation,summary.attention?t('center.attention',{n:summary.attention}):summary.time,'inspect',!!summary.attention):''}
            </section>`;
        }
        const details=diagnostics.get(row.serial);
        return `<section class="prep-snapshot" data-phone="${esc(row.serial)}">
            ${selected?line('phone',label(selected),[prepStatusText(status),code?t('prep.version',{n:code}):''].filter(Boolean).join(' · '),'',status!=='installed'):''}
            ${line('shield',t('prep.device_health'),health.join(' · ') || t('prep.full'),'inspect',Number.isFinite(info?.free_gb) && info.free_gb<1)}
            ${details?'<div class="prep-diagnosis" role="status">'+details+'</div>':''}
            ${line('sliders',t('prep.lab_link'),[d.lab_only?t('prep.lab_status'):'',rights].filter(Boolean).join(' · '),'lab',d.lab_only)}
        </section>`;
    }
    function draw(){
        if(center){
            center.pkg=selected;
            center.label=selected?label(selected):'';
        }
        summary.innerHTML=single?card(targets[0]):'';
        $('prepPackage').textContent=selected || '';
        $('prepPackage').hidden=!selected;
    }
    apps.onchange=()=>{if(!checking && active()){selected=apps.value; refresh();}};
    host.onclick=async event=>{
        const trigger=event.target.closest('[data-prep-action]');
        if(!trigger || checking || !active())return;
        const serial=trigger.closest('[data-phone]').dataset.phone;
        if(!targets.some(row=>row.serial===serial))return;
        if(center)return center.show(trigger.dataset.prepAction==='lab'?'lab':'inspect',serial);
        if(trigger.dataset.prepAction==='lab'){
            shiftWorkspace('lab',serial,false,()=>back(selected));
            return;
        }
        const owner=trigger.closest('.prep-snapshot'), own=generation;
        if(diagnostics.has(serial)){
            diagnostics.delete(serial); owner.querySelector('.prep-diagnosis')?.remove(); return;
        }
        const panel=document.createElement('div');
        panel.className='prep-diagnosis';panel.setAttribute('role','status');
        trigger.after(panel);
        panel.textContent=t('prep.wait');trigger.disabled=true;
        let html;
        try{
            const report=await api('/api/devices/'+encodeURIComponent(serial)+'/diagnostics',{cache:'no-store'});
            if(!Array.isArray(report?.checks)||!report.checks.length)throw Error();
            const notes=report.checks.filter(row=>row.status==='attention');
            html='<strong>'+esc(notes.length?t('prep.warn_count',{n:notes.length}):ddCheckCount(report.checks.length))+'</strong>'+
                '<div class="dd-groups">'+[...notes,...report.checks.filter(row=>row.status!=='attention')].map(ddCheckHtml).join('')+'</div>';
        }catch{html=esc(t('prep.inspect_error'));}
        if(!active() || own!==generation || !owner.isConnected)return;
        diagnostics.set(serial,html);panel.innerHTML=html;trigger.disabled=false;
    };
    return {issue,context,card,update(enabled,busy){
        checking=busy;
        $('prepAppLabel').hidden=!enabled;
        summary.hidden=!enabled;
        if(busy){apps.disabled=true;generation++;diagnostics.clear();}
        if(!enabled){
            $('prepPackage').hidden=$('prepNoApps').hidden=true;
            return;
        }
        if(busy)return;
        populate();draw();
    }};
}

function prepareSession(serials, {handoff=false, pickedApp=null, center=null}={}) {
    const devices = new Map(S.devices.map(d => [d.serial,d]));
    const targets = [...new Set(serials)].map(serial=>({serial,name:devices.get(serial)?.name || serial}));
    const integrated=handoff && window.FARM_LAB_DEMO!==true && typeof appDistinct==='function' && serials.length>0;
    let profile=integrated?center?.profile || 'run':'shoot', busy=false, page=0, onlyProblems=false, query='';
    const results=new Map(), expanded=new Map();
    $('mTitle').textContent=integrated?t('prep.hub'):targets.length===1?'Подготовить телефон':'Подготовить телефоны';
    modalSheet('prep-sheet');
    $('mBody').innerHTML=`<div id="prepSession">
      <div class="prep-fields"><label class="prep-mode"><span id="prepModeTitle"></span>
        <select id="prepMode">
          <option value="shoot">Съёмка</option>
          <option id="prepRecord" value="record"></option>
          <option value="run">Прогон</option>
        </select>
      </label>
      ${integrated?`<label class="prep-mode" id="prepAppLabel"><span>${esc(t('prep.target'))}</span>
        <select id="prepApps" disabled><option>${esc(t('prep.wait'))}</option></select></label>`:''}</div>
      ${integrated?`<div id="prepOverview"></div>
        <small id="prepPackage" hidden></small><small id="prepNoApps" hidden>${esc(t('prep.no_apps'))}</small>`:''}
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
    const hub=integrated?prepHubMount(box,targets,results,active,pickedApp,
        pkg=>prepareSession(targets.map(row=>row.serial),{handoff:true,pickedApp:pkg}),()=>{page=0;render();},center):null;
    const runMode=()=>hub && profile==='run';
    const issue=serial=>runMode()?hub.issue(serial):'';
    if(mode){
        mode.value=profile;
        $('prepModeTitle').textContent=t('prep.profile');
        $('prepRecord').textContent=t('prep.record');
    }
    const recording=box.querySelector?.('#prepRecording');
    const refreshRecording=recording && prepRecordingMount(recording,targets[0].serial,active,()=>busy);
    if(window.FARM_LAB_DEMO===true)prepLabMount($('prepLab'),active);
    const eligible=(action)=>targets.filter(t=>{
        const result=results.get(t.serial);
        if(action==='restore')return !!result?.restore;
        if(action==='apply')return !issue(t.serial) && prepState(result)==='change' && !!result.token;
        return true;
    });
    function withoutChanges() {
        // Only a valid preview with an optional settings change can be skipped.
        const allowed=new Set([...ready(), ...eligible('apply').map(row=>row.serial)]);
        return targets.filter(row=>allowed.has(row.serial)).map(row=>row.serial);
    }
    function ready() {
        return targets.filter(t=>!issue(t.serial) && prepState(results.get(t.serial))==='ready').map(t=>t.serial);
    }
    function fieldName(key){
        return key==='show_touches'?t('prep.capture_touches'):PREP_FIELDS[key]||key;
    }
    function renderRows() {
        const list=targets.filter(t=>(!onlyProblems || issue(t.serial) || ['error','change'].includes(prepState(results.get(t.serial)))) &&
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
        const html=list.slice(start,start+size).map(item=>{
            const result=results.get(item.serial),state=prepState(result);
            const labels={change:'Не настроен',error:'Пропущен',pending:'Не проверен',ready:'Совпадает',restored:'Возвращено'};
            if(state==='ready' && result.action==='apply')labels.ready='Применено';
            if(center && runMode()) labels.change=t('center.optional');
            const status=issue(item.serial) || (state==='error' && !result?.error?'Нужна проверка':labels[state]);
            const oneSetting=profile==='record' && state!=='error';
            const title=`<strong>${esc(center && targets.length===1 && result ? t('center.settings') : item.name)}</strong>${targets.length===1 && result ? (center && runMode() && state==='change' ? `<small>${esc(t('prep.changes',{n:result.rows.filter(r=>r.status==='change').length}))}</small>` : '') : `<small>${esc(status)}</small>`}`;
            if (!result) return `<div class="prep-row">${title}</div>`;
            const open=expanded.get(item.serial) ?? (targets.length===1 && (!runMode() || state==='error'));
            return `<details ${open?'open':''} data-prep-key="${esc(item.serial)}" data-state="${issue(item.serial)?'error':state}"><summary>${title}</summary>
              ${targets.length>1?'<small>'+esc(item.serial)+'</small>':''}
              ${runMode() && targets.length>1?hub.card(item):''}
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
        hub?.update(profile==='run',busy);
        if(hub){
            if(recording)recording.hidden=!!runMode();
            $('prepSession').classList.toggle('prep-run',!!runMode());
            $('prepHint').hidden=!!runMode() && targets.length===1;
        }
        const changes=eligible('apply').length,restore=eligible('restore').length;
        const errors=targets.filter(t=>issue(t.serial)||prepState(results.get(t.serial))==='error').length;
        if(mode)mode.disabled=busy;
        const record=profile==='record';
        if($('prepLab')) $('prepLab').hidden=record;
        $('prepHint').textContent=record?t('prep.record_hint'):'Экран активен 30 минут, на зарядке постоянно.'+
            (profile==='run'?' Отключим анимации.':'');
        $('prepUndoHint').hidden=!changes&&!restore;
        const configured=ready().length;
        const optional=runMode() && !busy && changes>0;
        const proceed=!record && handoff && !busy && !changes && configured>0;
        const restored=targets.filter(t=>prepState(results.get(t.serial))==='restored').length;
        let text=results.size ? [
            configured||!restored?'Подготовлено '+configured+' из '+targets.length:'',
            restored?'Настройки возвращены · '+restored:'',
            changes ? (runMode()?t('prep.suggested',{n:changes}):'Нужны изменения · '+changes):'',
            errors ? 'С замечаниями · '+errors:''].filter(Boolean).join(' · ')
            : 'Выбрано телефонов · '+targets.length+'. Проверка не меняет настройки.';
        if(targets.length===1 && results.size) {
            const result=results.get(targets[0].serial);
            if(issue(targets[0].serial))text=issue(targets[0].serial);
            else if(changes && runMode())text=t('prep.changes',{n:result.rows.filter(r=>r.status==='change').length});
            else if(changes) text='Изменения · '+result.rows.filter(r=>r.status==='change').length;
            else if(restored) text='Исходные настройки возвращены';
            else if(configured) text=record?(restore?t('prep.record_ready'):t('prep.already')):profile==='shoot'?'Телефон готов к съёмке':'Телефон готов к прогону';
            else if(errors) text=record&&!result.error?t('prep.record_check'):'Проверьте телефон перед продолжением';
        }
        if(runMode() && !results.size)text=t('prep.preview_only');
        $('prepProgress').textContent=text;
        $('prepProgress').hidden=!!(center && runMode() && targets.length===1 && !busy && changes);
        $('prepNextStep').hidden=!proceed && !optional;
        $('prepNextStep').className=optional?'ghost':'primary';
        $('prepNextStep').textContent=optional?(targets.length===1?t('prep.unchanged')
            :t('prep.optional_group',{n:withoutChanges().length,total:targets.length})):targets.length===1 && profile==='shoot'
            ? (window.REC?.edit || window.REC?.teach ? 'К редактору':'Записать сценарий')
            : S.scenarios.length ? 'К запуску · '+configured : 'К шаблонам';
        $('prepRead').hidden=!!optional && targets.length===1 || record&&!errors&&(!!restore || targets.length===1&&!!changes);
        $('prepRead').className=changes||proceed?'':'primary';
        $('prepRead').textContent=results.size?'Обновить':'Проверить';
        $('prepApply').hidden=!changes;
        $('prepApply').textContent=record?t('prep.record_apply')+(targets.length>1?' · '+changes:''):targets.length===1?'Применить':'Применить · '+changes;
        if(center && optional){
            $('prepNextStep').className='primary';
            if(targets.length===1)$('prepNextStep').textContent=t('center.prep_action');
            $('prepApply').className='';
            $('prepApply').textContent=t('center.apply')+(targets.length>1?' · '+changes:'');
        }else $('prepApply').className='primary';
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
        if(center)center.writing=action!=='preview';
        render();
        $('prepProgress').hidden=false;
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
                    const device=S.devices.find(d=>d.serial===t.serial);
                    const allowLabPreview=runMode() && action==='preview' && device?.lab_only && !device.lab_state_error;
                    const blocked=prepBlocked(allowLabPreview?{...device,start_block_reason:''}:device);
                    if(blocked)throw Error(blocked);
                    const path='/api/devices/'+encodeURIComponent(t.serial)+'/preparation';
                    const reply=action==='preview'?await api(path+'?profile='+profile+(runMode()?'&inspect_run=true':''),{cache:'no-store'}):
                        await post(path,{action,profile,token:action==='restore'?old.restore:old.token});
                    if(!Array.isArray(reply?.rows)||!reply.rows.length)throw Error('Нет данных. Обновите сервер фермы.');
                    results.set(t.serial,{inspection:action==='preview'?null:old?.inspection,...reply,action});
                } catch(e) {results.set(t.serial,{error:e.message||'Нет ответа.'});}
                if(!active())return;
                done++;
                progress();
            }
        }
        await Promise.all(Array.from({length:Math.min(3,batch.length)},worker));
        // A poll during preparation can capture our own busy_action lease.
        // Supersede even an in-flight poll before enabling the handoff.
        if(active() && handoff && profile!=='record' && action!=='restore' && typeof pollDevices==='function'){
            await pollDevices();
        }
        if(!active())return;
        busy=false;
        if(center)center.writing=false;
        if(recording?.open && !recording.hidden)refreshRecording();
        $('mActs').querySelectorAll('button').forEach(b=>b.disabled=false);
        render();
    }
    if(mode)mode.onchange=()=>{
        if(busy||profile===mode.value)return;
        profile=mode.value;
        if(center) center.profile=profile;
        results.clear(); if(recording)recording.open=false; page=0;onlyProblems=$('prepOnly').checked=false;render();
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
        const optional=runMode() && eligible('apply').length>0;
        const serials=optional?withoutChanges():ready();
        if(!serials.length || (!optional && eligible('apply').length) || serials.some(serial=>prepBlocked(S.devices.find(d=>d.serial===serial)))){
            toast('Состояние телефонов изменилось. Повторите проверку.', 'bad');
            return;
        }
        closeModal();
        if(targets.length===1 && profile==='shoot'){
            openDevice(serials[0]);
            if(S.view==='device' && S.active===serials[0] && !$('modal').classList.contains('on'))recBegin();
        } else if (S.scenarios.length) {
            const preparedApp=runMode()?hub.context(serials):null;
            const onPrepare=()=>center?center.show('prepare'):prepareSession(targets.map(row=>row.serial),{
                handoff:true,pickedApp:preparedApp?.package || ''
            });
            openRunDialog({serials,...(runMode()?{preparedApp,onPrepare}:{})});
        } else showView('gallery');
    };
    if(center)center.mount('prepare',box,()=>!center.writing);
    render();openModal();
    if (handoff && (targets.length===1 || integrated && targets.length<=8)) run('preview');
}
