"""Ordinary run offers an explicit, local-only AI explanation."""
from pathlib import Path
import subprocess
from _node import require_node


def test_local_ai_is_explicit_and_never_used_for_private_runs():
    source = Path(__file__).resolve().parents[2] / 'frontend/js/jobs.js'
    script = r'''
const assert=require('assert'),vm=require('vm'),fs=require('fs');
const ctx={S:{job:'aaaaaa'},window:null,document:{activeElement:null},
  $:()=>null,t:k=>k,esc:v=>String(v??''),setHTML:()=>{}};
ctx.window=ctx;vm.createContext(ctx);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const job={id:'aaaaaa',status:'failed',error_info:{kind:'not_found'},timeline:[{i:0,status:'failed'}]};
assert(ctx.jobLocalAiHtml(job).includes('Разобрать с локальным ИИ'));
assert(ctx.jobLocalAiHtml(job).includes('ИИ не предложил')===false);
assert(ctx.jobLocalAiHtml({...job,timeline:[{private_screen:true}]} )==='');
assert(ctx.jobLocalAiHtml({...job,error_info:{kind:'account_screen_check'}})==='');
let paths=[];ctx.paintJobSteps=()=>{};ctx.aiSettings=()=>{paths.push('settings')};
ctx.api=async(path)=>{paths.push(path);return path==='/api/vlm'
 ? {enabled:true,url:'http://127.0.0.1:11434/v1',model:'local',vision:'no'}
 : {observations:[{basis:'probable',text:'Возможная причина'}],suggestions:[]}};
(async()=>{
  await ctx.jobLocalAiAnalyze('aaaaaa');
  assert.deepEqual(paths,['/api/vlm','/api/jobs/aaaaaa/local-ai-analysis']);
  assert(ctx.jobLocalAiHtml(job).includes('Возможная причина'));
  vm.runInContext("jobLocalAiState.result={observations:[],suggestions:[]}",ctx);
  assert(ctx.jobLocalAiHtml(job).includes('ИИ не предложил дополнительных объяснений'));
  paths=[];ctx.api=async()=>({enabled:true,url:'https://remote.example/v1',model:'remote',vision:'yes'});
  await ctx.jobLocalAiAnalyze('aaaaaa');
  assert.deepEqual(paths,['settings'],'remote configuration opens settings, never posts run data');
})().catch(e=>{console.error(e);process.exitCode=1});
'''
    result = subprocess.run([require_node(), '-e', script, str(source)], capture_output=True, text=True)
    assert result.returncode == 0, result.stdout + result.stderr
