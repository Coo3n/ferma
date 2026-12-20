/* Блоки конструктора — рамки вокруг шагов, которые меняют ход сценария:

     ↻ Повторять 10 мин          — крутить шаги внутри (ctx.loop)
     🎲 С шансом 15%             — выполнить шаги внутри иногда (ctx.chance)
     🔎 Пока не найдёшь «…»      — крутить шаги, пока цель не появится (ctx.until_found)
     👁 Если на экране «…»       — выполнить шаги, только если цель есть / нет (ctx.seen)

   Сценарий — плоский список шагов, поэтому блок — тоже шаг (заголовок), а
   шаги внутри помнят свой блок: step.parent = id заголовка. Блоки
   вкладываются (повтор → с шансом), не глубже BLOCK_DEPTH_MAX. На сервер
   уходит span — сколько шагов за заголовком входит в блок (recPayload),
   обратно — по span (recBlocksFromSpan).

   Почему ссылка на блок, а не span в шаге: список правят руками — тащат,
   удаляют, дописывают записью. «Следующие N шагов» от каждой правки
   съезжали бы, а ссылка остаётся при шаге: вытащили шаг за рамку — вышел,
   бросили внутрь — вошёл (blockPlace). */

const BLOCK_DEPTH_MAX = 3;
const BLOCK_KINDS = {
    loop: {icon: 'repeat', defaults: () => ({times: 10, pause_min: 1, pause_max: 3, watch: true})},
    chance: {icon: 'dices', defaults: () => ({percent: 15})},
    until: {icon: 'search', defaults: () => ({tries: 20, on_fail: 'skip'})},
    if_seen: {icon: 'eye', defaults: () => ({negate: false, timeout: 3})},
    if_phone: {icon: 'phone', defaults: () => ({check: 'app_installed', negate: false})},
};
const UNTIL_ON_FAIL = ['skip', 'fail', 'ask'];
const UNTIL_FEATS = ['textContains', 'text', 'resourceId', 'descriptionContains'];

/* Поля каждой проверки «если на телефоне» — как steps.PHONE_CHECKS. */
const PHONE_CHECK_FIELDS = {
    app_installed: ['package'], app_older: ['package', 'version'], battery_below: ['percent'],
    offline: [], space_below: ['gb'], no_account: ['platform'],
};

function phoneCheckName(c) {
    return c === 'app_installed' ? t('rec.tel_c_app') : c === 'app_older' ? t('rec.tel_c_older')
        : c === 'battery_below' ? t('rec.tel_c_battery') : c === 'offline' ? t('rec.tel_c_offline')
        : c === 'space_below' ? t('rec.tel_c_space') : t('rec.tel_c_account');
}

function phoneCheckText(a) {
    const app = a.package ? recApp(a.package) : t('rec.tel_prilozhenie');
    const p = PLATFORM_NAMES[a.platform] || a.platform || '';
    switch (a.check) {
        case 'app_installed':
            return a.negate ? t('rec.tel_net_prilozheniya', {app}) : t('rec.tel_est_prilozhenie', {app});
        case 'app_older':
            return a.negate ? t('rec.tel_versiya_ne_nizhe', {app, v: a.version || '?'})
                : t('rec.tel_versiya_nizhe', {app, v: a.version || '?'});
        case 'battery_below':
            return a.negate ? t('rec.tel_zaryad_ne_menshe', {n: a.percent}) : t('rec.tel_zaryad_menshe', {n: a.percent});
        case 'offline':
            return a.negate ? t('rec.tel_est_internet') : t('rec.tel_net_interneta');
        case 'space_below':
            return a.negate ? t('rec.tel_mesta_hvataet', {n: recNum(a.gb)}) : t('rec.tel_malo_mesta', {n: recNum(a.gb)});
        default:
            return a.negate ? t('rec.tel_akkaunt_est', {p}) : t('rec.tel_net_akkaunta', {p});
    }
}

/* Ключи строк — буквально: test_strings ищет t('…') в коде. */
function untilFeatName(k) {
    return k === 'text' ? t('rec.feat_text') : k === 'resourceId' ? t('rec.feat_id')
        : k === 'descriptionContains' ? t('rec.feat_opisanie') : t('rec.feat_text_contains');
}

function untilOnFailName(v) {
    return v === 'fail' ? t('rec.on_fail_stop') : v === 'ask' ? t('rec.on_fail_ask') : t('rec.on_fail_skip');
}

function blockAddedHint(kind) {
    if (kind === 'if_seen') return t('rec.blok_dobavlen_esli');
    if (kind === 'if_phone') return t('rec.blok_dobavlen_telefon');
    return kind === 'chance' ? t('rec.blok_dobavlen_shans')
        : kind === 'until' ? t('rec.blok_dobavlen_poka') : t('rec.blok_dobavlen_povtor');
}

function blockIsHead(step) {
    return !!(step && BLOCK_KINDS[step.kind]);
}

function blockById() {
    return new Map(REC.steps.map(s => [s.id, s]));
}

/* Цепочка блоков над шагом: ближайший первым. */
function blockChain(step, byId) {
    const map = byId || blockById();
    const out = [];
    let p = step && step.parent;
    while (p != null && map.has(p) && out.length <= BLOCK_DEPTH_MAX + 1) {
        out.push(p);
        p = map.get(p).parent;
    }
    return out;
}

function blockDepth(step) {
    return blockChain(step).length;
}

/* Шаги внутри блока (на любой глубине) — подряд за заголовком. */
function blockInside(head) {
    const byId = blockById();
    const at = REC.steps.indexOf(head);
    const out = [];
    for (let i = at + 1; i < REC.steps.length && blockChain(REC.steps[i], byId).includes(head.id); i++) {
        out.push(REC.steps[i]);
    }
    return out;
}

function blockOf(step) {
    return blockIsHead(step) ? [step, ...blockInside(step)] : [step];
}

// Pair identity is local to adjacent siblings. A pasted copy can reuse the
// identifier without ever linking back to the original.
function blockPairHead(step) {
    if (!step?.args?.pair_id) return null;
    if (!step.args.otherwise) return step;
    const pos = REC.steps.indexOf(step);
    for (let i = pos - 1; i >= 0; i--) {
        const node = REC.steps[i];
        if ((node.parent ?? null) !== (step.parent ?? null)) continue;
        return node.kind === step.kind && !node.args.otherwise && node.args.pair_id === step.args.pair_id
            && i + blockOf(node).length === pos ? node : null;
    }
    return null;
}

function blockPairOther(step) {
    const head = blockPairHead(step);
    if (!head || step !== head) return head;
    const other = REC.steps[REC.steps.indexOf(head) + blockOf(head).length];
    return other?.kind === head.kind && other.args.otherwise && other.args.pair_id === head.args.pair_id
        && (other.parent ?? null) === (head.parent ?? null) ? other : null;
}

function blockPairGroup(step) {
    const head = blockPairHead(step), other = head && blockPairOther(head);
    return other ? [...blockOf(head), ...blockOf(other)] : blockOf(step);
}


/* Порядок в списке — источник правды. Идём сверху, держим стек открытых
   блоков: шаг принадлежит блоку из стека — закрываем вложенные до него;
   нет — смотрим на следующий шаг: он внутри открытого блока — значит, этот
   шаг вставлен в середину и тоже внутри; иначе шаг вне блоков.

   Пустой блок остаётся: удалить последний шаг внутри — не значит выбросить
   рамку с её настройками (раньше она пропадала молча, а новый блок ради этого
   создавался с паузой-заготовкой). Пустую рамку не пускает только сохранение
   и запуск — blockEmptyCheck. */
function recBlocksFix() {
    REC.steps.forEach(s => {
        if ('inLoop' in s) {             // черновики до блоков: повтор помечал inLoop
            if (s.parent == null && s.inLoop) s.parent = s.inLoop;
            delete s.inLoop;
        }
    });
    {
        const byId = blockById();
        const stack = [];
        REC.steps.forEach((step, i) => {
            if (step.parent != null && stack.includes(step.parent)) {
                while (stack[stack.length - 1] !== step.parent) stack.pop();
            } else {
                const next = REC.steps[i + 1];
                const nextChain = next ? blockChain(next, byId) : [];
                let adopt = null;
                for (let k = stack.length - 1; k >= 0; k--) {
                    if (nextChain.includes(stack[k])) {
                        adopt = stack[k];
                        break;
                    }
                }
                step.parent = adopt;
                if (adopt == null) stack.length = 0;
                else while (stack[stack.length - 1] !== adopt) stack.pop();
            }
            if (blockIsHead(step)) stack.push(step.id);
        });
    }
}

/* Перед сохранением и запуском: пустой блок сервер не примет («хотя бы один
   шаг»), а человеку нужно знать, какой именно. Раскрываем его и говорим. */
function blockEmptyCheck() {
    if (REC.steps.some(step => step.args?.pair_id && !blockPairOther(step))) {
        toast('Ветки «Если» и «Иначе» должны быть рядом. Отмените последнее изменение.', 'bad');
        return false;
    }
    const head = REC.steps.find(s => blockIsHead(s) && !blockInside(s).length);
    if (!head) return true;
    REC.open = head.id;
    REC.fold?.delete(head.id);
    recRender();
    if (typeof stepReveal === 'function') stepReveal(head, true, true);
    toast(t('rec.blok_pustoy', {n: REC.steps.indexOf(head) + 1}), 'bad');
    return false;
}

/* Место вставки остаётся рядом с «Добавить шаг», даже когда блок
   свёрнут или новая команда оказалась за краем списка. */
function blockCursorOwner() {
    const cursor = REC.insertAfter != null && recFind(REC.insertAfter);
    if (!cursor) return null;
    return blockIsHead(cursor) ? cursor : cursor.parent != null ? recFind(cursor.parent) : null;
}

function blockCursorSync() {
    const add = $('btnRecAdd');
    if (!add?.parentElement) return;
    const owner = blockCursorOwner();
    let panel = $('blockCursor');
    if (!owner) {
        panel?.remove();
        return;
    }
    if (!panel) {
        panel = document.createElement('div');
        panel.id = 'blockCursor';
        panel.innerHTML = `<span role="status"></span>
          <button type="button" class="sm ghost" onclick="recBlockExit()">${esc(t('rec.exit_block'))}</button>`;
        add.before(panel);
    }
    panel.firstElementChild.textContent = t('rec.inserting_block', {n: REC.steps.indexOf(owner) + 1});
}

function blockEmptyRow(head) {
    if (!blockIsHead(head) || blockInside(head).length || REC.fold?.has(head.id)
        || (REC.fold?.size && blockChain(head).some(id => REC.fold.has(id)))) return '';
    const depth = blockDepth(head) + 1;
    return `<div class="rs rs-empty rs-depth-${depth} rs-in-${head.kind} rs-block-end"
        title="${esc(t('rec.blok_pustoy_hint'))}"
        ondragover="event.preventDefault();this.classList.add('over-down')"
        ondragleave="this.classList.remove('over-down')"
        ondrop="recDrop(event, ${head.id})">
        <button class="sm ghost blk-enter" onclick="recBlockEnter(${head.id})">${recIcon('plus')}${esc(t('rec.enter_block'))}</button>
        ${S.active && !(REC.insertAfter === head.id && REC.on)
            ? `<button class="sm ghost" onclick="recBlockRecordInto(${head.id})">${esc(t('rec.zapisat_syuda'))}</button>` : ''}
      </div>`;
}

function blockSetCursor(id) {
    const head = recFind(id);
    if (!blockIsHead(head)) return false;
    if (REC.sel?.size) {
        toast(t('rec.block_unselect'));
        return false;
    }
    if (!REC.insertAfter) {
        REC.bannerBefore = REC.bannerMsg || '';
        REC.bannerBeforeTone = REC.bannerTone;
    }
    if (REC.blockPick != null) recBlockPickToggle(REC.blockPick);
    REC.fold?.delete(id);
    REC.insertAfter = id;
    recRender();
    return true;
}

function recBlockEnter(id) {
    if (blockSetCursor(id)) return recLibOpen();
}

function recBlockRecordInto(id) {
    if (!S.active || !blockSetCursor(id)) return;
    if (!REC.on) return recStart();
}

function recBlockExit() {
    REC.insertAfter = null;
    recRender();
    $('btnRecAdd')?.focus?.({preventScroll:true});
}

/* Перестановка (стрелки, перетаскивание) может загнать блок с вложенными в
   ещё один блок — глубже BLOCK_DEPTH_MAX. Сервер такой сценарий не примет,
   а узнал бы человек об этом только при сохранении. Поэтому перестановку,
   после которой стало слишком глубоко, откатываем сразу и говорим почему. */
function blockSnap() {
    return REC.steps.map(s => [s, s.parent ?? null]);
}

function blockUndoIfTooDeep(snap) {
    const byId = blockById();
    const ok = REC.steps.every(s => blockChain(s, byId).length + (blockIsHead(s) ? 1 : 0) <= BLOCK_DEPTH_MAX);
    if (ok) return false;
    REC.steps = snap.map(([s, parent]) => {
        s.parent = parent;
        return s;
    });
    toast(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}), 'bad');
    return true;
}

/* Рецепт с сервера: span → ссылки на блоки. */
function recBlocksFromSpan(steps = REC.steps, parent = null) {
    const open = [];   // [id, индекс последнего шага блока]
    steps.forEach((step, i) => {
        while (open.length && i > open[open.length - 1][1]) open.pop();
        step.parent = open.length ? open[open.length - 1][0] : parent;
        if (blockIsHead(step)) {
            open.push([step.id, i + (Number(step.args.span) || 0)]);
            delete step.args.span;
        }
    });
}

/* Аргументы заголовка для сервера: span + настройки своего вида. */
function blockPayloadArgs(step) {
    const a = step.args.otherwise ? blockPairHead(step)?.args || step.args : step.args;
    const out = {span: blockInside(step).length};
    if (step.args.pair_id) out.pair_id = step.args.pair_id;
    if (step.args.otherwise) out.otherwise = true;
    if (step.kind === 'loop') {
        if (a.minutes != null) out.minutes = Number(a.minutes);
        else out.times = Number(a.times) || 1;
        if (a.pause_min != null && a.pause_max != null) {
            out.pause_min = Number(a.pause_min);
            out.pause_max = Math.max(Number(a.pause_min), Number(a.pause_max));
        }
        if (a.watch) out.watch = true;
    } else if (step.kind === 'chance') {
        out.percent = Math.min(100, Math.max(1, Number(a.percent) || 1));
    } else if (step.kind === 'until') {
        out.tries = Math.max(1, Math.round(Number(a.tries) || 20));
        out.on_fail = UNTIL_ON_FAIL.includes(a.on_fail) ? a.on_fail : 'skip';
    } else if (step.kind === 'if_seen') {
        out.negate = !!a.negate;
        out.timeout = Math.min(60, Math.max(0, Number(a.timeout ?? 3)));
    } else if (step.kind === 'if_phone') {
        out.check = a.check;
        out.negate = !!a.negate;
        for (const f of PHONE_CHECK_FIELDS[a.check] || []) {
            out[f] = f === 'percent' || f === 'gb' ? Number(a[f]) : String(a[f] ?? '');
        }
    }
    if (out.otherwise) out.negate = !a.negate;
    return out;
}

function blockLoopMeasure(a) {
    if (a.minutes != null) return t('rec.povtor_minut', {n: recNum(a.minutes)});
    return t('rec.povtor_raz', {n: a.times, slovo: declOfNum(Number(a.times), t('rec.raz_formy').split('|'))});
}

/* Цель блока в подписи — само слово в кавычках («Подписаться»), без «по
   тексту / по внутреннему имени»: заголовок читают, а не разбирают. */
function blockTargetName(args) {
    const fields = recParseArgs(args);
    const first = fields && Object.values(fields).find(value => typeof value === 'string');
    if (!first) return recFeatText(args);
    if (fields.resourceId && typeof recFriendlyTarget === 'function' && recFriendlyTarget(first))
        return recFriendlyTarget(first);
    let v = first;
    if (/^resourceId/.test(args)) v = v.split('/').pop().replace(/_/g, ' ');
    if (/^resourceIdMatches/.test(args)) v = v.replace(/^\.\*\//, '').replace(/\$$/, '').replace(/\\(.)/g, '$1').replace(/_/g, ' ');
    return `«${v}»`;
}

function blockTarget(step) {
    const first = (step.any || [])[0];
    return first ? blockTargetName(first) : t('rec.ne_zadano_v_zagolovke');
}

function blockLabel(step) {
    if (step.args.otherwise) return t('rec.block_else');
    if (step.kind === 'if_phone') return phoneCheckText(step.args);
    if (step.kind === 'loop') return t('rec.povtoryat', {mera: blockLoopMeasure(step.args)});
    if (step.kind === 'chance') return t('rec.s_shansom', {p: recNum(step.args.percent)});
    if (step.kind === 'until' && !step.any?.length) return t('rec.dob_until');
    if (step.kind === 'if_seen') {
        if (!step.any?.length) return step.args.negate ? t('rec.l_esli_net') : t('rec.l_esli');
        return step.args.negate ? t('rec.esli_net', {chto: blockTarget(step)})
            : t('rec.esli_est', {chto: blockTarget(step)});
    }
    return t('rec.poka_ne_naydesh', {chto: blockTarget(step)});
}

/* Предпросмотр строки — зеркалит codegen (_loop / _chance / _until). */
function blockCode(step) {
    if (step.args.otherwise) return 'else:';
    const a = blockPayloadArgs(step);
    if (step.kind === 'chance') return `if ctx.chance(${recNum(a.percent)}):`;
    if (step.kind === 'if_phone') {
        const parts = [JSON.stringify(a.check)];
        for (const f of ['package', 'version', 'platform']) if (a[f] != null) parts.push(`${f}=${JSON.stringify(a[f])}`);
        for (const f of ['percent', 'gb']) if (a[f] != null) parts.push(`${f}=${recNum(a[f])}`);
        return `if ${a.negate ? 'not ' : ''}ctx.phone_is(${parts.join(', ')}):`;
    }
    if (step.kind === 'if_seen') {
        const цель = (step.any || []).map(x => `dict(${x})`).join(', ');
        return `if ${a.negate ? 'not ' : ''}ctx.seen([${цель}], timeout=${recNum(a.timeout)}):`;
    }
    if (step.kind === 'until') {
        const цель = (step.any || []).map(x => `dict(${x})`).join(', ');
        const fail = a.on_fail !== 'skip' ? `, on_fail=${JSON.stringify(a.on_fail)}` : '';
        return `for _ in ctx.until_found([${цель}], tries=${a.tries}${fail}):`;
    }
    const parts = [a.times != null ? `times=${a.times}` : `minutes=${recNum(a.minutes)}`];
    if (a.pause_min != null) parts.push(`pause=(${recNum(a.pause_min)}, ${recNum(a.pause_max)})`);
    if (a.watch) parts.push('watch=True');
    return `for _ in ctx.loop(${parts.join(', ')}):`;
}

/* Классы строки списка: заголовок блока, глубина, вид ближайшего блока и
   «последняя строка блока» — по ним CSS рисует рамки прямо в списке. */
function blockRowClass(step) {
    const byId = blockById();
    const chain = blockChain(step, byId);
    const cls = [];
    if (chain.length) {
        cls.push(`rs-depth-${chain.length}`, `rs-in-${byId.get(chain[0]).kind}`);
        const next = REC.steps[REC.steps.indexOf(step) + 1];
        if (!next || !blockChain(next, byId).includes(chain[0])) cls.push('rs-block-end');
    }
    if (blockIsHead(step)) cls.push('rs-block', `rs-block-${step.kind}`);
    return cls.join(' ');
}

/* ---------------------------------------------------------------- редакторы */

/* Раскрытый шаг. У заголовка — настройки блока. У обычного шага — тихие
   ссылки «в блок»: возможность находится там, где о ней думают, — глядя на
   шаг, который хочется крутить или делать иногда. */
function recBlockEditor(step) {
    if (!blockIsHead(step)) return '';   // «в блок» — в меню «⋯» строки (REC_ROW_MENU)
    const filled = blockInside(step).length > 0;
    const body = step.args.otherwise ? `<span class="blk-ed-hint">${esc(t('rec.block_else_description'))}</span>`
        : step.kind === 'loop' ? blockLoopEditor(step)
        : step.kind === 'chance' ? blockChanceEditor(step)
        : step.kind === 'if_seen' ? blockIfSeenEditor(step)
        : step.kind === 'if_phone' ? blockIfPhoneEditor(step) : blockUntilEditor(step);
    const actions = [
        filled && blockCursorOwner() !== step
            ? `<button class="sm ghost blk-enter" onclick="recBlockEnter(${step.id})">${recIcon('plus')}${esc(t('rec.enter_block'))}</button>` : '',
        step.kind === 'if_seen' || step.kind === 'if_phone' ? blockElseButton(step) : '',
        filled && !step.args.pair_id
            ? `<button class="sm ghost" onclick="recBlockUnwrap(${step.id})">${esc(t('rec.ubrat_ramku'))}</button>` : '',
    ].join('');
    return `<div class="blk-ed blk-settings">${body}
        ${actions ? `<div class="blk-ed-row blk-actions">${actions}</div>` : ''}
    </div>`;
}

function blockLoopSummary(a) {
    const lo = recNum(a.pause_min ?? 0), hi = recNum(a.pause_max ?? 0);
    const n = lo === hi ? lo : lo + '–' + hi;
    return [
        Number(a.pause_max) > 0 ? t('rec.loop_pause_summary', {n}) : t('rec.no_pause'),
        a.watch ? t('rec.block_loop_watch') : t('rec.block_loop_no_watch'),
    ].join(' · ');
}

function blockLoopEditor(step) {
    const a = step.args;
    const byTime = a.minutes != null;
    return `<div class="blk-ed-row">
        <span class="blk-ed-k">${esc(t('rec.skolko'))}</span>
        <input type="number" class="blk-ed-n" min="${byTime ? '0.001' : '1'}" step="${byTime ? 'any' : '1'}"
               max="${byTime ? 1440 : 10000}" aria-label="${esc(t('rec.skolko'))}"
               value="${byTime ? recNum(a.minutes) : a.times}"
               onchange="recBlockSet(${step.id}, 'amount', this.value)">
        <div class="chips" role="group">
          <button class="chip ${byTime ? '' : 'on'}" aria-pressed="${!byTime}"
                  onclick="recBlockSet(${step.id}, 'unit', 'times')">${esc(t('rec.raz'))}</button>
          <button class="chip ${byTime ? 'on' : ''}" aria-pressed="${byTime}"
                  onclick="recBlockSet(${step.id}, 'unit', 'minutes')">${esc(t('rec.minut'))}</button>
        </div>
      </div>
      <details class="blk-loop-details">
        <summary title="${esc(t('rec.loop_controls'))}">${esc(blockLoopSummary(a))}</summary>
        <div class="blk-ed-row blk-loop-pause">
        <span class="blk-ed-k">${esc(t('rec.pauza_mezhdu_krugami'))}</span>
        <input type="number" min="0" max="600" step="0.5" value="${recNum(a.pause_min ?? 0)}" aria-label="${esc(t('rec.ot'))}"
               onchange="recBlockSet(${step.id}, 'pause_min', this.value)">
        <span>–</span>
        <input type="number" min="0" max="600" step="0.5" value="${recNum(a.pause_max ?? 0)}" aria-label="${esc(t('rec.do'))}"
               onchange="recBlockSet(${step.id}, 'pause_max', this.value)">
        <span class="dim">${esc(t('rec.sek_sluchayno'))}</span>
      </div>
      <label class="kb" title="${esc(t('rec.storozh_podskazka'))}">
        <input type="checkbox" ${a.watch ? 'checked' : ''} style="accent-color:var(--accent)"
               onchange="recBlockSet(${step.id}, 'watch', this.checked)">
        ${esc(t('rec.storozh'))}</label></details>`;
}

function blockChanceEditor(step) {
    const p = Number(step.args.percent) || 0;
    const chip = v => `<button class="chip ${p === v ? 'on' : ''}" aria-pressed="${p === v}"
        onclick="recBlockSet(${step.id}, 'percent', ${v})">${v}%</button>`;
    return `<div class="blk-ed-row">
        <span class="blk-ed-k">${esc(t('rec.shans'))}</span>
        <input type="number" class="blk-ed-n" min="1" max="100" step="1" value="${recNum(p)}"
               aria-label="${esc(t('rec.shans'))}" onchange="recBlockSet(${step.id}, 'percent', this.value)">
        <span>%</span>
        <div class="chips" role="group" title="${esc(t('rec.shans_podskazka', {p: recNum(p)}))}">${[10, 25, 50].map(chip).join('')}</div>
      </div>`;
}

// Текст ещё не стал признаком. Менять настройки цикла можно без потери ввода.
const blockTargetDrafts = new WeakMap();

function blockTargetDraft(id) {
    const head = recFind(id);
    if (!head) return;
    blockTargetDrafts.set(head, {kind: $('untilKind' + id).value, text: $('untilVal' + id).value});
}

function blockFeatsEditor(step, after) {
    const any = step.any || [];
    const feats = any.map((args, i) => `${i ? `<span class="dim">${esc(t('rec.ili'))}</span>` : ''}
        <span class="blk-target" title="${esc(recFeatText(args))}">${esc(blockTargetName(args))}
        <button class="feat-x" aria-label="${esc(t('rec.ubrat') + ' ' + blockTargetName(args))}"
                onclick="recUntilDrop(${step.id}, ${i})">×</button></span>`).join('');
    const picking = REC.blockPick === step.id;
    const draft = blockTargetDrafts.get(step);
    const manual = !picking && any.length < 3;
    const editor = manual ? `<div class="blk-ed-row blk-manual" aria-label="${esc(t('rec.ili_tekstom'))}">
        <select id="untilKind${step.id}" aria-label="${esc(t('rec.kak_iskat'))}"
                onchange="blockTargetDraft(${step.id})">${UNTIL_FEATS.map(k =>
            `<option value="${k}" ${draft?.kind === k ? 'selected' : ''}>${esc(untilFeatName(k))}</option>`).join('')}</select>
        <input type="text" id="untilVal${step.id}" aria-label="${esc(t('rec.block_target_empty'))}"
               value="${esc(draft?.text || '')}" placeholder="${esc(t('rec.naprimer_podpisatsya'))}"
               oninput="blockTargetDraft(${step.id})"
               onkeydown="if(event.key==='Enter' && !event.isComposing){event.preventDefault();recUntilAdd(${step.id})}">
        <button class="sm ghost" onclick="recUntilAdd(${step.id})">${esc(t('rec.dobavit'))}</button>
      </div>` : '';
    return `<div class="blk-ed-row blk-match">
        <span class="blk-ed-k" title="${any.length ? '' : esc(t('rec.ne_zadano'))}">${esc(t('rec.chto_ischem'))}</span>
        ${feats}
        ${S.active ? `<button class="sm ${picking ? 'armed' : ''}" onclick="recBlockPickToggle(${step.id})"
                title="${esc(t('rec.ukazat_na_ekrane_podskazka'))}">${recIcon('crosshair')}${esc(picking ? t('rec.otmena') : t('rec.ukazat_na_ekrane'))}</button>` : ''}
        ${after && !any.length && !picking ? `<button class="sm ghost" onclick="recUntilFromStep(${step.id}, ${after.id})"
            title="${esc(recLabel(after))}">${esc(t('rec.vzyat_iz_shaga', {n: REC.steps.indexOf(after) + 1}))}</button>` : ''}
      </div>
      ${manual && any.length ? `<details class="blk-alternative">
        <summary title="${esc(t('rec.vvesti_tekstom'))}">${esc(t('rec.block_manual'))}</summary>${editor}</details>` : editor}`;
}

/* «Указать на экране» для цели блока: следующее нажатие по зеркалу не уходит
   на телефон, а выбирает элемент — как запись клика, только получается не
   шаг, а «что ищем». Работает и без записи: экран разбирается заново. Повторное
   нажатие кнопки или Esc — отмена. */
function recBlockPickToggle(id) {
    REC.blockPick = REC.blockPick === id ? null : id;
    REC.pickOwner = REC.blockPick == null ? null : {
        serial: S.active, head: recFind(id), edit: REC.edit, request: REC.editRequest, pending: false,
    };
    document.body.classList.toggle('rec-picking', REC.blockPick != null);
    if (REC.blockPick != null) {
        window.mirrorShow?.();
        toast(t('rec.nazhmite_na_ekrane_tsel'));
    }
    recRender();
}

/* Признаки условия соединены через ИЛИ. Общий id карточки рядом с названием
   товара делал условие истинным для любого товара. Выбираем один признак. */
function blockNodeFeatures(nodes, hit) {
    if (hit.password || hit.keyboard) return [];
    const candidates = [hit, nodes[hit.target]].filter(n => n && n.modalRoot === hit.modalRoot
        && !n.password && !n.keyboard && n.package !== 'com.android.systemui');
    for (const n of candidates) {
        if (n.text?.trim() && !n.textDynamic) return ['text=' + JSON.stringify(n.text)];
        if (n.description?.trim() && !n.descriptionDynamic) return ['description=' + JSON.stringify(n.description)];
    }
    for (const n of candidates) {
        if (n.resourceId && !n.idObfuscated && recCount(nodes,'resourceId',n.resourceId) === 1)
            return ['resourceId=' + JSON.stringify(n.resourceId)];
    }
    return [];
}

/* Перехват нажатия по зеркалу (screen.js, act). true — нажатие забрано. */
async function recBlockPickTap(payload) {
    const id = REC.blockPick, owner = REC.pickOwner;
    if (id == null) return false;
    const current = () => owner?.head && owner.serial === S.active && owner.request === REC.editRequest
        && owner.edit === REC.edit && recFind(id) === owner.head && S.view === 'device';
    if (!current()) {
        recBlockPickToggle(id);
        return true;
    }
    // Пока ищем выбранный элемент, повторный клик и длинное нажатие не
    // должны уйти в приложение. Esc и новый выбор отзывают старый ответ.
    if (owner.pending) return true;
    if (payload?.type !== 'tap') {
        toast(t('rec.nazhmite_na_ekrane_tsel'));
        return true;
    }
    owner.pending = true;
    const head = owner.head, before = JSON.stringify(head.any);
    let dump;
    try { dump = await api(`/api/devices/${owner.serial}/inspect`); }
    catch { dump = null; }
    if (REC.pickOwner !== owner || REC.blockPick !== id) return true;
    const valid = current() && JSON.stringify(head.any) === before;
    recBlockPickToggle(id);
    if (!valid) return true;
    if (!Array.isArray(dump?.nodes)) {
        toast(t('rec.ekran_ne_razobran'), 'bad');
        return true;
    }
    const hit = recHit(payload.x, payload.y, dump);
    const feats = hit ? blockNodeFeatures(dump.nodes || [], hit) : [];
    if (!feats.length) {
        toast(t('rec.element_ne_raspoznan'), 'bad');
        return true;
    }
    /* Указали на экране — это новая цель целиком, а не добавка к старой. */
    blockTargetDrafts.delete(head);
    head.any = feats;
    REC.open = head.id;
    recRender();
    recSave();
    toast(t('rec.tsel_vybrana', {chto: recFeatText(feats[0])}));
    return true;
}

document.addEventListener('keydown', e => {
    if (e.key === 'Escape' && window.REC && REC.blockPick != null) recBlockPickToggle(REC.blockPick);
});

function blockUntilEditor(step) {
    const a = step.args;
    return `${blockFeatsEditor(step, blockNextClick(step))}
      <div class="blk-ed-row">
        <span class="blk-ed-k">${esc(t('rec.ne_bolshe'))}</span>
        <input type="number" class="blk-ed-n" min="1" max="200" value="${a.tries ?? 20}" aria-label="${esc(t('rec.ne_bolshe'))}"
               onchange="recBlockSet(${step.id}, 'tries', this.value)">
        <span>${esc(t('rec.krugov'))}</span>
      </div>
      <div class="blk-ed-row">
        <span class="blk-ed-k">${esc(t('rec.esli_ne_nashel'))}</span>
        <select aria-label="${esc(t('rec.esli_ne_nashel'))}" onchange="recBlockSet(${step.id}, 'on_fail', this.value)">${
            UNTIL_ON_FAIL.map(v => `<option value="${v}" ${a.on_fail === v ? 'selected' : ''}>${esc(untilOnFailName(v))}</option>`).join('')}</select>
      </div>`;
}

/* «Если на экране»: есть / нет, сколько ждать. Кнопка «Иначе» добавляет
   связанную ветку. Обычные соседние проверки независимы. */
function blockIfSeenEditor(step) {
    const a = step.args;
    const chip = (neg, text) => `<button class="chip ${!!a.negate === neg ? 'on' : ''}" aria-pressed="${!!a.negate === neg}"
        onclick="recBlockSet(${step.id}, 'negate', ${neg})">${esc(text)}</button>`;
    return `<div class="blk-ed-row blk-condition">
        <span class="blk-ed-k">${esc(t('rec.uslovie'))}</span>
        <div class="chips" role="group">${chip(false, t('rec.uslovie_est'))}${chip(true, t('rec.uslovie_net'))}</div>
        <label class="blk-wait">${esc(t('rec.zhdat'))}
        <input type="number" class="blk-ed-n" min="0" max="60" step="1" value="${recNum(a.timeout ?? 3)}"
               aria-label="${esc(t('rec.zhdat'))}" onchange="recBlockSet(${step.id}, 'timeout', this.value)">
        <span>${esc(t('rec.sek'))}</span></label>
      </div>
      ${blockFeatsEditor(step, blockFirstClick(step))}`;
}

function blockIfPhoneEditor(step) {
    const a = step.args;
    const fields = PHONE_CHECK_FIELDS[a.check] || [];
    const row = (label, html) => `<div class="blk-ed-row"><span class="blk-ed-k">${esc(label)}</span>${html}</div>`;
    const chip = neg => `<button class="chip ${!!a.negate === neg ? 'on' : ''}" aria-pressed="${!!a.negate === neg}"
        onclick="recBlockSet(${step.id}, 'negate', ${neg})">${esc(phoneCheckText(Object.assign({}, a, {negate: neg})))}</button>`;
    const pid = 'phoneApp' + step.id;
    if (fields.includes('package')) setTimeout(() => appPickFill(pid), 0);
    const checks = Object.keys(PHONE_CHECK_FIELDS).map(c =>
        `<option value="${c}" ${a.check === c ? 'selected' : ''}>${esc(phoneCheckName(c))}</option>`).join('');
    const platforms = Object.keys(PLATFORM_NAMES).map(p =>
        `<option value="${p}" ${a.platform === p ? 'selected' : ''}>${esc(PLATFORM_NAMES[p])}</option>`).join('');
    return row(t('rec.uslovie'), `<select aria-label="${esc(t('rec.uslovie'))}"
            onchange="recPhoneCheck(${step.id}, this.value)">${checks}</select>`)
        + `<div class="blk-ed-row"><div class="chips" role="group">${chip(false)}${chip(true)}</div></div>`
        + (fields.includes('package') ? row(t('rec.tel_kakoe'),
            appPickHtml(pid, a.package, (v, typing) => recBlockSet(step.id, 'package', v, typing))) : '')
        + (fields.includes('version') ? row(t('rec.tel_versiya'), `<input type="text" class="blk-ed-n" placeholder="8.40"
            aria-label="${esc(t('rec.tel_versiya'))}" value="${esc(a.version || '')}"
            onchange="recBlockSet(${step.id}, 'version', this.value.trim())">`) : '')
        + (fields.includes('percent') ? row(t('rec.tel_zaryad'), `<input type="number" class="blk-ed-n" min="1" max="99"
            aria-label="${esc(t('rec.tel_zaryad'))}" value="${a.percent ?? 20}"
            onchange="recBlockSet(${step.id}, 'percent', this.value)"><span>%</span>`) : '')
        + (fields.includes('gb') ? row(t('rec.tel_mesto'), `<input type="number" class="blk-ed-n" min="0.1" max="256" step="0.5"
            aria-label="${esc(t('rec.tel_mesto'))}" value="${a.gb ?? 1}"
            onchange="recBlockSet(${step.id}, 'gb', this.value)"><span>${esc(t('rec.tel_gb'))}</span>`) : '')
        + (fields.includes('platform') ? row(t('rec.tel_akkaunt'), `<select data-platform-picker aria-label="${esc(t('rec.tel_akkaunt'))}"
            onchange="recBlockSet(${step.id}, 'platform', this.value)">${platforms}</select>`) : '');
}

/* Сменили проверку — поля прежней убираем, новой ставим значения по умолчанию. */
function recPhoneCheck(id, check) {
    const step = recFind(id);
    if (!step || !PHONE_CHECK_FIELDS[check]) return;
    const keep = {package: step.args.package || '', version: step.args.version || '',
        percent: step.args.percent ?? 20, gb: step.args.gb ?? 1, platform: step.args.platform || 'vk'};
    const {pair_id, negate} = step.args;
    step.args = {check, negate: !!negate};
    if (pair_id) step.args.pair_id = pair_id;
    for (const f of PHONE_CHECK_FIELDS[check]) step.args[f] = keep[f];
    recRender();
    recSave();
}

/* Первый клик внутри блока — обычно цель: «если есть „Закрыть“ — нажать». */
function blockFirstClick(head) {
    return blockInside(head).find(s => s.kind === 'click' && s.selector) || null;
}

// Two older independent checks are never converted on load.
function blockLegacyOpposite(head) {
    const next = REC.steps[REC.steps.indexOf(head) + blockOf(head).length];
    if (!next || next.kind !== head.kind || next.args.pair_id || head.args.pair_id
        || (next.parent ?? null) !== (head.parent ?? null) || !!next.args.negate === !!head.args.negate) return null;
    if (head.kind === 'if_seen') {
        return head.any?.length && JSON.stringify(head.any) === JSON.stringify(next.any) ? next : null;
    }
    const keys = ['check', ...(PHONE_CHECK_FIELDS[head.args.check] || [])];
    return keys.every(k => next.args[k] === head.args[k]) ? next : null;
}

function blockElseButton(step) {
    if (step.args.pair_id) return '';
    const merge = blockLegacyOpposite(step);
    return `<button class="sm ghost" title="${esc(t('rec.esli_podskazka'))}" onclick="recIfSeenElse(${step.id})">${recIcon('plus')}${esc(t('rec.block_else'))}</button>` +
        (merge ? `<button class="sm" onclick="recMergeOpposite(${step.id})">Объединить два условия…</button>` : '');
}

function recMergeOpposite(id) {
    const head = recFind(id), next = head && blockLegacyOpposite(head);
    if (!next) return;
    const index = REC.steps.indexOf(next) + 1;
    confirmModal('Проверять условие один раз?',
        `<p>Сейчас шаг ${index} заново проверяет условие «${esc(blockLabel(next))}».</p>
         <p>После объединения сработает только одна ветка. Условие «${esc(blockLabel(head))}» проверится один раз. Шаги второй ветки сохранятся.</p>`,
        'Объединить', () => {
            if (recFind(id) !== head || blockLegacyOpposite(head) !== next) return;
            blockLinkElse(head, next);
        });
}

function blockLinkElse(head, other) {
    head.args.pair_id = recStepUid();
    other.args.pair_id = head.args.pair_id;
    other.args.otherwise = true;
    REC.open = other.id;
    if (REC.insertAfter === head.id || blockInside(head).some(item => item.id === REC.insertAfter)) {
        REC.insertAfter = other.id;
    }
    recRender();
    if (typeof stepReveal === 'function') stepReveal(other, true, true);
    recSave();
    toast('Условие проверится один раз. Выполнится только одна ветка.');
}

function recIfSeenElse(id) {
    const head = recFind(id);
    if (!head || head.args.pair_id || !['if_seen', 'if_phone'].includes(head.kind)) return;
    const other = {id: REC.nextId++, kind: head.kind, parent: head.parent ?? null,
        args: {...head.args, negate: !head.args.negate}, param: null, note: '', warn: ''};
    if (head.kind === 'if_seen') other.any = [...(head.any || [])];
    if (head.stage) other.stage = {...head.stage};
    REC.steps.splice(REC.steps.indexOf(head) + blockOf(head).length, 0, other);
    blockLinkElse(head, other);
}

/* Шаг-клик сразу за блоком «пока не найдёшь» — обычно это и есть цель:
   «листай, пока не появится „Подписаться“, потом нажми его». */
function blockNextClick(head) {
    const next = REC.steps[REC.steps.indexOf(head) + blockOf(head).length];
    return next && next.kind === 'click' && next.selector ? next : null;
}

function blockClickFeatures(step) {
    const all = [step.selector.args, ...recFallbacks(step)].filter(Boolean);
    // В клике альтернативы нужны для восстановления, а здесь действует «или».
    // Общий ID карточки не должен дать совпадение вместо названия товара.
    const specific = all.find(args => /^(text|description)\s*=/.test(args));
    return specific ? [specific] : all.slice(0, 1);
}

function recUntilFromStep(id, stepId) {
    const head = recFind(id);
    const after = recFind(stepId);
    if (!head || !after || !after.selector) return;
    blockTargetDrafts.delete(head);
    head.any = blockClickFeatures(after);
    recRender();
    recSave();
}

function recUntilAdd(id) {
    const head = recFind(id);
    const kind = ($('untilKind' + id) || {}).value;
    const value = String(($('untilVal' + id) || {}).value || '').trim();
    if (!head || !UNTIL_FEATS.includes(kind)) return;
    if (!value) {
        $('untilVal' + id)?.focus();
        return toast(t('rec.block_target_empty'));
    }
    const feature = `${kind}=${JSON.stringify(value)}`;
    if (head.any?.includes(feature)) return toast('Такой признак уже добавлен.');
    if (head.any?.length >= 3) return toast('Удалите один из трёх признаков.', 'bad');
    blockTargetDrafts.delete(head);
    head.any = [...(head.any || []), feature];
    recRender();
    recSave();
}

function recUntilDrop(id, index) {
    const head = recFind(id);
    if (!head) return;
    head.any = (head.any || []).filter((_, i) => i !== index);
    recRender();
    recSave();
}

function recBlockSet(id, field, value, typing) {
    const step = recFind(id);
    if (!blockIsHead(step)) return;
    const a = step.args;
    if (field === 'unit') {
        if (value === 'minutes' && a.minutes == null) {
            if (a.times > 1440) {
                toast('Сначала уменьшите число повторов. Максимум — 1440 минут.', 'bad');
                return;
            }
            a.minutes = a.times;
            delete a.times;
        } else if (value === 'times' && a.times == null) {
            a.times = Math.max(1, Math.round(a.minutes));
            delete a.minutes;
        }
    } else if (field === 'amount') {
        const n = Number(value);
        if (a.minutes != null ? !(n >= .001 && n <= 1440)
            : !Number.isInteger(n) || n < 1 || n > 10000) {
            toast(a.minutes != null ? 'Введите от 0,001 до 1440 минут.' : 'Введите целое число от 1 до 10 000.', 'bad');
            recRender();
            return;
        }
        if (a.minutes != null) a.minutes = n;
        else a.times = n;
    } else if (field === 'watch') {
        a.watch = !!value;
    } else if (field === 'negate') {
        a.negate = !!value;
    } else if (field === 'timeout') {
        a.timeout = Math.min(60, Math.max(0, Number(value) || 0));
    } else if (field === 'on_fail') {
        a.on_fail = UNTIL_ON_FAIL.includes(value) ? value : 'skip';
    } else if (['package', 'version', 'platform'].includes(field)) {
        a[field] = String(value || '');
    } else if (field === 'percent' && step.kind === 'if_phone') {
        a.percent = Math.min(99, Math.max(1, Math.round(Number(value) || 1)));
    } else if (field === 'gb') {
        a.gb = Math.min(256, Math.max(0.1, Number(value) || 1));
    } else if (field === 'percent') {
        a.percent = Math.min(100, Math.max(1, Number(value) || 1));
    } else if (field === 'tries') {
        a.tries = Math.min(200, Math.max(1, Math.round(Number(value) || 1)));
    } else if (field === 'pause_min' || field === 'pause_max') {
        const n = Number(value);
        if (!(n >= 0 && n <= 600)) {
            toast('Между повторами можно ждать до 600 секунд.', 'bad');
            recRender();
            return;
        }
        a[field] = n;
        a.pause_min = Math.min(a.pause_min ?? 0, n);
        a.pause_max = Math.max(a.pause_max ?? 0, n);
    } else {
        a[field] = Math.max(0, Number(value) || 0);
    }
    /* Набор текста: перерисовка убрала бы поле из-под курсора. */
    if (!typing) recRender();
    recSave();
}

/* ------------------------------------------------------------ обернуть, убрать */

function blockCanRepeat(step) {
    return !!step && !blockIsHead(step) && !['branch', 'break', 'finish'].includes(step.kind);
}

/* A visible, single-command count loop. General loops keep their full editor.
   No private recipe marker: loading, copying and draft runs use parent/span. */
function blockRepeatHead(step) {
    if (!blockCanRepeat(step)) return null;
    const head = recFind(step.parent), a = head?.args;
    if (head?.kind !== 'loop' || !a || a.minutes != null || a.watch
        || Object.keys(a).some(key => !['times', 'pause_min', 'pause_max', 'watch'].includes(key))) return null;
    const count = Number(a.times), children = blockInside(head);
    return Number.isSafeInteger(count) && count >= 1 && count <= 100
        && children.length === 1 && children[0] === step ? head : null;
}

function recSetRepeat(id, value, input = null) {
    const step = recFind(id);
    if (!blockCanRepeat(step)) return false;
    const text = String(value ?? '').trim(), count = Number(text);
    const head = blockRepeatHead(step);
    const reject = message => {
        if (input) {
            input.value = head?.args.times ?? 1;
            input.setCustomValidity?.(message);
            input.reportValidity?.();
        }
        toast(message, 'bad');
        return false;
    };
    if (!/^[0-9]{1,3}$/.test(text) || !Number.isSafeInteger(count) || count < 1 || count > 100)
        return reject('Сколько раз: целое число от 1 до 100');
    if (!head && count > 1 && blockDepth(step) + 1 > BLOCK_DEPTH_MAX)
        return reject(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}));
    input?.setCustomValidity?.('');
    if (Number(head?.args.times ?? 1) === count) return true;
    if (head && count === 1) {
        step.parent = head.parent ?? null;
        REC.steps = REC.steps.filter(item => item !== head);
        if (REC.insertAfter === head.id) REC.insertAfter = step.id;
        if (REC.open === head.id) REC.open = step.id;
        if (REC.sel?.delete(head.id)) REC.sel.add(step.id);
        REC.fold?.delete(head.id);
    } else if (head) {
        head.args.times = count; // Preserve explicit between-iteration pauses.
    } else {
        const wrapper = {id: REC.nextId++, kind: 'loop', args: {times: count},
            param: null, note: '', warn: '', parent: step.parent ?? null};
        step.parent = wrapper.id;
        REC.steps.splice(REC.steps.indexOf(step), 0, wrapper);
    }
    REC.open = step.id;
    recRender();
    recSave();
    return true;
}

/* Обернуть шаги в блок. Берётся отрезок от первого до последнего из
   выбранных; задетый блок попадает в отрезок целиком; все шаги верхнего
   уровня отрезка обязаны лежать в одном блоке — рамка не может резать
   чужую рамку пополам. */
function recBlockWrap(kind, ids) {
    const idx = ids.map(id => REC.steps.findIndex(s => s.id === id)).filter(i => i >= 0);
    if (!idx.length || !BLOCK_KINDS[kind]) return;
    let from = Math.min(...idx), to = Math.max(...idx);
    if (REC.steps[from].args?.otherwise) from = REC.steps.indexOf(blockPairHead(REC.steps[from]) || REC.steps[from]);
    for (let i = from; i <= to; i++) {
        const s = REC.steps[i];
        if (blockIsHead(s) && !s.args.otherwise) to = Math.max(to, i + blockPairGroup(s).length - 1);
    }
    const range = REC.steps.slice(from, to + 1);
    const byId = blockById();
    const outer = range[0].parent ?? null;
    const top = range.filter(s => !range.some(o => blockChain(s, byId).includes(o.id)));
    if (top.some(s => (s.parent ?? null) !== outer)) {
        toast(t('rec.ramka_rezhet_ramku'), 'bad');
        return;
    }
    const innerDepth = Math.max(0, ...range.map(s => blockChain(s, byId).length
        - blockChain(range[0], byId).length + (blockIsHead(s) ? 1 : 0)));
    if (blockChain(range[0], byId).length + 1 + innerDepth > BLOCK_DEPTH_MAX) {
        toast(t('rec.slishkom_gluboko', {n: BLOCK_DEPTH_MAX}), 'bad');
        return;
    }
    const head = {id: REC.nextId++, kind, args: BLOCK_KINDS[kind].defaults(),
        param: null, note: '', warn: '', parent: outer};
    if (kind === 'until') {
        const after = REC.steps[to + 1];
        head.any = after && after.kind === 'click' && after.selector ? blockClickFeatures(after) : [];
    } else if (kind === 'if_seen') {
        const click = range.find(s => s.kind === 'click' && s.selector);
        head.any = click ? blockClickFeatures(click) : [];
    }
    top.forEach(s => { s.parent = head.id; });
    REC.steps.splice(from, 0, head);
    REC.open = head.id;
    if (REC.sel) REC.sel.clear();
    recRender();
    recSave();
    toast(recFirstHint('block-' + kind, blockAddedHint(kind), t('rec.blok_dobavlen')));
}

function recSelBlock(kind) {
    recBlockWrap(kind, REC.steps.filter(s => REC.sel.has(s.id)).map(s => s.id));
}

/* «Убрать рамку»: шаги остаются на месте, уровнем выше. */
function recBlockUnwrap(id) {
    const head = recFind(id);
    if (!head || head.args.pair_id) return;
    if (!recCanDelete([head])) return;
    REC.steps.forEach(s => { if (s.parent === id) s.parent = head.parent ?? null; });
    REC.steps = REC.steps.filter(s => s.id !== id);
    if (REC.open === id) REC.open = null;
    recRender();
    recSave();
}

/* Куда попал переставленный шаг (или блок целиком). Сразу за заголовком —
   внутри него. Между шагами одного блока — в нём. На нижней границе рамки
   решает направление: пришёл снизу (стрелкой вверх, бросили на строку
   блока) — вошёл в самый глубокий блок над ним, ушёл вниз — вышел. */
function blockPlace(step, enter, size = blockOf(step).length) {
    const byId = blockById();
    const i = REC.steps.indexOf(step);
    const prev = REC.steps[i - 1];
    const next = REC.steps[i + size];
    if (prev && blockIsHead(prev)) {
        step.parent = prev.id;
        return;
    }
    const prevC = prev ? (prev.parent ?? null) : null;
    const prevChain = prevC != null ? [prevC, ...blockChain(byId.get(prevC), byId)] : [];
    const nextP = next ? (next.parent ?? null) : null;
    if (nextP != null && prevChain.includes(nextP)) step.parent = enter ? prevC : nextP;
    else step.parent = enter ? prevC : null;
}

/* Дубль заголовка — дубль всего блока со всеми вложенными. */
const blockOrigDup = window.recDup;
window.recDup = function (id) {
    const selected = recFind(id), head = blockRepeatHead(selected) || selected;
    if (!blockIsHead(head) || head.args?.pair_id) return blockOrigDup.apply(this, arguments);
    const block = blockOf(head);
    const ids = new Map();
    const copies = block.map(s => {
        const c = stCopyOf(s);
        ids.set(s.id, c.id);
        return c;
    });
    copies.forEach((c, k) => { c.parent = k === 0 ? (head.parent ?? null) : ids.get(block[k].parent); });
    const at = REC.steps.indexOf(block[block.length - 1]);
    REC.steps.splice(at + 1, 0, ...copies);
    REC.open = copies[0].id;
    recRender();
    recSave();
};

/* ------------------------------------------------------------------ схема */

const GR_BLOCK_INDENT = 26;   // каждый уровень вложенности — сдвиг вправо
const GR_BLOCK_PAD = 11;   // две соседние рамки + зазор помещаются в промежуток карточек (26px)

/* Рамки блоков на схеме: прямоугольник вокруг заголовка и шагов внутри; у
   повтора и «пока не найдёшь» — стрелка «назад, к началу круга» справа:
   блок читается как петля, а не как ещё одна карточка в столбике. */
function grBlockFrames(layout) {
    const parts = [];
    REC.steps.filter(blockIsHead).forEach(head => {
        const block = blockOf(head);
        const depth = blockDepth(head);
        const boxes = block.map(s => layout.pos.get(s.id)).filter(Boolean);
        if (!boxes.length) return;
        const pad = GR_BLOCK_PAD - depth * 4;   // вложенная рамка заметно внутри внешней, края не сливаются
        const x1 = Math.min(...boxes.map(b => b.x)) - pad;
        let y1 = Math.min(...boxes.map(b => b.y)) - pad;
        const x2 = Math.max(...boxes.map(b => b.x)) + layout.nodeW + pad;
        /* Карточку перед блоком могли поставить вплотную (перетаскиванием):
           рамка тогда наезжала на неё сверху. Верх рамки не выше её низа. */
        const before = REC.steps[REC.steps.indexOf(head) - 1];
        const prev = before && layout.pos.get(before.id);
        if (prev && prev.x < x2 && prev.x + layout.nodeW > x1) {
            const floor = prev.y + GR_NODE_H + 3;
            if (y1 < floor) y1 = Math.min(floor, Math.min(...boxes.map(b => b.y)) - 3);
        }
        const y2 = Math.max(...boxes.map(b => b.y)) + GR_NODE_H + pad;
        parts.push(`<rect class="gr-block-box gr-block-${head.kind}" x="${x1}" y="${y1}"
            width="${x2 - x1}" height="${y2 - y1}" rx="12"/>`);
        if (head.kind === 'chance' || head.kind === 'if_seen' || head.kind === 'if_phone' || block.length < 2) return;   // пустому — без петли
        /* Петля «назад, к началу круга» — снаружи рамки, прямыми отрезками со
           скруглёнными углами: от последнего шага вправо, вверх по краю и к
           заголовку блока. Дуга по рамкам пересекала края вложенных блоков, и
           острие садилось на шаг внутри, а не на заголовок. Чем больше
           циклов вложено внутрь, тем дальше вправо уходит внешняя петля —
           петли не слипаются. */
        const last = layout.pos.get(block[block.length - 1].id);
        const top = layout.pos.get(head.id);
        const nested = block.slice(1).filter(s => s.kind === 'loop' || s.kind === 'until').length;
        const ax = x2 + 10 + Math.min(nested, 3) * 10;
        const y0 = last.y + GR_NODE_H / 2, yt = top.y + GR_NODE_H / 2, r = 8;
        const tx = top.x + layout.nodeW + 6;
        parts.push(`<path class="gr-block-back gr-block-${head.kind}"
            d="M${last.x + layout.nodeW},${y0} H${ax - r} Q${ax},${y0} ${ax},${y0 - r} V${yt + r} Q${ax},${yt} ${ax - r},${yt} H${tx}"
            marker-end="url(#grArrow-${head.kind})"/>`);
    });
    if (!parts.length) return '';
    const marker = kind => `<marker id="grArrow-${kind}" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7"
        orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" class="gr-block-arrow gr-block-${kind}"/></marker>`;
    return `<defs>${marker('loop')}${marker('until')}</defs>${parts.join('')}`;
}
