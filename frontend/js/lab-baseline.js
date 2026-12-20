'use strict';

// Local comparison of explicit observations only. Never infer app privileges from ADB.
window.labBaseline = (() => {
    const bool = x => typeof x === 'boolean';
    const percent = x => Number.isFinite(x) && x >= 0 && x <= 100;
    const valid = d => d?.lab_only === true && !d.lab_state_error && typeof d.serial === 'string' && d.serial;
    const storageKey = d => 'farm.lab-baseline.v1.' + d.serial;
    const fields = [
        ['root','Root в ADB shell',bool],
        ['su','su в PATH',bool],
        ['locked','Загрузчик заблокирован',bool],
        ['android','Android',v => typeof v === 'string' && /^\d{1,3}(?:\.\d{1,3}){0,3}$/.test(v)],
        ['patch','Патч Android',v => typeof v === 'string' && /^\d{4}-\d{2}-\d{2}$/.test(v)],
        ['temperature','Температура',v => Number.isFinite(v) && v >= -80 && v <= 150,(a,b) => b-a >= 5,' °C'],
        ['battery','Заряд',percent,(a,b) => a-b >= 10,'%'],
        ['ram','Свободно ОЗУ',percent,(a,b) => a-b >= 15,'%'],
        ['disk','Свободно места',percent,(a,b) => a-b >= 5,'%']
    ];
    function snapshot(d, reading) {
        if (!d.online) return {};
        const r = ['measured','partial'].includes(reading?.status) ? reading.report : null;
        const values = {
            root:r?.adb_shell_root, su:r?.su_present, locked:r?.boot?.bootloader_locked ?? r?.bootloader_locked, android:r?.os?.release, patch:r?.os?.security_patch,
            temperature:!d.power_observation_error ? d.temperature : undefined,
            battery:!d.power_observation_error ? d.battery : undefined, ram:d.ram_free,
            disk:percent(d.rom_used) ? 100-d.rom_used : undefined
        };
        return Object.fromEntries(fields.filter(([k,,test]) => test(values[k])).map(([k]) => [k,values[k]]));
    }
    function load(d) {
        try {
            const raw=localStorage.getItem(storageKey(d));
            if (raw === null) return {raw};
            const data=JSON.parse(raw);
            if (!Number.isSafeInteger(data?.at) || data.at<=0 || data.at>8640000000000000 ||
                !data.values || !Object.keys(data.values).length ||
                !Object.entries(data.values).every(([k,v])=>fields.some(([name,,test])=>name===k && test(v)))) {
                throw Error();
            }
            return {raw,...data};
        } catch { return {error:true}; }
    }
    function display(v,unit='') {
        if (v == null) return '—';
        if (bool(v)) return v?'Да':'Нет';
        return v.toLocaleString('ru-RU') + unit;
    }
    function diff(base, current) {
        return fields.map(([key,label,,changed,unit])=>{
            const a=base?.[key], b=current[key];
            const known=a!=null && b!=null;
            return {label,known,alert:known && (changed ? changed(a,b) : a!==b),
                before:display(a,unit),after:display(b,unit)};
        });
    }
    function compare(d,reading) {
        const base=valid(d) && load(d).values;
        const changes=base ? diff(base,snapshot(d,reading)).filter(f=>f.alert)
            .map(f=>f.label+' '+f.before+' → '+f.after) : [];
        return {hasBaseline:!!base,changes};
    }
    function mount(container,d,reading,onChange) {
        container.replaceChildren();
        if (!valid(d)) return;
        const current=snapshot(d,reading), key=storageKey(d);
        const saved=load(d), has=!!saved.values;
        const rows=diff(saved.values,current);
        const alerts=rows.filter(f=>f.alert).length, known=rows.filter(f=>f.known).length;
        const canSave=bool(current.root) || bool(current.su);
        const status=saved.error?'Эталон недоступен':!has?'Эталон телефона':
            alerts?'Изменений · '+alerts:known?'Сравнено · '+known+' из '+fields.length:'Нет общих замеров';
        const date=has ? new Date(saved.at).toLocaleString('ru-RU',{dateStyle:'short',timeStyle:'short'}) : '';
        const view=rows.map(f=>'<tr'+(f.alert?' class="lab-drift"':'')+'><th scope="row">'+f.label+
            '</th>'+(has?'<td>'+f.before+'</td>':'')+'<td>'+f.after+'</td></tr>').join('');
        container.innerHTML='<details class="lab-baseline"><summary>'+status+'</summary>'+
            '<table><thead><tr><th>Показатель</th>'+(has?'<th>Эталон</th>':'')+'<th>Сейчас</th></tr></thead>'+
            '<tbody>'+view+'</tbody></table>'+
            '<small>'+(has?'Сохранено в этом браузере · '+date+'. ':'')+
            'Отмечаем изменение ADB, su, Android, рост температуры от 5 °C и снижение заряда, свободной ОЗУ или места от 10, 15 и 5 п. п. соответственно. Прочерк означает отсутствие данных.</small>'+
            '<div role="status"></div><div class="lab-baseline-actions"></div></details>';
        const panel=container.querySelector('details'), info=panel.querySelector('[role=status]');
        const controls=panel.querySelector('.lab-baseline-actions');
        function button(label,run) {
            const el=document.createElement('button');
            el.type='button';el.className='sm';el.textContent=label;el.onclick=run;
            controls.append(el);
        }
        function persist(remove) {
            if (!panel.isConnected) return;
            try {
                if (localStorage.getItem(key)!==saved.raw) {
                    info.textContent='Эталон изменён в другой вкладке. Откройте карточку заново.';
                    return;
                }
                if (remove) localStorage.removeItem(key);
                else localStorage.setItem(key,JSON.stringify({at:Date.now(),values:current}));
            } catch {
                info.textContent='Не удалось изменить эталон. Проверьте доступ к хранилищу браузера.';
                return;
            }
            mount(container,d,reading,onChange);
            const next=container.querySelector('details');
            next.open=true;
            next.querySelector('summary').focus({preventScroll:true});
            onChange?.();
        }
        function confirm(remove) {
            controls.replaceChildren();
            const missing=has && Object.keys(saved.values).some(k=>current[k]==null);
            info.textContent=remove?'Удалить эталон только из этого браузера?':
                'Заменить сохранённый эталон?'+(missing?' В новом замере часть данных отсутствует.':'');
            button('Отмена',actions);
            button(remove?'Удалить эталон':'Подтвердить замену',()=>persist(remove));
            controls.firstElementChild.focus({preventScroll:true});
        }
        function actions() {
            controls.replaceChildren();
            if (saved.error) {
                info.textContent='Проверьте хранилище браузера. Сохранённые данные не изменены.';
                return;
            }
            info.textContent=canSave?'':'Для сохранения нужен замер ADB на подключённом телефоне.';
            if (canSave) button(has?'Заменить эталон':'Сохранить эталон',()=>has?confirm(false):persist(false));
            if (has) button('Удалить',()=>confirm(true));
        }
        actions();
    }
    return {compare,mount};
})();
