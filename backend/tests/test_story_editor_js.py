"""Регрессии интеграции единого редактора. Без запросов к устройствам."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2] / "frontend/js"


def run(source):
    script = r"""
const assert = require('node:assert/strict'), vm = require('vm'), fs = require('fs');
const mem = new Map(), nodes = {}, calls = [];
const c = {assert, calls, console, toast() {}, t:k=>k, $:id=>nodes[id],
    document:{addEventListener(){},querySelector:()=>null},
    localStorage:{getItem:k=>mem.get(k),setItem:(k,v)=>mem.set(k,v)},mem,
    S:{view:'scen',active:'a',devices:[{serial:'a',online:true}],hidden:new Set(),scenarios:[{}]}};
c.window=c;
vm.createContext(c);
for(const file of ['recorder','steptools','blocks','scenario-stages','story-drafts','scenarios'])
    vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),c);
vm.runInContext('recRender=()=>recBlocksFix();recSave=()=>{};REC.sel=new Set();',c);
vm.runInContext('(async()=>{'+process.argv[2]+'})()',c).then(()=>console.log('ok')).catch(e=>{console.error(e);process.exitCode=1;});
"""
    result = subprocess.run([require_node(), "-e", script, str(ROOT), source],
                            capture_output=True, text=True, timeout=20)
    assert result.returncode == 0 and result.stdout.strip() == "ok", result.stderr


def test_caption_and_material_cannot_restore_transfer_or_approval():
    run(r"""
const d=STAGES.draft={kind:'album', serial:'a', text:'Мой пост', profile:'@me',checked:true,confirmed:true,
 files:['1.jpg','2.jpg'].map(name=>({file:{private:'bytes'},url:'blob:private',name,size:2,sent:true}))};
assert.equal(storyIssue(d),'');
storySave(d);
assert.equal(d.confirmed,false);
const saved=storyRead('album');
assert.ok(storyIssue(saved).includes('заново'));
assert.equal(saved.checked,undefined);
assert.equal(saved.files[0].sent,undefined);
assert(!mem.get(STORY_KEY+'album').includes('private'));
S.devices[0].busy_job='other';
assert.ok(storyIssue(d).includes('свободный'));
S.devices[0].busy_job=null;
storyDraw=()=>{};
storyOrder(1,-1);
assert.equal(d.files[0].name,'2.jpg');
storyField('serial','b');
assert.equal(d.checked,false);
assert.ok(d.files.every(f=>!f.sent));
""")


def test_draft_restore_and_changed_phone_do_not_dispatch():
    run(r"""
STAGES.draft={kind:'post',serial:'a',text:'Текст',profile:'канал',files:[]};
closeModal=()=>{};setActive=()=>{};recOpen=keep=>calls.push(keep);storyBar=()=>{};
storyToEditor();
assert.deepEqual(calls.slice().join(','),'false');
assert.equal(STAGES.linked.kind,'post');
STAGES.draft={kind:'album', serial:'a'};
assert.equal(STAGES.linked.kind,'post');
REC.runOpen=true;REC.runSettings={serial:'b'};
recRunOpen=()=>calls.push('recheck');
post=()=>calls.push('unexpected');
await recRunStart();
assert.equal(calls.join(','),'false,recheck');
""")


def test_stage_copy_nested_steps_and_parameter_independence():
    run(r"""
REC.nextId=4; REC.params={caption:{label:'Подпись',default:'Раз'}};
REC.steps=[{id:1,uid:'first',kind:'loop',args:{times:3},stage:{id:'s',title:'Пост'}},
 {id:2,uid:'second',kind:'type',args:{value:'Раз'},param:'caption',parent:1},
 {id:3,uid:'third',kind:'key',args:{name:'home'}}];
assert.equal(stageUnits().length,2);
stageCopy(0);
assert.equal(stageUnits().length,3);
assert.equal(REC.steps[3].parent,4);
assert.notEqual(REC.steps[2].uid,'first');
assert.notEqual(REC.steps[2].stage.id,'s');
assert.notEqual(REC.steps[3].param,'caption');
REC.params[REC.steps[3].param].default='Два';
assert.equal(REC.params.caption.default,'Раз');
stageMove(1,1);
assert.equal(REC.steps.at(-1).parent,4);
assert.equal(recPayload({}).steps[3].args.span,1);
""")


def test_move_linked_pair_into_loop_keeps_following_step_inside():
    run(r"""
REC.steps=[{id:1,kind:'loop',args:{times:3}},{id:2,kind:'key',args:{name:'home'},parent:1},
 {id:3,kind:'key',args:{name:'back'},parent:1},
 {id:4,kind:'if_seen',args:{pair_id:'pair'},any:['text="Yes"']},
 {id:5,kind:'key',args:{name:'home'},parent:4},
 {id:6,kind:'if_seen',args:{pair_id:'pair',otherwise:true}},
 {id:7,kind:'key',args:{name:'back'},parent:6}];
assert(recMovePack(blockPairGroup(recFind(4)),3,true));
assert.equal(recFind(3).parent,1);
assert.equal(recFind(4).parent,1);
assert.equal(recFind(6).parent,1);
assert.equal(recPayload({}).steps[0].args.span,6);
REC.sel.add(4); REC.nextId=8;
recSelPause();
assert.equal(REC.steps[6].kind,'sleep');
assert.equal(blockPairOther(recFind(4)).id,6);
""")



def test_append_replace_reselect_and_order_are_distinct():
    run(r"""
const d=STAGES.draft={kind:'album', serial:'a',text:'Зима',profile:'@studio',files:[]};
storyDraw=()=>{};
URL={createObjectURL:f=>'blob:'+f.name, revokeObjectURL:url=>calls.push(url)};
const pick=(...names)=>({files:names.map(name=>({name,size:32}))});
storyFiles(pick('a.png'));
storyFiles(pick('b.png','c.png'));
storyOrder(1,-1);
d.files[0].sent=true;
storyFiles(pick('d.png'),false,1);
assert.equal(d.files.map(f=>f.name).join(),'b.png,d.png,c.png');
assert(d.files[0].sent);
assert.equal(calls.join(),'blob:a.png');
storyFiles(pick('b.png'));
storyFiles(pick('kit.apk'));
storyFiles(pick('c.png'),false,1);
assert.equal(d.files.map(f=>f.name).join(),'b.png,d.png,c.png');
STAGES.draft=storyRead('album');
storyFiles(pick('d.png','b.png','c.png'));
assert.equal(STAGES.draft.files.map(f=>f.name).join(),'b.png,d.png,c.png');
assert(STAGES.draft.files.every(f=>f.file && !f.sent));
storyFiles(pick('z.png','w.png'),true);
assert.equal(STAGES.draft.files.map(f=>f.name).join(),'z.png,w.png');
""")


def test_update_one_bound_step_without_overwriting_other_params():
    run(r"""
S.view='device';REC.builder=true;REC.params={caption:{label:'Чужое',default:'Старый'}};
REC.steps=[{id:1,uid:'first',kind:'type',param:'caption',args:{value:'Старый'}}];
REC.nextId=2;
const d=STAGES.linked={kind:'video',profile:'@studio',serial:'a',text:'Раз',files:[{file:{},sent:true}],checked:true};
storyCaption();
storyCaption();
assert.equal(REC.steps.length,2);
assert.equal(REC.steps[1].param,'caption_2');
assert.equal(REC.params.caption.default,'Старый');
d.text='Два\n\nабзаца 👋';
storyCaption();
assert.equal(REC.steps.length,2);
assert.equal(REC.params.caption_2.default,d.text);
assert.equal(REC.steps[1].args.value,d.text);
d.variable=false;storyCaption();
assert.equal(REC.steps[1].param,null);
assert(!REC.params.caption_2);
assert(REC.params.caption);
d.checked=false;d.text='Три';storyCaption();
assert.notEqual(REC.steps[1].args.value,'Три');
""")


def test_files_in_same_tab_only_for_same_recipe_uid_and_phone():
    run(r"""
const step={kind:'type',uid:'abc',args:{value:'Тест'}};
REC.steps=[step];REC.edit={key:'my_post'};
STAGES.linked={kind:'post',serial:'a',uid:'abc',profile:'@studio',text:'Тест',variable:false,
files:[{file:{private:'bytes'},url:'blob:private',name:'a.png',size:10,sent:true}]};
storyRemember('my_post');
assert(![...mem.values()].join('').includes('private'));
STAGES.linked=null;
storyRecall('my_post');
assert(STAGES.linked.files[0].sent);
assert(!STAGES.linked.checked);
S.active='b';STAGES.linked=null;storyRecall('my_post');
assert(!STAGES.linked.files[0].file && !STAGES.linked.files[0].sent);
S.active='a';storySession.clear();storyRecall('my_post');
assert.equal(STAGES.linked.files[0].name,'a.png');
assert(!STAGES.linked.files[0].file);
STAGES.linked=null;step.uid='other';storyRecall('my_post');
assert.equal(STAGES.linked,null);
step.uid='abc';step.args.value='Изменено в другом окне';storyRecall('my_post');
assert.equal(STAGES.linked,null);
""")


def test_transfer_stops_on_missing_receipt_and_does_not_repeat_successes():
    run(r"""
S.view='device';REC.builder=true;
const d=STAGES.linked={kind:'album',serial:'a',profile:'@studio',text:'Тест',checked:true,
 files:['a.png','b.png','c.png'].map(name=>({name,file:{name}}))};
esc=String;
let confirm;
confirmModal=(a,b,c,ok)=>{confirm=ok;};
bulkUpload=async ([serial],file)=>{calls.push(serial+':'+file.name);return calls.length!==2;};
storyTransfer();
assert.equal(calls.length,0);
await Promise.all([confirm(),confirm()]);
assert.equal(calls.join(),'a:a.png,a:b.png');
assert(d.error && !STAGES.pending);
storyTransfer();await confirm();
assert.equal(calls.join(),'a:a.png,a:b.png,a:b.png,a:c.png');
assert(d.files.every(f=>f.sent));
d.files[1].sent=false;storyTransfer();S.active='b';await confirm();
assert.equal(calls.length,4);
""")


def test_text_edit_preserves_blank_lines_and_parameter_defaults():
    run(r"""
esc=value=>String(value).replaceAll('<','&lt;');
document.querySelector=()=>null;
const text='\nПервая строка\n\nВторая строка\n\nТретья 🎾';
const step={id:1,uid:'t',kind:'type',args:{value:text}};
REC.steps=[step];
assert(recValueEditorPlain(step,'value').includes('>\n'+text+'</textarea>'));
recEditValue(1,text+'!');
assert.equal(recPayload({}).steps[0].args.value,text+'!');
assert(paramField('caption',{type:'text'},text).includes('>\n'+text+'</textarea>'));
assert(paramField('other',{type:'text'},text).includes('<textarea'));
assert(paramField('other',{type:'text'},'Одна строка').includes('type="text"'));
""")


def test_editor_empty_video_shortcut_and_stage_views():
    run(r"""
emptyBig=opts=>opts;
captureAvailable=()=>true;
REC.on=false;
assert.equal(recEmptySteps().action.onClick,"captureOpen(null,'video')");
REC.on=true;
assert.equal(recEmptySteps().action,null);
REC.on=false;
captureAvailable=()=>false;
assert.equal(recEmptySteps().action,null);
recRow=(step,index)=>'STEP'+index;
recIcon=()=>'';esc=String;
REC.steps=[{id:1,kind:'key',args:{name:'home'},stage:{id:'s',title:'Начало'}}];
assert(!stageRows().includes('stageToggle('));
REC.steps.push({id:2,kind:'key',args:{name:'back'},stage:{id:'t',title:'Конец'}});
const grouped=stageRows();
assert.equal(grouped.match(/stageArrange\(/g).length,1);
assert(!grouped.includes('stageToggle(true)'));
assert(grouped.includes('Начало') && grouped.includes('Конец'));
stageToggle(true);
const flat=stageRows();
assert(flat.includes('stageToggle(false)') && flat.includes('STEP0STEP1'));
assert(!flat.includes('stage-heading'));
""")


def test_stage_plan_split_merge_and_reject_stale_edit():
    run(r"""
const original={id:'one',title:'Фото'};
REC.steps=[{id:1,kind:'key',args:{name:'home'},stage:original},
 {id:2,kind:'loop',args:{times:3},stage:original},
 {id:3,kind:'key',args:{name:'back'},parent:2,stage:original},
 {id:4,kind:'key',args:{name:'back'},stage:{id:'two',title:'Готово'}}];
const plan=stagePlan();
assert.equal(plan.length,3);
assert.deepEqual(plan[1].steps.map(s=>s.id),[2,3]);
plan[1].start=true;
plan[1].title='  Подбор  ';
assert.equal(stageUnits().length,2,'until apply the editor does not change');
assert(stageCommit(plan));
assert.equal(stageUnits().length,3);
assert.equal(REC.steps[1].stage.title,'Подбор');
assert.equal(REC.steps[1].stage.id,REC.steps[2].stage.id);
assert.notEqual(REC.steps[0].stage.id,REC.steps[1].stage.id);
assert.equal(REC.steps[2].parent,2);
plan[1].start=false;
assert(stageCommit(plan));
assert.equal(stageUnits().length,2);
assert.equal(REC.steps[2].stage.title,'Фото');
plan[0].title='Changed';
REC.steps.reverse();
assert(!stageCommit(plan));
assert.equal(REC.steps.at(-1).stage.title,'Фото');
""")


def test_stage_boundaries_respect_paired_branches():
    run(r"""
REC.steps=[{id:1,kind:'if_seen',args:{pair_id:'pair'},any:['text="Yes"']},
 {id:2,kind:'key',args:{name:'home'},parent:1},
 {id:3,kind:'if_seen',args:{pair_id:'pair',otherwise:true}},
 {id:4,kind:'key',args:{name:'back'},parent:3},
 {id:5,kind:'key',args:{name:'home'}}];
const plan=stagePlan();
assert.deepEqual(plan.map(r=>r.at),[0,4]);
plan[1].start=true;plan[1].title=' ';
assert(!stageCommit(plan));
assert(REC.steps.every(step=>!step.stage));
plan[1].title='Домой';
assert(stageCommit(plan));
assert.deepEqual(stageUnits().map(g=>g.steps.length),[4,1]);
assert.deepEqual(REC.steps.map(s=>s.id),[1,2,3,4,5]);
""")
