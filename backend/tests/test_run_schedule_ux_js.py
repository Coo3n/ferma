"""User recovery: no false empty preflight; invalid schedules stay in the form."""
import subprocess
from pathlib import Path
import pytest
from _node import require_node

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const which=process.argv[1],root=process.argv[2],nodes={},calls=[];let focused='';
const el=id=>nodes[id]||=( {id,value:'',textContent:'',innerHTML:'',disabled:false,hidden:false,dataset:{},attrs:{},
 setAttribute(k,v){this.attrs[k]=v},removeAttribute(k){delete this.attrs[k]},getAttribute(k){return this.attrs[k]},
 focus(){focused=id},closest(){return null},insertAdjacentElement(){},appendChild(){},querySelector(){return null},querySelectorAll(){return []}} );
for(const id of ['rdScen','rdGo','rdCheck','rdTrialRow','rdRepeat','rdFormError','schForm','schName','schScen','schGroup','schTag','schFrom','schTo','schRuns','schFormError','schPhones','schDays'])el(id);
nodes.rdScen.value=nodes.schScen.value='demo';nodes.rdRepeat.value='1';
nodes.schName.value='Смена';nodes.schFrom.value='10:00';nodes.schTo.value='14:00';nodes.schRuns.value='2';
let kind='all',days=[{dataset:{day:'1'}}],selectedPhones=[];
nodes.schForm.querySelector=()=>({dataset:{kind}});
nodes.schForm.querySelectorAll=sel=>sel.includes('sch-days')?days:sel.includes('schPhones')?selectedPhones:[];
nodes.modal={classList:{contains:()=>true}};
const c={console,window:{},store:{get:(k,d)=>d},S:{scenarios:[{key:'demo',name:'Demo'}],devices:[{serial:'a',name:'A',online:true}],hidden:new Set()},
 $:id=>nodes[id],t:k=>k,esc:String,setHTML:(e,s)=>e.innerHTML=s,setText:(e,s)=>e.textContent=s,
 disableWithReason:(e,off)=>e.disabled=off,toast(){},closeModal(){calls.push('close')},
 paramsRead:()=>({}),post:async(url,data)=>{calls.push({url,data});return {}},
 api:async()=>[],clearTimeout(){},setTimeout(){},clearInterval(){},setInterval(){},
 document:{activeElement:null,querySelectorAll:()=>[]}};
vm.createContext(c);
for(const file of ['rundialog','schedule'])vm.runInContext(fs.readFileSync(root+'/frontend/js/'+file+'.js','utf8'),c);
c.rdRenderTrial=()=>{};c.loadSchedules=async()=>{};
vm.runInContext("RD.picked=new Set(['a']);",c);
(async()=>{
 if(which==='run-loading'){
   c.rdRefresh();assert.ok(nodes.rdCheck.innerHTML.includes('run.checking'),'pending check looks like no phones');
   assert.equal(nodes.rdGo.disabled,true);
 }else if(which==='run-retry'){
   c.post=async()=>{throw Error('offline')};await c.rdPreflight();
   assert.ok(nodes.rdCheck.innerHTML.includes('rdRefresh()'),'error offers no retry');
   c.post=async()=>({counts:{ready:1},devices:{a:{status:'ready'}}});await c.rdPreflight();
   assert.equal(nodes.rdGo.disabled,false,'retry recovers launch');
 }else if(which.startsWith('run-repeat')){
   vm.runInContext("RD.check={devices:{a:{status:'ready'}},counts:{ready:1}};RD.checkKey=rdSelectionKey();",c);
   nodes.rdRepeat.value=which.endsWith('zero')?'0':'1.5';
   await c.rdGo();assert.equal(calls.length,0,'invalid repeat sent to server');
   assert.equal(focused,'rdRepeat');assert.equal(nodes.rdRepeat.attrs['aria-invalid'],'true');
 }else if(which==='plan-clock'){
   const plan=c.schPlanHtml({working:true,phones:[{name:'Phone',online:true,slots:[
     {at:0,time:'10:30',status:'wait',note:'phone busy'}]}]});
   assert.ok(plan.includes('>10:30</time>'),'server clock must be visible, not reinterpreted in browser timezone');
   assert.ok(plan.includes('phone busy'),'reason is readable without hover');
   assert.equal(c.schWhen(Date.now()/1000+3*86400,'03.12 в 10:30 MSK'),'03.12 в 10:30 MSK');
   const paused=c.schPlanHtml({enabled:false,working:true,phones:[{name:'Phone',online:true,slots:[{at:0,time:'10:30',status:'wait'}]}]});
   assert.ok(paused.includes('Выключено') && paused.includes('Не запустится'));
   assert.ok(!paused.includes('Ожидает'),'disabled schedule must not promise a pending launch');
 }else{
   if(which==='name')nodes.schName.value='   ';
   if(which==='days')days=[];
   if(which==='time')nodes.schTo.value='09:00';
   if(which==='runs')nodes.schRuns.value='0';
   if(which==='fraction')nodes.schRuns.value='1.5';
   if(which==='group')kind='group';
   if(which==='phones')kind='serials';
   if(which==='manual-phones'){kind='serials';selectedPhones=[{value:'a'}];c.S.devices.push({serial:'b',name:'B',online:true});}
   const btn=el('schSave');await c.schSave(btn);
   if(which==='valid'||which==='manual-phones'){
     assert.equal(calls[0].url,'/api/schedules');
     if(which==='manual-phones')assert.deepEqual(calls[0].data.target,{kind:'serials',value:['a']},'manual scope cannot broaden to all visible phones');
   }
   else{
     assert.equal(calls.length,0,'invalid schedule sent to API');
     assert.ok(nodes.schFormError.textContent,'persistent explanation missing');
     assert.ok(focused,'invalid field/group not focused');assert.equal(btn.disabled,false);
   }
 }
})().catch(e=>{console.error(e);process.exitCode=1});
"""


@pytest.mark.parametrize('case', ['run-loading', 'run-retry', 'run-repeat-zero', 'run-repeat-fraction',
                                 'name', 'days', 'time', 'runs', 'fraction', 'group', 'phones', 'valid', 'manual-phones', 'plan-clock'])
def test_run_schedule_recovery(case):
    result = subprocess.run([require_node(), '-e', SCRIPT, case, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
