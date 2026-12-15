'use strict';

// Explicit emulator actions only. Closing the sheet never starts or repeats an action.
window.labSnapshots=(()=>{
    function mount(host,device,count){
        if(!device?.lab_only||!/^emulator-\d+$/.test(device.serial))return;
        host.innerHTML='<details class="avd-sheet"><summary>Контрольные точки эмулятора</summary><div></div></details>';
        const panel=host.querySelector('details'),body=panel.querySelector('div');
        const url='/api/devices/'+encodeURIComponent(device.serial)+'/lab-snapshots';
        const alive=()=>host.isConnected&&host.closest('#modal.on');
        practice(host,url,alive,count);
        let busy=false,loaded=false;
        function error(text){
            body.innerHTML='<p role="alert"></p><button class="sm ghost" type="button">Обновить список</button>';
            body.querySelector('p').textContent=text;
            body.querySelector('button').onclick=refresh;
        }
        async function refresh(){
            if(busy||!alive())return;
            if(count){body.textContent='У эмулятора есть рабочие привязки. Выберите отдельный тестовый AVD.';return;}
            busy=true;body.textContent='Читаем список точек…';
            try{
                const data=await api(url);
                if(alive()){loaded=true;render(data);}
            }catch(e){if(alive())error(e.message);}
            finally{busy=false;}
        }
        panel.ontoggle=()=>{if(panel.open&&!loaded)refresh();};
        function render(data,message=''){
            if(!data.available){error(data.reason||'Сейчас эмулятор недоступен.');return;}
            const choices=data.points.map((p,i)=>{
                const date=new Date(p.created_at*1000).toLocaleString('ru-RU');
                return `<option value="${i}">${p.kind==='return'?'Возврат':'Снимок'} · ${esc(date)}</option>`;
            }).join('');
            body.innerHTML=`<strong>${esc(data.avd)}</strong><small>Свободных мест · ${Number(data.remaining)}</small>
              <p role="status">${esc(message)}</p>
              <label>Действие<select><option value="save">Создать точку</option>${choices?'<option value="restore">Восстановить состояние</option>':''}</select></label>
              <label hidden>Выберите точку<select>${choices}</select></label>
              <p class="avd-note"></p>
              <label class="avd-consent"><input type="checkbox">Подтверждаю, что это тестовый AVD без личных данных и аккаунтов</label>
              <button type="button" class="sm" disabled></button>`;
            const [action,choice]=body.querySelectorAll('select');
            const consent=body.querySelector('input'),submit=body.querySelector('button');
            const note=body.querySelector('.avd-note');
            const reset=()=>{
                consent.checked=false;submit.disabled=true;
                const restore=action.value==='restore';
                choice.parentElement.hidden=!restore;
                submit.textContent=restore?'Восстановить точку':'Сохранить точку';
                const blocked=restore?!data.can_restore:!data.can_save;
                note.textContent=blocked?(data.remaining===1?'Последнее место зарезервировано для отката.':'Действие недоступно. Проверьте свободные места и эмулятор.'):
                    restore&&data.remaining===1?'Последний откат изменит приложения и файлы. Точка возврата займёт последнее место. Восстановить её через ферму уже не получится.':
                    restore?'Состояние Android, приложения и файлы изменятся. Перед откатом сохраним точку возврата.':
                    'Снимок включает данные приложений и файлы эмулятора. Ферма не может проверить их содержимое.';
                consent.disabled=blocked;
            };
            action.onchange=choice.onchange=reset;reset();
            consent.onchange=()=>{submit.disabled=!consent.checked||consent.disabled;};
            submit.onclick=async()=>{
                if(!alive()||busy||submit.disabled||!consent.checked)return;
                const restore=action.value==='restore';
                const payload={action:action.value,confirm:true,avd:data.avd,session:data.session};
                if(restore)payload.point_id=data.points[Number(choice.value)].id;
                busy=true;
                for(const control of body.querySelectorAll('button,input,select'))control.disabled=true;
                body.querySelector('[role=status]').textContent=restore?'Сохраняем точку возврата и восстанавливаем…':'Сохраняем состояние…';
                try{
                    const next=await post(url,payload);
                    if(alive())render(next,restore?'Состояние восстановлено. Сделайте новый замер.':'Контрольная точка сохранена.');
                    if(restore&&alive())host.dispatchEvent(new Event('avdrestored'));
                }catch(e){if(alive())error(e.message+' Сверьте список точек перед повтором.');}
                finally{busy=false;}
            };
        }
    }
    function practice(host,url,alive,count){
        if(count)return;
        const labels={
            wait:t('avd.wait'), click:t('avd.click'), expect:t('avd.expect'),
            wait_gone:t('avd.wait_gone'), other:t('avd.other'), unsupported:t('avd.unsupported'),
            missing:t('avd.missing'), blocked:t('avd.blocked'), ambiguous:t('avd.ambiguous'),
            present:t('avd.present'), absent:t('avd.absent'), found:t('avd.found'),
            fallback:t('avd.fallback'), need_screen:t('avd.need_screen')
        };
        const box=document.createElement('details');
        box.className='avd-sheet avd-practice';
        box.innerHTML=`<summary>${esc(t('avd.practice'))}</summary><div></div>`;
        host.append(box);
        const body=box.querySelector('div');
        let busy=false;
        async function open(){
            if(busy||!alive())return;
            busy=true;
            body.textContent=t('avd.loading');
            try{
                const [data,stories]=await Promise.all([api(url),api('/api/scenarios')]);
                if(!alive())return;
                if(!data.available)throw Error(data.reason);
                const choices=stories.filter(s=>s.editable&&!s.error&&s.steps>0&&s.steps<=120);
                if(!choices.length)throw Error(t('avd.empty'));
                box.ontoggle=null;
                form(data,choices);
            }catch(e){
                body.textContent=e.message;
            }finally{busy=false;}
        }
        box.ontoggle=()=>{if(box.open)open();};
        function form(data,choices){
            body.innerHTML=`
                <p>${esc(t('avd.note'))}</p>
                ${choices.length>10?`<input type="search" aria-label="${esc(t('avd.search'))}" placeholder="${esc(t('avd.search'))}">`:''}
                <label>${esc(t('avd.scenario'))}<select>${choices.map(s=>`<option value="${esc(s.key)}">${esc(s.name)} · ${s.steps}</option>`).join('')}</select></label>
                <label class="avd-consent"><input type="checkbox">${esc(t('avd.agree'))}</label>
                <div class="avd-actions"><button type="button" class="sm" disabled>${esc(t('avd.capture'))}</button>
                <button type="button" class="sm ghost" hidden>${esc(t('avd.repeat'))}</button>
                <button type="button" class="sm ghost" hidden title="${esc(t('avd.clear'))}" aria-label="${esc(t('avd.clear'))}"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg></button></div>
                <p role="status"></p><div class="avd-steps"></div>`;
            const select=body.querySelector('select'),consent=body.querySelector('input[type=checkbox]');
            const [capture,repeat,clear]=body.querySelectorAll('button');
            const status=body.querySelector('[role=status]'),list=body.querySelector('.avd-steps');
            let frames=[];
            const find=body.querySelector('input[type=search]');
            if(find){
                const options=Array.from(select.options);
                find.oninput=()=>{
                    const query=find.value.toLocaleLowerCase().trim();
                    const matches=options.filter(o=>o.textContent.toLocaleLowerCase().includes(query));
                    const previous=select.value;
                    select.replaceChildren(...matches);
                    if(matches.some(o=>o.value===previous))select.value=previous;
                    list.replaceChildren();
                    status.textContent=matches.length?'':t('avd.not_found');
                    buttons();
                };
            }
            function buttons(){
                if(find)find.disabled=busy;
                consent.disabled=select.disabled=busy||!select.value;
                capture.disabled=busy||!consent.checked||frames.length>=8||!select.value;
                capture.textContent=frames.length?t('avd.next'):t('avd.capture');
                repeat.hidden=clear.hidden=!frames.length;
                repeat.disabled=busy||!consent.checked||!select.value;
                clear.disabled=busy;
            }
            async function send(action){
                if(busy||!alive()||(!consent.checked&&action!=='clear'))return;
                busy=true;
                buttons();
                status.textContent=t('avd.loading');
                list.replaceChildren();
                try{
                    const result=await post(url,{action,confirm:true,session:data.session,avd:data.avd,scenario:select.value||choices[0].key,frames});
                    if(!alive())return;
                    frames=result.frames;
                    if(action==='clear'){
                        consent.checked=false;
                        status.textContent=t('avd.cleared');
                        return;
                    }
                    const rows=result.rows;
                    const count=rows.filter(r=>r.kind!=='other').length;
                    let summary=t('avd.progress',{n:frames.length,m:result.matched,total:count,skip:rows.length-count,version:result.revision});
                    const firstIssue=rows.find(row=>!['found','fallback','absent','unsupported'].includes(row.result));
                    if(firstIssue)summary+=' '+t('avd.issue',{n:firstIssue.step});
                    if(!count)summary+=' '+t('avd.no_targets');
                    const renderRows=items=>items.map(row=>`<div data-result="${esc(row.result)}"><span>${row.step}. ${esc(labels[row.kind])}</span><span>${esc(labels[row.result])}${row.screen?' · '+esc(t('avd.screen',{n:row.screen})):''}</span></div>`).join('');
                    const sim=result.simulation;
                    if(sim){
                        status.textContent=t('avd.sim',{n:sim.completed,total:rows.length});
                        if(sim.stopped)status.textContent+=' '+t('avd.stopped',{step:sim.stopped,reason:labels[sim.reason]});
                        list.innerHTML=renderRows(sim.trace)+`<small>${esc(t('avd.sim_note'))}</small>
                            <details><summary>${esc(t('avd.scan',{n:frames.length}))}</summary>
                            <p>${esc(summary)}</p><div class="avd-steps">${renderRows(rows)}</div></details>`;
                    }else{
                        status.textContent=summary;
                        list.innerHTML=renderRows(rows);
                    }
                    const last=list.children[Math.min(4,list.children.length-1)]||status;
                    last.scrollIntoView({block:'nearest'});
                    status.scrollIntoView({block:'nearest'});
                }catch(e){if(alive())status.textContent=e.message;}
                finally{busy=false;buttons();}
            }
            consent.onchange=buttons;
            select.onchange=()=>{list.replaceChildren();status.textContent='';if(frames.length&&consent.checked)send('replay');};
            capture.onclick=()=>send('capture');
            repeat.onclick=()=>send('replay');
            clear.onclick=()=>send('clear');
        }
    }
    return {mount};
})();
