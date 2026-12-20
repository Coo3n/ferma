'use strict';

// ADB observations are scoped to a phone. They do not prove account state.
function shiftSnapshot(accounts,devices,dirty,observations){
    const phones=new Map(devices.map(d=>[d.serial,d]));
    const targets=new Set(), bindings=new Map();
    const binding=a=>JSON.stringify([a.platform,(a.platform_name || '').toLowerCase(),a.serial]);
    for(const a of accounts)if(a.serial)bindings.set(binding(a),(bindings.get(binding(a))||0)+1);
    const rows=accounts.map(a=>{
        const phone=phones.get(a.serial), notes=[];
        if(dirty.has(a.id))notes.push('Есть несохранённые правки');
        if(a.status!=='active')notes.push(({login:'Нужен вход',new:'Новый профиль',banned:'Есть ограничение'})[a.status]||'Уточните статус');
        if(a.serial&&bindings.get(binding(a))>1)notes.push('Несколько профилей одной сети на телефоне');
        if(!a.serial)notes.push('Телефон не назначен');
        else if(!phone)notes.push('Нет данных телефона');
        else if(phone.lab_state_error)notes.push(t('zone.failure'));
        else if(phone.lab_only)notes.push(t('zone.isolated'));
        else if(!phone.online)notes.push('Телефон не в сети');
        else if(phone.enabled===false)notes.push('Телефон выключен в ферме');
        else if(phone.busy_job||phone.busy_action)notes.push('Идёт другое задание');
        else if(phone.available===false||phone.rest||phone.power_observation_error)notes.push('Телефон временно недоступен');
        else targets.add(a.serial);
        const reading=observations?.get(a.serial);
        const info=reading && ['measured','partial'].includes(reading.status)?reading.report:null;
        const lab=info?.adb_shell_root===true || info?.su_present===true;
        let adb='';
        if(info?.adb_shell_root===true)adb='ADB shell с root';
        else if(info?.su_present===true)adb='Найден su, доступ неизвестен';
        else if(info?.adb_shell_root===false&&info?.su_present===false)adb='Обычная сессия ADB';
        else if(observations&&targets.has(a.serial))adb='Права ADB неизвестны';
        if(lab || (observations && targets.has(a.serial) && !(info?.adb_shell_root===false && info?.su_present===false)))notes.push(adb);
        return {id:a.id,login:a.login,platform:a.platform,platform_name:a.platform_name,avatar:a.avatar,device:phone?.name||a.serial||'',serial:a.serial,notes,lab,adb};
    });
    rows.sort((a,b)=>Number(!!b.notes.length)-Number(!!a.notes.length));
    return {rows,targets:[...targets]};
}
function accountShiftOpen(){
    modalSheet('wide','shift-sheet');
    $('mTitle').textContent=t('shift.open');
    $('mBody').innerHTML=`<section class="shift" id="shiftPanel">
      ${shiftTabs('profiles')}
      <div class="shift-nav">
        <select id="shiftNet" aria-label="Площадка"><option value="">${esc(t('shift.filter'))}</option>${accPlatformOptions()}</select>
        <input id="shiftFind" type="search" placeholder="Логин, телефон, причина" aria-label="Найти профиль или проблему">
      </div>
      <div id="shiftStats" role="group" aria-label="Фильтр по состоянию"></div>
      <div id="shiftInfo" role="status">Читаем список профилей…</div>
      <div id="shiftRows"></div>
      <small id="shiftNote">${esc(t('ops.profiles_note'))}</small>
      </section>`;
    $('mActs').innerHTML=`<button class="sm ghost" id="shiftRefresh">${recIcon('refresh')}${esc(t('zone.refresh'))}</button>
      <button class="primary" id="shiftProbe" disabled>${esc(t('shift.check'))}</button>`;
    const panel=$('shiftPanel'), query=$('shiftFind'), net=$('shiftNet');
    const info=$('shiftInfo'), list=$('shiftRows'), stats=$('shiftStats'), probe=$('shiftProbe');
    const current=()=>panel.isConnected && $('modal').classList.contains('on');
    let snapshot,mode='all', accounts=[],devices=[],observations=null, stamp='',seq=0, pending=false;
    const filters={all:[t('shift.count'),()=>true],issues:[t('shift.issues'),r=>r.notes.length],
        lab:[t('shift.lab'),r=>r.lab]};
    function draw(){
        if(!snapshot||pending)return;
        const terms=query.value.toLowerCase().trim().split(/\s+/);
        const rows=snapshot.rows.filter(r=>(!net.value||r.platform===net.value)&&terms.every(q=>
            [r.login,r.device,...r.notes,r.adb,accPlatformLabel(r),r.serial].join(' ').toLowerCase().includes(q)));
        const shown=rows.filter(filters[mode][1]);
        stats.innerHTML=Object.entries(filters).map(([k,[name,f]])=>`<button type="button" class="ghost" data-kind="${k}" aria-pressed="${k===mode}"
            ${k==='lab'&&!observations?'disabled':''}>
            <strong>${k==='lab'&&!observations?'—':rows.filter(f).length}</strong>${esc(name)}</button>`).join('');
        info.textContent=stamp;
        list.innerHTML=shown.map((r,i)=>`<button type="button" class="ghost shift-record" data-row="${i}">
          ${accPhoto(r)}<span><b>${esc(r.login)}</b><small>${esc([accPlatformLabel(r),r.device].filter(Boolean).join(' · '))}</small></span>
          <span class="shift-work">${esc(r.serial||'')}</span>
          <span class="shift-why" data-attention="${!!r.notes.length}">${esc(r.notes.join(' · ')||r.adb||'Есть привязка')}</span>${recIcon('right')}</button>`).join('') || `<p>${esc(t('shift.noresults'))}</p>`;
        list.scrollTop=0;
        list.onclick=async ev=>{
            const button=ev.target.closest('[data-row]');if(!button)return;
            const r=shown[Number(button.dataset.row)];
            if(!ACC.items.some(a=>a.id===r.id))await loadAccounts();
            if(!current()||!button.isConnected)return;
            if(!ACC.items.some(a=>a.id===r.id)){info.textContent='Профиль недоступен. Обновите сводку.';return;}
            closeModal();
            if(S.view!=='accounts')showView('accounts');
            if(!accShownRows().some(a=>a.id===r.id))accResetFilters();
            accOpen(r.id,true);
            ACC.rows.get(r.id)?.scrollIntoView?.({block:'nearest'});
        };
    }
    function compute(){
        if(!stamp||pending)return;
        snapshot=shiftSnapshot(accounts,devices,ACC.drafts,observations);
        const n=snapshot.targets.length;
        probe.disabled=pending||!n||n>200;
        probe.textContent=pending?'Проверяем…':t('shift.check')+' · '+n;
        probe.title='Все свободные привязанные телефоны. Только чтение, без запроса root.';
        if(n>200)stamp='За один раз можно проверить до 200 телефонов';
        draw();
    }
    async function refresh(withProbe=false){
        const id=++seq;pending=true;probe.disabled=true;
        if(withProbe)probe.textContent='Проверяем…';
        stats.inert=list.inert=true;
        info.textContent='Обновляем сводку…';
        try{
            const [acc,dev]=await Promise.all([api('/api/accounts'),api('/api/devices')]);
            if(!current()||id!==seq)return;
            if(!acc.length){
                pending=false;
                list.inert=false;
                shiftFirst(panel,true);
                return;
            }
            accounts=acc;devices=dev;observations=null;
            if(mode==='lab'&&!withProbe)mode='all';
            const time=new Date().toLocaleTimeString('ru-RU');
            stamp='Данные на '+time;
            if(withProbe){
                const {targets}=shiftSnapshot(acc,dev,ACC.drafts,null);
                if(targets.length&&targets.length<=200){
                    const data=await post('/api/devices/readiness',{serials:targets,force:false});
                    if(!current()||id!==seq)return;
                    observations=new Map(Object.entries(data.devices||{}));
                    const measured=targets.filter(s=>{
                        const reading=observations.get(s);
                        return ['measured','partial'].includes(reading?.status)&&typeof reading.report?.adb_shell_root==='boolean';
                    }).length;
                    stamp+=' · ADB определён на '+measured+' из '+targets.length+' телефонов · Возможен кэш до 30 с';
                }
            }
            stats.inert=list.inert=false;pending=false;compute();
        }catch{
            if(!current()||id!==seq)return;
            stats.inert=list.inert=false;pending=false;stamp='';snapshot=null;
            info.textContent='Не удалось обновить сводку. Нажмите «Обновить».';
            stats.replaceChildren();list.replaceChildren();
            probe.disabled=true;probe.textContent=t('shift.check');
        }
    }
    stats.onclick=ev=>{
        const b=ev.target.closest('[data-kind]');
        if(!b||b.disabled)return;
        mode=b.dataset.kind;draw();stats.querySelector('[aria-pressed=true]').focus({preventScroll:true});
    };
    query.oninput=net.onchange=draw;
    accPlatformPicker(net);
    query.onkeydown=ev=>{if(ev.key==='Enter')list.querySelector('[data-row]')?.click();};
    $('shiftRefresh').onclick=()=>refresh();
    probe.onclick=()=>refresh(true);
    openModal();refresh();
}
