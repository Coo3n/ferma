'use strict';

window.labWatch = (() => {
    const alerts = {bootloader_locked:'Изменилась блокировка загрузчика',battery:'Мало заряда',temperature:'Достигнут порог температуры',adb_shell_root:'Изменились права ADB',
        su_present:'Изменилось наличие su',release:'Другая версия Android',security_patch:'Другой патч Android'};
    const skipped = {busy:'Телефон занят',offline:'Нет связи',paused:'Проверка на паузе',reconnected:'Изменилось подключение',
        error:'Ошибка чтения',partial:'Неполный замер'};
    const time = sec => new Date(sec*1000).toLocaleString('ru-RU',{day:'numeric',month:'short',hour:'2-digit',minute:'2-digit'});
    function keys(row) {
        return [...new Set([...(Array.isArray(row?.issues)?row.issues:[]),
            ...(Array.isArray(row?.confirmed)?row.confirmed:[])])];
    }
    function attention(row){
        return !!row && (['offline','reconnected','error'].includes(row.status) ||
            keys(row).some(k=>k!=='back_online'));
    }
    function label(k,row){
        const r=row.report;
        if(k==='reboot')return t('watch.reboot');
        if(k==='boot_reset')return t('watch.reset');
        if(k==='oom')return t('watch.oom',{n:row.oom_delta});
        if(k==='ram_pressure')return t('watch.low');
        if(k==='back_online')return t('watch.back');
        if(k==='offline')return skipped.offline;
        if(k==='adb_shell_root'&&typeof r?.adb_shell_root==='boolean')return r.adb_shell_root?t('watch.adb_root'):t('watch.adb_user');
        if(k==='su_present'&&typeof r?.su_present==='boolean')return r.su_present?t('watch.su_added'):t('watch.su_removed');
        return alerts[k];
    }
    function describe(row){
        const codes=keys(row);
        const stable=Array.isArray(row?.confirmed)?row.confirmed:[];
        const findings=codes.filter(k=>!stable.includes(k)).map(k=>label(k,row));
        const repeat=stable.map(k=>label(k,row)).filter(Boolean);
        if(repeat.length)findings.push(t('watch.confirmed',{event:repeat.join(', ')}));
        if(!codes.includes(row?.status))findings.push(skipped[row?.status]);
        return findings.filter(Boolean).join(' · ');
    }
    function advice(row){
        const codes=keys(row);
        if(['error','offline','reconnected'].includes(row.status))return t('watch.network_hint');
        if(codes.includes('oom'))return t('watch.oom_hint');
        if(codes.includes('reboot'))return t('watch.reboot_hint');
        if(codes.includes('boot_reset'))return t('watch.reset_hint');
        if(codes.includes('su_present')||codes.includes('adb_shell_root'))return t('watch.root_hint');
        if(codes.includes('ram_pressure'))return t('watch.ram_hint');
        return '';
    }
    function retryNote(row){
        const retry=row.retry;
        if(!retry || !['partial','error','reconnected'].includes(retry.reason))return '';
        const cause={event:skipped[retry.reason]};
        if(retry.outcome==='recovered')return t('watch.retry_ok',cause);
        if(retry.outcome==='failed')return t('watch.retry_failed',cause);
        if(retry.outcome==='skipped')return t('watch.retry_skipped',cause);
        return '';
    }
    function observation(device,data,reading){
        const last=device.lab_only&&data?.settings.minutes?data.history[0]:null;
        const recorded=last?.devices[device.serial];
        const source=reading||recorded;
        const report=['partial','measured'].includes(source?.status)?source.report:null;
        return {report,stamp:!reading&&report?time(recorded.at||last.at):'',recorded};
    }
    function history(container,device,data){
        if(!device.lab_only || !data)return;
        const samples=data.history.filter(h=>h.devices?.[device.serial]);
        if(!samples.length)return;
        const latest=samples[0].devices[device.serial];
        const hint=advice(latest);
        const runtime=latest.report?.runtime;
        const missing=runtime&&[runtime.uptime_s,runtime.boot_count,runtime.oom_kill].some(v=>v==null);
        const lines=samples.map(h=>{
            const r=h.devices[device.serial], counters=r.report?.runtime;
            const metrics=[r.battery!=null?r.battery+'%':'',r.temperature!=null?r.temperature+' °C':'',
                r.ram_free!=null?t('watch.ram',{n:r.ram_free}):''].filter(Boolean).join(' · ');
            const system=[
                counters?.uptime_s!=null?t('watch.uptime',{n:Math.floor(counters.uptime_s/60)}):'',
                counters?.boot_count!=null?t('watch.boots',{n:counters.boot_count}):'',
                counters?.oom_kill!=null?t('watch.oom_total',{n:counters.oom_kill}):''].filter(Boolean).join(' · ');
            const status=describe(r), retry=retryNote(r);
            const access=[];
            if(typeof r.report?.adb_shell_root==='boolean')access.push(r.report.adb_shell_root?t('watch.root_yes'):t('watch.root_no'));
            if(typeof r.report?.su_present==='boolean')access.push(r.report.su_present?t('watch.su_yes'):t('watch.su_no'));
            if(typeof r.report?.bootloader_locked==='boolean')access.push(r.report.bootloader_locked?'Загрузчик заблокирован':'Загрузчик разблокирован');
            if(r.adb_after_reboot==='unchanged')access.push('После перезагрузки права ADB прежние');
            if(r.adb_after_reboot==='changed')access.push('После перезагрузки права ADB изменились');
            return `<li><time>${esc(time(r.at||h.at))}</time>
              <span class="${attention(r)?'lab-watch-alert':!status&&retry?'lab-watch-recovered':''}">${esc(status||retry||'Замер сохранён')}</span>
              ${status&&retry?'<small>'+esc(retry)+'</small>':''}
              ${access.length?'<small>'+esc(access.join(' · '))+'</small>':''}
              ${metrics?'<small>'+esc(metrics)+'</small>':''}
              ${system?'<small>'+esc(system)+'</small>':''}</li>`;
        });
        const prior=container.querySelector('details');
        const open=prior?.open??(!!data.settings.minutes&&!!hint);
        const recovered=latest.retry?.outcome==='recovered'&&!attention(latest);
        container.innerHTML=`<details class="watch-history" ${open?'open':''}><summary>${esc(t('watch.timeline',{n:lines.length}))}${recovered?' · '+esc(t('watch.retry_summary')):''}</summary>
            ${hint?'<p>'+esc(hint)+'</p>':''}
            <ol>${lines.join('')}</ol>${missing?'<small>'+esc(t('watch.missing'))+'</small>':''}</details>`;
    }
    function mount(host,data,refresh){
        if(!data){host.textContent='Фоновые проверки недоступны на этом сервере';return;}
        const prefs=data.settings, last=data.history[0];
        const stamp=last?' · '+time(last.at):'';
        const title=data.error?'Не удалось прочитать или сохранить журнал':!prefs.minutes?'Выключена':data.running||!data.next_at?'Идёт проверка…':
            'Каждые '+prefs.minutes+' мин'+stamp;
        host.innerHTML=`<details class="lab-watch"><summary>Автопроверка · ${esc(title)}</summary>
          <form><label>Интервал<select name="minutes">${[0,5,15,60].map(n=>`<option value="${n}" ${n===prefs.minutes?'selected':''}>${n?n+' мин':'Выкл.'}</option>`).join('')}</select></label>
          <label>Заряд до, %<input type="number" required name="low_charge" min="5" max="90" value="${prefs.low_charge}"></label>
          <label>Нагрев от, °C<input type="number" required name="high_temp" min="25" max="55" value="${prefs.high_temp}"></label>
          <button type="submit" class="sm">Сохранить</button></form>
          <small>${esc(t('watch.help'))} ${esc(t('watch.retry_hint'))}${prefs.minutes&&data.next_at?' Следующая — '+esc(time(data.next_at))+'.':''}</small>
          <div role="status"></div></details>`;
        const form=host.querySelector('form'), note=host.querySelector('[role=status]'), button=form.querySelector('button');
        form.onsubmit=async e=>{
            e.preventDefault();
            if(button.disabled||!form.isConnected)return;
            const settings=Object.fromEntries([...new FormData(form)].map(([k,v])=>[k,Number(v)]));
            button.disabled=true;
            note.textContent='Сохраняем…';
            try{
                let next=await post('/api/lab-watch',{settings,revision:data.revision});
                if(!form.isConnected)return;
                note.textContent=settings.minutes?'Настройки сохранены. Ждём замер…':'Проверки отключены';
                for(let i=0;i<5 && settings.minutes&&(next.running||!next.next_at);i++){
                    await new Promise(resolve=>setTimeout(resolve,750));
                    if(!form.isConnected||!host.closest('#modal.on'))return;
                    next=await api('/api/lab-watch');
                }
                window.labAlerts?.refresh(true);
                if(form.isConnected)refresh();
            }catch(err){
                if(form.isConnected){button.disabled=false;note.textContent=err.message;}
            }
        };
    }
    return {mount,history,describe,observation,attention};
})();
