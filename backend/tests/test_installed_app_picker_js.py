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


def test_explicit_form_phone_is_scoped_without_changing_shared_active_phone():
    body = r'''
const {box,select,input}=picker();const status=element(),retry=element();
box.children['.apppick-status']=status;box.children['.apppick-retry']=retry;box.dataset.installedOnly='true';
ctx.S.active='';ctx.S.devices=[{serial:'A',name:'Телефон Альфа',online:true},{serial:'B',name:'Телефон Бета',online:true}];
let a=ctx.appPickFill('app','A');await tick();
assert(calls.some(c=>c.url==='/api/devices/A/apps'),'explicit phone must load apps with no globally opened phone');
assert.equal(ctx.S.active,'');assert(status.textContent.includes('Альфа'));
let b=ctx.appPickFill('app','B');await tick();
reply('/api/devices/B/apps',[{package:'org.telegram.messenger',label:'Telegram'}]);await b;
reply('/api/devices/A/apps',[{package:'org.old',label:'Wrong phone'}]);await a;
assert(select.innerHTML.includes('Telegram'));assert(!select.innerHTML.includes('Wrong phone'));
assert(status.textContent.includes('Бета'));assert.equal(input.hidden,true,'manual package must remain optional');
vm.runInContext('APP_PICK.byDevice={}',ctx);
b=ctx.appPickFill('app');await tick();
assert.equal(calls.at(-1).url,'/api/devices/B/apps','retry must retain explicit form phone');
reply('/api/devices/B/apps',Error('offline'),true,1);await tick();reply('/api/devices/B/packages',Error('offline'),true);await b;
assert(status.textContent.includes('Не удалось'));assert.equal(retry.hidden,false);
assert.equal(ctx.S.active,'');
'''
    script = HARNESS + '\n(async()=>{' + body + '\nconsole.log("completed")})().catch(e=>{console.error(e);process.exitCode=1});'
    result = subprocess.run([require_node(), '-e', script, str(JS), json.dumps(['apppick.js'])], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stdout + result.stderr
    assert result.stdout.strip().endswith('completed')
