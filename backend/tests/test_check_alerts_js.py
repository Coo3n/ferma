"""Only fresh, distinct check rejections can raise the bell."""
import subprocess
from pathlib import Path

from _node import require_node


def test_check_alerts_inbox():
    script = r"""
const assert = require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
const frontend=process.argv[1];
const strings=JSON.parse(fs.readFileSync(frontend+'/strings/ru.json','utf8'));
const c={S:{devices:[{serial:'demo-sensitive',name:'Каталог · 03'}],jobs:[]},esc:String,
  t:(key,args={})=>strings[key].replace(/\{(\w+)\}/g,(m,k)=>args[k]??m)};
vm.createContext(c);
for (const name of ['check-alerts','inbox']) vm.runInContext(fs.readFileSync(frontend+'/js/'+name+'.js','utf8'),c);
const now=Math.floor(Date.now()/1000);
const first={source:'qa',check:'web_challenge',serial:'demo-sensitive',status:'rejected',checked_at:now-50,
  expires_at:now+50,extra:'sensitive-extra'};
const events=[first,first,{...first,check:'purchase_signature',expires_at:now-1},
  {...first,check:'upload',status:'unavailable'},{...first,status:'passed',check:'login'},
  {...first,check:'sync',checked_at:null},{...first,check:'__proto__'},
  {...first,check:'publish',status:'unrecognized'},{...first,source:'untrusted'}];
const state=vm.runInContext('CHECK_ALERTS',c);
state.items=events;
assert.equal(c.inboxCount(),1);
assert.equal(c.checkAlertRows(events,now+55).filter(r=>r.status==='rejected').length,0);
assert.equal(c.checkAlertRows([first,{...first,status:'passed',checked_at:now}])[0].status,'passed');
assert.equal(c.checkAlertRows([{...first,source:'service_qa',check:'service_decision'},first]).length,2);
assert.equal(c.checkAlertRows(events).filter(r=>r.status==='unavailable').length,3);
let html=c.inboxHtml();
assert.match(html,/Веб-проверка/);
assert.match(html,/Отчёт QA/);
assert.match(html,/Причина отказа не указана/);
assert.match(html,/на странице проверки/);
assert.match(c.checkAlertHint({status:'rejected',check:'publish'}),/появился ли пост/);
assert.equal(c.checkAlertHint({status:'passed',check:'publish'}),'');
assert.match(c.checkAlertView(['каталог','03']),/Каталог · 03/);
const originalPhone=c.S.devices[0];
c.S.devices.unshift({serial:'unrelated',name:'Other'});
let opened;
c.inboxOpenPhone=serial=>{opened=serial;};
c.checkAlertPhone({dataset:{phone:'1'}});
assert.equal(opened,originalPhone.serial);
originalPhone.name=originalPhone.serial;
assert.doesNotMatch(c.inboxHtml(),/sensitive/);
assert.doesNotMatch(html,/sensitive|__proto__|Подпись покупки/);
state.filter='expired';
assert.match(c.inboxHtml(),/Подпись покупки/);
assert.match(c.inboxHtml(),/Нужна новая проверка/);
assert.doesNotMatch(c.inboxHtml(),/Причина отказа/);
state.filter='unavailable';
assert.match(c.inboxHtml(),/Загрузка/);
assert.match(c.inboxHtml(),/Источник не сообщил результат/);
assert.doesNotMatch(c.inboxHtml(),/Веб-проверка/);
state.filter='passed';
assert.match(c.inboxHtml(),/Вход/);
state.filter='rejected';
state.items=[first,{...first,serial:'another'}];
assert.equal(c.inboxCount(),2);
assert.equal((c.inboxHtml().match(/<summary>/g)||[]).length,1);
assert.match(c.checkAlertView(['веб','qa']),/Веб-проверка/);
assert.doesNotMatch(c.checkAlertView(['загрузка']),/Веб-проверка/);
state.failed=true;
assert.match(c.inboxHtml(),/Не удалось обновить/);
"""
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    subprocess.run([require_node(), "-e", script, str(frontend)], check=True, timeout=15)
