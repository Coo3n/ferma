"""Named run choices: no free text/secrets, schema changes and storage failures."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/rundialog.js"


@pytest.mark.parametrize("case", ["privacy", "schema", "ui-storage"])
def test_run_parameter_sets(case):
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const memory=new Map(), nodes={}, scenario={key:'one',params:{count:{type:'number',min:1,max:20},enabled:{type:'bool'},mode:{options:['short','long']}}};
let values={count:4,enabled:true,mode:'short'};
const c={window:{},t:k=>k,esc:String,Date,Math,S:{scenarios:[scenario]},$:id=>nodes[id],
 store:{get:(key,fallback)=>memory.has(key)?JSON.parse(memory.get(key)):fallback,set:(key,value)=>memory.set(key,JSON.stringify(value))},
 paramsRead:()=>values,paramsFormHtml:(sc,params)=>JSON.stringify(params),
};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
nodes.rdScen={value:'one'};nodes.rdPresets={innerHTML:'',hidden:false};nodes.rdParams={innerHTML:''};nodes.rdPresetName={value:'Morning',focus(){}};
vm.runInContext('rdRenderCheck=()=>{}',c);
const plain=value=>JSON.parse(JSON.stringify(value));
(async()=>{
if(process.argv[2]==='privacy'){
 Object.assign(scenario.params,{
   password:{type:'number',default:123456},api_key:{options:['secret-key']},
   session_count:{type:'number'},login:{options:['login-secret']},
   choice:{options:['Bearer test-secret']},otp:{type:'number'},
   pin_number:{type:'number'},hidden:{type:'number',sensitive:true},
   text:{default:'default-private-value'},data:{type:'textarea'},
 });
 const captured=c.rdPresetCapture(scenario,{...values,password:123456,api_key:'secret-key',session_count:999,
  login:'login-secret',choice:'Bearer test-secret',otp:654321,pin_number:234567,hidden:777,
  text:'sk-proj-private-credential',data:'expanded-account-password'});
 assert.deepEqual(Object.keys(captured.fields).sort(),['count','enabled','mode']);
 const raw=JSON.stringify(captured);
 for(const secret of ['123456','secret-key','login-secret','Bearer','654321','234567','777','default-private-value','sk-proj-private-credential','expanded-account-password'])assert.ok(!raw.includes(secret),secret);
 assert.equal(c.rdPresetCapture(scenario,{count:Infinity}).fields.count,undefined);
 assert.equal(c.rdPresetCapture(scenario,{count:40}).fields.count,undefined);
}else if(process.argv[2]==='schema'){
 const preset=c.rdPresetCapture(scenario,values);
 let check=c.rdPresetCompatibility(scenario,preset);
 assert.equal(check.stale,false);assert.deepEqual(plain(check.values),values);
 scenario.params.count.max=10;scenario.params.mode.options=['other'];scenario.params.new_field={type:'bool'};
 check=c.rdPresetCompatibility(scenario,preset);
 assert.equal(check.stale,true);assert.deepEqual(plain(check.values),{enabled:true});assert.equal(check.ignored,2);
 delete scenario.params.enabled;assert.deepEqual(plain(c.rdPresetCompatibility(scenario,preset).values),{});
 const poison={schema:c.rdPresetSchema(scenario),fields:{account_password:{signature:'x',value:'secret'},unknown:{value:'text'}}};
 assert.deepEqual(plain(c.rdPresetCompatibility(scenario,poison).values),{});
}else{
 scenario.params.text={type:'text',default:''};nodes.rd_text={value:'true'};values.text=true;
 c.rdPresetSave();let list=c.rdPresetList(scenario);assert.equal(list.length,1);assert.equal(list[0].name,'Morning');
 const id=list[0].id;
 values={count:7,enabled:false,mode:'long',text:true};c.rdPresetChoose(id);
 assert.deepEqual(JSON.parse(nodes.rdParams.innerHTML),{count:4,enabled:true,mode:'short',text:'true'});
 scenario.params.count.max=8;
 assert.equal(c.rdPresetReady(),false,'live schema change must block submit');
 let launches=0;c.post=async()=>{launches++;return {}};await c.rdGo();
 assert.equal(launches,0,'unreviewed preset sent a run');
 assert.equal(nodes.rdParams.innerHTML,'null','stale form must reset to current defaults');
 assert.ok(nodes.rdPresets.innerHTML.includes('Поля сценария изменились'));
 c.rdPresetApply();assert.equal(c.rdPresetReady(),true);
 assert.deepEqual(JSON.parse(nodes.rdParams.innerHTML),{count:7,enabled:true,mode:'short',text:'true'},'only matching stored fields apply');
 c.rdPresetDelete();assert.equal(c.rdPresetList(scenario).length,0);
 c.store.set=()=>{};nodes.rdPresetName.value='Blocked';c.rdPresetSave();
 assert.ok(nodes.rdPresets.innerHTML.includes('Браузер не сохранил'));
 assert.equal(c.rdPresetList(scenario).length,0);
 memory.set(c.rdPresetKey(scenario),'{}');assert.equal(c.rdPresetList(scenario).length,0);
 assert.notEqual(c.rdPresetKey(scenario),c.rdPresetKey({key:'two'}));
}
console.log('DONE');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(JS), case], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    assert "DONE" in result.stdout
