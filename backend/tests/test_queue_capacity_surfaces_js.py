"""Definitive queue refusals preserve drafts without inventing run evidence."""
import subprocess
from pathlib import Path
from _node import require_node

FRONTEND = Path(__file__).resolve().parents[2] / 'frontend/js'


def node(script, *files):
    result = subprocess.run([require_node(), '-e', script, *[str(FRONTEND / f) for f in files]],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_ai_rejected_history_has_no_execution_or_analysis_controls():
    node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={window:{},S:{devices:[]},esc:String,t:k=>k,localStorage:{getItem:()=>null}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
vm.runInContext(`W.key='sample';W.steps=[{kind:'key',args:{name:'home'}}];
 W.run={run_id:'refused',job_id:null,status:'rejected',submission_state:'not_enqueued',error:'capacity'};
 W.runs=[W.run];W.analysisMsg='OLD ANALYSIS ERROR';W.analysis={observations:[{basis:'confirmed',text:'OLD EVIDENCE'}],suggestions:[]};`,c);
for(const expression of ['aiRunPanel()','aiStage3()[0]']) {
 const html=vm.runInContext(expression,c);
 assert(html.includes('Не запущено: очередь заполнена'),expression);
 for(const forbidden of ['data-act="analyze"','data-act="stop"','data-i="3"','OLD EVIDENCE','OLD ANALYSIS ERROR','Пока без подробностей','Шаг —'])
   assert(!html.includes(forbidden),expression+' leaked '+forbidden);
}
assert(vm.runInContext('aiHistory()',c).includes('не запущено: очередь заполнена'));
vm.runInContext("W.run={run_id:'real',job_id:'job',status:'failed'};W.analysis=null",c);
assert(vm.runInContext('aiStage3()[0]',c).includes('data-act="analyze"'),'real failed run lost analysis');
''', 'ai-wizard.js')


def test_package_capacity_keeps_form_and_ambiguous_retry_identity():
    node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const storage=new Map(),nodes={tpRoot:{},mTitle:{},mBody:{},mActs:{},modal:{classList:{contains:()=>true}}};
let failure,calls=0;
const c={window:{},S:{scenarios:[{key:'s',params:{}}],devices:[]},esc:String,$:id=>nodes[id],
 modalSheet(){},openModal(){},crypto:{randomUUID:()=>String(calls+1)},
 sessionStorage:{getItem:k=>storage.get(k)||null,setItem:(k,v)=>storage.set(k,v),removeItem:k=>storage.delete(k)},
 post:async()=>{calls++;throw failure;}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.tpOpen('s');
const state=c.window.TP;state.csv='serial\nA';state.preview={valid:true,preview_id:'p',preview_revision:'v',rows:[{row_id:'1'}]};state.trial='1';
(async()=>{
 failure=Object.assign(Error('{"code":"queue_capacity_exceeded","submission_state":"not_enqueued"}'),{status:429});
 await c.tpCommand('accept');assert.equal(calls,1);assert.equal(state.pending,null);
 assert.equal(state.csv,'serial\nA');assert.equal(state.trial,'1');assert(state.error.includes('Очередь заполнена'));assert(!state.error.includes('{'));
 failure=Error('lost response');await c.tpCommand('accept');assert.equal(calls,2);
 const identity=state.pending.payload.command_id;assert(identity);assert(storage.size);
 failure=Object.assign(Error('limited without receipt'),{status:429});await c.tpResume();
 assert.equal(state.pending.payload.command_id,identity,'unclassified 429 discarded pending command');
 assert.equal(calls,3,'unexpected automatic replay');
})().catch(e=>{console.error(e);process.exit(1)});
''', 'task-package.js')


def test_show_once_capacity_keeps_editable_draft_without_false_unknown_state():
    node(r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const nodes={soError:{},showOnce:{}},storage=new Map();let posts=0,gets=0;
const draft={id:'d',revision:1,source_serial:'A',target_serial:'B',name:'Draft',recipe:{steps:[]},
 expected:{text:'Saved',package:'com.example.app'},proof:{state:'draft'}};
const c={window:{},S:{devices:[]},esc:String,t:k=>k,$:id=>nodes[id],toast(){},clearTimeout(){},setTimeout:()=>0,
 localStorage:{setItem:(k,v)=>storage.set(k,v),getItem:k=>storage.get(k)},
 api:async(url,options)=>{if(options?.method==='PUT')return structuredClone(draft);gets++;throw Error('offline');},
 post:async()=>{posts++;throw Object.assign(Error('{"code":"queue_capacity_exceeded","submission_state":"not_enqueued"}'),{status:429});}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);c.draft=draft;
vm.runInContext('SO.draft=draft;showOnceRender=()=>{}',c);
(async()=>{await c.showOnceRun();
 assert.equal(posts,1);assert.equal(gets,0,'definitive refusal treated as uncertain delivery');
 assert.equal(vm.runInContext('SO.draft.expected.text',c),'Saved');
 assert.equal(vm.runInContext('SO.draft.proof.state',c),'draft');
 assert(!vm.runInContext('showOnceLocked()',c));assert(!vm.runInContext('SO.busy',c));
 assert(vm.runInContext('SO.error',c).includes('Очередь заполнена'));assert(!vm.runInContext('SO.error',c).includes('{'));
})().catch(e=>{console.error(e);process.exit(1)});
''', 'show-once.js')
