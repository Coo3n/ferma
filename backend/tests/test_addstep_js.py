"""«Добавить шаг» (addstep.js): какие пункты показать по месту вставки."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "addstep.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + ';this.plan=addStepPlan;this.search=addStepSearch', ctx);
const plan = c => JSON.parse(JSON.stringify(ctx.plan(Object.assign({depthMax: 3}, c))));
const keys = p => p.groups.map(g => g.key);
const items = (p, g) => p.groups.find(x => x.key === g).items;
const item = (p, k) => p.groups.flatMap(g => g.items).find(i => i.key === k);

// Обычное место: все разделы, по порядку из спеки; «выйти из повтора» нет.
let p = plan({sel: 0, depth: 0, inLoop: false, phone: true});
assert.strictEqual(p.wrap, false);
assert.deepStrictEqual(keys(p), ['action', 'mine', 'repeat', 'cond', 'other']);
const sub = (p, s) => items(p, 'cond').filter(i => i.sub === s).map(i => i.key);
assert.deepStrictEqual(sub(p, 'phone'),
    ['phone_app', 'phone_no_app', 'phone_older', 'phone_battery', 'phone_offline', 'phone_space', 'phone_account']);
assert.deepStrictEqual(items(p, 'repeat').map(i => i.key), ['loop', 'until']);
assert.deepStrictEqual(sub(p, 'seen'), ['if_seen', 'if_not', 'anchor', 'account_check']);
assert.deepStrictEqual(sub(p, 'chance'), ['chance']);
assert.deepStrictEqual(items(p, 'other').map(i => i.key), ['budget', 'finish']);
assert.deepStrictEqual(items(p, 'mine').map(i => i.key), ['mine']);
assert.deepStrictEqual(items(p, 'action').map(i => i.key), ['presets', 'wait', 'wait_gone']);
assert.ok(p.groups.flatMap(g => g.items).every(i => i.off === null));

// Создание веток доступно в «Условиях», но не при оборачивании выделенных шагов.
const branchOptions = {sel: 0, depth: 0, phone: true, branchAllowed: true, forkAllowed: true};
p = plan(branchOptions);
assert.deepStrictEqual(sub(p, 'seen').slice(2, 4), ['screen_branch', 'fork']);
assert.strictEqual(item(plan({...branchOptions, phone:false}), 'screen_branch').off, 'phone');
assert.strictEqual(item(plan({...branchOptions, forkAllowed:false}), 'fork'), undefined);
for (const k of ['screen_branch', 'fork']) assert.strictEqual(item(plan({...branchOptions, sel:2}), k), undefined);

// Внутри повтора — появляется «выйти из повтора».
p = plan({sel: 0, depth: 1, inLoop: true, phone: true});
assert.deepStrictEqual(items(p, 'repeat').map(i => i.key), ['loop', 'until', 'break']);

// Без телефона «убедиться, что экран тот» выключен с причиной.
p = plan({sel: 0, depth: 0, inLoop: false, phone: false});
assert.strictEqual(item(p, 'anchor').off, 'phone');
assert.strictEqual(item(p, 'account_check').off, 'phone');
assert.strictEqual(item(p, 'loop').off, null);

// На предельной глубине новый блок не встанет — блоки выключены, остальное нет.
p = plan({sel: 0, depth: 3, inLoop: true, phone: true});
for (const k of ['loop', 'until', 'if_seen', 'if_not', 'chance', 'phone_app', 'phone_battery']) assert.strictEqual(item(p, k).off, 'deep');
for (const k of ['break', 'anchor', 'mine', 'finish']) assert.strictEqual(item(p, k).off, null);

// Выбраны шаги: только блоки (их берут внутрь), без действий, проверки
// экрана, «выйти из повтора» и «другого». Глубину проверит recBlockWrap.
p = plan({sel: 2, depth: 3, inLoop: true, phone: true});
assert.strictEqual(p.wrap, true);
assert.deepStrictEqual(keys(p), ['repeat', 'cond']);
assert.deepStrictEqual(p.groups.flatMap(g => g.items).map(i => i.key),
    ['loop', 'until', 'if_seen', 'if_not', 'phone_app', 'phone_no_app', 'phone_older', 'phone_battery',
     'phone_offline', 'phone_space', 'phone_account', 'chance']);
assert.ok(p.groups.flatMap(g => g.items).every(i => i.off === null));

// Поиск: все слова (AND), подстрока, регистр и ё/е не важны, порядок исходный.
const cards = [
    {key: 'a', title: 'Двойной тап', desc: 'два быстрых нажатия', words: 'дабл'},
    {key: 'b', title: 'Пауза', desc: 'подождать', words: 'случайная пауза ёлка'},
    {key: 'c', title: 'Включить прокси', desc: 'для аккаунта', words: ''},
    {key: 'd', title: 'Пауза перед прокси', desc: '', words: ''},
];
const find2 = () => JSON.parse(JSON.stringify(ctx.search('x', null)));
const find = q => JSON.parse(JSON.stringify(ctx.search(q, cards).map(c => c.key)));
assert.deepStrictEqual(find('пауза'), ['b', 'd']);
assert.deepStrictEqual(find('ПАУЗ'), ['b', 'd']);
assert.deepStrictEqual(find('пауза прокси'), ['d']);
assert.deepStrictEqual(find('  прокси   пауза '), ['d']);
assert.deepStrictEqual(find('елка'), ['b']);
assert.deepStrictEqual(find('ЁЛКА'), ['b']);
assert.deepStrictEqual(find('дабл'), ['a']);
assert.deepStrictEqual(find('аккаунт'), ['c']);
assert.deepStrictEqual(find(''), []);
assert.deepStrictEqual(find('   '), []);
assert.deepStrictEqual(find('зебра'), []);
assert.deepStrictEqual(find('пауза зебра'), []);
assert.deepStrictEqual(find2(), []);

// Короткое слово — по началу слова: «ip» не должно находить «swipe».
const net = [
    {key: 's', title: 'Свайп вверх', desc: '', words: 'swipe свайп'},
    {key: 'n', title: 'Сменить IP', desc: '', words: 'ip айпи'},
    {key: 'c', title: 'Скрыть клавиатуру', desc: '', words: 'clip'},
];
const findNet = q => JSON.parse(JSON.stringify(ctx.search(q, net).map(c => c.key)));
assert.deepStrictEqual(findNet('ip'), ['n']);
assert.deepStrictEqual(findNet('swi'), ['s']);
assert.deepStrictEqual(findNet('свайп'), ['s']);
// От четырёх букв — подстрока: ловит формы слова.
assert.deepStrictEqual(findNet('вайп'), ['s']);
"""


def test_addstep_plan():
    node = require_node()
    res = subprocess.run([node, "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_if_not_only_negates_successfully_created_block():
    node = require_node()
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {document: {addEventListener() {}, querySelector() { return null; }}, t: k => k, toast() {}, closeModal() {}};
ctx.window = ctx;
vm.createContext(ctx);
for (const name of ['recorder.js', 'blocks.js'])
    vm.runInContext(fs.readFileSync(process.argv[1] + '/' + name, 'utf8'), ctx);
vm.runInContext(`
this.renders = 0; this.saves = 0;
recRender = () => { renders++; recBlocksFix(); }; recSave = () => { saves++; };
recFirstHint = (key, long) => long;
`, ctx);
const run = code => vm.runInContext(code, ctx);
const plain = value => JSON.parse(JSON.stringify(value));
for (const wrap of [true, false]) {
    run(`REC.steps = [
        {id: 1, kind: 'if_seen', parent: null, args: {negate: false}},
        {id: 2, kind: 'loop', parent: 1, args: {times: 2}},
        {id: 3, kind: 'chance', parent: 2, args: {percent: 10}},
        {id: 4, kind: 'sleep', parent: 3, args: {seconds: 1}}
    ]; REC.nextId = 5; REC.open = 1;
    REC.sel = new Set(${wrap ? '[4]' : '[]'}); REC.insertAfter = 4;`);
    const before = plain(ctx.REC.steps);
    ctx.renders = 0; ctx.saves = 0;
    run("recAddPick('if_not')");
    assert.deepStrictEqual(plain(ctx.REC.steps), before, 'failed creation must not mutate steps');
    assert.strictEqual(ctx.REC.open, 1);
    assert.strictEqual(ctx.REC.insertAfter, 4, 'refusal must preserve insertion cursor');
    assert.strictEqual(ctx.REC.nextId, 5, 'refusal must not consume ids');
    assert.strictEqual(ctx.renders, 0, 'refusal must not render partial state');
    assert.strictEqual(ctx.saves, 0, 'refusal must not save a draft');
    run("recPush({kind: 'sleep', args: {seconds: 2}})");
    assert.strictEqual(ctx.REC.steps[4].id, 5);
    assert.strictEqual(ctx.REC.steps[4].parent, 3);
    assert.strictEqual(ctx.REC.insertAfter, 5);
}
for (const wrap of [true, false]) {
    run(`REC.steps = [{id: 1, kind: 'sleep', parent: null, args: {seconds: 1}}];
        REC.nextId = 2; REC.open = 1; REC.insertAfter = null;
        REC.sel = new Set(${wrap ? '[1]' : '[]'}); recAddPick('if_not');`);
    const head = ctx.REC.steps.find(s => s.id === ctx.REC.open);
    assert.strictEqual(head.kind, 'if_seen');
    assert.strictEqual(head.args.negate, true);
    if (wrap) assert.strictEqual(ctx.REC.steps[1].parent, head.id);
}
"""
    res = subprocess.run([node, "-e", script, str(JS.parent)], capture_output=True, text=True)
    assert res.returncode == 0, res.stderr


def test_addstep_plain_text_and_screen_recording():
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const nodes={mTitle:{},mBody:{},mActs:{},addTextValue:{},addTextApply:{}}, added=[], warnings=[];
const ctx={REC:{steps:[],sel:new Set(),insertAfter:4},S:{active:'one',scenarios:[]},window:{},
    captureAvailable:()=>true, esc:String, t:s=>s, recIcon:()=>'',
    $:id=>nodes[id], modalSheet(){}, openModal(){}, toast:m=>warnings.push(m),
    recLibAdd:p=>added.push(...p.steps)};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const build=sel=>ctx.addStepBuildCards(ctx.addStepPlan({sel,depthMax:3,phone:!!ctx.S.active}),[
    {key:'launch_app',group:'apps',title:'Открыть приложение'},
    {key:'sleep',group:'wait',title:'Пауза'}
]);
const cards=build(0);
const names=list=>Array.from(list,c=>c.preset);
assert.deepEqual(names(ctx.addStepFrequent(cards)),['launch_app','capture','plain_text','sleep','capture_video']);
assert.deepEqual(names(ctx.addStepActionLists(cards).find(l=>l.key==='media').list),['capture_video']);
assert.equal(ctx.addStepSearch('ввести текст',cards)[0].preset,'plain_text');
assert(!build(2).some(c=>c.tab==='action'));
ctx.S.active='';
assert(!names(build(0)).includes('capture'));
assert(names(build(0)).includes('capture_video'));
ctx.addStepTextOpen();
const input=nodes.addTextValue, apply=nodes.addTextApply;
input.value='  \n'; input.oninput(); apply.onclick();
assert(apply.disabled); assert.equal(added.length,0);
input.value='Строка 1\n<строка 2> '; input.oninput();
assert(!apply.disabled);
ctx.REC.insertAfter=8;
apply.onclick();
assert.equal(added.length,0); assert.equal(warnings.length,1);
ctx.addStepTextOpen();
apply.onclick();
assert.equal(added.length,1);
assert.equal(added[0].kind,'type'); assert.equal(added[0].args.value,input.value);
assert.equal(added[0].args.clear,false);
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
