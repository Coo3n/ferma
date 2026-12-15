"""Opt-in selection and late catalogue protection in AI wizard; no browser/network."""
import subprocess
from pathlib import Path
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js/ai-wizard.js'
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const later=()=>{let resolve;const promise=new Promise(r=>resolve=r);return{promise,resolve}};
let calls=[], handler=()=>({blocks:[],limit:12});
const node={classList:{add(){},remove(){}},addEventListener(){},hidden:false};
const ctx={console,confirm:()=>true,t:k=>k,esc:v=>String(v??''),$:()=>node,window:{},
 document:{hidden:false,querySelector:()=>null,addEventListener(){}},setTimeout:()=>1,clearTimeout(){},S:{devices:[],scenarios:[]},
 net:async(method,path,body)=>{calls.push({method,path,body});return handler(method,path,body)}};
vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 aiRender=()=>{};aiLive=()=>{};aiCall=(m,p,b)=>net(m,p,b);
 this.f={W,aiDraft,aiLoadBlocks,aiClose,aiChange,aiStage0,aiHeader};`,ctx);
const {W}=ctx.f;
(async()=>{
 Object.assign(W,{open:true,task:'Открыть настройки',useBlocks:true,blocks:[{key:'settings',bundle_revision:'revision',eligible:true}],blockKeys:['settings']});
 handler=()=>({status:'steps',steps:[{kind:'key',args:{name:'home'}}],notes:['Новый сценарий ещё не проверен'],version:'v',composition:{verification:'unverified'}});
 await ctx.f.aiDraft(false);
 const req=calls.find(c=>c.path==='/draft');assert(req.body.use_blocks);
 assert.deepEqual(JSON.parse(JSON.stringify(req.body.blocks)),[{key:'settings',bundle_revision:'revision'}]);
 assert.equal(W.runs.length,0);assert.equal(W.saved,false);
 W.stage=0;W.blockKeys=[];calls=[];await ctx.f.aiDraft(false);assert.equal(calls.length,0);assert(W.draftMsg.includes('Выберите'));
 const pending=later();handler=()=>pending.promise;const loading=ctx.f.aiLoadBlocks();ctx.f.aiClose();
 pending.resolve({blocks:[{key:'late',eligible:true}]});await loading;assert(!W.blocks.some(b=>b.key==='late'));
 Object.assign(W,{open:true,useBlocks:true,blocks:[],blocksMsg:'',busy:{},blockKeys:[]});
 const html=ctx.f.aiStage0()[0];assert(html.includes('Проверенных действий пока нет'));assert(html.includes('Из сохранённых действий'));assert(html.includes('С нуля'));
 W.blocks=[{key:'unsupported',name:'Python',eligible:false,reason:'Нужен сценарий конструктора',params:{}}];
 assert(ctx.f.aiStage0()[0].includes('Нужен сценарий конструктора'));
 W.blocks=Array.from({length:13},(_,i)=>({key:'b'+i,eligible:true}));
 W.blockKeys=W.blocks.slice(0,12).map(b=>b.key);
 ctx.f.aiChange({target:{dataset:{in:'block',key:'b12'},checked:true}});
 assert.equal(W.blockKeys.length,12,'selection must remain bounded');
 assert(!W.blockKeys.includes('b12'));
 W.blocks.push({key:'not-ready',eligible:false});
 ctx.f.aiChange({target:{dataset:{in:'block',key:'not-ready'},checked:true}});
 assert(!W.blockKeys.includes('not-ready'),'ineligible action must not be admitted');
 const task=W.task;
 ctx.f.aiChange({target:{dataset:{in:'useBlocks'},value:'scratch'}});
 assert.equal(W.useBlocks,false);assert.equal(W.task,task,'changing mode preserves task');
 W.draftMsg='сначала укажите адрес нейросети в настройках';
 assert(ctx.f.aiStage0()[0].includes('Настроить подключение'),'missing AI endpoint must link to settings');
 assert(!ctx.f.aiHeader().includes('data-act="settings"'),'connection recovery keeps one settings entry');
 W.draftMsg='';W.useBlocks=true;W.blocks=[];W.busy.blocks=true;
 assert(ctx.f.aiStage0()[0].includes('ai-block-empty'),'refresh must preserve the previous empty state');
})().catch(e=>{console.error(e);process.exit(1)});
"""

def test_ai_block_selection_and_stale_catalog():
    result = subprocess.run([require_node(), '-e', SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
