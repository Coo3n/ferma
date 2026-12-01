"""Installed-app choices preserve user input and expose transport failure."""
import json
import subprocess

from _node import require_node
from test_remaining_ui_state_js import HARNESS, JS


def test_installed_apps_states_and_retry():
    body = r'''
const {box,select,input}=picker();
const status=element(),retry=element();
box.children['.apppick-status']=status;box.children['.apppick-retry']=retry;
box.dataset.installedOnly='true';
ctx.apkList=async()=>{throw Error('installed picker must not query APK library')};
let p=ctx.appPickFill('app');await tick();
assert(status.textContent.includes('Загружаем'));
reply('/api/devices/A/apps',Error('offline'),true);await tick();
reply('/api/devices/A/packages',Error('offline'),true);await p;
assert(status.textContent.includes('Не удалось'));assert.equal(retry.hidden,false);
assert(!status.textContent.includes('не найдены'),'failure must not masquerade as empty');
p=ctx.appPickFill('app');await tick();
reply('/api/devices/A/apps',[],false,1);await p;
assert(status.textContent.includes('не найдены'));assert.equal(retry.hidden,false);
p=ctx.appPickFill('app');await tick();
reply('/api/devices/A/apps',[{package:'org.actual',label:'Настоящее имя'}],false,2);await p;
assert(select.innerHTML.includes('Настоящее имя'));assert(!select.innerHTML.includes('Browser'));
assert(status.textContent.includes('выбранного телефона'));assert.equal(retry.hidden,true);
select.value='org.actual';assert.equal(ctx.appPickValue('app'),'org.actual');
select.value='__other__';ctx.appPickChanged('app');input.value='org.manual';
assert.equal(ctx.appPickValue('app'),'org.manual');
// A different device never gets A's choices.
ctx.S.active='B';p=ctx.appPickFill('app');await tick();
reply('/api/devices/B/apps',[{package:'org.second',label:'Второй'}]);await p;
assert(select.innerHTML.includes('Второй'));assert(!select.innerHTML.includes('org.actual'));
assert.equal(ctx.appPickValue('app'),'org.manual');
// Offline editing has an actionable explanation and performs no phone request.
ctx.S.active='';const before=calls.length;p=ctx.appPickFill('app');await p;
assert(status.textContent.includes('Выберите телефон'));assert.equal(calls.length,before);
'''
    script = HARNESS + '\n(async()=>{' + body + '\nconsole.log("completed")})().catch(e=>{console.error(e);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(JS), json.dumps(['apppick.js'])], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith('completed')
