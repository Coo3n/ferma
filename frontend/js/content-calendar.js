'use strict';

// Publication intentions are browser-local. Never submit to the run scheduler.
window.contentCalendar = (() => {
    const key = 'farm.content-plan.v1';
    const pad = n => String(n).padStart(2, '0');
    const dateKey = d => [d.getFullYear(),pad(d.getMonth()+1),pad(d.getDate())].join('-');
    function shift(day,n) {
        const d = new Date(day+'T12:00');
        d.setDate(d.getDate()+n);
        return dateKey(d);
    }
    function week(day) {
        const offset = (new Date(day+'T12:00').getDay()+6)%7;
        return Array.from({length:7},(_,i)=>shift(day,i-offset));
    }
    const label = day => new Date(day+'T12:00').toLocaleDateString('ru-RU',{day:'numeric',month:'short'});
    let day, items, raw, accounts, selected, editing, sequence=0;
    function mount() {
        if ($('contentPlanOpen')) return;
        const button = document.createElement('button');
        button.id='contentPlanOpen';
        button.className='sm';
        button.innerHTML=`<svg class="ic" aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-14 5h4"/></svg>Контент-план`;
        button.onclick=open;
        $('scheduleActions').prepend(button);
    }
    function read() {
        raw=localStorage.getItem(key);
        items=raw===null ? [] : JSON.parse(raw);
        if (!Array.isArray(items) || !items.every(x=>x && ['title','kind','date','time','text'].every(k=>typeof x[k]==='string')
            && Object.hasOwn(STORY,x.kind) && Array.isArray(x.ids) && x.ids.every(i=>typeof i==='string')))
            throw Error('Некорректный формат плана');
    }
    function commit(next) {
        try {
            if (localStorage.getItem(key)!==raw) return fail('План изменён в другой вкладке. Откройте его заново.');
            const value=JSON.stringify(next);
            localStorage.setItem(key,value);
            items=next;
            raw=value;
            return true;
        } catch { return fail('Не удалось сохранить план. Проверьте доступ и свободное место в браузере.'); }
    }
    function fail(msg) {
        const box=$('cpError');
        box.textContent=msg;
        box.scrollIntoView({block:'nearest'});
        return false;
    }
    function panel(title,body,actions) {
        $('mTitle').textContent=title;
        $('mBody').innerHTML=`<div class="cp" id="cpPanel">${body}<div role="alert" id="cpError"></div></div>`;
        $('mActs').innerHTML=actions;
        modalSheet('cp-sheet');
        openModal();
    }
    async function open() {
        const seq=++sequence;
        day=dateKey(new Date());
        accounts=null;
        try { read(); }
        catch {
            return panel('Контент-план','Не удалось открыть план в браузере. Сохранённые данные оставлены без изменений.',
                '<button onclick="contentCalendar.open()">Повторить</button>');
        }
        overview();
        try {
            const rows=await api('/api/accounts');
            if (seq!==sequence) return;
            accounts=new Map(rows.map(a=>[String(a.id), a.login+' · '+(PLATFORM_NAMES[a.platform]||a.platform)]));
        } catch {
            if (seq!==sequence) return;
            accounts=new Map();
            accounts.failed=true;
        }
        if ($('cpList')) renderList(); else if ($('cpForm')) find();
    }
    function overview() {
        panel('Контент-план',`<div class="cp-nav">
          <button aria-label="Предыдущая неделя" onclick="contentCalendar.move(-7)"><svg class="ic" aria-hidden="true" style="transform:rotate(180deg)"><use href="#i-right"/></svg></button>
          <strong id="cpRange"></strong><button aria-label="Следующая неделя" onclick="contentCalendar.move(7)"><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>
          <button class="sm" onclick="contentCalendar.move()">Сегодня</button>
        </div><div class="cp-week" id="cpWeek"></div>
        <div id="cpList" aria-live="polite"></div>
        <p class="cp-note">Местное время · План в этом браузере · Публикация вручную</p>`,
        '<button class="primary" onclick="contentCalendar.edit()">Добавить публикацию</button>');
        renderList();
    }
    function move(n) {
        day=n!==undefined ? shift(day,n) : dateKey(new Date());
        renderList();
    }
    function renderList() {
        const days=week(day);
        $('cpRange').textContent=(days[0].slice(0,7)===days[6].slice(0,7)?Number(days[0].slice(-2)):label(days[0]))+'–'+label(days[6])+' '+days[6].slice(0,4);
        const counts=new Map();
        for (const x of items) counts.set(x.date,(counts.get(x.date)||0)+1);
        const focus=document.activeElement?.closest('#cpWeek');
        $('cpWeek').innerHTML=days.map((d,i)=>`<button aria-label="${label(d)}, публикаций — ${counts.get(d)||0}" aria-pressed="${day===d}" onclick="contentCalendar.move(${i-days.indexOf(day)})" ${d===dateKey(new Date())?'aria-current="date"':''}>
          <span>${SCH_DAYS[i]}</span><strong>${+d.slice(-2)}</strong><small>${counts.get(d)||''}</small></button>`).join('');
        if (focus) $('cpWeek').querySelector('[aria-pressed=true]').focus({preventScroll:true});
        const list=items.map((x,i)=>({x,i})).filter(({x})=>x.date===day).sort((a,b)=>a.x.time.localeCompare(b.x.time));
        $('cpList').innerHTML=(accounts?.failed?'<p role="alert">Аккаунты недоступны. Откройте план заново для обновления.</p>':'')+
          (list.map(({x,i})=>`<button class="cp-entry" onclick="contentCalendar.edit(${i})">
          <time>${esc(x.time)}</time><span>${esc(x.title)}<small>${esc(STORY[x.kind].title)} · ${x.ids.length ? esc(x.ids.slice(0,2).map(id=>accounts ? accounts.get(id)||'Аккаунт недоступен' : '…').join(', '))+(x.ids.length>2?' +'+(x.ids.length-2):''):'Без аккаунта'}</small></span><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>`).join('')||
          `<div class="cp-empty"><img src="assets/illustrations/schedule-clock.png" width="96" height="96" alt="">
          <strong>На ${label(day)} планов нет</strong><p>Выберите день и добавьте идею или текст из черновика.</p></div>`);
    }
    function edit(index=-1) {
        editing=index;
        const x=items[index]||{kind:'video',date:day,time:'12:00',title:'',text:'',ids:[]};
        selected=new Set(x.ids);
        panel(index<0?'Новая публикация':'Изменить публикацию',`<form id="cpForm" onsubmit="event.preventDefault();contentCalendar.save()">
          <label>Тема<input id="cpTitle" required maxlength="160" placeholder="Например, обзор за неделю"></label>
          <div class="cp-pair"><label>Дата<input type="date" id="cpDate" min="1000-01-01" max="9998-12-31" required value="${esc(x.date)}"></label>
          <label>Время<input type="time" id="cpTime" required value="${esc(x.time)}"></label></div>
          <label>Формат<select id="cpKind">${Object.entries(STORY).map(([k,s])=>`<option value="${k}" ${x.kind===k?'selected':''}>${esc(s.title)}</option>`).join('')}</select></label>
          <label>Текст или заметки<textarea rows="3" id="cpText"></textarea></label>
          <button class="sm" type="button" id="cpImport" onclick="contentCalendar.importText()">Взять текст из черновика</button>
          <label><span id="cpTotal"></span><input type="search" id="cpSearch" placeholder="Найти по логину или сети" onkeydown="if(event.key==='Enter')event.preventDefault()" oninput="contentCalendar.find()"></label>
          <div id="cpAccounts"></div><p>План сохранится в браузере без автопубликации.</p></form>`,
          `${index>=0?'<button onclick="contentCalendar.remove(this)">Удалить</button>':''}
           <button onclick="contentCalendar.overview()">Назад</button><button form="cpForm" type="submit" class="primary">Сохранить</button>`);
        $('cpTitle').value=x.title;
        $('cpText').value=x.text;
        const hint=()=>{ $('cpImport').hidden=!!$('cpText').value||!storyRead($('cpKind').value)?.text; };
        $('cpKind').onchange=$('cpText').oninput=hint;
        hint();
        find();
    }
    function importText() {
        const d=storyRead($('cpKind').value);
        if (!d?.text || $('cpText').value) return;
        $('cpText').value=d.text;
        if (!$('cpTitle').value.trim()) $('cpTitle').value=d.title.slice(0,160);
        $('cpImport').hidden=true;
    }
    function count() { $('cpTotal').textContent='Аккаунты · выбрано '+selected.size; }
    function find(limit=60) {
        count();
        const q=$('cpSearch').value.trim().toLowerCase();
        const names=new Map([...selected].map(id=>[id,'Недоступный аккаунт №'+id]));
        accounts?.forEach((name,id)=>names.set(id,name));
        const matched=[...names].filter(([,name])=>name.toLowerCase().includes(q));
        $('cpSearch').hidden=!names.size;
        if (limit===60) $('cpAccounts').scrollTop=0;
        $('cpAccounts').innerHTML=matched.slice(0,limit).map(([id,name])=>`<label>
          <input type="checkbox" value="${esc(id)}" ${selected.has(id)?'checked':''}>${esc(name)}</label>`).join('')+
          (matched.length>limit?`<button type="button" class="sm" onclick="contentCalendar.find(${limit+60})">Показать ещё · ${limit} из ${matched.length}</button>`:matched.length?'':`<p>${q?'Совпадений нет':accounts?.failed?'Аккаунты не загрузились. Можно назначить их позже.':accounts?'Можно назначить аккаунты позже.':'Загружаем аккаунты…'}</p>`);
        $('cpAccounts').onchange=({target})=>{
            if (target.checked) selected.add(target.value); else selected.delete(target.value);
            count();
        };
    }
    function save() {
        const x={title:$('cpTitle').value.trim(),kind:$('cpKind').value,date:$('cpDate').value,
            time:$('cpTime').value,text:$('cpText').value,ids:[...selected]};
        if (!x.title) return fail('Укажите тему публикации.');
        const clash=items.find((y,i)=>i!==editing && y.date===x.date && y.time===x.time && y.ids.some(id=>selected.has(id)));
        if (clash) return fail('На это время уже запланирована публикация «'+clash.title+'» для того же аккаунта.');
        const next=items.slice();
        next[editing<0 ? items.length : editing]=x;
        if (commit(next)) {day=x.date;overview();}
    }
    function remove(button) {
        if (!button.dataset.confirm) {
            button.dataset.confirm='yes';
            button.textContent='Удалить точно?';
            return;
        }
        if (commit(items.filter((_,i)=>i!==editing))) overview();
    }
    return {mount,open,move,edit,overview,save,remove,find,importText};
})();
