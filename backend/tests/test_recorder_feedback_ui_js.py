"""State-sensitive recording and truthful popup-rule guidance, without device IO."""
from test_mode_regressions_js import run_js


def test_recording_actions_follow_recording_state():
    run_js(["recorder.js"], r"""
disableWithReason=(el,off)=>{el.disabled=off};
REC.steps=[{kind:'key',args:{name:'home'}}];REC.teach=false;
REC.on=true;recStepControlsSync();
assert.equal(node('btnRecSave').hidden,true);
assert.equal(node('btnRecRun').hidden,true);
REC.on=false;recStepControlsSync();
assert.equal(node('btnRecSave').hidden,false);
assert.equal(node('btnRecRun').hidden,false);
REC.steps=[];recStepControlsSync();
assert.equal(node('btnRecSave').hidden,true);
assert.equal(node('btnRecRun').hidden,true);
""")


def test_popup_empty_guidance_offers_retry_without_fabricated_target():
    run_js(["popups.js"], r"""
recIcon=()=>'';
recNodeLabel=node=>node.text || '';
const empty=popChoiceHtml({list:[],node:null});
assert.ok(empty.includes('Обновить снимок'));
assert.ok(!empty.includes('closeModal()'),'do not add a second close action to the dialog');
assert.ok(!empty.includes('popSave()'));
const ready=popChoiceHtml({list:[{text:'fixture'}],node:null});
assert.ok(ready.includes('Выберите кнопку на снимке'));
assert.ok(!ready.includes('не распознаны'));
assert.ok(ready.includes('vpPick(VP.list[0])'),'discovered button needs a visible choice');
vpChoiceHtml=()=> 'actual selected target';
POP.act='click';
const chosen=popChoiceHtml({node:{text:'fixture'},choice:'text=fixture'});
assert.ok(chosen.includes('actual selected target') && chosen.includes('popTargetCheck'));
assert.ok(!popChoiceHtml({node:{text:'fixture',clickable:true},choice:'text=fixture'}).includes('popTargetCheck'));
assert.ok(popChoiceHtml({node:{},list:[{}]}).includes('Выберите другую кнопку'));
""")
