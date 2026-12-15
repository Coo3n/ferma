"""Галерея: поиск, платформы, карточка (экранирование, бейджи, шаги, «уже в моих»)."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "gallery.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const src = fs.readFileSync(process.argv[1], 'utf8');
const ctx = {
  esc: s => String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;'),
  t: (k, v) => k + (v ? JSON.stringify(v) : ''),
};
vm.createContext(ctx);
vm.runInContext(src + ';this.card=galleryCard;this.filter=galleryFilter;this.plats=galleryPlatforms;this.tone=galleryTone;this.preview=galleryPreviewHtml;this.actions=galleryPreviewActions;this.busy=k=>GALLERY.busy.add(k)', ctx);
const plain = x => JSON.parse(JSON.stringify(x));

const item = {key: 'tiktok_feed', name: 'TikTok <лента>', description: 'Листает', platform: 'TikTok',
              verified: false, package: 'com.x', added: false, kind: 'code', editable: false,
              steps_text: [{text: 'Открыть <приложение>', depth: 0}, {text: 'Лайкнуть', depth: 2}],
              params: [{name: 'n', label: 'Сколько <раз>'}]};

// --- карточка
let html = ctx.card(item, {});
assert.ok(html.includes('TikTok &lt;лента&gt;'), 'имя экранируется');
assert.ok(!html.includes('<лента>'));
assert.ok(html.includes('gallery.ne_proveren'), 'бейдж «не проверено»');
assert.ok(html.includes('gallery.tolko_parametry'), 'код — только параметры');
assert.ok(!html.includes('gallery.pravitsya</span>'), 'не «правится»');
assert.ok(html.includes('aria-haspopup="dialog"'), 'подробности открываются отдельно');
assert.ok(!html.includes('gal-steps'), 'шаги не растягивают карточку');
assert.ok(html.includes('tabindex="-1"'));
assert.ok(ctx.card(item, {focus: true}).includes('tabindex="0"'));
assert.ok(html.includes('2 шага'));
const track = {...item, description:'Ищет слово, запускает первый трек, слушает полминуты-полторы, лайкает по шансу.',
  steps_text:Array.from({length:12}, () => ({text:'Действие'}))};
const compact = ctx.card(track);
assert.ok(compact.includes('12 шагов') && compact.includes('30–90 секунд') && compact.includes('лайк'));
assert.ok(!compact.includes('полминуты'));
assert.ok(ctx.preview(track).includes(track.description));
assert.equal(ctx.filter([track],'полминуты','').length,1);
assert.equal(ctx.filter([track],'30–90','').length,1);
const changed = ctx.card({...track,description:track.description+' Важно: <ограничение>',steps_text:[]});
assert.ok(changed.includes('Важно: &lt;ограничение&gt;') && !changed.includes('0 шагов'));

html = ctx.preview(item);
assert.ok(html.includes('Открыть &lt;приложение&gt;'), 'шаги экранируются');
assert.ok(html.includes('--d:2'), 'отступ по depth');
assert.ok(html.includes('Сколько &lt;раз&gt;'), 'метки полей экранируются');
assert.ok(html.includes('<details class="gal-steps">'), 'шаги изначально свёрнуты');
assert.ok(html.includes('gal-preview-path') && html.includes('Первые действия'), 'первые действия видны до раскрытия');
assert.equal((html.match(/class="gal-preview-path-text"/g) || []).length, 2, 'краткий обзор показывает реальные шаги');
assert.ok(html.includes('gallery.ne_proveren_d'), 'предупреждение видно до добавления');
html = ctx.actions(item);
assert.ok(html.includes("galleryAdd('tiktok_feed')"), 'добавление доступно в просмотре');
assert.ok(html.includes('class="primary"'), 'добавление — основное действие');

const added = {...item, verified: true, added: true, editable: true, kind: 'recipe'};
html = ctx.card(added, {});
assert.ok(!html.includes('gallery.ne_proveren'));
assert.ok(html.includes('gallery.pravitsya</span>'));
assert.ok(html.includes('В ваших сценариях') && html.includes('Открыть</button>'));
assert.ok(html.includes("galleryOpenMine('tiktok_feed')"));
assert.equal((html.match(/<button\b/g)||[]).length,1,'в списке оставили только переход к своей копии');
assert.ok(!html.includes('galleryRemoveMine('),'случайно удалить прямо из каталога нельзя');
assert.ok(ctx.actions(added).includes("galleryRemoveMine('tiktok_feed')"),'удаление доступно в просмотре');
assert.ok(ctx.preview(added).includes('galleryBookmark('),'избранное доступно в просмотре');
assert.ok(!ctx.actions(added).includes("galleryAdd('tiktok_feed')"));
assert.ok(ctx.actions(added).includes("closeModal();galleryOpenMine('tiktok_feed')"));

html = ctx.preview({...item, steps_text: [], params: []});
assert.ok(!html.includes('gal-steps') && !html.includes('gal-preview-params'), 'пустые блоки скрыты');
ctx.busy('a"b');
html = ctx.actions({...item, key: 'a"b'});
assert.ok(!html.includes('a"b'), 'ключ экранируется');
assert.ok(html.includes('disabled'), 'во время добавления кнопка выключена');

// --- поиск и платформы
const items = [
  {key: 'a', name: 'Автолистание', description: 'Листает ленту', platform: 'YouTube',
   steps_text: [{text: 'Провести вверх', depth: 0}], params: [{name: 'n', label: 'Сколько повторов'}]},
  {key: 'b', name: 'Лента VK', description: 'Лайки', platform: 'VK', steps_text: [], params: []},
  {key: 'c', name: 'Шортсы', description: 'Короткие видео', platform: 'YouTube', steps_text: [], params: []},
];
const keys = r => r.map(i => i.key).join('');
assert.strictEqual(keys(ctx.filter(items, '', '')), 'abc');
assert.strictEqual(keys(ctx.filter(items, '  ', null)), 'abc');
assert.strictEqual(keys(ctx.filter(items, 'ЛЕНТ', '')), 'ab', 'без учёта регистра, по имени и описанию');
assert.strictEqual(keys(ctx.filter(items, 'вверх', '')), 'a', 'по шагам');
assert.strictEqual(keys(ctx.filter(items, 'повторов', '')), 'a', 'по меткам полей');
assert.strictEqual(keys(ctx.filter(items, 'ленту youtube', '')), 'a', 'все слова обязательны');
assert.strictEqual(keys(ctx.filter(items, '', 'YouTube')), 'ac');
assert.strictEqual(keys(ctx.filter(items, 'лайки', 'YouTube')), '');
assert.strictEqual(keys(ctx.filter(null, 'x', '')), '');
assert.deepStrictEqual(plain(ctx.plats(items)), [['VK', 1], ['YouTube', 2]]);
assert.deepStrictEqual(plain(ctx.plats([])), []);
assert.deepStrictEqual(plain(ctx.plats([{platform: ''}, {}])), []);
assert.strictEqual(ctx.tone('VK'), ctx.tone('VK'), 'цвет платформы стабилен');
"""


def test_gallery_js():
    node = require_node()
    out = subprocess.run([node, "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_all_count_includes_stories_without_platform():
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {esc: String, t: k => k};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8') + `
GALLERY.list = [
  ...Array.from({length:5}, (_,i)=>({key:'p'+i,name:'Лента '+i,platform:'VK'})),
  {key:'empty',name:'Без платформы',platform:''},
  {key:'missing',name:'Без платформы'},
  {key:'other',name:'Другой сюжет',platform:''}
];
this.chips = galleryChipsHtml;
this.query = q => { GALLERY.query = q; };
`, ctx);
function count() {
  const html = ctx.chips();
  const match = html.match(/gallery\.vse · (\d+)<\/option>/);
  assert.ok(match, 'all option is rendered');
  return Number(match[1]);
}
assert.equal(count(), 8, 'all includes unnamed platforms');
ctx.query('Без платформы');
assert.equal(count(), 2, 'search matches without a platform count too');
ctx.query('не существует');
assert.equal(count(), 0);
"""
    out = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_gallery_preview_opens_without_mutating_catalog():
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
const nodes={mTitle:{},mBody:{},mActs:{}};
const calls=[];
const ctx={esc:String,t:k=>k,$:id=>nodes[id],modalSheet:kind=>calls.push(kind),openModal:()=>calls.push('open')};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+
  ';this.card=galleryCard;this.toggle=galleryToggle;this.seed=i=>GALLERY.list=[i];',ctx);
const story={key:'example',name:'Сюжет',platform:'VK',description:'Описание',
  editable:false,verified:false,steps_text:[{text:'Нажать',depth:0}],params:[]};
ctx.seed(story);
const before=ctx.card(story,{});
assert.ok(!before.match(/<article[^>]*\stitle=/),'карточка без общего перекрывающего tooltip');
ctx.toggle('example');
assert.equal(nodes.mTitle.textContent,'Сюжет');
assert.ok(nodes.mBody.innerHTML.includes('Нажать'));
assert.ok(nodes.mActs.innerHTML.includes("galleryAdd('example')"));
assert.deepEqual(calls,['wide','open']);
assert.equal(ctx.card(story,{}),before,'просмотр не меняет разметку и размеры карточки');
"""
    out = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr


def test_gallery_nested_preview_and_guarded_copy_removal():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const file=process.argv[1];
const calls=[];const ctx={esc:s=>String(s).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;').replaceAll('"','&quot;'),t:k=>k,S:{scenarios:[]},toast:()=>{},loadScenarios:async()=>{},closeModal:()=>calls.push('close'),deleteScenario:(key,cb)=>{calls.push(key);ctx.deleted=cb;},api:()=>{throw Error('No API mutation allowed')}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(file,'utf8')+';this.G=GALLERY;',ctx);
(async()=>{
const steps=[{text:'Повторять 5 раз',depth:0},{text:'Если на экране есть <вход>:',depth:1},{text:'Ввести текст',depth:2},{text:'Пауза 3 с',depth:1},{text:'Закончить сценарий',depth:0}];
const original=JSON.stringify(steps), html=ctx.galleryStepsHtml(steps);
assert.ok(html.includes('gal-step-group'),'nested steps have a real group');
assert.ok(html.includes('#i-repeat')&&html.includes('#i-text-input'),'meaningful step icons');
assert.ok(html.includes('&lt;вход&gt;'),'step labels stay escaped');
assert.equal(JSON.stringify(steps),original,'preview never mutates execution steps');
assert.equal((html.match(/data-step="\d+"/g)||[]).length,5,'every original step once');
const item={key:'story',added:true,added_key:'story_2',kind:'recipe',editable:true,name:'Story',platform:'VK'};
ctx.G.list=[item];ctx.S.scenarios=[{key:'story_2',template:false}];
await ctx.galleryRemoveMine('story');
assert.deepEqual(calls,['close','story_2'],'reuse guarded workflow with the actual added copy');
assert.ok(ctx.galleryPreviewActions(item).includes("galleryRemoveMine('story')"),'removal available in template details');
assert.ok(!ctx.galleryCard({...item,added:false},{}).includes("galleryEditable"),'capability badge does not add another action');
ctx.G.mine.story='story_2';ctx.galleryLoad=async()=>calls.push('refresh');await ctx.deleted();assert.equal(ctx.G.mine.story,undefined);assert.equal(calls.at(-1),'refresh','refresh gallery only after confirmed deletion');
calls.length=0;ctx.S.scenarios=[{key:'story_2',template:true}];await ctx.galleryRemoveMine('story');assert.equal(calls.length,0,'builtins cannot be removed');
calls.length=0;ctx.G.list=[{...item,added:false}];await ctx.galleryRemoveMine('story');assert.equal(calls.length,0,'template card cannot be removed');
console.log('PASS grouped preview, escaping, nonmutation, guarded copy deletion, builtin/no-copy guards');
})().catch(e=>{console.error(e);process.exitCode=1});

"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
