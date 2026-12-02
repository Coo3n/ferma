"""Explicit command loops survive the actual editor/schema/codegen boundaries."""
import json

import pytest

from farm.context import DeviceContext
from farm.recorder import codegen, presets, steps
from test_mode_regressions_js import run_js


EDITOR = r'''
recRender=()=>recBlocksFix();recSave=()=>{};recSync=()=>{};
REC.builder=true;REC.params={};REC.steps=[];REC.nextId=1;
'''


class Execution:
    loop = DeviceContext.loop
    LOOP_LOG_EVERY = 10
    def __init__(self): self.events = []; self.params = {}
    def check_cancel(self): pass
    def log(self, message): pass
    def tap(self, *args, **kwargs): self.events.append('tap')
    def type(self, *args, **kwargs): self.events.append('type')
    def sleep(self, *args, **kwargs): self.events.append('sleep')
    def launch_app(self, *args, **kwargs): self.events.append('launch_app')
    def stop_app(self, *args, **kwargs): self.events.append('stop_app')
    def run(self, *args, **kwargs): self.events.append('call')
    def wait_for(self, *args, **kwargs): self.events.append('wait')


def execute(payload):
    normalized = steps.normalize_steps(payload['steps'])
    params = steps.normalize_params(payload.get('params', {}))
    steps.check_params(params, normalized)
    meta = steps.normalize_meta({'name': 'Command repetitions', 'watch_popups': False, 'human': False})
    source = codegen.render(meta, params, normalized)
    namespace = {}
    exec(compile(source, '<repeated commands>', 'exec'), namespace)
    ctx = Execution()
    namespace['run'](ctx)
    return ctx.events


@pytest.mark.parametrize('command', [
    {'kind': 'tap', 'args': {'x': .2, 'y': .3}},
    {'kind': 'type', 'args': {'value': 'accepted text'}},
    {'kind': 'sleep', 'args': {'seconds': 1}},
    {'kind': 'launch_app', 'args': {'package': 'com.example.app'}},
    {'kind': 'call', 'args': {'scenario': 'saved_block', 'params': {}}},
    {'kind': 'wait', 'args': {'timeout': 1}, 'any': ['text="Ready"']},
])
@pytest.mark.parametrize('count', [1, 4, 100])
def test_command_count_executes_exactly_after_save_and_reload(command, count):
    output = run_js(['recorder.js', 'blocks.js'], EDITOR + f'''
const step={{id:1,parent:null,...{json.dumps(command)}}};REC.steps=[step];REC.nextId=2;
assert.ok(recRepeatEditor(step).includes('min="1"'));
assert.ok(recRepeatEditor(step).includes('max="100"'));
recSetRepeat(1,{json.dumps(str(count))});
assert.equal(REC.steps.length,{1 if count == 1 else 2});
const saved=recPayload({{name:'Repeat'}});
REC.steps=saved.steps.map((s,i)=>({{...s,id:10+i,args:{{...s.args}}}}));recBlocksFromSpan();
const child=REC.steps.at(-1),head=blockRepeatHead(child);
assert.equal(head?.args.times||1,{count});
console.log(JSON.stringify(recPayload({{name:'Repeat'}})));
''')
    assert execute(json.loads(output)) == [command['kind']] * count


@pytest.mark.parametrize('value', ['', '0', '-1', '1.5', '101', '1e2', 'NaN'])
def test_invalid_command_count_is_atomic(value):
    run_js(['recorder.js', 'blocks.js'], EDITOR + f'''
REC.steps=[{{id:1,kind:'tap',args:{{x:.2,y:.3}}}}];REC.nextId=2;REC.open=1;
const before=JSON.stringify(REC);let saves=0;recSave=()=>saves++;
assert.equal(recSetRepeat(1,{json.dumps(value)}),false);
assert.equal(JSON.stringify(REC),before);assert.equal(saves,0);
console.log('DONE');
''')


def test_repeat_depth_rejection_and_unwrap_keep_outer_state():
    run_js(['recorder.js', 'blocks.js'], EDITOR + r'''
REC.steps=[{id:1,kind:'loop',args:{times:2,watch:true}},
 {id:2,kind:'if_phone',parent:1,args:{check:'offline'}},
 {id:3,kind:'chance',parent:2,args:{percent:50}},
 {id:4,kind:'tap',parent:3,args:{x:.2,y:.3}}];REC.nextId=5;REC.open=4;
const before=JSON.stringify(REC);assert.equal(recSetRepeat(4,'2'),false);assert.equal(JSON.stringify(REC),before);
REC.steps=[{id:1,kind:'loop',args:{times:2,watch:true}},
 {id:4,kind:'tap',parent:1,args:{x:.2,y:.3}},
 {id:6,kind:'sleep',parent:1,args:{seconds:1}}];REC.nextId=7;
assert.equal(recSetRepeat(4,'3'),true);
const head=blockRepeatHead(recFind(4));assert.equal(head.parent,1);
REC.insertAfter=head.id;REC.open=head.id;REC.sel=new Set([head.id]);
assert.equal(recSetRepeat(4,'1'),true);
assert.equal(recFind(4).parent,1);assert.deepEqual(REC.steps.map(s=>s.id),[1,4,6]);
assert.equal(recFind(1).args.watch,true);assert.equal(recFind(1).args.times,2);
assert.ok(REC.insertAfter==null||recFind(REC.insertAfter));assert.ok(REC.open==null||recFind(REC.open));
assert.ok([...REC.sel].every(id=>recFind(id)));console.log('DONE');
''')


def test_existing_loop_options_and_control_steps_are_not_silently_changed():
    run_js(['recorder.js', 'blocks.js'], EDITOR + r'''
for(const args of [{minutes:10},{times:200,watch:true},{times:5,watch:true,pause_min:1,pause_max:3}]){
 REC.steps=[{id:1,kind:'loop',parent:null,args:{...args}},{id:2,kind:'tap',parent:1,args:{x:.2,y:.3}}];REC.nextId=3;
 const before=JSON.stringify(REC.steps[0]);recRepeatEditor(recFind(2));assert.equal(JSON.stringify(REC.steps[0]),before);
 recSetRepeat(2,'2');assert.equal(JSON.stringify(REC.steps[0]),before);assert.equal(REC.steps.length,3);
}
for(const kind of ['loop','until','if_seen','if_phone','chance','branch','break','finish']){
 REC.steps=[{id:1,kind,args:{}}];const before=JSON.stringify(REC);
 assert.equal(recRepeatEditor(REC.steps[0]),'');assert.equal(recSetRepeat(1,'2'),false);
 assert.equal(JSON.stringify(REC),before);
}
console.log('DONE');
''')


def test_repeat_copy_keeps_visible_loop_and_executes_same_count():
    output = run_js(['recorder.js', 'blocks.js', 'steptools.js'], EDITOR + r'''
stSyncButtons=()=>{};recPrune=()=>{};
REC.steps=[{id:1,kind:'tap',args:{x:.2,y:.3}}];REC.nextId=2;
recSetRepeat(1,'4');const head=blockRepeatHead(recFind(1));REC.sel=new Set([head.id]);
recStepsCopy();REC.steps=[];REC.sel.clear();REC.insertAfter=null;recStepsPaste();
assert.equal(REC.steps.length,2);assert.equal(REC.steps[1].parent,REC.steps[0].id);
assert.equal(REC.steps[0].args.times,4);
console.log(JSON.stringify(recPayload({name:'Copied repeat'})));
''')
    assert execute(json.loads(output)) == ['tap'] * 4


def test_draft_freeze_keeps_accepted_command_repeat_without_publishing():
    from farm.recorder import trial
    output = run_js(['recorder.js', 'blocks.js'], EDITOR + r'''
REC.steps=[{id:1,kind:'tap',args:{x:.2,y:.3}}];REC.nextId=2;recSetRepeat(1,'5');
console.log(JSON.stringify(recPayload({name:'Trial repeat',human:false,watch_popups:false})));
''')
    payload = json.loads(output)
    frozen = trial.freeze_draft(payload)
    try:
        payload['steps'][0]['args']['times'] = 100
        ctx = Execution()
        frozen.module.run(ctx)
        assert ctx.events == ['tap'] * 5
        assert frozen.execution_recipe['steps'][0]['args'] == {'span': 1, 'times': 5}
    finally:
        trial.release(frozen)


def test_duplicate_command_includes_its_simple_repeat_with_distinct_ids():
    output = run_js(['recorder.js', 'steptools.js', 'blocks.js'], EDITOR + r'''
REC.steps=[{id:1,kind:'tap',args:{x:.2,y:.3}}];REC.nextId=2;
recSetRepeat(1,'4');recDup(1);
assert.equal(REC.steps.length,4);assert.equal(new Set(REC.steps.map(s=>s.id)).size,4);
const [a,x,b,y]=REC.steps;
assert.equal(x.parent,a.id);assert.equal(y.parent,b.id);assert.notEqual(a.id,b.id);
assert.equal(a.args.times,4);assert.equal(b.args.times,4);
b.args.times=2;assert.equal(a.args.times,4);
console.log(JSON.stringify(recPayload({name:'Duplicate repeat'})));
''')
    assert execute(json.loads(output)) == ['tap'] * 6


def test_plain_preset_count_repeats_whole_pack_and_scroll_has_only_one_count():
    row = next(p for p in presets.PRESETS if p['key'] == 'restart_app')
    filled = presets.fill(row, {'package': 'com.example.app', 'repetitions': '4'})
    assert filled[0] == {'kind': 'loop', 'args': {'span': 3, 'times': 4}}
    output = run_js(['recorder.js', 'blocks.js'], EDITOR + f'''
const preset={json.dumps(row, ensure_ascii=False)};
assert.equal(preset.inputs.filter(i=>i.name==='repetitions').length,1);
addStepRecentPush=()=>{{}};recLibAdd(preset,{{package:'com.example.app',repetitions:'4'}});
console.log(JSON.stringify(recPayload({{name:'Preset repeat'}})));
''')
    payload = json.loads(output)
    normalized = steps.normalize_steps(payload['steps'])
    assert normalized[0]['args'] == {'span': 3, 'times': 4}
    assert execute(payload) == ['stop_app', 'sleep', 'launch_app'] * 4
    for key in ('scroll_up', 'scroll_down'):
        scroll = next(p for p in presets.PRESETS if p['key'] == key)
        assert all(i['name'] != 'repetitions' for i in scroll['inputs'])
        assert len(presets.fill(scroll, {'count': '4'})) == 2


@pytest.mark.parametrize('count', ['0', '101', '1.5', ''])
def test_preset_repetitions_reject_before_insertion(count):
    row = next(p for p in presets.PRESETS if p['key'] == 'restart_app')
    with pytest.raises(ValueError, match='Сколько раз'):
        presets.fill(row, {'package': 'com.example.app', 'repetitions': count})
    run_js(['recorder.js', 'blocks.js'], EDITOR + f'''
const before=JSON.stringify(REC);recLibAdd({json.dumps(row, ensure_ascii=False)},
 {{package:'com.example.app',repetitions:{json.dumps(count)}}});
assert.equal(JSON.stringify(REC),before);console.log('DONE');
''')


def test_repeated_preset_depth_refusal_keeps_entire_editor():
    row = next(p for p in presets.PRESETS if p['key'] == 'restart_app')
    run_js(['recorder.js', 'blocks.js'], EDITOR + f'''
REC.steps=[{{id:1,kind:'loop',args:{{times:2,watch:true}}}},
 {{id:2,kind:'chance',parent:1,args:{{percent:50}}}},
 {{id:3,kind:'chance',parent:2,args:{{percent:50}}}},
 {{id:4,kind:'tap',parent:3,args:{{x:.2,y:.3}}}}];REC.nextId=5;REC.insertAfter=4;
const before=JSON.stringify(REC);recLibAdd({json.dumps(row, ensure_ascii=False)},
 {{package:'com.example.app',repetitions:'2'}});
assert.equal(JSON.stringify(REC),before);console.log('DONE');
''')


def test_editing_scroll_repeat_preserves_pause_without_multiplying():
    run_js(['recorder.js', 'blocks.js'], EDITOR + r'''
REC.steps=[{id:1,kind:'loop',args:{times:3,pause_min:.6,pause_max:.6}},
 {id:2,kind:'swipe',parent:1,args:{x1:.5,y1:.8,x2:.5,y2:.2}}];REC.nextId=3;
recSetRepeat(2,'4');assert.equal(REC.steps.length,2);
assert.deepEqual(REC.steps[0].args,{times:4,pause_min:.6,pause_max:.6});
assert.ok(recRepeatEditor(recFind(2)).includes('value="4"'));console.log('DONE');
''')
