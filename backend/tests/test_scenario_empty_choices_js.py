"""The first scenario offers two direct paths without an extra choice dialog."""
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
const nodes={scList:{innerHTML:''},'view-scen':{classList:{toggle(){}}}};
const c={S:{scenariosLoaded:true,scenarios:[]},$:id=>nodes[id],t:x=>x,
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
console.log('DONE');
'''
    result = subprocess.run(
        [require_node(), '-e', script, str(root / 'frontend/js/scenarios.js'),
         str(root / 'frontend/js/core.js'), str(root / 'frontend/css/empty-states.css')],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
    assert 'DONE' in result.stdout
