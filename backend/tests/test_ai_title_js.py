"""Draft titles retain package/URL dots while remaining short and user-editable."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/ai-wizard.js"
SCRIPT = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const ctx={clearTimeout(){},t:k=>k};vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+`
 aiRender=()=>{};aiLive=()=>{};
 aiCall=async()=>({status:'steps',steps:[{kind:'key',args:{name:'home'}}]});
 this.f={W,aiDraft};`,ctx);
const {W,aiDraft}=ctx.f;
async function title(task,name='') {
 Object.assign(W,{open:true,busy:{},req:{},name,task,useBlocks:false,steps:[],session:0,editSeq:0});
 await aiDraft(false);return W.name;
}
(async()=>{
 assert.equal(await title('Открой com.example.demo; результат: текст «Continue» в приложении com.example.demo'),
  'Открой com.example.demo');
 assert.equal(await title('Открой https://example.com/a?b=1. Затем вернись домой'),
  'Открой https://example.com/a?b=1');
 assert.equal(await title('Открой настройки. Затем вернись домой'), 'Открой настройки');
 assert.equal(await title('Открой настройки! Потом назад'), 'Открой настройки');
 assert.equal(await title('Открой настройки\nПотом назад'), 'Открой настройки');
 assert.equal(await title('  Открой   com.example.demo  '), 'Открой com.example.demo');
 for(const task of ['Очень '.repeat(1000),'a'.repeat(1000),'😀'.repeat(1000),'Открой '+ 'com.'+'a'.repeat(1000)]) {
  const name=await title(task);
  assert(name.length>0&&Array.from(name).length<=44,name);
  assert(name.endsWith('…'),name);
  assert(!/[\uD800-\uDBFF]…$/.test(name),'split Unicode character');
 }
 assert.equal(await title('Открой com.example.demo','Моё название'), 'Моё название');
})().catch(error=>{console.error(error);process.exit(1)});
"""


def test_draft_title_preserves_tokens_and_bounds_long_tasks():
    result = subprocess.run([require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
