"""Editor commands use explicit selection, preserve native inputs and cloned blocks."""
import json

import pytest

from farm.recorder import codegen, steps
from test_mode_regressions_js import run_js

SETUP = r"""
const listeners={};document.addEventListener=(name,fn)=>(listeners[name]??=[]).push(fn);
window.getSelection=()=>'';
"""
BODY = r"""
recRender=()=>{};recSync=()=>{};stSyncButtons=()=>{};recPrune=()=>{};
REC.builder=true;REC.steps=[{id:1,kind:'type',args:{value:'original'}},{id:2,kind:'sleep',args:{seconds:1}}];REC.nextId=3;
stHistReset();
function key(key,code,extra={}){const e={key,code,target:{tagName:'DIV'},preventDefault(){this.prevented=true},...extra};for(const fn of listeners.keydown||[])fn(e);return e;}
"""


def test_delete_and_russian_undo_preserve_distinct_fast_actions():
    run_js(['recorder.js','blocks.js','steptools.js'], BODY + r"""
REC.sel=new Set([1]);key('Delete','Delete');assert.equal(REC.steps.length,1,'Delete selected step');
REC.sel=new Set([2]);key('Delete','Delete');assert.equal(REC.steps.length,0);
key('я','KeyZ',{ctrlKey:true});assert.deepEqual(REC.steps.map(s=>s.id),[2],'undo only last fast delete');
key('я','KeyZ',{metaKey:true});assert.deepEqual(REC.steps.map(s=>s.id),[1,2]);
key('я','KeyZ',{metaKey:true,shiftKey:true});assert.deepEqual(REC.steps.map(s=>s.id),[2]);
""", SETUP)


def test_shortcuts_leave_inputs_modal_ime_and_hidden_editor_alone():
    run_js(['recorder.js','blocks.js','steptools.js'], BODY + r"""
REC.sel=new Set([1]);
REC.steps.push({id:3,kind:'sleep',args:{seconds:2}});stHistNote();
for(const target of [{tagName:'INPUT',type:'text'},{tagName:'TEXTAREA'},{tagName:'SELECT'},{tagName:'DIV',isContentEditable:true}]){
 assert.ok(!key('Delete','Delete',{target}).prevented);assert.ok(!key('я','KeyZ',{ctrlKey:true,target}).prevented);
}
assert.ok(!key('Delete','Delete',{isComposing:true}).prevented);
document.querySelector=()=>({});assert.ok(!key('Delete','Delete').prevented);document.querySelector=()=>null;
REC.builder=false;assert.ok(!key('Delete','Delete').prevented);assert.ok(!key('я','KeyZ',{ctrlKey:true}).prevented);assert.equal(REC.steps.length,3);
""", SETUP)


def test_clipboard_clones_nested_blocks_and_survives_source_edit_without_aliasing():
    run_js(['recorder.js','blocks.js','steptools.js'], BODY + r"""
REC.steps=[{id:1,kind:'loop',args:{times:2}},{id:2,kind:'type',parent:1,args:{value:'original'},param:'text'}];
REC.params={text:{default:'original'}};REC.sel=new Set([1]);stHistReset();
key('с','KeyC',{ctrlKey:true});REC.steps[1].args.value='changed';
REC.steps=[];REC.params={text:{default:'other'}};REC.sel.clear();REC.nextId=1;stHistReset();
key('м','KeyV',{ctrlKey:true});assert.equal(REC.steps.length,2);
const [head,child]=REC.steps;assert.equal(child.parent,head.id);assert.equal(child.args.value,'original');
assert.notEqual(child.param,'text');assert.equal(REC.params[child.param].default,'original');assert.equal(REC.params.text.default,'other');
const ids=REC.steps.map(s=>s.id);key('м','KeyV',{ctrlKey:true});assert.equal(new Set(REC.steps.map(s=>s.id)).size,4);
assert.ok(!REC.steps.slice(2).some(s=>ids.includes(s.id)));recUndo();assert.equal(REC.steps.length,2);
REC.sel.clear();window.getSelection=()=> 'selected text';assert.ok(!key('с','KeyC',{ctrlKey:true}).prevented);
""", SETUP)


def test_dismiss_draft_banner_preserves_draft_and_polling_does_not_restore_it():
    run_js(['start.js'], r"""
let hasDraft=true;aiHasDraft=()=>hasDraft;
S.devicesLoaded=S.scenariosLoaded=true;S.devices=[{online:true,serial:'one'}];S.scenarios=[{}];S.hidden=new Set();
node('fleetFirstTask').dataset={};setHTML=(el,html)=>{el.innerHTML=html};
fleetFirstTaskRender();assert.ok(node('fleetFirstTask').innerHTML.includes('fleetFirstTaskDismiss()'));
fleetFirstTaskDismiss();fleetFirstTaskRender();assert.equal(node('fleetFirstTask').hidden,true);assert.equal(hasDraft,true);
hasDraft=false;fleetFirstTaskRender();assert.equal(node('fleetFirstTask').hidden,true,'existing scenarios do not need a creation banner');
hasDraft=true;fleetFirstTaskRender();assert.equal(node('fleetFirstTask').hidden,false,'new draft may be offered');
""")


def test_empty_editor_keeps_paste_button_for_touch_input():
    run_js(['recorder.js','blocks.js','steptools.js'], r"""
stSyncButtons=()=>{};stRunSyncOptions=()=>{};stRunPaint=()=>{};
recStepControlsSync=()=>{};recBlocksFix=()=>{};recSchemeSpine=()=>{};recSchemeRefresh=()=>{};recEmptySteps=()=>'<p>empty</p>';
REC.steps=[];REC.builder=true;REC.view='list';REC.sel.clear();stClipboard={steps:[{id:1,kind:'sleep',args:{seconds:1}}],params:{}};
node('recSteps').insertAdjacentHTML=(_,html)=>{node('recSteps').innerHTML=html+node('recSteps').innerHTML};
recRender();assert.ok(node('recSteps').innerHTML.includes('recStepsPaste()'));assert.ok(node('recSteps').innerHTML.includes('empty'));
""")


def _validate_payload(output):
    payload = json.loads(output)
    params = steps.normalize_params(payload['params'])
    normalized = steps.normalize_steps(payload['steps'])
    steps.check_params(params, normalized)
    source = codegen.render(steps.normalize_meta(payload['meta']), params, normalized)
    compile(source, '<pasted steps>', 'exec')
    return payload


def test_clipboard_long_parameter_collision_roundtrips_real_backend_schema():
    output = run_js(['recorder.js', 'blocks.js', 'steptools.js'], BODY + r"""
const name='a'.repeat(32), taken='a'.repeat(25)+'_copy_2';
REC.steps=[{id:1,kind:'type',args:{value:''},param:name}];
REC.params={[name]:{label:'Value',default:'source'}};REC.sel=new Set([1]);
recStepsCopy();REC.steps=[];REC.sel.clear();
REC.params={[name]:{label:'Value',default:'destination'},[taken]:{label:'Other',default:'keep'}};
recStepsPaste();const pasted=REC.steps[0].param;
assert.equal(REC.params[pasted].default,'source');
assert.equal(REC.params[name].default,'destination');assert.equal(REC.params[taken].default,'keep');
recStepsPaste();assert.equal(REC.steps[1].param,pasted,'same copied definition reuses the bounded name');
console.log(JSON.stringify(recPayload({name:'Clipboard review'})));
""", SETUP)
    payload = _validate_payload(output)
    assert payload['steps'][0]['param'] == 'a' * 25 + '_copy_3'


def test_orphan_break_copy_preserves_buffer_and_paste_rejects_before_mutation():
    output = run_js(['recorder.js', 'blocks.js', 'steptools.js'], BODY + r"""
const messages=[];toast=message=>messages.push(message);
REC.sel=new Set([1]);recStepsCopy();const previous=JSON.stringify(stClipboard);
REC.steps=[{id:10,kind:'loop',args:{times:3}},{id:11,kind:'break',args:{},parent:10}];
REC.params={};REC.nextId=12;REC.sel=new Set([11]);stHistReset();
const before=JSON.stringify([REC.steps,REC.params,[...REC.sel],REC.nextId]);
recStepsCopy();assert.equal(JSON.stringify(stClipboard),previous,'rejected copy preserves old buffer');
assert.ok(messages.at(-1).includes('вместе с повтором'));
assert.equal(JSON.stringify([REC.steps,REC.params,[...REC.sel],REC.nextId]),before);
stClipboard={steps:[{id:11,kind:'break',args:{},parent:10}],params:{unused:{default:'do not add'}}};
recStepsPaste();assert.equal(JSON.stringify([REC.steps,REC.params,[...REC.sel],REC.nextId]),before,'defensive paste is atomic');
assert.ok(messages.at(-1).includes('вместе с повтором'));
console.log(JSON.stringify(recPayload({name:'Clipboard review'})));
""", SETUP)
    payload = _validate_payload(output)
    assert [s['kind'] for s in payload['steps']] == ['loop', 'break']


@pytest.mark.parametrize('kind', ['loop', 'until'])
def test_break_copied_with_its_loop_keeps_nested_structure_and_valid_schema(kind):
    output = run_js(['recorder.js', 'blocks.js', 'steptools.js'], BODY +
                   'const kind=' + json.dumps(kind) + ';' + r"""
const head=kind==='loop'?{id:10,kind,args:{times:3}}:
    {id:10,kind,args:{tries:3,pause:1,on_fail:'fail'},any:['text="done"']};
REC.steps=[head,{id:11,kind:'if_seen',args:{timeout:1},any:['text="stop"'],parent:10},
    {id:12,kind:'break',args:{},parent:11}];
REC.params={};REC.sel=new Set([10]);recStepsCopy();
REC.steps=[];REC.sel.clear();REC.nextId=20;
recStepsPaste();assert.equal(REC.steps.length,3);
assert.equal(REC.steps[1].parent,REC.steps[0].id);assert.equal(REC.steps[2].parent,REC.steps[1].id);
console.log(JSON.stringify(recPayload({name:'Clipboard review'})));
""", SETUP)
    payload = _validate_payload(output)
    assert [s['kind'] for s in payload['steps']] == [kind, 'if_seen', 'break']
