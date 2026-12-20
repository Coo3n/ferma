"""Quick recording and navigation should preserve an operator's current task."""

from test_scenarios_deep_ux_js import run_js


def test_new_recording_only_starts_after_phone_and_draft_checks():
    run_js("scenarios.js", r"""
const rec=ctx.REC={steps:[],editRequest:1};
let then, opened=0, starts=0, dialog=false;
nodes.modal={classList:{contains:()=>dialog}};
Object.assign(ctx,{
    pickPhone:(title,cb)=>then=cb, setActive:serial=>ctx.S.active=serial,
    recNew:()=>{opened++;ctx.S.view='device';rec.builder=true},
    recStart:()=>starts++,recSync(){},showView:name=>ctx.S.view=name,
    stCurSig:()=>'edited',
});
ctx.S.view='scen';
ctx.scenarioRecordNow();
assert.equal(starts,0);
then('one'); assert.equal(starts,1); assert.equal(opened,1);
ctx.S.view='scen';
ctx.scenarioRecordNow();rec.editRequest++;then('two');
assert.equal(ctx.S.active,'one');assert.equal(starts,1);
dialog=true;
ctx.scenarioRecordNow();then('one');
assert.equal(opened,2);assert.equal(starts,1,'restore prompt must not record under the modal');
dialog=false;ctx.S.view='scen';
const draft=rec.steps=[{kind:'tap'}];
ctx.scenarioRecordNow();then('two');
assert.equal(starts,1);assert.equal(opened,2);assert.equal(rec.steps,draft);assert.equal(ctx.S.active,'one');
ctx.S.view='scen'; rec.edit={key:'story'}; rec.savedSig='old';
ctx.scenarioRecordNow();then('two');
assert.equal(starts,1);assert.equal(opened,2);assert.equal(rec.steps,draft);
""")


def test_card_keyboard_focus_crosses_pages_without_changing_the_open_recipe():
    run_js("scenarios.js", r"""
const S=ctx.S;
S.scenario='item-1';S.scenarios=Array.from({length:53},(_,i)=>({key:'item-'+i,name:'Item '+i}));
let focused=null;
const cards=S.scenarios.map((_,i)=>({focus:()=>focused=i}));
let visible=cards.slice(0,50);
ctx.document.querySelectorAll=()=>visible;
ctx.scRenderList=()=>{const page=vm.runInContext('SC_FILTER.page',ctx);visible=cards.slice(page*50,page*50+50)};
const arrow=(n,key)=>ctx.scMoveFocus({currentTarget:cards[n],key,preventDefault(){}});
arrow(49,'ArrowDown'); assert.equal(focused,50);
arrow(50,'End');assert.equal(focused,52);
arrow(52,'Home');assert.equal(focused,0);
assert.equal(S.scenario,'item-1');
""")


def test_empty_list_records_automatically_while_manual_entry_stays_paused():
    run_js("scenarios.js", r"""
const rec=ctx.REC={steps:[],editRequest:1};
let starts=0;
nodes.modal={classList:{contains:()=>false}};
Object.assign(ctx,{
    pickPhone:(title,cb)=>cb('one'), setActive:serial=>ctx.S.active=serial,
    recNew:()=>{ctx.S.view='device';rec.builder=true},
    recStart:()=>starts++,closeModal(){},
});
ctx.S.view='scen';
ctx.scenarioCreateChoose('manual');
assert.equal(ctx.S.view,'device'); assert.equal(starts,0);
ctx.S.view='scen';
ctx.scenarioCreateChoose('record');
assert.equal(ctx.S.view,'device'); assert.equal(starts,1);
""")
