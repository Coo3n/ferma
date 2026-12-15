"""Builder recovery paths: mocked saves, edits while saving and keyboard tabs."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def test_builder_deep_ux():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const root=process.argv[1];
const ctx={console,setImmediate,assert,window:{},document:{querySelector:()=>null},esc:x=>String(x),t:x=>x,toast:()=>{}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(root+'/frontend/js/ai-wizard.js','utf8'),ctx);
async function run(code){return vm.runInContext('(async()=>{'+code+'})()',ctx);}
(async()=>{
 await run(`
 W.open=true;
 aiRender=()=>{};aiLive=()=>{};aiRefreshHead=()=>{};aiSnapshot=async()=>({version:'test'});aiRefreshRuns=async()=>{};
 W.steps=[{kind:'type',args:{text:'old'}}];W.name='old';W.saved=true;W.dirty=false;W.key='test';
 aiInput({target:{dataset:{in:'name'},value:'new'}});
 if(!W.dirty || W.name!=='new')throw Error('rename must be unsaved');
 let release;api=()=>new Promise(resolve=>release=resolve);
 const saving=aiSave(false);
 const duplicate=await aiSave(false);if(duplicate!==false)throw Error('duplicate save');
 aiInput({target:{dataset:{in:'name'},value:'edited during save'}});
 release({});await saving;
 if(!W.dirty || W.name!=='edited during save')throw Error('save discarded live edits');
 let opened=0;editScenario=()=>opened++;api=async()=>{throw Error('offline')};
 await aiOpenBuilder();if(opened)throw Error('builder opened stale saved file after failure');
 api=async()=>({});await aiOpenBuilder();if(opened!==1||W.dirty)throw Error('builder did not save changes');
 W.task='task';W.busy.draft=false;
 let draftRelease;aiCall=()=>new Promise(resolve=>draftRelease=resolve);
 const draft=aiDraft(false);
 // Wait for the draft persistence step before simulating an edit during the request.
 await new Promise(setImmediate);assert.equal(typeof draftRelease,'function');
 W.editSeq++;draftRelease({status:'steps',steps:[{kind:'sleep'}]});await draft;
 if(W.busy.draft)throw Error('stale draft left button disabled');
 W.saveMsg='failed to save';W.run=null;W.runs=[];
 if(!aiStage3()[0].includes('failed to save'))throw Error('stage 4 hides save errors');
 W.steps=[{kind:'type',args:{value:'recipe text'}}];
 if(aiTextArg(W.steps[0])!=='value')throw Error('recipe text is not editable');
 aiInput({target:{dataset:{in:'st0',actInput:'text',i:'0'},value:'edited'}});
 if(W.steps[0].args.value!=='edited'||'text' in W.steps[0].args)throw Error('text edit changed wrong recipe field');
 W.key='draft';W.stage=0;W.loadMsg='keep error';
 let loads=0;confirm=()=>false;api=async()=>{loads++;return {meta:{name:'Other'},steps:[{kind:'sleep',args:{seconds:1}}]}};
 const beforeLoad=JSON.stringify(W);
 await aiLoad('other');
 if(loads||JSON.stringify(W)!==beforeLoad)throw Error('cancelled load changed state or fetched recipe');
 W.steps=[];await aiLoad('other');
 if(loads||!W.dirty)throw Error('deleted-all dirty draft was not protected');
 confirm=()=>true;api=async()=>{throw Error('offline')};await aiLoad('other');
 if(W.key!=='draft'||!W.dirty||W.loadMsg!=='offline')throw Error('failed replacement lost draft');
 api=async()=>({meta:{name:'Other'},steps:[{kind:'sleep',args:{seconds:1}}]});await aiLoad('other');
 if(W.key!=='other'||W.dirty||W.stage!==1)throw Error('confirmed replacement did not open recipe');
 if(!aiPhoneMatches({name:'Телефон 40',group:'VK'},'40 vk'))throw Error('phone search must include group and name');
 if(aiPhoneMatches({name:'Телефон 4'},'40'))throw Error('phone search false match');
 W.run=null;W.runs=[];W.stage=3;
 if(!aiStage3()[0].includes('ai.check_phone'))throw Error('first test mislabeled as repeat');
 W.questions=['Какой экран?'];W.answers=[''];
 const questionMarkup=aiStage0()[0];
 if(!questionMarkup.includes('class="primary" data-act="answer"') || questionMarkup.includes('class="primary" data-act="draft"'))throw Error('answer must be the only primary when clarification is needed');
 if(!questionMarkup.includes('Составить заново'))throw Error('restarting a draft needs an explicit label');
 W.questions=null;
 const stepStage=aiStage1(),stepMarkup=stepStage.join('');
 if(!stepMarkup.includes('ai.check_logic')||!stepMarkup.includes('ai.save_draft'))throw Error('logic review or draft save label ambiguous');
 if((stepMarkup.match(/data-act="review"/g)||[]).length!==1 || !stepStage[1].includes('data-act="review"'))throw Error('logic review must live once next to findings');
 if((stepMarkup.match(/data-act="savecopy"/g)||[]).length!==1)throw Error('save copy must remain available once');
 if(!/class="primary" data-act="stage" data-i="2"/.test(stepStage[0]))throw Error('phone check must be the primary next step');
 if(!stepStage[0].includes('>Действия со сценарием</summary>'))throw Error('secondary scenario actions need a named disclosure');
 const improvementMarkup=aiStage3().join('');
 if((improvementMarkup.match(/data-act="savecopy"/g)||[]).length!==1 || (improvementMarkup.match(/data-act="compareversions"/g)||[]).length!==1)throw Error('improvement actions must not be duplicated in history');
 W.busy.save=true;
 if(!/data-act="savecopy"[^>]*disabled/.test(aiScenarioActions()))throw Error('copy must be disabled while saving');
 W.busy.save=false;W.expectedForm={text:'Expected result',package:''};
 if(!/data-act="savecopy"[^>]*disabled/.test(aiScenarioActions()))throw Error('copy must respect invalid expected result');
 W.expectedForm=null;
 `);
 // Load recorder declarations without its application startup wiring.
 const source=fs.readFileSync(root+'/frontend/js/recorder.js','utf8');
 const start=source.indexOf('async function recSubmit('),end=source.indexOf('/* Выйти из режима',start);
 const button={disabled:false},error={hidden:true,textContent:'',innerHTML:'',querySelectorAll:()=>[]};
 const nodes={recKey:{value:'existing'},recStay:{checked:true},recSaveError:error,mActs:{querySelectorAll:()=>[button]}};
 Object.assign(ctx,{REC:{edit:null},$:id=>nodes[id],recPayload:meta=>({meta,steps:[{kind:'sleep'}]}),recMeta:()=>({name:'User title'}),recStayAfterSave:async()=>{}});
 vm.runInContext(source.slice(start,end),ctx);
 let requests=[];ctx.post=async(path,body)=>{requests.push(body);throw Error('уже существует')};
 await ctx.recSubmit(false);
 assert.ok(error.innerHTML.includes('recSubmit(true)'));
 assert.equal(nodes.recKey.value,'existing');assert.equal(button.disabled,false);
 ctx.post=async(path,body)=>requests.push(body);
 await ctx.recSubmit(true);
 assert.equal(requests[1].overwrite,true);assert.equal(requests[1].meta.name,'User title');
 let release;ctx.post=()=>new Promise(resolve=>release=resolve);
 const pending=ctx.recSubmit(false);assert.equal(button.disabled,true);
 await ctx.recSubmit(false);release({});await pending;assert.equal(button.disabled,false);
 vm.runInContext(fs.readFileSync(root+'/frontend/js/addstep.js','utf8'),ctx);
 const tabs=['a','b','c'].map(key=>({dataset:{tab:key},click(){this.clicked=true},focus(){this.focused=true}}));
 ctx.document.querySelectorAll=()=>tabs;
 ctx.addStepTabKey({key:'ArrowUp',target:tabs[0],preventDefault(){}});
 assert.ok(tabs[2].clicked&&tabs[2].focused);
 ctx.addStepTabKey({key:'Home',target:tabs[2],preventDefault(){}});
 assert.ok(tabs[0].clicked&&tabs[0].focused);
 ctx.store={get:()=>''};ctx.window.store=ctx.store;
 const html=ctx.addStepActionPane([{tab:'action',group:'wait',key:'wait',html:()=>'<button>Wait</button>'}]);
 assert.ok(!html.includes('data-chip="freq"'),'empty frequent tab must not hide available actions');
 assert.ok(html.includes('data-chipgrid="wait"')&&!html.includes(' hidden'));
 ctx.S={devices:Array.from({length:40},(_,i)=>({serial:'p'+i,name:'Phone '+i,online:true,busy_job:i===0?'job':null}))};
 vm.runInContext("W.serial='p0';W.phoneQuery='';",ctx);
 const phones=vm.runInContext('aiStage2()[0]',ctx);
 assert.ok(phones.includes('ai.phone_queued'));
 assert.ok(phones.indexOf('data-act="run"')<phones.indexOf('class="ai-phones"'),'run action must precede long list');
 vm.runInContext("W.phoneQuery='missing';",ctx);
 assert.ok(vm.runInContext('aiStage2()[0]',ctx).includes('ai.phone_not_found'));
 console.log('builder deep UX: rename, in-flight edits, builder handoff, collision retry, duplicate save, tabs, empty frequent passed');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), "-e", script, str(ROOT)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
