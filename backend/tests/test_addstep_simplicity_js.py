"""Общий поиск команд и клавиатура в каталоге шагов."""
from test_mode_regressions_js import run_js


def test_fork_and_phone_conditions_do_not_overlap():
    run_js(['addstep.js'], r"""
globalThis.REC={steps:[]};
const build = (sel=0) => addStepPlan({sel,phone:true,forkAllowed:true,branchAllowed:true,depthMax:3});
const cards=addStepBuildCards(build(), []);
assert.deepEqual(addStepSearch('иначе',cards).map(c=>c.key), ['fork']);
assert.deepEqual(addStepSearch('цикл',cards).map(c=>c.key), ['loop','until']);
assert.equal(addStepSearch('иначе',addStepBuildCards(build(2), [])).length,0);
assert.equal(cards.filter(c=>c.tab==='phone').length,7);
assert.equal(cards.filter(c=>c.tab==='cond').length,7);
assert.equal(addStepSearch('заряд',cards)[0].tab,'phone');
globalThis.recIcon=()=>''; REC.sel=new Set([1,2]);
const html=addStepHtml(build(2), []);
assert(html.includes('id="addTab-phone"') && html.includes('value="phone"'));
assert.equal(html.split("recAddPick('phone_battery')").length,2);
""")


def test_search_keyboard_never_adds_unrequested_card():
    run_js(['addstep.js'], r"""
let picked=null, focus=null;
const card=id=>({focus(){focus=id},click(){picked=id}});
const input=card(0), blocked={...card(1),disabled:true}, a=card(2), b=card(3);
document.querySelector=q=>q.includes('disabled')?a:blocked;
document.getElementById=()=>input;
const event=(key,target=input)=>({target,key,preventDefault(){},currentTarget:{querySelectorAll:()=>[a,b]}});
addStepSearchKey(event('Enter')); assert.equal(picked,null);
addStepSearchKey(event('ArrowDown')); assert.equal(focus,2);
addStepResultKey(event('ArrowDown',a)); assert.equal(focus,3);
addStepResultKey(event('ArrowUp',a)); assert.equal(focus,0);
""")
