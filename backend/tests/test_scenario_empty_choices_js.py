"""A first-time operator can start with a template, AI, or a recording."""
from pathlib import Path
import subprocess

from _node import require_node


def test_empty_scenarios_have_two_direct_choices_and_secondary_gallery():
    root = Path(__file__).resolve().parents[2]
    script = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const scenarioSource=fs.readFileSync(process.argv[1],'utf8');
const coreSource=fs.readFileSync(process.argv[2],'utf8');
const startSource=coreSource.slice(coreSource.indexOf('function startPanel('),coreSource.indexOf('/* Пишем разметку',coreSource.indexOf('function startPanel(')));
const strings=JSON.parse(fs.readFileSync(process.argv[4],'utf8'));
const nodes={mTitle:{},mBody:{},mActs:{},scList:{innerHTML:''},'view-scen':{classList:{toggle(){}}}};
const c={S:{scenariosLoaded:true,scenarios:[]},$:id=>nodes[id],t:k=>strings[k]||k,
 esc:x=>String(x).replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 setHTML:(node,html)=>{node.innerHTML=html},scRenderTrialRecovery:()=>{}};
vm.createContext(c);vm.runInContext(startSource+'\n'+scenarioSource,c);
c.scRenderList();
const html=nodes.scList.innerHTML;
assert.equal((html.match(/<button\b/g)||[]).length,3,'two direct methods plus one gallery link');
assert.ok(html.includes('onclick="aiOpen()"'),'AI choice should open directly');
assert.ok(html.includes('onclick="scenarioCreateChoose(&#39;record&#39;)"')||html.includes('onclick="scenarioCreateChoose(\'record\')"'),'record choice should open directly');
assert.ok(html.includes("showView('gallery')")||html.includes('showView(&#39;gallery&#39;)'),'ready-made scenarios remain available');
assert.ok(!html.includes('scenarioCreateOpen()'),'empty state must not reopen method picker');
assert.ok(html.indexOf('Описать задачу ИИ') >= 0 && html.indexOf('Записать на телефоне') >= 0);
const css=fs.readFileSync(process.argv[3],'utf8');
assert.ok(css.includes('#view-scen.sc-empty #btnScenRecord'),'header creation control must be hidden only in empty state');
const calls=[];
Object.assign(c,{closeModal(){},openModal(){},aiOpen:()=>calls.push('ai'),recNew:()=>calls.push('record'),
    showView:name=>calls.push(name),storyFilePick:()=>calls.push('file'),
    localStorage:{getItem:key=>{throw Error('Opening automation must not read old content drafts')}}});
c.scenarioCreateOpen();
const menu = nodes.mBody.innerHTML;
for(const [,handler] of menu.matchAll(/onclick="([^"]+)"/g)) vm.runInContext(handler,c);
assert.deepEqual(calls,['gallery','ai','record','file']);
assert(!menu.includes('storyOpen'));
c.startHasDraft=()=>true;
c.scRenderList();
assert(nodes.scList.innerHTML.includes(strings['welcome.resume_ai']));
console.log('DONE');
'''
    result = subprocess.run(
        [require_node(), '-e', script, str(root / 'frontend/js/scenarios.js'),
         str(root / 'frontend/js/core.js'), str(root / 'frontend/css/empty-states.css'),
         str(root / 'frontend/strings/ru.json')],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
