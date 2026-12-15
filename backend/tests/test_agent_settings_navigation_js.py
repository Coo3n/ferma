"""Jump directly to agent settings and preserve the operator's draft."""
from test_modal_lifecycle_audit_js import run_js


def test_agent_tools_skip_disconnected_interstitial_without_loop():
    run_js(r"""
let back;
ctx.aiSettings = handler => {back=handler;};
const opened=ctx.agentOpen({fromTools:true});
reply(requests.shift(),false);
await opened;
assert.equal(typeof back,"function");
const ret=back();
reply(requests.shift(),false);
await ret;
assert(nodes.mBody.innerHTML.includes('agent.vykl_title'));
assert.equal(requests.length,0);
""")


def test_provider_without_configured_flag_and_back_preserve_agent_setup():
    run_js(r"""
let back, setup;
ctx.agentBuild = value => {setup=value;};
ctx.aiSettings = handler => {back=handler;};
ctx.agentAlive=()=>true;
nodes.agPhone={value:'d2'};
nodes.agTask={value:'Проверить альбом'};
const online={url:'https://demo.invalid/',model:'model',enabled:true};
const opened=ctx.agentOpen({fromTools:true});
requests.shift().resolve(online);
await opened;
assert.equal(setup,null);
vm.runInContext("AGENT.mode='draft'",ctx);
ctx.agentSettings();
assert.equal(typeof back,"function");
const ret=back();
requests.shift().resolve(online);
await ret;
assert.equal(setup.mode,'draft');
assert.equal(setup.serial,'d2');
assert.equal(setup.task,'Проверить альбом');
assert.equal(requests.length,0);
""")
