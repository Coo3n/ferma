"""Popup rules stay reachable without turning panel navigation into writes."""
from test_mode_regressions_js import run_js


def test_rule_disclosure_preserves_context_state_and_existing_actions():
    output = run_js(['popups.js'], r'''
REC={edit:{key:'story'}};S.scenario='story';S.view='scen';S.scenarios=[];
recIcon=()=>'';recApp=p=>p;vpFriendly=s=>({value:s});
t=(key,args)=>key+JSON.stringify(args || {});
setHTML=(el,html)=>{el.innerHTML=html};
const rules=[{source:'global',name:'Close',when:{any:[{text:'Close'}]},action:{key:'back'}},
 {source:'org.telegram.messenger',name:'Later',when:{any:[{text:'Later'}]},action:{click:{text:'Later'}}}];
const calls=[];let off=false;
api=async(url,options)=>{calls.push([url,options]);return {rules,packages:['org.telegram.messenger'],off}};
post=()=>{throw Error('opening rules must never mutate server state')};
await popScenarioLoad('story');
const html=node('scPopups').innerHTML;
const disclosure=html.match(/<details\b[^>]*data-pop-rules="([^"]+)"[^>]*>/);
assert(disclosure,'saved rules are expanded instead of one disclosure');
assert(!/\bopen\b/.test(disclosure[0]),'initial rule list must be collapsed');
const summary=html.match(/<summary[^>]*>([\s\S]*?)<\/summary>/)[1];
assert(summary.includes('org.telegram.messenger') && summary.includes('pop.vse_prilozheniya'),'scope vanished behind disclosure');
assert(html.includes('aria-checked="true"'));
assert(html.indexOf('role="switch"')<html.indexOf('<details'),'enabled state was hidden with rules');
assert(html.includes('popEditToggle(') && html.includes('popDelete('),'existing rule actions were removed');
const initialCalls=calls.length;
popRulesToggle({isConnected:true,dataset:{popRules:disclosure[1]},open:true});
assert.equal(calls.length,initialCalls,'disclosure requested server state');
await popScenarioLoad('story');
assert(/<details\b[^>]*\bopen\b/.test(node('scPopups').innerHTML),'refresh closed the operator’s rule list');
S.scenario='other';await popScenarioLoad('other');
assert(!/<details\b[^>]*\bopen\b/.test(node('scPopups').innerHTML),'another scenario inherited open rules');
off=true;await popScenarioLoad('other');
assert(node('scPopups').innerHTML.includes('aria-checked="false"'));
assert(node('scPopups').innerHTML.includes('pop.vyklyucheny'));
assert(node('scPopups').innerHTML.includes('<details'),'disabled rules cannot be inspected');
assert(calls.every(([,options])=>options===undefined),'loading panel sent a mutation');
const editor=popSideHtml({rules,obstacles:[]},'org.telegram.messenger');
assert(editor.includes('pop-rules-visible'),'editor rules need an immediately visible list');
assert(!editor.includes('<details'),'editor hides rules behind a second disclosure');
assert(editor.includes('popEditToggle(') && editor.includes('popDelete('));
const six=popSideHtml({rules:Array.from({length:6},(_,i)=>({...rules[i%2],name:'Rule '+i})),obstacles:[]},'org.telegram.messenger');
assert.equal((six.match(/class="pop-rule /g)||[]).length,6,'all six saved rules must be shown');
const empty=popSideHtml({rules:[],obstacles:[]},'org.telegram.messenger');
assert(!empty.includes('<details'),'empty state introduced a dead disclosure');
console.log('POP_DISCLOSURE_DONE');
''')
    assert 'POP_DISCLOSURE_DONE' in output
