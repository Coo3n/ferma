"""Compact target settings preserve all configured search and recovery values."""
import base64
import io
import json

from PIL import Image

from test_mode_regressions_js import run_js


def test_target_summary_keeps_count_visible_and_tuning_collapsed_without_mutation():
    run_js(['recorder.js', 'blocks.js', 'stepfail.js', 'steptools.js', 'findhow.js'], r'''
const step={id:2,kind:'click',parent:1,args:{},selector:{call:'click',args:'text="Continue"'},
 or:['description="Continue"'],texts:['Continue'],crop:'fixture-image',point:[.4,.8],
 scroll:{dir:'down',max:7},retries:2,optional:true};
REC.steps=[{id:1,kind:'loop',args:{times:5}},step];
const before=JSON.stringify(REC.steps);
const html=recStepBody(step,1);
assert.equal(JSON.stringify(REC.steps),before,'display must not rewrite a configured step');
const disclosure=html.match(/<details class="rec-step-settings"[^>]*>/)[0];
assert(!/\bopen\b/.test(disclosure),'advanced target settings should start collapsed');
assert(html.indexOf('rec-target-overview')<html.indexOf(disclosure));
assert(html.indexOf('id="recRepeat2"')<html.indexOf(disclosure));
assert(html.includes('value="5"'),'repeat count must remain immediately editable');
assert(html.includes('howPick(2, \'button\')'),'target editing must remain discoverable');
assert(html.includes('поиск с прокруткой: до 7'));
assert(html.includes('попыток при сбое: 3'));
assert(html.includes('пропустить при сбое'));
assert(html.includes('howMode(2, \'point\')'),'point mode must remain available');
assert(html.includes('recSetScroll(2,') && html.includes('recSetFail(2,'));
assert(html.includes('id="orVal2"'),'manual fallback editor must remain available');
''')


def test_point_target_keeps_its_coordinates_when_settings_are_rendered():
    run_js(['recorder.js', 'blocks.js', 'stepfail.js', 'steptools.js', 'findhow.js'], r'''
const step={id:9,kind:'tap',args:{x:.5,y:.5}};REC.steps=[step];
const before=JSON.stringify(step);const html=recStepBody(step,0);
assert(html.includes('Нажатие в точку') && html.includes('в середине по центру'));
assert(html.includes('howPick(9, \'point\')'));
assert(html.includes('howMode(9, \'button\')'));
assert.equal(JSON.stringify(step),before);
''')


def test_replacing_target_removes_old_fallbacks_but_retains_execution_policy():
    # vpCrop produces a display-only JPEG data URL, not a recorder PNG asset.
    image = io.BytesIO()
    Image.new('RGB', (1, 1), 'white').save(image, format='JPEG')
    preview = 'data:image/jpeg;base64,' + base64.b64encode(image.getvalue()).decode()
    run_js(['recorder.js', 'blocks.js', 'stepfail.js', 'steptools.js', 'findhow.js'], r'''
const step={id:2,kind:'click',parent:1,args:{},selector:{call:'click',args:'text="Old"'},
 or:['description="Old"'],crop:'old-image',cropName:'old.png',texts:['Old'],point:[.1,.1],
 within:'text="Old group"',near:'text="Old anchor"',point_rel:[.1,.1],scopes:[{}],scopeMatches:1,
 alts:[{args:'text="Old"'}],shot:'old-screen',bounds:[0,0,.2,.2],adopted:true,
 retries:2,optional:true,scroll:{dir:'down',max:7}};
REC.steps=[{id:1,kind:'loop',args:{times:5}},step];
VP={node:{},dump:{},at:[.6,.7],choice:'text="New"',crop:JPEG_DATA_URI};
recBuildClickStep=()=>({selector:{call:'click',args:'text="New"'},texts:['New'],point:[.6,.7],
 bounds:[.5,.6,.7,.8],shot:'new-screen',note:'New',warn:'',alts:[]});
let saves=0;recRender=()=>{};recSave=()=>saves++;
howApply(2,'button');
assert.equal(step.selector.args,'text="New"');assert.equal(step.crop,undefined);
assert.equal(step.shot,'new-screen');assert.deepEqual(step.point,[.6,.7]);
assert(recThumb(step).includes('src="new-screen"'),'new target still has its fresh preview');
recExpectedSteps=steps=>steps;
const payload=recPayload({name:'Target replacement'});
assert.equal(payload.assets,undefined,'picker JPEG data URL must never enter PNG asset map');
assert(!JSON.stringify(payload).includes('data:image/jpeg'));
for(const key of ['or','cropName','within','near','point_rel','scopes','scopeMatches','adopted'])
 assert.equal(step[key],undefined,'old target leaked through '+key);
assert.equal(step.retries,2);assert.equal(step.optional,true);assert.equal(step.parent,1);
assert.equal(REC.steps[0].args.times,5);assert.equal(step.scroll.max,7);assert.equal(saves,1);
// Choosing an alternate selector cannot inherit a scope for the default one.
VP.choice='description="New"';VP.crop='';
recBuildClickStep=()=>({selector:{args:'text="New"'},within:'text="New group"',point_rel:[.2,.3],scopes:[{}],scopeMatches:1});
howApply(2,'button');assert.equal(step.within,undefined);assert.equal(step.crop,undefined);
assert.equal(step.selector.args,'description="New"');
'''.replace('JPEG_DATA_URI', json.dumps(preview)))
