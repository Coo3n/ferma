"""Schedule overview only promises server-planned, enabled launches."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "schedule.js"


def test_card_reads_from_name_to_next_run_then_timing_and_keeps_actions_accessible():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 t:k=>k,declOfNum:()=> 'раз',S:{scheduleTimezone:'MSK'},document:{querySelectorAll:()=>[]}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const card=c.schCardHtml({id:'s',name:'Утро',scenario_name:'Демо',scenario_missing:false,
 enabled:true,next_at:100,next_label:'10:00',window:{from:'09:00',to:'12:00'},days:[0,1,2,3,4],
 target:{kind:'all'},runs_per_day:1});
assert(card.indexOf('Утро') < card.indexOf('sch-next'));
assert(card.indexOf('sch-next') < card.indexOf('sch-timing'));
assert(card.includes('aria-label="Расписание «Утро»"'));
assert(card.includes('aria-expanded="false"') && card.includes('aria-controls="schPlan-s"'));
assert(card.includes('class="sch-card-open"') && card.includes('schedule.plan_actions'));
assert(card.includes('class="sch-mark"') && card.includes('aria-hidden="true"'));
assert.equal((card.match(/onclick="schTogglePlan/g)||[]).length,1,'one disclosure opens the plan');
assert.equal((card.match(/class="sch-toggle"/g)||[]).length,1,'toggle stays available');
assert(card.includes('id="schPlan-s" hidden'),'secondary actions stay hidden with the plan');
assert(card.includes("schEdit('s')") && card.includes("schDelete('s', this)"));
const closed=card.split('id="schPlan-s" hidden')[0];
assert.equal((closed.match(/<button\b/g)||[]).length,1,'one row opens schedule details');
assert(!closed.includes('schToggle('),'cannot enable a schedule while browsing rows');
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_overview_uses_real_enabled_times_and_paused_edit_has_no_side_effect():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let writes=0,edited='';
const c={esc:s=>String(s).replace(/</g,'&lt;'),t:k=>k,S:{scheduleTimezone:'MSK'},
 post(){writes++;},api(){writes++;},document:{querySelectorAll:()=>[]}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const base={id:'a',name:'Позже',enabled:true,scenario_missing:false,next_at:300,next_label:'03.12 в 14:30 MSK',target:{kind:'all'}};
const items=[base,{...base,id:'b',name:'Раньше <тест>',next_at:200,next_label:'03.12 в 12:20 MSK'},
 {...base,id:'paused',name:'Пауза',enabled:false,next_at:10,next_label:'НЕ ПОКАЗЫВАТЬ ПАУЗУ'},
 {...base,id:'missing',name:'Нет сценария',scenario_missing:true,next_at:1,next_label:'НЕ ПОКАЗЫВАТЬ УДАЛЁННЫЙ'},
 {...base,id:'no-phone',name:'Нет телефонов',next_at:null,next_label:''}];
let html=c.schOverviewHtml(items);
assert(html.includes('Раньше &lt;тест>'),'the nearest server-planned launch is shown');
assert(!html.includes('Позже'),'compact overview does not repeat later registry entries');
assert(html.includes('03.12 в 12:20 MSK'),'server timezone/time remains literal');
assert(!html.includes('НЕ ПОКАЗЫВАТЬ'),'paused/missing scenarios must never promise future launches');
assert(!html.includes('schToggle('),'overview cannot silently enable or launch anything');
assert.equal(writes,0);
html=c.schOverviewHtml([{...base,enabled:false,next_at:null}]);
assert(html.includes('Все расписания выключены'));
assert(!html.includes("schEdit("),'paused overview leaves editing inside the schedule details');
assert(!html.includes('sch-upcoming-row'),'paused overview must not fabricate a timeline');
c.schEdit=id=>{edited=id};vm.runInContext("schEdit('a')",c);assert.equal(edited,'a');assert.equal(writes,0);
html=c.schOverviewHtml([{...base,next_at:null}]);
assert(html.includes('Ближайших запусков пока нет'));
assert(html.includes("schEdit('a')"));assert(!html.includes('14:30'));
assert.equal(c.schOverviewHtml([]),'','no decorative sidebar for an empty list');
"""
    result = subprocess.run([require_node(), "-e", script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_uncertain_dispatch_remains_visible_without_current_slots_and_report_links_are_scoped():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={esc:s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('"','&quot;'),
 t:k=>k,S:{scheduleTimezone:'MSK'},document:{querySelectorAll:()=>[]}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const at=1796068800;
const unresolved=[{serial:'p1',name:'Телефон <1>',at,note:'Исход неизвестен <тест>'}];
for(const p of [{working:false,phones:[]},{working:true,phones:[]}]){
 const html=c.schPlanHtml({...p,unresolved},'schedule');
 assert(html.includes('Нужно проверить результат'));
 assert(html.includes('Телефон &lt;1>')&&html.includes('Исход неизвестен &lt;тест>'));
 assert(html.includes("showView('jobs')"));
 assert(!html.includes('schToggle('),'review cannot automatically enable schedule');
}
const html=c.schPlanHtml({working:true,enabled:true,unresolved:[],phones:[{name:'Phone',online:true,slots:[
 {at,status:'started',job:'job/one'}, {at:at+1,status:'unknown',note:'Проверьте результат'}]}]},'schedule');
assert(html.includes('Исход неизвестен'));
assert(html.includes('/api/jobs/job%2Fone/report.html'));
assert.equal((html.match(/class="sch-slot-report"/g)||[]).length,1,'no invented report for unknown job');
assert(!html.includes('Нужно проверить результат'),'visible unknown must not duplicate detached warning');
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_unknown_review_requires_explicit_confirmation_and_preserves_error():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
let calls=[],confirmed=false;
const error={hidden:true,textContent:''},btn={disabled:false,dataset:{review:JSON.stringify({date:'2026-11-29',serial:'p1',at:100})},parentElement:{querySelector:()=>error}};
const c={esc:s=>String(s??'').replaceAll('"','&quot;'),t:k=>k,S:{scheduleTimezone:'MSK'},document:{querySelectorAll:()=>[]},
 armConfirm:()=>confirmed,$:()=>({}),setHTML(){}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
c.loadSchedules=async()=>{};
(async()=>{
 c.post=async(path,data)=>{calls.push({path,data});throw Error('Сохранить не удалось')};
 await c.schReviewUnknown('sid',btn);assert.equal(calls.length,0);
 confirmed=true;await c.schReviewUnknown('sid',btn);
 assert.equal(calls.length,1);assert.deepEqual(calls[0],{path:'/api/schedules/sid/unknown/review',data:{date:'2026-11-29',serial:'p1',at:100}});
 assert.equal(btn.disabled,false);assert.equal(error.hidden,false);assert.equal(error.textContent,'Сохранить не удалось');
 c.post=async()=>({working:false,unresolved:[],phones:[]});
 await c.schReviewUnknown('sid',btn);assert.equal(error.hidden,true);
 const html=c.schReviewButton('sid',{reviewed_at:123});
 assert(html.includes('Прошлый исход не подтверждён'));
 assert(!html.includes('<button'),'reviewed result cannot offer repeat acknowledgment');
})().catch(e=>{console.error(e);process.exit(1)});
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_daily_plan_sorts_by_time_and_retains_phone_grouping():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={esc:String,t:k=>k,S:{scheduleTimezone:'MSK'}};
c.window=c;vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
const plan={working:true,phones:[
 {name:'A',online:true,slots:[{at:100,status:'wait',time:'10:00'},{at:300,status:'wait',time:'12:00'}]},
 {name:'B',online:true,slots:[{at:200,status:'wait',time:'11:00'}]}]};
let html=c.schPlanHtml(plan,'id');
assert.ok(html.indexOf('11:00')<html.indexOf('12:00'));
vm.runInContext("SCH.grouped.add('id')",c);
html=c.schPlanHtml(plan,'id');
assert.ok(html.indexOf('11:00')>html.indexOf('12:00'));
assert.equal(plan.phones[0].slots.length,2);
"""
    result = subprocess.run([require_node(), '-e', script, str(JS)], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
