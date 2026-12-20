from test_mode_regressions_js import run_js


def test_new_command_trial_only_preselects_its_own_range():
    run_js(["recorder.js"], r"""
const steps = REC.steps = [{id:1},{id:2},{id:3}];
REC.on=true; REC.capture={pending:0};
let opened=0;
recPause=()=>{REC.on=false};
recRunOpen=()=>{REC.runOpen=true;opened++};
stRunNote=()=>{};
recRunGo=()=>assert.fail('explicit confirmation required');
assert.ok(!recLibraryTrial([steps[1]]));
const action=recLibraryTrial(steps.slice(1));
REC.capture.pending=1;action.onClick();assert.equal(opened,0);
REC.capture.pending=0;steps.push({id:4});action.onClick();assert.equal(opened,0);
steps.pop();action.onClick();
assert.equal(opened,1);
assert.equal(node('runFrom').value,'1');
assert.equal(node('runOnly').checked,false);
assert.ok(!REC.on);
action.onClick();assert.equal(opened,1);
""")
