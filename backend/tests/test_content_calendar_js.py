"""Local publication planning never schedules runs or persists account credentials."""
import subprocess
from pathlib import Path

from _node import require_node


def test_content_calendar():
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const nodes={}, get=id=>nodes[id]??={value:'',scrollIntoView(){}};
let raw=null;
const c={window:{},document:{},$:get,esc:s=>s,modalSheet(){},openModal(){},
  localStorage:{getItem:()=>raw,setItem:(k,v)=>{raw=v}},STORY:{video:{title:'Ролик'}},
  SCH_DAYS:['Пн','Вт','Ср','Чт','Пт','Сб','Вс'],PLATFORM_NAMES:{vk:'VK'},
  storyRead:()=>({title:'Идея',text:'Текст'}),
  async api(path){assert.equal(path,'/api/accounts');return Array.from({length:1200},(_,i)=>
     ({id:i,login:'name'+i,password:'secret',platform:'vk'}))}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),c);
const cal=c.window.contentCalendar;
const select=(id,checked=true)=>get('cpAccounts').onchange({target:{value:id,checked}});
(async()=>{
 await cal.open();
 assert.equal(get('cpWeek').innerHTML.match(/aria-pressed=/g).length,7);
 cal.edit();
 get('cpKind').value='video';get('cpDate').value='2026-12-31';get('cpTime').value='08:30';
 get('cpSearch').value='name1199';cal.find();
 assert.match(get('cpAccounts').innerHTML,/name1199/);
 select('1199');select('10');
 cal.importText();cal.save();
 assert.deepEqual(JSON.parse(raw)[0],{title:'Идея',text:'Текст',kind:'video',date:'2026-12-31',time:'08:30',ids:['1199','10']});
 assert.ok(!raw.includes('secret'));
 assert.match(get('cpList').innerHTML,/name1199/);
 cal.move(7);assert.match(get('cpRange').textContent,/2027/);
 cal.move(-7);assert.match(get('cpList').innerHTML,/08:30/);
 const first=raw;
 cal.edit();cal.importText();select('10');cal.save();assert.equal(raw,first);
 assert.match(get('cpError').textContent,/уже запланирована/);
 cal.edit(0);get('cpTitle').value='Изменено';select('10',false);cal.save();
 assert.equal(JSON.parse(raw)[0].title,'Изменено');
 assert.deepEqual(JSON.parse(raw)[0].ids,['1199']);
 cal.edit(0);raw=first;cal.save();
 assert.match(get('cpError').textContent,/другой вкладке/);
 assert.equal(raw,first);
 await cal.open();cal.edit(0);
 const b={dataset:{}};
 cal.remove(b);assert.equal(raw,first);
 cal.remove(b);assert.equal(raw,'[]');
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/content-calendar.js"
    result = subprocess.run([require_node(), "-e", script, str(js)], text=True,
                            capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
