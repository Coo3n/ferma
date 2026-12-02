"""Adding an app step reads a selected phone's names, without executing it."""
import json
import subprocess

from _node import require_node
from test_remaining_ui_state_js import HARNESS, JS
from farm.recorder.presets import PRESETS


def test_new_app_step_offers_phone_and_app_before_manual_package():
    preset = next(p for p in PRESETS if p['key'] == 'launch_app')
    body = r'''
ctx.S.active='';ctx.S.selected=new Set();ctx.S.devices=[{serial:'A',name:'Мой телефон',online:true}];
ctx.REC.lib=[JSON.parse(process.argv[3])];
Object.defineProperty(node('mBody'),'innerHTML',{configurable:true,get(){return this.html||''},set(html){
 this.html=html;
 const repeats=nodes.lib_repetitions=element('lib_repetitions');
 repeats.value=html.match(/id="lib_repetitions"[^>]*value="([^"]*)"/)?.[1]||'';
 repeats.removeAttribute=()=>{};
 const field=picker();delete nodes.app;nodes.lib_package=field.box;field.box.id='lib_package';field.box.dataset.installedOnly='true';
 field.select.removeAttribute=()=>{};
 field.box.children['.apppick-status']=element();field.box.children['.apppick-retry']=element();
 field.box.children['select:not([hidden]), input:not([hidden])']=field.select;
 if(html.includes('id="recLibPhone"')){
  const phone=nodes.recLibPhone=element('recLibPhone');
  const section=html.split('id="recLibPhone"')[1].split('</select>')[0];
  phone.value=[...section.matchAll(/<option value="([^"]*)"([^>]*)>/g)].find(o=>/\bselected\b/.test(o[2]))?.[1]||'';
 }
}});
const added=[];ctx.recLibAdd=(p,values)=>added.push({preset:p.key,values});
ctx.recLibPick(0);await tick();
assert(node('mBody').innerHTML.includes('Приложения с телефона'));
assert.equal(nodes.recLibPhone.value,'A','only online phone is the initial explicit visible source');
assert.equal(calls.at(-1).url,'/api/devices/A/apps');assert.equal(ctx.S.active,'');
reply('/api/devices/A/apps',[{package:'org.telegram.messenger',label:'Telegram'}]);await tick();
const box=nodes.lib_package,select=box.children.select;
assert(select.innerHTML.includes('Telegram'));assert.equal(box.children.input.hidden,true);
select.value='org.telegram.messenger';ctx.recLibSubmit(0);
assert.deepEqual(added,[{preset:'launch_app',values:{package:'org.telegram.messenger',repetitions:'1'}}]);
assert(calls.every(c=>c.url.endsWith('/apps')),'adding the step must not launch an app');
ctx.S.devices.push({serial:'B',name:'Другой телефон',online:true});ctx.recLibPick(0);await tick();
assert.equal(nodes.recLibPhone.value,'','multiple phones must not be silently selected');
const before=calls.length;nodes.recLibPhone.value='B';nodes.recLibPhone.onchange();await tick();
assert.equal(calls.length,before+1);assert.equal(calls.at(-1).url,'/api/devices/B/apps');
reply('/api/devices/B/apps',[]);await tick();
assert.equal(ctx.S.active,'');
'''
    script = HARNESS + '\n(async()=>{' + body + '\nconsole.log("completed")})().catch(e=>{console.error(e);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(JS), json.dumps(['recorder.js', 'apppick.js']), json.dumps(preset)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith('completed')
