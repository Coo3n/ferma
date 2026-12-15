'use strict';

/* Галерея готовых сюжетов: вкладка раздела «Сценарии».

   Шапка: поиск, чипы платформ со счётчиками, «N из M». Карточка: плитка
   платформы, название, строка описания, бейджи (правится в конструкторе /
   только параметры / не проверено), «Что делает» — сворачиваемый список шагов,
   метки полей формы. Карточка сначала раскрывает сюжет; «Добавить в мои»
   доступно в одном раскрытом сюжете. После добавления — «Уже в моих · Открыть».

   Клавиатура (roving tabindex): стрелки — между карточками, Enter/Пробел —
   «Что делает», A — добавить, O — открыть добавленное. */

const GALLERY = {
    list: null,          // null — ещё грузим
    error: '',           // текст ошибки загрузки
    query: '',
    page: 0,
    matches: [],
    platform: '',        // '' — все
    open: new Set(),     // ключи карточек с раскрытым «Что делает»
    mine: {},            // ключ сюжета → ключ копии, добавленной в этой сессии
    busy: new Set(),     // ключи, которые добавляются прямо сейчас
    focus: '',           // карточка с tabindex=0
    loadSeq: 0,          // поздний ответ не заменяет свежий каталог или результат добавления
};

/* An unresolved add retains its identity through F5. Do not send if the
   browser cannot persist it: otherwise a lost response could create a copy. */
const GALLERY_PENDING_PREFIX = 'farm.gallery.add.v1.';
function galleryPending(key) {
    try {
        const command = sessionStorage.getItem(GALLERY_PENDING_PREFIX + key);
        return /^[A-Za-z0-9_-]{1,128}$/.test(command || '') ? command : '';
    } catch (_) { return ''; }
}
function galleryCommand(key) {
    const command = galleryPending(key) || crypto.randomUUID();
    try {
        sessionStorage.setItem(GALLERY_PENDING_PREFIX + key, command);
        if (sessionStorage.getItem(GALLERY_PENDING_PREFIX + key) !== command) throw Error();
    } catch (_) {
        throw Error('Браузер не сохранил команду. Добавление не отправлено.');
    }
    return command;
}
function galleryCommandDone(key, command) {
    try {
        if (galleryPending(key) === command) sessionStorage.removeItem(GALLERY_PENDING_PREFIX + key);
    } catch (_) { /* A retained receipt is safe to replay. */ }
}

/* ------------------------------------------------------------ чистые функции */

/* Поиск по словам: каждое слово запроса должно встретиться в названии,
   описании, платформе, шагах или метках полей. Платформа '' — все. */
const GALLERY_SAVED = '@saved';
function gallerySaved(key) {
    try { return localStorage.getItem('farm.template.v1.' + key) === '1'; }
    catch { return false; }
}
function galleryBookmark(key) {
    try {
        const name = 'farm.template.v1.' + key;
        if (gallerySaved(key)) localStorage.removeItem(name);
        else localStorage.setItem(name, '1');
    } catch { return toast(t('gallery.storage'), 'bad'); }
    const removed = GALLERY.platform === GALLERY_SAVED && !gallerySaved(key);
    if (removed) {
        const at = GALLERY.matches.findIndex(item => item.key === key);
        GALLERY.focus = (GALLERY.matches[at+1] || GALLERY.matches[at-1])?.key || '';
    }
    galleryRender();
    const preview = $('galPreview');
    if (preview?.dataset.key === key) {
        const button = preview.querySelector('.gal-save');
        const saved = gallerySaved(key);
        button.setAttribute('aria-pressed', String(saved));
        button.querySelector('span').textContent = saved ? t('gallery.unsave') : t('gallery.save');
        // A bookmark changes the grid. Restore focus to the replacement card on close.
        if (typeof modalReturn !== 'undefined') {
            modalReturn = document.querySelector('#galResults .gal-card[tabindex="0"]') || $('galPlatform');
        }
    }
}

function galleryFilter(items, query, platform) {
    const words = String(query || '').toLowerCase().split(/\s+/).filter(Boolean);
    return (items || []).filter(item => {
        if (platform === GALLERY_SAVED ? !gallerySaved(item.key) : platform && item.platform !== platform) return false;
        if (!words.length) return true;
        const hay = [
            item.name, item.description, gallerySummary(item), item.platform,
            ...(item.steps_text || []).map(s => s.text),
            ...(item.params || []).map(p => p.label),
        ].join(' ').toLowerCase();
        return words.every(w => hay.includes(w));
    });
}

/* Платформы с числом сюжетов: [[платформа, число], …] по алфавиту — порядок
   чипов не прыгает, пока человек печатает. */
function galleryPlatforms(items) {
    const counts = new Map();
    for (const item of items || []) {
        const name = item.platform || '';
        if (name) counts.set(name, (counts.get(name) || 0) + 1);
    }
    return [...counts.entries()].sort((a, b) => a[0].localeCompare(b[0], 'ru'));
}

/* Цвет плитки — из токенов, по имени платформы: одна и та же платформа всегда
   одного цвета. */
const GAL_TONES = ['mint', 'sage', 'forest'];

function galleryTone(platform) {
    let h = 0;
    for (const ch of String(platform || '')) h = (h * 31 + ch.charCodeAt(0)) >>> 0;
    return GAL_TONES[h % GAL_TONES.length];
}

function galleryIcon(platform) {
    const name = String(platform || '').toLowerCase();
    const brand = {vk: 'vk', 'вконтакте': 'vk', instagram: 'inst', inst: 'inst', tiktok: 'tiktok', telegram: 'tg', tg: 'tg'}[name];
    const icon = name.includes('spotify') ? 'music' : name.includes('youtube') ? 'video' : 'layers';
    return brand ? `<span class="gal-brand" data-brand="${brand}"></span>`
        : `<svg class="ic" aria-hidden="true"><use href="#i-${icon}"/></svg>`;
}

/* Icons are presentation only; text and server-provided nesting remain unchanged. */
function galleryStepIcon(text) {
    const value = String(text || '').toLowerCase();
    const icons = [
        [/^повтор|из повтора/, 'repeat'], [/^если|^развилка/, 'branch'], [/^с шансом/, 'dices'],
        [/пауз|^ждать|ожида/, 'timer'], [/провести|листает|листан|свайп/, 'swipe'],
        [/ввести|вводит|писать|комментар/, 'text-input'], [/нажа|лайк|избранное|подпис/, 'pointer'],
        [/^открыть|открывает|приложение установлено/, 'app'],
        [/закрыть приложение/, 'app-close'], [/ссылк/, 'external'],
        [/скриншот/, 'camera'], [/^закончить/, 'check-circle'], [/^провер|^убедиться/, 'check'],
    ];
    return (icons.find(([pattern]) => pattern.test(value)) || [null, 'play'])[1];
}

function galleryStepTone(icon) {
    if (['repeat', 'pointer', 'text-input', 'swipe'].includes(icon)) return 'action';
    if (['timer', 'branch', 'dices'].includes(icon)) return 'condition';
    if (['check', 'check-circle'].includes(icon)) return 'result';
    return 'app';
}

function galleryStepsHtml(steps) {
    const roots = [], stack = [];
    for (const [index, step] of (steps || []).entries()) {
        const depth = Math.max(0, parseInt(step.depth, 10) || 0);
        const node = {text: step.text, depth, number: index + 1, children: []};
        while (stack.length && stack[stack.length - 1].depth >= depth) stack.pop();
        (stack.length ? stack[stack.length - 1].children : roots).push(node);
        stack.push(node);
    }
    const render = nodes => nodes.map(node => {
        const icon = galleryStepIcon(node.text);
        const row = `<span class="gal-step-number">${node.number}</span><span class="gal-step-icon" data-tone="${galleryStepTone(icon)}" aria-hidden="true"><svg class="ic"><use href="#i-${icon}"/></svg></span><span class="gal-step-text">${esc(node.text)}</span>`;
        return `<li class="gal-step${node.children.length ? ' gal-step-block' : ''}" data-step="${node.number}" style="--d:${node.depth}">${node.children.length
            ? `<details class="gal-step-group"${node.depth === 0 ? ' open' : ''}><summary>${row}<svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary><ol>${render(node.children)}</ol></details>`
            : `<div class="gal-step-row">${row}</div>`}</li>`;
    }).join('');
    return render(roots);
}

/* A short map of the real first actions, before the full nested step list. */
function galleryPreviewPathHtml(steps) {
    const first = (steps || []).slice(0, 3);
    if (!first.length) return '';
    return `<div class="gal-preview-path"><span class="gal-preview-path-title">Первые действия</span><ol>${first.map(step => `<li><span class="gal-preview-path-icon" data-tone="${galleryStepTone(galleryStepIcon(step.text))}" aria-hidden="true"><svg class="ic"><use href="#i-${galleryStepIcon(step.text)}"/></svg></span><span class="gal-preview-path-text">${esc(step.text)}</span></li>`).join('')}</ol></div>`;
}

// Короткие подписи только для знакомых описаний. Когда автор изменит текст
// (например, добавит ограничение), сразу покажем его целиком, без обрезки.
const GALLERY_SUMMARIES = new Map([
    ['Листает вертикальную ленту (TikTok, YouTube Shorts, Reels) со случайной паузой на ролик.',
        'Листает любую ленту со случайными паузами.'],
    ['Ищет слова, запускает первый трек, слушает целиком или заданное время, лайкает по шансу.',
        'Первый трек по каждому запросу. Возможны лайки.'],
    ['Ищет слово, запускает первый трек, слушает полминуты-полторы, лайкает по шансу.',
        'Первый трек на 30–90 секунд. Возможен лайк.'],
    ['Открывает каналы по списку названий, проверяет открытие и листает посты; последний канал остаётся открытым. Ничего не пишет.',
        'Только чтение. Последний канал остаётся открытым.'],
    ['Находит точный канал, проверяет открытие и листает посты. Оставляет канал открытым. Ничего не пишет.',
        'Только чтение. Канал остаётся открытым.'],
    ['Листает ленту с паузой на видео, ставит лайки, добавляет в избранное, подписывается и пишет комментарии по шансам; меняет слова поиска.',
        'Возможны лайки, подписки, избранное и комментарии.'],
    ['Листает ленту VK с паузой, ставит лайки по шансу, соблюдая потолок за сутки.',
        'Ставит лайки выборочно, с лимитом на сутки.'],
    ['Открывает Shorts, смотрит ролики с паузой и ставит лайки по шансу.',
        'Смотрит ролики и иногда ставит лайки.'],
]);
function gallerySummary(item) {
    return GALLERY_SUMMARIES.get(item.description) || item.description || '';
}

const GALLERY_PLURALS = new Intl.PluralRules('ru');
function galleryCardMeta(item) {
    const n = item.steps_text?.length;
    const unit = {one:'шаг', few:'шага', many:'шагов'};
    const platform = item.platform !== 'Любая лента' && !item.name?.startsWith(item.platform) ? item.platform : '';
    return [platform, n ? n + ' ' + unit[GALLERY_PLURALS.select(n)] : '',
        item.verified ? '' : t('gallery.ne_proveren')].filter(Boolean).join(' · ');
}

/* state: {focus}. Все строки экранируются. */
function galleryCard(item, state) {
    const st = state || {}, key = esc(item.key), tab = st.focus ? 0 : -1;
    const pending = galleryPending(item.key);
    const saved = gallerySaved(item.key);
    const editHint = item.editable ? t('gallery.pravitsya_d') : t('gallery.tolko_parametry_d');
    const editLabel = item.editable ? t('gallery.pravitsya') : t('gallery.tolko_parametry');
    const tip = [editHint, item.verified ? '' : t('gallery.ne_proveren') + '. ' + t('gallery.ne_proveren_d')].filter(Boolean).join('\n');
    return `<article class="gal-card" data-key="${key}" data-tone="${galleryTone(item.platform)}" tabindex="${tab}" aria-haspopup="dialog" aria-label="${esc(item.name)}. Подробнее о сценарии">
      <header><span class="gal-tile" aria-hidden="true">${galleryIcon(item.platform)}</span>
        <div class="gal-head"><b title="${esc(item.name)}">${esc(item.name)}</b>
          <span class="gal-sub"><span class="gal-plat">${esc(galleryCardMeta(item))}</span>${item.added ? '<span class="gal-added">В ваших сценариях</span>' : ''}</span></div>
        ${saved ? `<span class="gal-saved" title="${esc(t('gallery.saved'))}"><svg class="ic" aria-hidden="true"><use href="#i-bookmark"/></svg></span>` : ''}
        <svg class="ic gal-chevron" aria-hidden="true"><use href="#i-right"/></svg></header>
      <p>${esc(gallerySummary(item))}</p>
      <footer><span class="gal-badge${item.editable ? ' ok' : ''}" title="${esc(tip)}"><span>${esc(editLabel)}</span></span>
        ${pending ? `<button type="button" class="sm gal-open" tabindex="${tab}" onclick="galleryAdd('${key}')">Проверить добавление</button>` : item.added ? `<button type="button" class="sm gal-open" tabindex="${tab}" title="${esc(t('gallery.details'))}" onclick="galleryOpenMine('${key}')">Открыть</button>` : ''}
      </footer>
    </article>`;
}

function galleryPreviewHtml(item) {
    const steps = item.steps_text || [], params = item.params || [];
    const saved = gallerySaved(item.key);
    return `<div id="galPreview" data-key="${esc(item.key)}">
      <div class="gal-preview-hero">
        <span class="gal-tile gal-preview-tile" aria-hidden="true">${galleryIcon(item.platform)}</span><div><div class="gal-preview-row">
          ${item.platform ? `<span class="gal-preview-platform">${esc(item.platform)}</span>` : ''}
          <button type="button" class="sm ghost gal-save" aria-pressed="${saved}" onclick="galleryBookmark(this.closest('#galPreview').dataset.key)"><svg class="ic" aria-hidden="true"><use href="#i-bookmark"/></svg><span>${esc(saved ? t('gallery.unsave') : t('gallery.save'))}</span></button></div>
          <p class="gal-preview-description">${esc(item.description)}</p>
          ${item.editable ? '<span class="gal-preview-editable">Шаги можно изменить в своей копии</span>' : ''}</div>
      </div>
      ${params.length ? `<div class="gal-preview-setup"><h3>Перед запуском</h3><ul class="gal-preview-params">${params.map(p => `<li>${esc(p.label || p.name)}</li>`).join('')}</ul></div>` : ''}
      ${!item.verified ? `<p class="gal-preview-note"><svg class="ic" aria-hidden="true"><use href="#i-info"/></svg><span>${esc(t('gallery.ne_proveren_d'))}</span></p>` : ''}
      ${galleryPreviewPathHtml(steps)}
      ${steps.length ? `<details class="gal-steps"><summary><span>Все шаги · ${steps.length}</span><svg class="ic chev" aria-hidden="true"><use href="#i-down"/></svg></summary><ol>${galleryStepsHtml(steps)}</ol></details>` : ''}
    </div>`;
}

function galleryPreviewActions(item) {
    const key = esc(item.key), busy = GALLERY.busy.has(item.key), pending = galleryPending(item.key);
    return (item.added && !pending ? `<button class="ghost danger gal-preview-remove" onclick="galleryRemoveMine('${key}')"><svg class="ic" aria-hidden="true"><use href="#i-trash"/></svg>Удалить из моих</button>` : '') + `<span class="sp"></span>`
      + (item.added && !pending ? `<button class="primary" onclick="closeModal();galleryOpenMine('${key}')">Открыть сценарий</button>`
        : `<button class="primary" ${busy ? 'disabled' : ''} onclick="galleryAdd('${key}')">${esc(busy ? 'Добавляю…' : pending ? 'Проверить добавление' : t('gallery.dobavit'))}</button>`);
}

function galleryPreviewUpdate(key) {
    const preview = $('galPreview');
    const item = (GALLERY.list || []).find(i => i.key === key);
    if (!preview || preview.dataset.key !== key || !item || !$('modal').classList.contains('on')) return;
    setHTML($('mActs'), galleryPreviewActions(item));
}

/* ---------------------------------------------------------------- отрисовка */

async function galleryShow() {
    GALLERY.error = '';
    if (!GALLERY.list) galleryRender();
    await galleryLoad();
}

async function galleryLoad() {
    const seq = ++GALLERY.loadSeq;
    try {
        const list = await api('/api/gallery');
        if (seq !== GALLERY.loadSeq) return;
        GALLERY.list = list;
        GALLERY.error = '';
    } catch (e) {
        if (seq !== GALLERY.loadSeq) return;
        GALLERY.error = e.message || String(e);
        if (GALLERY.list) toast(GALLERY.error, 'bad');
    }
    galleryRender();
}

function galleryRetry() {
    GALLERY.error = '';
    GALLERY.list = null;
    galleryRender();
    galleryLoad();
}

function gallerySkeleton() {
    const card = `<div class="gal-card gal-skel" aria-hidden="true">
        <div class="gal-skel-head"><span class="sk gal-skel-tile"></span><span class="sk-line sk" style="--w:55%"></span></div>
        <span class="sk-line sk"></span><span class="sk-line sk" style="--w:70%"></span>
        <span class="sk-chip sk" style="--w:120px"></span></div>`;
    return `<div class="gal-grid" aria-busy="true">${card.repeat(6)}</div>`;
}

function galleryChipsHtml(matches = galleryFilter(GALLERY.list,GALLERY.query,'')) {
    const list = GALLERY.list || [], platforms = galleryPlatforms(list);
    const hits = new Map(galleryPlatforms(matches));
    return `<label class="gal-platform-filter"><span>${esc(t('gallery.platforma'))}</span><select id="galPlatform" aria-label="${esc(t('gallery.platforma'))}" onchange="galleryPick(this.value)">
      <option value="">${esc(t('gallery.vse'))} · ${matches.length + (typeof storyMatches === 'function' ? storyMatches(GALLERY.query).length : 0)}</option>
      <option value="${GALLERY_SAVED}"${GALLERY.platform === GALLERY_SAVED ? ' selected' : ''}>${esc(t('gallery.saved'))} · ${matches.filter(i=>gallerySaved(i.key)).length}</option>
      ${platforms.map(([name]) => `<option value="${esc(name)}"${GALLERY.platform === name ? ' selected' : ''}>${esc(name)} · ${hits.get(name) || 0}</option>`).join('')}</select></label>`;
}

// The three social formats are independent shortcuts, not pageable templates.
const GALLERY_PAGE_SIZE = 24;
function galleryWindow(matches, page, focusedKey) {
    const index = matches.findIndex(item => item.key === focusedKey);
    const last = Math.max(0, Math.ceil(matches.length / GALLERY_PAGE_SIZE) - 1);
    const current = index >= 0 ? Math.floor(index / GALLERY_PAGE_SIZE) : Math.max(0, Math.min(last, page));
    const offset = current * GALLERY_PAGE_SIZE;
    return {current, offset, last, items: matches.slice(offset, offset + GALLERY_PAGE_SIZE)};
}

function galleryPager({current, last}, title, total) {
    if (!last) return title;
    const ranges = Array.from({length: last + 1}, (_, page) => {
        const offset = page * GALLERY_PAGE_SIZE;
        return `<option value="${page}"${page === current ? ' selected' : ''}>${offset + 1}–${Math.min(offset + GALLERY_PAGE_SIZE, total)} из ${total}</option>`;
    });
    return `<nav class="gal-pager" aria-label="${esc(t('gallery.pages'))}">
        ${title}
        <select id="galPage" aria-label="${esc(t('gallery.range'))}" onchange="galleryChangePage(Number(this.value),this.id)">${ranges.join('')}</select>
        <button id="galPrev" aria-label="${esc(t('gallery.prev_page'))}" onclick="galleryChangePage(GALLERY.page-1,this.id)" ${current===0?'disabled':''}><svg class="ic" aria-hidden="true"><use href="#i-left"/></svg></button>
        <button id="galNext" aria-label="${esc(t('gallery.next_page'))}" onclick="galleryChangePage(GALLERY.page+1,this.id)" ${current===last?'disabled':''}><svg class="ic" aria-hidden="true"><use href="#i-right"/></svg></button>
    </nav>`;
}

function galleryChangePage(page, controlId) {
    const first = GALLERY.matches[page * GALLERY_PAGE_SIZE];
    if (!first || page === GALLERY.page) return;
    GALLERY.page = page;
    GALLERY.focus = first.key;
    galleryRender();
    const control = $(controlId);
    (control?.disabled ? $('galPage') : control)?.focus({preventScroll:true});
    const box = $('galList'), results = $('galResults') || box;
    box.scrollTop += results.getBoundingClientRect().top - box.getBoundingClientRect().top;
}

function galleryRender() {
    if (!$('galList')) return;
    if (typeof stageGallery === 'function') stageGallery();
    const box = $('galResults') || $('galList');
    const active = document.activeElement;
    const focusedCard = active && active.closest && active.closest('#galList .gal-card[data-key]');
    const focusedKey = focusedCard && focusedCard.dataset.key;
    const focusedButton = focusedCard ? [...focusedCard.querySelectorAll('button')].indexOf(active) : -1;
    const list = GALLERY.list;
    const chips = $('galChips');
    const count = $('galCount');
    if (!list) {
        GALLERY.matches = [];
        if (chips) setHTML(chips, '');
        if (count) count.textContent = '';
        if (GALLERY.error) {
            setHTML(box, emptyBig({
                art: 'calm', title: esc(t('gallery.oshibka')), text: esc(GALLERY.error),
                action: {label: esc(t('gallery.povtorit')), onClick: 'galleryRetry()', icon: 'refresh'},
            }));
        } else {
            setHTML(box, gallerySkeleton());
        }
        return;
    }
    if (!list.length) {
        GALLERY.matches = [];
        if (chips) setHTML(chips, '');
        if (count) count.textContent = '';
        setHTML(box, emptyBig({intro: true, image:'assets/illustrations/farm-ready.png',
            title: t('gallery.pusto'), text: t('gallery.pusto_d'),
            action:{label:t('welcome.prepare'), icon:'scroll', onClick:"showView('scen')"}}));
        return;
    }
    const matches = galleryFilter(list, GALLERY.query, '');
    const shown = GALLERY.platform ? galleryFilter(matches, '', GALLERY.platform) : matches;
    GALLERY.matches = shown;
    if (chips) setHTML(chips, galleryChipsHtml(matches));
    if (count) {
        const extras = typeof storyMatches === 'function' ? storyMatches('').length : 0;
        const n = shown.length + (extras && !GALLERY.platform ? storyMatches(GALLERY.query).length : 0);
        count.textContent = t('gallery.naydeno', {n, total:list.length + extras});
        count.hidden = n === list.length + extras;
    }
    if (!shown.length) {
        if ($('storyGallery') && !$('storyGallery').hidden) {
            if (count) count.hidden = true;
            setHTML(box, '');
            return;
        }
        const noBookmarks = GALLERY.platform === GALLERY_SAVED && !GALLERY.query.trim();
        setHTML(box, emptyBig({
            image: 'assets/illustrations/farm-phone-search-empty.png', title: esc(noBookmarks ? t('gallery.saved_empty') : t('gallery.nichego')),
            text: esc(noBookmarks ? t('gallery.save_hint') : t('gallery.nichego_d')),
            action: {label: esc(noBookmarks ? t('welcome.templates') : t('gallery.sbrosit')), onClick: 'galleryReset()'},
        }));
        return;
    }
    const page = galleryWindow(shown, GALLERY.page, GALLERY.focus);
    GALLERY.page = page.current;
    if (!page.items.some(item => item.key === GALLERY.focus)) GALLERY.focus = page.items[0].key;
    const head = $('storyGallery') && !$('storyGallery').hidden ? `<h3 class="story-section">${esc(t('story.templates'))}</h3>` : '';
    // Roving tabindex is live DOM state. Keep it out of the markup cache so
    // refreshing identical data after an arrow key does not replace the grid.
    setHTML(box, `${galleryPager(page, head, shown.length)}<div class="gal-grid">${page.items.map(item => galleryCard(item)).join('')}</div>`);
    galleryFocusCard(GALLERY.focus, false);
    if (focusedKey && !active.isConnected) {
        const card = galleryCards().find(el => el.dataset.key === focusedKey);
        if (card) {
            const button = card.querySelectorAll('button')[focusedButton];
            (button && !button.disabled ? button : card).focus({preventScroll:true});
        }
    }
}

function gallerySearch(value) {
    if ($('galList')) $('galList').scrollTop = 0;
    GALLERY.focus = '';
    GALLERY.page = 0;
    GALLERY.query = value;
    galleryRender();
}

function galleryPick(platform) {
    if ($('galList')) $('galList').scrollTop = 0;
    GALLERY.focus = '';
    GALLERY.page = 0;
    GALLERY.platform = platform;
    galleryRender();
    $('galPlatform')?.focus();
}

function galleryReset() {
    if ($('galList')) $('galList').scrollTop = 0;
    GALLERY.focus = '';
    GALLERY.page = 0;
    GALLERY.query = '';
    GALLERY.platform = '';
    const input = $('galSearch');
    if (input) input.value = '';
    galleryRender();
    if (input) input.focus();
}

/* ----------------------------------------------------------------- действия */

/* Подробности не меняют геометрию каталога; закрытие возвращает фокус в карточку. */
function galleryToggle(key) {
    const item = (GALLERY.list || []).find(i => i.key === key);
    if (!item) return;
    $('mTitle').textContent = item.name;
    $('mBody').innerHTML = galleryPreviewHtml(item);
    $('mActs').innerHTML = galleryPreviewActions(item);
    modalSheet('wide');
    openModal();
}

async function galleryRemoveMine(key) {
    const item = (GALLERY.list || []).find(i => i.key === key);
    if (!item?.added || galleryPending(key) || GALLERY.busy.has(key)) return;
    const remembered = GALLERY.mine[key];
    const target = ((S.scenarios || []).some(s => s.key === remembered) && remembered) || item.added_key;
    if (!target) return;
    try {
        if (!(S.scenarios || []).some(s => s.key === target)) await loadScenarios(true);
        const copy = (S.scenarios || []).find(s => s.key === target);
        if (!copy || copy.template) {
            toast('Копия недоступна для удаления. Обновите список сценариев.', 'bad');
            return;
        }
        closeModal();
        deleteScenario(target, async () => {
            delete GALLERY.mine[key];
            await galleryLoad();
        });
    } catch (e) { toast(e.message, 'bad'); }
}

/* Клик по телу карточки — предпросмотр: то же, что «Что делает». */
function galleryCardClick(event, key) {
    if (event.target.closest('button')) return;
    galleryFocusCard(key, false);
    galleryToggle(key);
}

async function galleryAdd(key) {
    if (GALLERY.busy.has(key)) return;
    GALLERY.busy.add(key);
    galleryRender();
    galleryPreviewUpdate(key);
    let res, command;
    try {
        command = galleryCommand(key);
        res = await api(`/api/gallery/${encodeURIComponent(key)}/add`, {
            method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({command_id: command}),
        });
        if (!res || typeof res.key !== 'string' || !/^[a-z][a-z0-9_]*$/.test(res.key)) {
            throw Error('Не удалось подтвердить добавление. Повторите проверку.');
        }
    } catch (e) {
        GALLERY.busy.delete(key);
        galleryRender();
        galleryPreviewUpdate(key);
        toast(e.message, 'bad');
        return;
    }
    galleryCommandDone(key, command);
    GALLERY.busy.delete(key);
    ++GALLERY.loadSeq;
    if (res.missing) {
        delete GALLERY.mine[key];
        const item = (GALLERY.list || []).find(i => i.key === key);
        if (item) { item.added = false; delete item.added_key; }
        galleryRender();
        galleryPreviewUpdate(key);
        toast('Добавленная ранее копия удалена. При необходимости добавьте сценарий заново.', 'bad');
        return;
    }
    GALLERY.mine[key] = (res && res.key) || key;
    const item = (GALLERY.list || []).find(i => i.key === key);
    if (item) {
        item.added = true;
        item.added_key = GALLERY.mine[key];
    }
    galleryRender();
    galleryPreviewUpdate(key);
    try {
        await loadScenarios(true);
        await galleryLoad();
    } catch (e) {
        toast(e.message, 'bad');
    }
    galleryRender();
    toast(t('gallery.dobavlen'), 'ok', {label: t('gallery.otkryt'), onClick: () => galleryOpenMine(key)});
}

/* Открыть добавленное: рецепт — в конструктор (то же, что «Править» в списке
   сценариев), код — выбрать в «Сценариях». */
async function galleryOpenMine(key) {
    if (galleryPending(key)) { await galleryAdd(key); return; }
    const item = (GALLERY.list || []).find(i => i.key === key);
    const remembered = GALLERY.mine[key];
    const stillExists = remembered && (S.scenarios || []).some(s => s.key === remembered);
    // После перезагрузки ключ даёт сервер; удалённая копия из памяти не важнее его.
    const target = (stillExists && remembered) || (item && item.added_key) || remembered || key;
    // Both template types open their saved copy. Picking a phone belongs
    // to the explicit edit or launch action, not the gallery preview.
    if (document.querySelector('#modal.on #galPreview')) closeModal();
    showView('scen');
    if (!(S.scenarios || []).some(s => s.key === target)) await loadScenarios(true);
    pickScenario(target);
    const row = document.querySelector('#scList .sc.on');
    if (row) row.scrollIntoView({block: 'nearest'});
}

/* ----------------------------------------------------------------- клавиатура */

function galleryCards() {
    return [...document.querySelectorAll('#galList .gal-card[data-key]')];
}

/* Roving tabindex: tabindex=0 только у выбранной карточки и её кнопок. */
function galleryFocusCard(key, focus) {
    GALLERY.focus = key;
    for (const card of galleryCards()) {
        const on = card.dataset.key === key;
        const tab = on ? 0 : -1;
        if (card.tabIndex !== tab) {
            card.tabIndex = tab;
            card.querySelectorAll('button').forEach(b => { b.tabIndex = tab; });
        }
        if (on && focus) {
            card.focus({preventScroll:true});
            card.scrollIntoView({block:'nearest'});
        }
    }
}

function galleryColumns(cards) {
    if (cards.length < 2) return 1;
    const top = cards[0].offsetTop;
    const n = cards.findIndex(c => c.offsetTop !== top);
    return n < 0 ? cards.length : n;
}

function galleryKey(event) {
    const card = event.target.closest && event.target.closest('.gal-card[data-key]');
    if (!card || event.ctrlKey || event.metaKey || event.altKey) return;
    const key = card.dataset.key;
    const onButton = event.target.closest('button');
    const cards = galleryCards();
    const at = cards.indexOf(card);
    const cols = galleryColumns(cards);
    const move = {ArrowRight: 1, ArrowLeft: -1, ArrowDown: cols, ArrowUp: -cols}[event.key];
    const item = (GALLERY.list || []).find(i => i.key === key);
    const absolute = GALLERY.page * GALLERY_PAGE_SIZE + at;
    const target = move ? absolute + move : {Home:0, End:GALLERY.matches.length - 1,
        PageDown:absolute + GALLERY_PAGE_SIZE, PageUp:absolute - GALLERY_PAGE_SIZE}[event.key];
    if (Number.isInteger(target)) {
        event.preventDefault();
        const index = Math.max(0, Math.min(GALLERY.matches.length - 1, target));
        const next = GALLERY.matches[index];
        if (next) {
            if (Math.floor(index / GALLERY_PAGE_SIZE) !== GALLERY.page) {
                GALLERY.focus = next.key;
                galleryRender();
            }
            galleryFocusCard(next.key, true);
        }
    } else if ((event.key === 'Enter' || event.key === ' ') && !onButton) {
        event.preventDefault();
        galleryToggle(key);
    } else if ('aAфФ'.includes(event.key) && event.key.length === 1) {
        if (item && !item.added) {
            event.preventDefault();
            galleryAdd(key);
        }
    } else if ('oOщЩ'.includes(event.key) && event.key.length === 1) {
        if (item && item.added) {
            event.preventDefault();
            galleryOpenMine(key);
        }
    }
}

function galleryInit() {
    const box = $('galList');
    if (box && !box._galBound) {
        box._galBound = true;
        box.addEventListener('keydown', galleryKey);
        box.addEventListener('click', e => {
            const card = e.target.closest('.gal-card[data-key]');
            if (card) galleryCardClick(e, card.dataset.key);
        });
        box.addEventListener('focusin', e => {
            const card = e.target.closest('.gal-card[data-key]');
            if (card && card.dataset.key !== GALLERY.focus) galleryFocusCard(card.dataset.key, false);
        });
    }
    const input = $('galSearch');
    if (input && !input._galBound) {
        input._galBound = true;
        // A floating shortcut hint covered navigation while typing.
        input.setAttribute('aria-description', t('gallery.klavishi'));
        input.removeAttribute('title');
        delete input.dataset.tip;
        input.addEventListener('keydown', e => {
            if (e.key === 'ArrowDown') {
                const first = galleryCards()[0];
                if (first) {
                    e.preventDefault();
                    galleryFocusCard(first.dataset.key, true);
                }
            } else if (e.key === 'Escape' && input.value) {
                e.stopPropagation();
                galleryReset();
            }
        });
    }
}

if (typeof document !== 'undefined' && document.addEventListener) {
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', galleryInit);
    else galleryInit();
}
