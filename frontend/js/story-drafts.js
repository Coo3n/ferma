'use strict';

/* Материалы не входят в исполняемый рецепт. Файлы и подтверждения живут
   только во вкладке, а локальное описание позволяет продолжить подготовку. */
const STORY = {
    video: {title:'Короткий ролик', icon:'play', hint:'Видео с подписью', tags:'видео reels shorts клип тикток', example:'Что я успел за 30 минут до работы?'},
    album: {title:'Карусель', icon:'layers', hint:'Серия из двух и более фото', tags:'фото альбом серия слайды', example:'Листайте до последнего кадра. Там результат.'},
    post: {title:'Пост в канал', icon:'text-input', hint:'Текст с фото или без', tags:'текст канал телеграм telegram', example:'Три вывода после недели эксперимента'}
};
const STORY_KEY = 'farm.story.v1.';
/* Сценарий хранит параметр и шаг ввода, браузер — только описание
   материалов для подготовки. Подтверждения и сами файлы не сериализуем. */
function storyRecord(d) {
    return {...(d.board && typeof boardRead === 'function' ? {board:boardRead(d.board)} : {}),kind:d.kind, profile:d.profile, text:d.text, outline:typeof d.outline === 'string' ? d.outline : '', serial:d.serial, title:d.title || '',
        planIndex:Number.isInteger(d.planIndex) && d.planIndex >= 0 && d.planIndex < 3 ? d.planIndex : null,
        variable:d.variable !== false, files:d.files.map(({name,size})=>({name,size}))};
}
function storyRead(kind, storageKey = STORY_KEY + kind) {
    try {
        const d = JSON.parse(localStorage.getItem(storageKey));
        if (d?.kind !== kind || !Array.isArray(d.files) || typeof d.text !== 'string' || typeof d.profile !== 'string') return null;
        return storyRecord({...d,serial:typeof d.serial === 'string' ? d.serial : '',title:typeof d.title === 'string' ? d.title : '',
            files:d.files.map(f=>({name:String(f.name),size:Number(f.size)}))});
    } catch { return null; }
}

function stageStartOptions() {
    return Object.entries(STORY).filter(([k]) => storyRead(k)).map(([k,item]) => ({
        title:'Продолжить · ' + item.title, text:'Локальный черновик', onClick:"storyOpen('" + k + "')",
    }));
}
function storyMatches(query='') {
    return Object.entries(STORY).filter(([k,o]) => query.toLowerCase().trim().split(/\s+/).every(word =>
        (o.title + ' ' + o.hint + ' ' + o.tags + ' материал файл публикация подпись').toLowerCase().includes(word)));
}
// A compact illustration for each format, shared by the picker and gallery.
function storyArt(kind) {
    const motif = {
        video: `<g transform="rotate(8 48 36)">
            <rect x="34" y="5" width="43" height="62" rx="8" fill="#287c6d"/>
            <path d="M66 14v41" stroke="#88efc3" stroke-width="3" stroke-dasharray="3 5"/>
        </g><g transform="rotate(-7 40 36)">
            <rect x="17" y="4" width="43" height="63" rx="8" fill="#acf4d2"/>
            <circle cx="45" cy="21" r="9" fill="#ffb476"/>
            <path d="M17 29Q27 22 42 30T60 28V54H17Z" fill="#4fcba8"/>
            <path d="M17 39Q32 47 60 33V59Q60 67 52 67H25Q17 67 17 59Z" fill="#197b70"/>
            <circle cx="38" cy="34" r="12" fill="#112e34" opacity=".85"/>
            <path d="M35 28L44 34 35 40Z" fill="white"/>
            <path d="M24 58H53" stroke="#c1f5dd" stroke-width="2"/><circle cx="34" cy="58" r="3" fill="white"/>
        </g>`,
        album: `<g transform="rotate(-13 38 38)">
            <rect x="7" y="12" width="56" height="45" rx="6" fill="#e77958"/>
            <path d="M12 17H57V47H12Z" fill="#763b53"/>
        </g><g transform="rotate(7 52 36)">
            <rect x="21" y="8" width="61" height="52" rx="6" fill="#ffebba"/>
            <path d="M26 13H77V50H26Z" fill="#ffb55b"/>
            <circle cx="60" cy="25" r="8" fill="#fff3cd"/>
            <path d="M26 39L40 23 58 43 70 30 77 39V50H26Z" fill="#e87455"/>
            <path d="M26 43L35 35 44 43 61 32 77 46V50H26Z" fill="#633651"/>
        </g><circle cx="40" cy="67" r="2" fill="#ffce72"/><path d="M48 67H57" stroke="#ffce72" stroke-width="4"/>`,
        post: `<g transform="rotate(-6 44 35)">
            <rect x="8" y="9" width="57" height="53" rx="8" fill="#99d7ff"/>
            <circle cx="21" cy="21" r="6" fill="#5269c0"/>
            <path d="M33 21H52M17 35H52M17 43H41M17 51H32" stroke="#295599" stroke-width="3"/>
        </g><path d="M34 45L83 24 72 64 58 53 49 61 47 49Z" fill="#477bdd"/>
        <path d="M34 45L83 24 47 49Z" fill="#fbfcfc"/>
        <path d="M52 50L83 24 72 64Z" fill="#70c3fc"/>
        <path d="M49 61L52 50 58 53Z" fill="#284c95"/>`
    };
    return `<svg class="story-art" viewBox="0 0 90 72" aria-hidden="true">${motif[kind]}</svg>`;
}
function storyCards(query='') {
    const cards = storyMatches(query);
    if (!cards.length) return '';
    return `<div class="story-list">${cards.map(([k,o]) => {
        const saved = storyRead(k);
        return `<button type="button" class="story-card" data-kind="${k}" onclick="storyOpen('${k}')">
          ${storyArt(k)}<span><b>${esc(o.title)}</b><small class="${saved ? 'resumable' : ''}">${esc(saved ? t('welcome.resume') : o.hint)}</small></span>${recIcon('right')}</button>`;
    }).join('')}</div>`;
}
function stageGallery() {
    let box = $('storyGallery');
    if (!box) {
        box = document.createElement('div');
        box.id = 'storyGallery';
        const results = document.createElement('div');
        results.id = 'galResults';
        $('galList').prepend(box, results);
    }
    const cards = !GALLERY.platform && storyCards(GALLERY.query);
    box.hidden = !cards;
    if (cards && !box.contains(document.activeElement)) setHTML(box, `<h3 class="story-section">${esc(t('story.shortcuts'))}</h3>` + cards);
}
function stageTemplates() {
    $('mTitle').textContent = 'Что подготовить?';
    $('mBody').innerHTML = storyCards() + '<p>Черновик доступен в этом браузере. Публикация остаётся за вами.</p>';
    $('mActs').innerHTML = '<button onclick="closeModal();showView(\'gallery\')">Все шаблоны</button>';
    openModal();
}
const storyDrafts = new Map();
function storyEdit(d) {
    if (STAGES.pending) return toast('Дождитесь окончания передачи.');
    STAGES.draft = d;
    storyDraw();
}
function storyOpen(kind) {
    if (!Object.hasOwn(STORY,kind)) return;
    if (!storyDrafts.has(kind)) storyDrafts.set(kind,storyRead(kind) || {kind,profile:'',text:'',serial:'',files:[],title:'',variable:true});
    storyEdit(storyDrafts.get(kind));
}
function storyStore(d) {
    try {
        localStorage.setItem(d.localKey || STORY_KEY+d.kind, JSON.stringify(storyRecord(d)));
        d.saved = true;
    } catch { d.saved = false; }
}
function storySave(d) {
    d.confirmed = false;
    d.error = '';
    if (!d.localKey) storyStore(d);
    if ($('storyStorage')) $('storyStorage').textContent = storyStorageText(d);
    if (S.view === 'gallery' && $('storyGallery')) stageGallery();
    if (S.view === 'scen' && !S.scenarios.length) scRenderList();
    if (S.view === 'device') storyBar();
}
function storyStorageText(d) {
    if (d.localKey) return 'Список материалов хранится в этом браузере. Изменения сохраните вместе со сценарием.';
    if (d.saved === false) return 'Нет места. Изменения хранятся только в этой вкладке.';
    return (d.saved ? 'Сохранено в браузере.' : 'Автосохранение в браузере.') +
        (d.files.length ? ' После перезагрузки файлы нужно выбрать заново.' : '');
}
function storyDevice(d) {
    return S.devices.find(p => p.serial === d.serial && p.online && p.enabled !== false && !p.busy_job && !S.hidden.has(p.serial));
}
function storyIssue(d) {
    if (!d.profile.trim()) return d.kind === 'post' ? t('story.channel') : t('story.profile');
    if (d.kind === 'video' && d.files.length !== 1) return 'Выберите один ролик.';
    if (d.kind === 'album' && d.files.length < 2) return d.files.length ? t('story.more') : 'Для карусели выберите минимум два фото.';
    if (d.files.some(f => !f.file)) return d.kind === 'album'
        ? 'Восстановлены только названия. Нажмите «Добавить фото» и выберите исходные файлы заново в любом порядке.'
        : 'Восстановлены только названия. Выберите файл заново.';
    if (!d.text.trim()) return d.kind === 'post' ? t('story.post') : t('story.description');
    if (!storyDevice(d)) return 'Для продолжения выберите свободный телефон.';
    return '';
}
function storyField(field,value) {
    const d = STAGES.draft;
    if (STAGES.pending) return;
    if (field === 'profile' || field === 'serial') d.checked = false;
    if (field === 'serial' && $('storyPrep')) $('storyPrep').hidden=!value;
    if (field === 'serial' && value !== d.serial) d.files.forEach(f => delete f.sent);
    d[field] = value;
    if (field === 'outline') {
        if (!value.trim()) d.planIndex = null;
        for (const b of $('storyIdeas')?.querySelectorAll('button') || [])
            b.setAttribute('aria-pressed',String(Number(b.dataset.idea) === d.planIndex));
        if ($('storyText')) $('storyText').placeholder = storyExampleText(d);
        if ($('storyPlanUse')) $('storyPlanUse').disabled = !value.trim();
        if (typeof storyAssistPlanState === 'function') storyAssistPlanState();
    }
    if (field === 'text' && typeof storyAssistTextState === 'function') storyAssistTextState();
    storySave(d);
    storyState();
}
// План остаётся в локальном черновике. В шаг ввода попадает только подпись.
function storyPlans(kind) {
    if (kind === 'video') return [
        [t('plan.before'),t('plan.video_before')], [t('plan.day'),t('plan.video_day')], [t('plan.mistake'),t('plan.video_mistake')]
    ];
    if (kind === 'album') return [
        [t('plan.guide'),t('plan.album_guide')], [t('plan.trip'),t('plan.album_trip')], [t('plan.compare'),t('plan.album_compare')]
    ];
    return [
        [t('plan.experiment'),t('plan.post_experiment')], [t('plan.opinion'),t('plan.post_opinion')], [t('plan.news'),t('plan.post_news')]
    ];
}
function storyPlanHtml(d) {
    return `<details class="story-plan" ${d.planOpen ? 'open' : ''} ontoggle="if (this.isConnected) STAGES.draft.planOpen=this.open">
      <summary>${recIcon('list-checks')}${esc(t('plan.title'))}</summary>
      <div class="plan-body">
        <small>${esc(t('plan.hint'))}</small>
        <div class="plan-actions" id="storyIdeas">${storyPlans(d.kind).map(([label],i)=>`<button type="button" class="sm" data-idea="${i}" aria-pressed="${d.planIndex === i}" onclick="storyPlanAdd(${i})">${esc(label)}</button>`).join('')}</div>
        <textarea rows="4" id="storyOutline" aria-label="${esc(t('plan.title'))}" oninput="storyField('outline',this.value)" placeholder="${esc(t('plan.placeholder'))}"></textarea>
        <div class="plan-actions"><button type="button" class="sm" id="storyPlanUse" ${d.outline?.trim() ? '' : 'disabled'} onclick="storyPlanAdd()">${recIcon('down')}${esc(d.kind === 'post' ? t('plan.post') : t('plan.caption'))}</button>
        <small>${esc(t('plan.local'))}</small></div>
      </div>
    </details>`;
}
function storyPlanAdd(index) {
    const d = STAGES.draft;
    if (!d || STAGES.pending) return;
    const use = index === undefined;
    const input = $(use ? 'storyText' : 'storyOutline');
    const fragment = use ? d.outline : storyPlans(d.kind)[index]?.[1];
    if (!input || !fragment?.trim()) return;
    const current = input.value;
    if (!use) d.planIndex = index;
    if (!current.endsWith(fragment)) {
        const next = current ? current + '\n\n' + fragment : fragment;
        input.value = next;
        storyField(use ? 'text' : 'outline', next);
    }
    input.focus();
    input.setSelectionRange(input.value.length - fragment.length,input.value.length);
    input.scrollIntoView?.({block:'nearest'});
}
function storyExampleText(d) {
    if (!Number.isInteger(d.planIndex)) return STORY[d.kind].example;
    const examples = {
        video:[t('plan.ex_before'),t('plan.ex_day'),t('plan.ex_mistake')],
        album:[t('plan.ex_guide'),t('plan.ex_trip'),t('plan.ex_compare')],
        post:[t('plan.ex_experiment'),t('plan.ex_opinion'),t('plan.ex_news')]
    };
    return examples[d.kind][d.planIndex] || STORY[d.kind].example;
}
function storyUseExample() {
    const input = $('storyText');
    if (!input || input.value || STAGES.pending) return;
    const d = STAGES.draft;
    input.value = storyExampleText(Number.isInteger(d.planIndex) ? d : {...d,planIndex:d.kind === 'video' ? 1 : 0});
    storyField('text',input.value);
    input.focus();
    input.select();
}
function storyDrag(event) {
    if (!event.dataTransfer?.types.includes('Files')) return;
    event.preventDefault();
    const area = event.currentTarget;
    if (event.type === 'dragover') {
        area.classList.add('is-over');
    } else if (event.type === 'drop') {
        area.classList.remove('is-over');
        const d = STAGES.draft;
        if (d.files.length && d.kind !== 'album' && d.files[0].file) return toast(t('story.replace'));
        storyFiles({files:event.dataTransfer.files});
    } else if (!area.contains(event.relatedTarget)) area.classList.remove('is-over');
}
function storyFileKey(f) {
    return f.name.toLowerCase();
}
function storyFiles(input, replace=false, index=null) {
    const d = STAGES.draft, files = [...input.files];
    input.value = '';
    if (!files.length || STAGES.pending) return;
    const valid = d.kind === 'video' ? /\.(mp4|mov|webm|m4v)$/i : /\.(png|jpe?g|webp|heic)$/i;
    if (files.some(f => !valid.test(f.name) || !f.size) || new Set(files.map(storyFileKey)).size !== files.length ||
        (d.kind !== 'album' && files.length !== 1)) return toast('Проверьте формат, размер и уникальность имён файлов.', 'bad');
    if (index !== null) {
        if (d.kind !== 'album' || files.length !== 1 || !d.files[index]) return;
        const file = files[0];
        if (d.files.some((f,i)=>i !== index && storyFileKey(f) === storyFileKey(file)))
            return toast('Это фото уже есть в карусели.', 'bad');
        const old = d.files[index];
        d.files[index] = {file,name:file.name,size:file.size,url:URL.createObjectURL(file)};
        if (old.url) URL.revokeObjectURL(old.url);
        storyRefreshFiles(d);
        return;
    }
    const append = d.kind === 'album' && !replace;
    if (append && files.some(f => d.files.some(old => old.file && storyFileKey(old) === storyFileKey(f))))
        return toast('Такое фото уже есть. Уберите его или выберите другое имя.', 'bad');
    const next = append ? [...d.files] : [];
    for (const file of files) {
        const at = next.findIndex(old => !old.file && old.name === file.name && old.size === file.size);
        const item = {file,name:file.name,size:file.size,url:URL.createObjectURL(file)};
        if (at >= 0) next[at] = item;
        else next.push(item);
    }
    if (new Set(next.map(storyFileKey)).size !== next.length) {
        next.filter(f => !d.files.includes(f)).forEach(f => URL.revokeObjectURL(f.url));
        return toast('Размер файла изменился. Уберите старую копию или замените весь набор.', 'bad');
    }
    d.files.filter(f=>f.url && !next.includes(f)).forEach(f => URL.revokeObjectURL(f.url));
    if (d.kind === 'album') d.photoIndex = next.findIndex(item=>item.file===files[0]);
    d.files = next;
    storyRefreshFiles(d);
}
function storyRefreshFiles(d) {
    const scroll = $('mBody')?.scrollTop || 0;
    storySave(d);
    storyDraw();
    if ($('mBody')) $('mBody').scrollTop = scroll;
    const active = $('mBody')?.querySelector?.('.story-strip button[aria-pressed=true]');
    if (active) {
        const strip = active.parentElement;
        strip.scrollLeft = active.offsetLeft - (strip.clientWidth-active.offsetWidth)/2;
        active.focus({preventScroll:true});
    }
}
function storyOrder(i,delta) {
    const d = STAGES.draft;
    if (STAGES.pending || !d.files[i]) return;
    if (!delta) {
        const [file] = d.files.splice(i,1);
        d.photoIndex = Math.max(0,Math.min(i,d.files.length-1));
        if (file.url) URL.revokeObjectURL(file.url);
    } else if (d.files[i+delta]) {
        d.photoIndex = i+delta;
        [d.files[i],d.files[i+delta]] = [d.files[i+delta],d.files[i]];
    }
    storyRefreshFiles(d);
}
function storyCanUpdate(d) {
    const step = storyBound(d);
    return storyWritable(d) && step && !storySame(step,d) && d.checked && !storyIssue(d) && d.files.every(f=>f.sent);
}
function storyState() {
    const d = STAGES.draft;
    if (!$('storyState')) return;
    const error = storyIssue(d);
    $('storyState').textContent = error || (STAGES.linked === d && d.serial === S.active
        ? 'Проверьте изменения в редакторе.' : d.kind === 'post' ? 'Далее сверьте канал на телефоне.' : 'Далее сверьте профиль на телефоне.');
    $('storyState').classList.toggle('ready', !error);
    if (STAGES.linked === d && S.view === 'device') $('storyState').hidden = !error && storyHere(d);
    if ($('storyByline')) $('storyByline').textContent = d.profile.trim() || STORY[d.kind].title;
    $('storyExample').hidden = !!d.text;
    if ($('storyClear')) $('storyClear').hidden = !!$('storyByline') || !(d.board || d.outline || d.text || d.profile || d.serial || d.files.length || d.variable === false);
    $('storyPhone').disabled = (!!error && !storyHere(d)) || STAGES.pending;
    $('storyPhone').textContent = storyCanUpdate(d) ? 'Обновить текст шага' : storyHere(d) ? 'Вернуться к шагам' : 'К телефону';
    if ($('storyNext')) $('storyNext').disabled = STAGES.pending || !(d.text.trim() || d.files.length);
    $('storyCount').textContent = [...d.text].length + ' зн.';
}
function storyPreparePhone() {
    const d=STAGES.draft;
    if (STAGES.pending || !storyDevice(d))return toast(t('prep.reselect'));
    const preview = !$('storyPreview').hidden;
    const scroll=$('mBody').scrollTop;
    document.querySelectorAll('#mBody video').forEach(v=>v.pause());
    prepareSession([d.serial]);
    const back=document.createElement('button');
    back.type='button';
    back.id='prepToStory';
    back.innerHTML=recIcon('back')+esc(t('prep.back'));
    back.onclick=()=>{
        if (d!==STAGES.draft || STAGES.pending)return;
        storyDraw();
        if (preview) storyReview(true);
        $('mBody').scrollTop=scroll;
        $('storyPrep')?.focus({preventScroll:true});
    };
    $('mActs').prepend(back);
}

function storyFreePhones() {
    return S.devices.filter(p => p.online && p.enabled !== false && !p.busy_job && !S.hidden.has(p.serial));
}
function storyDestination(d,phones=storyFreePhones()) {
    const post = d.kind === 'post';
    return `        <div class="story-cols">
          <label>${post ? 'Канал' : 'Профиль'}<input id="storyProfile" type="text" maxlength="120" placeholder="@название" value="${esc(d.profile)}" oninput="storyField('profile',this.value)"></label>
          <label>Телефон<select id="storySerial" onchange="storyField('serial',this.value)"><option value="">${d.serial && !storyDevice(d) ? 'Недоступен · сменить' : 'Выберите телефон'}</option>${phones.map(p => `<option value="${esc(p.serial)}" ${d.serial === p.serial ? 'selected' : ''}>${esc(p.name || p.serial)}</option>`).join('')}</select></label>
        </div>
        ${typeof prepareSession==='function'?`<button type="button" id="storyPrep" class="sm ghost" onclick="storyPreparePhone()" ${storyDevice(d)?'':'hidden'}>${recIcon('sliders')}${esc(t('prep.from_story'))}</button>`:''}
        <label class="story-variable"><input type="checkbox" ${d.variable !== false?'checked':''} onchange="storyField('variable',this.checked)"> Менять текст при запуске</label>
`;
}

// Only the active slide is mounted. A restored file name is never used as a URL.
function storySlide(d,index) {
    const f = d.files[index];
    if (!f) return '';
    const fallback = `<small role="status">${esc(f.name)} · ${esc(t('story.unsupported'))}</small>`;
    if (!f.file || !f.url) return `<small>${esc(f.name)} · ${esc(t('story.missing'))}</small>`;
    const attr = `src="${esc(f.url)}" onerror="this.hidden=true;this.nextElementSibling.hidden=false"`;
    return (d.kind === 'video'
        ? `<video ${attr} controls playsinline preload="metadata"></video>`
        : `<img ${attr} alt="${esc(f.name)}">`) + `<div hidden>${fallback}</div>`;
}
function storyTurn(delta) {
    const d = STAGES.draft, frame = $('storySlide');
    if (!frame || d.files.length < 2) return;
    const index = (Number(frame.dataset.index) + delta + d.files.length) % d.files.length;
    frame.dataset.index = index;
    frame.innerHTML = storySlide(d,index);
    $('storyPosition').textContent = `${index+1} / ${d.files.length}`;
}
function storyPreviewHtml(d,offline) {
    const count = d.files.length;
    return `<article class="story-paper" tabindex="-1" aria-label="${esc(t('story.preview'))}">
        <header>${storyArt(d.kind)}<b id="storyByline">${esc(d.profile.trim() || STORY[d.kind].title)}</b></header>
        ${count ? `<div id="storySlide" data-index="0">${storySlide(d,0)}</div>` : ''}
        ${count > 1 ? `<nav>
           <button type="button" aria-label="${esc(t('story.prev'))}" onclick="storyTurn(-1)">${recIcon('left')}</button>
           <span id="storyPosition" aria-live="polite">1 / ${count}</span>
           <button type="button" aria-label="${esc(t('story.next'))}" onclick="storyTurn(1)">${recIcon('right')}</button>
        </nav>` : ''}
        ${d.text.trim() ? `<div class="story-prose">${esc(d.text)}</div>
          <button type="button" class="sm ghost" onclick="scCopyText(this)">${recIcon('copy')}${esc(t('story.copy'))}</button>`
           : `<small>${esc(t('story.empty_caption'))}</small>`}
      </article>
      ${offline ? `<div class="story-offline"><small>${esc(S.devices.length ? t('story.no_phone') : t('story.local_only'))}</small>
        <button type="button" class="ghost sm" onclick="closeModal();deviceConnectOpen()">${recIcon('plug')}${esc(t('story.connect'))}</button></div>` : ''}`;
}
function storyReview(open) {
    const d = STAGES.draft, preview = $('storyPreview');
    if (STAGES.pending || !d || !preview || (open && !d.text.trim() && !d.files.length)) return;
    const phones = storyFreePhones(), linked = storyHere(d);
    const target = linked || (open && phones.length > 0);
    $('mBody').querySelectorAll('video').forEach(v=>v.pause());
    if (open) {
        preview.dataset.scroll = $('mBody').scrollTop;
        if (!linked && !d.serial && phones.length === 1) storyField('serial',phones[0].serial);
    }
    $('mTitle').textContent = open ? t('story.preview') : STORY[d.kind].title;
    $('storyCompose').hidden = open;
    preview.hidden = !open;
    preview.innerHTML = open ? storyPreviewHtml(d,!target) : '';
    $('storyDestination').hidden = !target;
    $('storyDestination').innerHTML = target ? storyDestination(d,phones) : '';
    $('storyPhone').hidden = $('storyState').hidden = !target;
    $('storyNext').hidden = open;
    $('storyBack').hidden = !open;
    $('storyDone').hidden = !open || target;
    storyState();
    $('mBody').scrollTop = open ? 0 : Number(preview.dataset.scroll || 0);
    (open ? preview.querySelector('article') : $('storyNext')).focus({preventScroll:true});
}

function storyFileStatus(f) {
    return !f.file ? 'Выберите заново' : f.sent ? 'Передан' : Math.ceil(f.size/1024)+' КБ';
}
function storyAlbumHtml(d) {
    if (!d.files.length) return '';
    const chosen = Math.min(d.photoIndex || 0,d.files.length-1);
    return `<div class="story-strip" role="group" aria-label="Порядок фото">
      ${d.files.map((f,i)=>`<button type="button" aria-label="Фото ${i+1} · ${esc(f.name)} · ${esc(storyFileStatus(f))}"
         aria-pressed="${i===chosen}" onclick="storyPickPhoto(${i})">
          ${f.url ? `<img src="${esc(f.url)}" loading="lazy" alt="">` : recIcon('upload')}<span>${i+1}</span></button>`).join('')}
      </div><div id="storyPhotoTools">${storyPhotoTools(d,chosen)}</div>`;
}
function storyPhotoTools(d,i) {
    const f=d.files[i];
    return `<small role="status">${i+1}. ${esc(f.name)} · ${esc(storyFileStatus(f))}</small>
        <div class="story-photo-actions">
          <button type="button" aria-label="Фото ${i+1} левее" ${!i?'disabled':''} onclick="storyOrder(${i},-1)">${recIcon('left')}</button>
          <button type="button" aria-label="Фото ${i+1} правее" ${!d.files[i+1]?'disabled':''} onclick="storyOrder(${i},1)">${recIcon('right')}</button>
          <input type="file" id="storySwap${i}" hidden accept=".png,.jpg,.jpeg,.webp,.heic" onchange="storyFiles(this,false,${i})">
          <button type="button" class="sm ghost" aria-label="Заменить фото ${i+1}" onclick="$('storySwap${i}').click()">Заменить</button>
          <button type="button" class="sm ghost" aria-label="Убрать фото ${i+1}" onclick="storyOrder(${i},0)">${recIcon('trash')}</button>
        </div>`;
}
function storyPickPhoto(i) {
    const d = STAGES.draft;
    if (STAGES.pending || !d.files[i]) return;
    d.photoIndex = i;
    $('mBody').querySelectorAll('.story-strip button').forEach((el,n)=>el.setAttribute('aria-pressed',String(n===i)));
    $('storyPhotoTools').innerHTML = storyPhotoTools(d,i);
}

function storyDraw() {
    const d = STAGES.draft, o = STORY[d.kind], album = d.kind === 'album', post = d.kind === 'post';
    for (const f of d.files) if (f.file && !f.url) f.url = URL.createObjectURL(f.file);
    const linked = storyHere(d);
    const clear = d.localKey ? '' : '<button type="button" id="storyClear" class="sm ghost" onclick="storyDiscard()">Очистить</button>';
    const caption = `        <div class="story-caption">
          <div class="story-caption-head"><label for="storyText">${post?'Текст поста':'Подпись'}</label>
            <button type="button" class="sm ghost" id="storyExample" onclick="storyUseExample()">${esc(t('story.suggest'))}</button>
            <small id="storyCount" aria-hidden="true"></small></div>
          <textarea id="storyText" rows="${post ? 5 : 3}" oninput="storyField('text',this.value)" placeholder="${esc(storyExampleText(d))}">${esc(d.text)}</textarea>
        </div>
`;
    const media = `        <div class="story-media" data-kind="${d.kind}" ondragover="storyDrag(event)" ondragleave="storyDrag(event)" ondrop="storyDrag(event)">
        <div class="story-file story-pick">${storyArt(d.kind)}<span>${album ? (d.files.length ? 'Фото карусели · ' + d.files.length : esc(t('story.album_files'))) : post ? 'Фото к посту · по желанию' : 'Видео для ролика'}
          ${d.files.length ? '' : `<small>${esc(t('story.drag'))}</small>`}</span>
          <input hidden id="storyPicker" type="file" ${album?'multiple':''} accept="${d.kind==='video' ? '.mp4,.mov,.webm,.m4v' : '.png,.jpg,.jpeg,.webp,.heic'}" onchange="storyFiles(this,this.dataset.replace==='yes')">
          ${album && d.files.length ? `<button type="button" class="sm ghost" onclick="$('storyPicker').dataset.replace='yes';$('storyPicker').click()">Заменить все</button>` : ''}
          <button type="button" class="sm story-choose" onclick="$('storyPicker').dataset.replace='no';$('storyPicker').click()">${recIcon('upload')}${d.files.length ? (album ? 'Добавить фото' : 'Заменить') : d.kind === 'video' ? 'Выбрать видео' : 'Выбрать фото'}</button>
        </div>
        ${album ? storyAlbumHtml(d) : d.files.map((f,i)=>`<div class="story-file story-item">
        ${f.url ? (d.kind==='video' ? `<video src="${esc(f.url)}" controls preload="metadata"></video>` : `<img src="${esc(f.url)}" alt="">`) : ''}
        <span>${esc(f.name)}<small>${esc(storyFileStatus(f))}</small></span>
        <button class="sm ghost" aria-label="Убрать файл ${i+1}" onclick="storyOrder(${i},0)">${recIcon('trash')}</button></div>`).join('')}
        </div>
`;
    $('mTitle').textContent = o.title;
    modalSheet('story-sheet');
    $('mBody').innerHTML = `<div class="story-form">
      <fieldset ${STAGES.pending ? 'disabled' : ''}>
        <div id="storyCompose">
          ${post ? caption : media}
          ${post ? media : caption}
          <div class="story-tools">
            ${typeof storyAssistHtml === 'function' ? storyAssistHtml(d) : ''}
            ${typeof boardHtml==='function'?boardHtml(d):''}
            ${storyPlanHtml(d)}
          </div>
        </div>
        <div id="storyPreview" hidden></div>
        <div id="storyDestination" ${linked ? '' : 'hidden'}>${linked ? storyDestination(d) : ''}</div>
        <div class="story-saved"><small id="storyStorage" role="status">${storyStorageText(d)}</small>${linked ? clear : ''}</div>
      </fieldset></div>`;
    $('mActs').innerHTML = `<strong id="storyState" role="status" ${linked ? '' : 'hidden'}></strong>
       ${linked ? '' : clear}
       <button id="storyBack" hidden onclick="storyReview(false)">${recIcon('left')}Изменить</button>
       <button id="storyDone" hidden class="primary" onclick="closeModal()">Готово</button>
       <button id="storyNext" class="${linked ? 'sm' : 'primary'}" onclick="storyReview(true)">${linked ? 'Просмотр' : esc(t('story.preview')) + recIcon('right')}</button>
       <button class="primary" id="storyPhone" aria-describedby="storyState" ${linked ? '' : 'hidden'} onclick="storyToEditor()">К телефону</button>`;
    // HTML parsing removes an initial newline from textarea content.
    $('storyText').value = d.text;
    if ($('storyOutline')) $('storyOutline').value = d.outline || '';
    if (typeof boardRender==='function') boardRender();
    storyState(); openModal();
}

function storyDiscard() {
    const d = STAGES.draft;
    if (STAGES.pending || !d || d.localKey) return;
    confirmModal('Очистить черновик?', '<p>Будут удалены план, текст и список файлов в браузере. Сценарий и файлы на телефоне останутся.</p>', 'Очистить', () => {
        try { localStorage.removeItem(STORY_KEY+d.kind); }
        catch { return toast('Не удалось очистить черновик.', 'bad'); }
        d.files.forEach(f => { if (f.url) URL.revokeObjectURL(f.url); });
        storyDrafts.delete(d.kind);
        if (STAGES.linked === d) STAGES.linked = null;
        STAGES.draft = null;
        if (S.view === 'gallery') stageGallery();
        if (S.view === 'scen') scRenderList();
        if (S.view === 'device') recRender();
        stageTemplates();
    }, true);
}
function storyToEditor() {
    const d = STAGES.draft;
    if (storyHere(d) && !STAGES.pending) {
        const update = storyCanUpdate(d);
        closeModal();
        if (update) storyCaption();
        else recRender();
        return;
    }
    if (storyIssue(d) || STAGES.pending) return storyState();
    if (REC.runStarting || REC.run?.active) return toast('Дождитесь завершения пробы.', 'bad');
    if (REC.situationSession || REC.situationRuleEdit || REC.teach || REC.on) return toast('Сначала завершите текущую запись.', 'bad');
    const enter = () => {
        if (storyIssue(d)) return storyEdit(d);
        closeModal();
        setActive(d.serial);
        STAGES.linked = d;
        recOpen(!!REC.steps.length);
        storyBar();
    };
    if (REC.steps.length && (S.view !== 'device' || !REC.builder || S.active !== d.serial)) {
        return confirmModal('Открыть вместе с текущими шагами?',
            '<p>В редакторе уже есть шаги (' + REC.steps.length + '). Они останутся в прежнем порядке. Подпись добавляется отдельно.</p>',
            'Оставить шаги', enter);
    }
    enter();
}
/* Подготовка идёт рядом с экраном. Кнопки изменяют сценарий,
   на телефон отправляются только явно подтверждённые файлы. */
function storyHere(d) {
    return d && STAGES.linked === d && S.view === 'device' && REC.builder && d.serial === S.active
        && !REC.teach && !REC.situationSession && !REC.situationRuleEdit;
}
function storyWritable(d) {
    return storyHere(d) && !REC.on && !REC.runStarting && !REC.run?.active && !REC.submitting && !STAGES.pending;
}
function storyInspect() {
    const d = STAGES.linked;
    if (!storyWritable(d) || !storyDevice(d)) return storyBar();
    const serial = d.serial, profile = d.profile;
    $('mTitle').textContent = storyDevice(d).name || serial;
    $('mBody').innerHTML = `<div class="story-snapshot"><b>${esc(profile)}</b><img id="storyScreen" alt="Снимок выбранного телефона"><p id="storyScreenState" role="status">Получаем снимок…</p></div>`;
    $('mActs').innerHTML = '<button onclick="storyInspect()">Обновить</button><button id="storySeen" class="primary" disabled></button>';
    const img = $('storyScreen'), seen = $('storySeen'), status = $('storyScreenState');
    seen.textContent = d.kind === 'post' ? 'Канал совпадает' : 'Профиль совпадает';
    const valid = () => $('storyScreen') === img && storyWritable(d) && storyDevice(d) && serial === d.serial && d.profile === profile;
    img.onload = () => {
        if (!valid()) return;
        seen.disabled = false;
        status.textContent = 'Если название не совпадает, откройте нужный экран на телефоне и обновите снимок.';
    };
    img.onerror = () => { status.textContent = 'Не удалось получить снимок. Попробуйте обновить.'; };
    seen.onclick = () => {
        if (!valid()) return toast('Сменился телефон или профиль. Получите новый снимок.', 'bad');
        closeModal(); storyCheckProfile(true);
    };
    img.src = '/api/devices/' + encodeURIComponent(serial) + '/frame?t=' + Date.now();
    openModal();
}
function storyCheckProfile(ok) {
    const d = STAGES.linked;
    if (!storyHere(d) || STAGES.pending) return;
    d.checked = !!ok && !!storyDevice(d);
    d.confirmed = false;
    storyBar();
}
function storyTransfer() {
    const d = STAGES.linked;
    if (!storyWritable(d) || storyIssue(d) || !d.checked) return storyBar();
    const waiting = d.files.filter(f => !f.sent), phone = storyDevice(d), target = d.serial;
    if (!waiting.length) return;
    const profile = d.profile;
    confirmModal('Передать материалы?', `<p>${esc(phone.name)} · ${esc(profile)}</p><ol>${waiting.map(f => `<li>${esc(f.name)}</li>`).join('')}</ol><p>Файлы попадут в «Загрузки». Выберите их в приложении самостоятельно.</p>`,'Передать',async () => {
        if (!storyWritable(d) || storyIssue(d) || !d.checked || d.serial !== target || d.profile !== profile ||
            waiting.some(f => !d.files.includes(f) || f.sent)) return;
        STAGES.pending = true;
        d.error = '';
        try {
            for (const f of waiting) {
                if (!storyHere(d) || !storyDevice(d) || !d.checked || d.serial !== target) break;
                storyBar();
                if (!await bulkUpload([target],f.file,'push')) {
                    d.error = 'Нет подтверждения для «' + f.name + '». Сверьте «Загрузки» до повтора.';
                    break;
                }
                if (d.serial === target && d.files.includes(f)) f.sent = true;
            }
        } catch {
            d.error = 'Связь прервалась. Проверьте «Загрузки» до повтора.';
        } finally {
            STAGES.pending = false;
            storyBar();
        }
    });
}
function storyBound(d) {
    return d?.uid && REC.steps.find(s => s.uid === d.uid && s.kind === 'type' && !s.args?.account);
}
function storySame(step,d) {
    if (!step || !!step.param !== (d.variable !== false)) return false;
    return (step.param ? REC.params[step.param]?.default : step.args.value) === d.text;
}
function storyBar() {
    const el = $('storyBar'), d = STAGES.linked;
    if (!el) return;
    el.hidden = !storyHere(d);
    if (el.hidden) { el.innerHTML = ''; return; }
    const error = storyIssue(d), post = d.kind === 'post';
    const sent = d.files.filter(f => f.sent).length, total = d.files.length;
    const bound = storyBound(d), same = storySame(bound,d), done = same && !error && d.checked && sent === total;
    const busy = STAGES.pending || REC.on || REC.runStarting || REC.run?.active;
    let hint = error, action = '';
    if (d.localKey && d.files.some(f=>!f.file) && same) hint = 'Порядок сохранён. Для новой передачи выберите файлы заново.';
    if (STAGES.pending) hint = `Передаём файлы · ${sent} из ${total}${sent < total ? ' · ' + d.files[sent].name : ''}`;
    else if (busy) hint = 'Дождитесь завершения пробы или остановите запись.';
    else if (!error && !d.checked) {
        hint = post ? 'Откройте канал на телефоне и сверьте название.' : 'Откройте профиль на телефоне и сверьте имя.';
        action = `<button class="sm primary story-wide" onclick="storyCheckProfile(true)">Вижу ${esc(d.profile)}</button>
            <button class="sm primary story-narrow" onclick="storyInspect()">Сверить ${post ? 'канал' : 'профиль'}</button>`;
    } else if (!error && sent < total) {
        hint = d.error || (sent ? `Передано ${sent} из ${total}` : 'Передача в «Загрузки» на одном телефоне.');
        action = `<button class="sm primary" onclick="storyTransfer()">Передать ${total-sent === 1 ? 'файл' : 'файлы · '+(total-sent)}</button>`;
    } else if (!error && !same) {
        hint = bound ? 'В сценарии пока прежний текст. Обновите шаг перед сохранением.' :
            (total ? 'Передано ' + sent + ' из ' + total + '. ' : '') + 'Добавится шаг сценария. На телефоне текст пока не вводится.';
        action = `<button class="sm primary" onclick="storyCaption()">${bound ? 'Обновить' : 'Добавить'} ${post ? 'текст поста' : 'подпись'}</button>`;
    } else if (done) {
        hint = (total ? 'Выбор файлов в приложении — вручную. ' : '') + 'Проверьте шаги перед сохранением. Публикация вручную.';
    }
    const names = d.files.map((f,i)=>`<li>${esc(f.name)} · ${f.sent ? 'передан' : f.file ? 'на компьютере' : 'выберите заново'}</li>`).join('');
    el.innerHTML = `<div class="story-context"><b>${esc(STORY[d.kind].title)} · ${esc(d.profile)}</b>
        <button class="sm ghost" onclick="storyEdit(STAGES.linked)" ${STAGES.pending?'disabled':''}>Изменить</button>
        <button class="sm ghost" aria-label="Скрыть черновик" ${STAGES.pending?'disabled':''} onclick="storyRelease();recRender()">${recIcon('x')}</button></div>
        <div class="story-next"><span role="status">${esc(hint)}</span>${action}</div>
        ${names ? `<details class="story-order"><summary>${d.kind==='album'?'Порядок фото':'Файл'} · ${d.files.some(f=>!f.file) ? 'нужен повторный выбор' : sent+' из '+total+' передано'}</summary><ol>${names}</ol></details>` : ''}`;
}
function storyParam(step,d) {
    const current = step.param;
    const shared = current && REC.steps.some(s => s !== step && s.param === current);
    if (d.variable === false) {
        if (current && !shared) delete REC.params[current];
        step.param = null;
        return;
    }
    let key = current && !shared ? current : '';
    if (!key) {
        const base = d.kind === 'post' ? 'post_text' : 'caption';
        key = base;
        let n = 1;
        while (key in REC.params) key = base + '_' + (++n);
    }
    const label = d.kind === 'post' ? 'Текст поста' : 'Подпись';
    REC.params[key] = {label:REC.params[key]?.label || label,default:d.text};
    step.param = key;
}
function storyCaption() {
    const d = STAGES.linked;
    if (!storyWritable(d) || storyIssue(d) || !d.checked || d.files.some(f => !f.sent)) return storyBar();
    const prior = storyBound(d);
    if (storySame(prior,d)) return;
    const step = prior || {kind:'type',uid:recStepUid(),args:{clear:false},
        stage:{id:recStepUid(),title:d.kind==='post' ? 'Ввести текст поста' : 'Ввести подпись'}};
    storyParam(step,d);
    step.args.value = d.text;
    d.uid = step.uid;
    if (prior) { recRender(); recSave(); }
    else recPush(step);
    storyBar();
}

/* Карточку подготовки храним локально по ключу рецепта и UID шага.
   Если в другой версии сменился UID, не привязываем прежние материалы. */
const storySession = new Map();
function storyRelease() {
    const d = STAGES.linked;
    if (d?.localKey) for (const f of d.files) {
        if (f.url) URL.revokeObjectURL(f.url);
        delete f.url;
    }
    STAGES.linked = null;
}
function storySavedKey(key,uid) {
    return STORY_KEY + 'saved.' + encodeURIComponent(key) + '.' + uid;
}
function storyRemember(key) {
    const d = STAGES.linked, step = storyBound(d);
    if (!step || !storySame(step,d)) return;
    const record = {...d,localKey:storySavedKey(key,step.uid)};
    storySession.delete(record.localKey);
    storySession.set(record.localKey,{serial:d.serial,revision:JSON.stringify(storyRecord(d)),
        files:d.files.map(({file,sent})=>({file,sent}))});
    if (storySession.size > 12) storySession.delete(storySession.keys().next().value);
    storyStore(record);
    if (!record.saved) toast('Сценарий сохранён. Не хватило места для списка материалов в браузере.', 'bad');
}
function storyRecall(key) {
    if (REC.edit?.key !== key) return;
    for (const step of REC.steps) {
        if (step.kind !== 'type' || step.args?.account || !step.uid) continue;
        const localKey = storySavedKey(key,step.uid);
        let kind;
        try { kind = JSON.parse(localStorage.getItem(localKey))?.kind; } catch { continue; }
        if (!Object.hasOwn(STORY,kind)) continue;
        const d = storyRead(kind,localKey);
        if (!d || !storySame(step,d)) continue;
        const recent = storySession.get(localKey);
        if (recent && recent.serial === S.active && recent.revision === JSON.stringify(storyRecord(d))) {
            d.files.forEach((f,i)=>Object.assign(f,recent.files[i]));
        }
        Object.assign(d,{uid:step.uid,localKey,serial:S.active,checked:false});
        STAGES.linked = d;
        return;
    }
}
