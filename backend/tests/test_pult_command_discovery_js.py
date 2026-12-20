"""Remote commands preserve the current recording and never launch from search."""
from test_pult_command_submission_js import run_js


def test_new_command_does_not_replace_an_unsaved_scenario_or_begin_recording():
    run_js(r"""
const {c}=pult();
let confirmed=0;
c.confirmModal=()=>{confirmed++};
c.recNew=()=>assert.fail('replaced the current scenario');
c.recStart=()=>assert.fail('started recording');
for(const state of [{steps:[{id:7}]},{edit:{key:'demo'},steps:[]},{steps:[],params:{name:'one'}},
    {steps:[],teach:{}},{steps:[],runPending:true}]) {
    c.REC=state;
    const before=JSON.stringify(state);
    c.recBegin(true);
    assert.equal(JSON.stringify(c.REC),before);
}
assert.equal(confirmed,5);
console.log('DONE');
""")


def test_remote_command_search_includes_description_and_keeps_count():
    run_js(r"""
const {c,nodes}=pult(),box=nodes.pultCmds,query={},hint={};
nodes.pultCmdCount={};
const commands=c.S.scenarios=Array.from({length:6},(_,i)=>({key:String(i),name:'Тест '+i,command:true,description:i===3?'Мой отчёт':''}));
const rows=commands.map(s=>({textContent:s.name}));
box.insertAdjacentHTML=()=>{};
box.querySelector=s=>s==='input'?query:hint;
box.querySelectorAll=()=>rows;
c.pultCommands();
assert.equal(nodes.pultCmdCount.textContent,'6');
query.value='отчет ТЕСТ';query.oninput();
assert.deepEqual(rows.filter(item=>!item.hidden),[rows[3]]);
commands[1].name='Новое имя';
c.pultCommands();
assert.equal(query.value,'отчет ТЕСТ');
assert.equal(requests.length,0);
console.log('DONE');
""")


def test_first_command_is_visible_once_then_respects_manual_collapse():
    run_js(r"""
const {c,nodes}=pult();
c.S.scenarios=[];c.pultCommands();
let expanded=false;
nodes.pultCmdSect={querySelector:()=>({setAttribute:(key,value)=>{expanded=value==='true'}})};
c.S.scenarios=[{key:'one',name:'Открыть форму',command:true,
    description:'Записано конструктором фермы 19.12.2026.'}];
c.pultCommands();
assert.ok(expanded);
assert.ok(!nodes.pultCmds.innerHTML.includes('конструктором фермы'));
expanded=false;
c.S.scenarios[0].description='Ввод данных';
c.pultCommands();
assert.ok(!expanded);
assert.ok(nodes.pultCmds.innerHTML.includes('Ввод данных'));
assert.equal(requests.length,0);
console.log('DONE');
""")
