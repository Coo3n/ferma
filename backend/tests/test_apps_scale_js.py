"""Large APK libraries and installed-app pickers preserve the actual package."""
import json
import subprocess

from _node import require_node
from test_remaining_ui_state_js import HARNESS, JS


def test_large_app_search_and_exact_package_selection():
    body = r"""
ctx.REC_PKG_NOISE = new Set(['com','org']);
const list = Array.from({length:650}, (_,i)=>({
    package:'org.catalog.project'+i+'.viewer', label:'Каталог'
}));
const unique = ctx.appDistinct(ctx.mergeApps(list,[...list,list[10]]));
assert.equal(unique.length,650);
assert.equal(new Set(unique.map(a=>a.label)).size,650,'duplicate tails must be distinguishable');
const {box,select,input}=picker('org.catalog.project1.viewer');
const search=element(), count=element();
search.parentElement=element();
box.children['.apppick-search']=search;
box.children['.apppick-count']=count;
box.children['.apppick-match']=element();
box.children['.apppick-manual']=input;
box.dataset.installedOnly='true';
let chosen=[];
ctx.appPickHtml('app','',pkg=>chosen.push(pkg),true);
ctx.appChoices=async()=>unique;
await ctx.appPickFill('app');
assert(!search.hidden);
search.value='КАТАЛОГ project254';search.oninput();
assert.equal(ctx.appPickValue('app'),list[1].package,'typing alone never commits a choice');
assert.equal((select.innerHTML.match(/<option /g)||[]).length,3);
const enter={key:'Enter',preventDefault(){},stopPropagation(){}};
search.onkeydown(enter);
assert.equal(ctx.appPickValue('app'),list[254].package);
assert.deepEqual(chosen,[list[254].package]);
assert.equal(search.value,'');
search.value='missing';search.oninput();search.onkeydown(enter);
assert.equal(ctx.appPickValue('app'),list[254].package);
assert.equal(chosen.length,1);
select.value='__other__';ctx.appPickChanged('app');input.value='org.manual';
ctx.appPickChanged('app',true);
assert.equal(ctx.appPickValue('app'),'org.manual');
ctx.appChoices=async()=>list.slice(0,2);
await ctx.appPickFill('app','B');
assert(search.hidden && search.parentElement.hidden);
assert.equal(ctx.appPickValue('app'),'org.manual');
const rows=list.map(a=>({hidden:false,dataset:{search:('Каталог '+a.package).toLowerCase()},querySelector(){return null}}));
nodes.apkList={scrollTop:2000,querySelectorAll:()=>rows};
ctx.list=list;vm.runInContext('APK_LIB.list=list;',ctx);
ctx.apkFilter('КАТАЛОГ project254');
assert.equal(rows.filter(r=>!r.hidden).length,1);
assert(!rows[254].hidden && nodes.apkNoResults.hidden);
assert.equal(nodes.apkList.scrollTop,0);
ctx.apkFilter('missing');assert(!nodes.apkNoResults.hidden);
ctx.apkFilter('');assert.equal(rows.filter(r=>!r.hidden).length,650);
"""
    script = HARNESS + '\n(async()=>{' + body + '})().catch(e=>{console.error(e);process.exitCode=1})'
    result = subprocess.run([require_node(), '-e', script, str(JS), json.dumps(['apppick.js','apklib.js'])],
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
