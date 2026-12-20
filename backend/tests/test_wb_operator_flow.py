from types import SimpleNamespace

from farm.devices import runner
from test_mode_regressions_js import run_js


def test_preserve_join_space_and_translate_the_selector_only_for_display():
    run_js(["recorder.js","addstep.js"],r"""
const preset={key:"search_enter",inputs:[{name:"query",label:"Запрос"}],
              steps:[{kind:"type",args:{value:"{query}"}},{kind:"key",args:{name:"enter"}}]};
REC.lib=[preset];node("lib_query").value=" синий ";
node("lib_query").removeAttribute=()=>{};
node("addTextMode").value="append";node("addTextMethod").value="auto";
let called=false;
recLibAdd=(p,v)=>{called=true;assert.equal(recFill(p,v)[0].args.value," синий ")};
recLibSubmit(0);assert.ok(called);
assert.equal(recHumanNote("«sortButton»"),"«Сортировка»");
assert.equal(recHumanNote("«HITT»"),"«HITT»");
""")


def test_compare_adjacent_frames_never_pairs_across_missing_steps():
    run_js(["recorder.js","steptools.js"],r"""
const job={id:'a',status:'passed',timeline:[0,1,2].map(i=>({i,shot:'step_0'+(i+1)+'.jpg',status:'ok'}))};
REC.run={job};REC.steps=[{kind:'click'},{kind:'swipe'},{kind:'swipe'}];
assert.equal(stGesturePairs(job).length,2);
assert.ok(stReportLink(job).includes("Сверить свайпы"));
job.timeline[1].private_screen=true;assert.equal(stGesturePairs(job).length,0);
delete job.timeline[1].private_screen;
REC.run.stale=true;assert.equal(stGesturePairs(job).length,0);
REC.run.stale=false;job.timeline.splice(1,1);
assert.equal(stGesturePairs(job).length,0);
""")


def test_only_swipe_evidence_waits_for_animation(monkeypatch,tmp_path):
    events=[]
    job=runner.Job('trial','a','A','demo','Demo',{})
    (tmp_path/'trial').mkdir()
    job._scenario=SimpleNamespace(execution_recipe={'steps':[{'kind':'swipe'},{'kind':'key'}]})
    monkeypatch.setattr(runner.config,'ARTIFACTS_DIR',tmp_path)
    monkeypatch.setattr(runner.control,'screenshot',lambda *a,**k: events.append('shot') or b'demo')
    monkeypatch.setattr(job._cancel,'wait',lambda s: events.append('settle'))
    runner._step_shot(job,{'i':0})
    job.step_shots=True
    runner._step_shot(job,{'i':0,'private_screen':True})
    runner._step_shot(job,{'i':0})
    runner._step_shot(job,{'i':1})
    assert events==['settle','shot','shot']
