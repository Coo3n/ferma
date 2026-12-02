"""Configuration is checked before generation; reading it never calls a model."""
from pathlib import Path
import subprocess
from _node import require_node


def test_connection_entry_gates_generation_and_preserves_input():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/ai-wizard.js'
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let reads=0,posts=0,response={url:'',model:''},resolve;
const node={hidden:false,classList:{add(){},remove(){}},addEventListener(){}};
const c={console,confirm:()=>true,esc:String,t:k=>k,S:{devices:[],scenarios:[]},$:()=>node,window:{},
 document:{addEventListener(){},querySelector:()=>null},clearTimeout(){},setTimeout:()=>1,
 api:async path=>{assert.equal(path,'/api/vlm');reads++;return typeof response==='function'?response():response}};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`;
aiRender=()=>{};aiLive=()=>{};aiCall=async()=>{posts++;return {status:'steps',steps:[{kind:'key',args:{name:'home'}}]}};
this.f={W,aiOpen,aiClose,aiDraft,aiStage0,aiConnectionCheck,aiConnectionApply};`,Object.assign(c,{posts}));
// aiCall counter lives outside the VM.
c.countPost=()=>posts++;vm.runInContext(`aiCall=async()=>{countPost();return {status:'steps',steps:[{kind:'key',args:{name:'home'}}]}}`,c);
const f=c.f,W=f.W;
(async()=>{
 f.aiOpen({task:'Открыть настройки'});await W.connectionPromise;
 assert.equal(reads,1);assert.equal(posts,0);assert.equal(W.connectionState,'missing');
 assert(f.aiStage0()[0].includes('Подключить ИИ'));assert(!f.aiStage0()[0].includes('data-act="draft"'));
 await f.aiDraft(false);assert.equal(posts,0);assert.equal(W.task,'Открыть настройки');
 response={url:'https://model.test/v1',model:'test',enabled:false};
 await f.aiConnectionCheck();assert.equal(W.connectionState,'ready','screen assistant switch must not disable text generation');
 assert(f.aiStage0()[0].includes('data-act="draft"'));assert.equal(posts,0);
 await f.aiDraft(false);assert.equal(posts,1);
 W.stage=0;W.draftOperation=null;W.steps=[];W.draftMsg='';
 response=()=>{throw Error('offline')};await f.aiConnectionCheck();
 assert.equal(W.connectionState,'error');assert(f.aiStage0()[0].includes('Проверить подключение'));
 await f.aiDraft(false);assert.equal(posts,1);
 response=()=>new Promise(r=>resolve=r);const loading=f.aiConnectionCheck();
 const draft=f.aiDraft(false);W.draftInputSeq++;
 resolve({url:'https://new.test/v1',model:'new'});await loading;await draft;
 assert.equal(posts,1,'an edited task withdraws the waiting generation intent');
 response=()=>new Promise(r=>resolve=r);const old=f.aiConnectionCheck();
 f.aiConnectionApply({url:'https://new.test/v1',model:'new'});resolve({url:'',model:''});await old;
 assert.equal(W.connectionState,'ready','late read replaced saved connection');
 response=()=>new Promise(r=>resolve=r);const closing=f.aiConnectionCheck();f.aiClose();resolve({url:'',model:''});await closing;
 assert(!W.open);assert.notEqual(W.connectionState,'missing','late read changed closed wizard');

 // Loading a saved scenario changes its session, not the owner of the
 // configuration check. A failed recipe read must not leave the entry stuck.
 let settingsResolve;
 c.api=async path=>{
  if(path==='/api/vlm')return new Promise(r=>settingsResolve=r);
  if(path==='/api/recorder/recipe/saved')throw Error('recipe unavailable');
  throw Error('unexpected '+path);
 };
 f.aiOpen();const checking=W.connectionPromise;
 await c.aiLoad('saved');
 settingsResolve({url:'https://configured.test/v1',model:'configured'});await checking;
 assert.equal(W.loadMsg,'recipe unavailable');
 assert.equal(W.connectionState,'ready','scenario session change stranded configuration loading');
 assert(f.aiStage0()[0].includes('data-act="draft"'));

 // Removing scenario ownership must still reject replies from an old opening.
 f.aiClose();f.aiOpen();const previous=W.connectionPromise,previousResolve=settingsResolve;
 f.aiClose();f.aiOpen();const reopened=W.connectionPromise;
 settingsResolve({url:'https://current.test/v1',model:'current'});await reopened;
 previousResolve({url:'',model:''});await previous;
 assert.equal(W.connectionState,'ready','late previous opening replaced current configuration');
 assert.equal(posts,1);
 console.log('CONNECTION_DONE');
})().catch(e=>{console.error(e);process.exit(1)});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert 'CONNECTION_DONE' in result.stdout
