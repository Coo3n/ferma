"""Task-aware recipient proposals never invent evidence or widen their scope."""
from pathlib import Path
import subprocess
from _node import require_node

JS = Path(__file__).resolve().parents[2] / 'frontend/js'
PRELUDE = r'''
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const c={};vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1]+'/run-device-match.js','utf8'),c);
const now=Date.parse('2026-12-01T10:00:00Z'),revision='a'.repeat(64);
const devices=[{serial:'a',name:'Alpha',online:true,enabled:true,group:'North',tags:['red']},
 {serial:'b',name:'Beta',online:true,enabled:true,group:'North',tags:['blue'],busy_job:'job'},
 {serial:'c',name:'Gamma',online:true,enabled:true,group:'South',tags:['red']},
 {serial:'offline',online:false,group:'North'},{serial:'hidden',online:true,group:'North',tags:['red']}];
const scenario={key:'demo',bundle_revision:revision,accounts_complete:true,needs_accounts:[],error:''};
function scope(who='group',picked=[]){return c.rdMatchScope({who,group:'North',tag:'red',picked,devices,hidden:new Set(['hidden'])});}
const preflight={devices:{a:{status:'ready'},b:{status:'busy'},c:{status:'ready'},offline:{status:'offline'}}};
const rules={schema:1,min_api:31,apps:[{package:'com.example.app',version_code:'90071992547409931234'}],emulator_policy:'unspecified'};
function observation(api=33,version=rules.apps[0].version_code,age=0){
 const stamp=new Date(now-age).toISOString();const checks=[
 {id:'min_api',expected:31,observed:api,status:api>=31?'matched':'mismatch',observed_at:stamp},
 {id:'app:com.example.app',expected:rules.apps[0].version_code,observed:version,status:version===rules.apps[0].version_code?'matched':'mismatch',observed_at:stamp}];
 return {status:'measured',age_ms:age,checked_at:stamp,report:{checked_at:stamp},requirements_check:{status:checks.some(x=>x.status==='mismatch')?'mismatch':'matched',requirements_revision:revision,checks}};
}
function evidence(items,requirements=rules){return {receivedAt:now,data:{requirements,requirements_revision:revision,devices:items}};}
function build(extra={}){return c.rdMatchBuild({scope:scope(),count:2,scenario,devices,preflight,requirements:null,nowMs:now,...extra});}
'''


def run_js(body):
    result = subprocess.run([require_node(), '-e', PRELUDE + body, str(JS)], capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr


def test_scope_and_requirements_never_expand_or_coerce_versions():
    run_js(r'''
assert.deepEqual(Array.from(scope().serials),['a','b','offline']);assert.deepEqual(Array.from(scope('tag').serials),['a','c']);
assert.deepEqual(Array.from(scope('phones',['missing','hidden','b','b']).serials),['b','missing']);
assert.deepEqual(Array.from(scope('phones',[]).serials),[]);assert.ok(c.rdMatchScope({who:'all',devices,picked:[],hidden:new Set()}).error);
assert.equal(build({scope:scope('phones',[])}).status,'empty');
for(const count of [0,1.5,201,NaN])assert.equal(build({count}).status,'blocked');
assert.equal(build({scope:{...scope(),serials:Array.from({length:201},(_,i)=>'d'+i)}}).status,'blocked');
const parsed=c.rdMatchRequirements({min_api:'031',package:' com.example.app ',version_code:'00090071992547409931234'});
assert.equal(parsed.error,'');assert.equal(parsed.value.min_api,31);assert.equal(parsed.value.apps[0].version_code,'90071992547409931234');
assert.equal(c.rdMatchRequirements({}).value,null);
for(const bad of [{min_api:'1.2'},{min_api:'1000'},{package:'bad',version_code:'2'},{package:'com.example.app'},{version_code:'2'}])assert.ok(c.rdMatchRequirements(bad).error);
''')


def test_configured_conditions_require_actual_fresh_matching_evidence():
    run_js(r'''
let result=build({requirements:rules,readiness:evidence({a:observation(),b:observation(29),offline:observation()})});
assert.deepEqual(Array.from(result.serials),['a']);assert.equal(result.shortfall,1);assert.equal(result.excluded.length,2);
assert.ok(result.rows[0].reasons.some(x=>x.includes('Версия совпала')));
result=build({requirements:rules,readiness:evidence({b:observation()})});
assert.deepEqual(Array.from(result.serials),['b'],'unknown free device cannot fill matched selection');
assert.deepEqual(Array.from(result.unknown,x=>x.serial),['a']);
for(const changed of [evidence({a:observation(33,rules.apps[0].version_code,30000)}),
 {...evidence({a:observation()}),receivedAt:now+1},evidence({a:{...observation(),age_ms:-1}}),
 evidence({a:observation()},{...rules,min_api:32}),
 evidence({a:{...observation(),requirements_check:{status:'matched',requirements_revision:revision,checks:[]}}}),
 evidence({a:{...observation(),requirements_check:{...observation().requirements_check,requirements_revision:'wrong'}}})]){
 const proposal=build({requirements:rules,readiness:changed});assert.equal(proposal.serials.length,0);assert.ok(proposal.unknown.length);
}
const forged=observation();forged.requirements_check.checks[1].observed='1';
assert.equal(build({requirements:rules,readiness:evidence({a:forged})}).serials.length,0,'status label is not evidence');
const source=observation();const delayed=evidence({a:source});delayed.receivedAt=now-20000;source.age_ms=11000;
assert.equal(build({requirements:rules,readiness:delayed}).serials.length,0,'receipt time must not renew TTL');
''')


def test_neutral_shortlist_is_stable_and_known_blockers_are_not_selected():
    run_js(r'''
const result=build();assert.deepEqual(Array.from(result.serials),['a','b']);assert.ok(result.rows.every(row=>row.evidence==='not_configured'));
assert.ok(result.rows.every(row=>row.reasons.some(reason=>reason.includes('не заданы'))));
assert.deepEqual(Array.from(build({devices:[...devices].reverse()}).serials),['a','b']);
assert.deepEqual(Array.from(build({devices:devices.map(d=>d.serial==='a'?{...d,rest:'низкий заряд'}:d)}).serials),['b']);
assert.deepEqual(Array.from(build({preflight:{devices:{b:{status:'busy'}}}}).serials),['b']);
const before=JSON.stringify(devices);result.scope.serials.push('outside');result.rows[0].name='edit';assert.equal(JSON.stringify(devices),before);
assert.deepEqual(Array.from(scope().serials),['a','b','offline']);
''')


def test_known_account_dependencies_work_but_sessions_are_always_unverified():
    run_js(r'''
const accountScenario={...scenario,needs_accounts:['vk','tg']};
const bound=devices.map(d=>({...d,accounts:[{platform:'vk',status:'active'},{platform:'tg',status:'login'}]}));
let result=build({scenario:accountScenario,devices:bound,preflight:{devices:{a:{status:'login'},b:{status:'busy'},offline:{status:'offline'}}}});
assert.deepEqual(Array.from(result.serials),['a','b']);assert.ok(result.rows.every(row=>row.reasons.some(reason=>reason.includes('сессия не проверена'))));
assert.ok(result.rows[0].reasons.some(reason=>reason.includes('нужен вход')));
for(const accounts of [[],[{platform:'vk',status:'active'}],[{platform:'vk',status:'banned'},{platform:'tg',status:'active'}],[{platform:'vk',status:'mystery'},{platform:'tg',status:'active'}]]){
 result=build({scenario:accountScenario,devices:bound.map(d=>d.serial==='a'?{...d,accounts}:d)});assert.ok(!result.serials.includes('a'));
}
for(const sc of [{...scenario,accounts_complete:false},{...scenario,accounts_complete:undefined},{...scenario,error:'broken'},null])assert.equal(build({scenario:sc}).status,'blocked');
assert.equal(build({scenario:accountScenario,devices:bound,preflight:{devices:{a:{status:'no_account'},b:{status:'banned'}}}}).serials.length,0);
''')
