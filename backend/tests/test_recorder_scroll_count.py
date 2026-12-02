"""Deterministic scroll presets use an editable, finite repeat block."""
import json
from types import SimpleNamespace

import pytest

from farm.recorder import presets, steps, codegen
from farm.context import DeviceContext
from test_mode_regressions_js import run_js


def preset(key):
    return next(p for p in presets.PRESETS if p['key'] == key)


@pytest.mark.parametrize('key', ['scroll_down', 'scroll_up'])
@pytest.mark.parametrize('count', [1, 3, 100])
def test_scroll_count_is_exact_editable_loop_with_only_between_iteration_pause(key, count):
    filled = [steps.normalize_step(s) for s in presets.fill(preset(key), {'count': str(count)})]
    assert len(filled) == 2
    head, swipe = filled
    assert head['kind'] == 'loop'
    assert head['args'] == {'span': 1, 'times': count, 'pause_min': .6, 'pause_max': .6}
    assert swipe['kind'] == 'swipe'
    assert (swipe['args']['y1'] > swipe['args']['y2']) == (key == 'scroll_down')
    assert codegen._loop(head) == f'for _ in ctx.loop(times={count}, pause=(0.6, 0.6)):'
    events = []
    fake = SimpleNamespace(LOOP_LOG_EVERY=10, check_cancel=lambda: None, log=lambda _: None,
                           sleep=lambda seconds: events.append(('pause', seconds)))
    for _ in DeviceContext.loop(fake, times=count, pause=(.6, .6)):
        events.append(('swipe', None))
    assert events == [('swipe', None)] + [('pause', .6), ('swipe', None)] * (count - 1)


@pytest.mark.parametrize('count', ['', '0', '-1', '1.5', '101', 'NaN', '1e2'])
def test_scroll_count_rejects_bad_input_in_python_and_frontend_before_mutation(count):
    row = preset('scroll_down')
    with pytest.raises(ValueError, match='Сколько раз'):
        presets.fill(row, {'count': count})
    run_js(['recorder.js'], f"""
const preset={json.dumps(row, ensure_ascii=False)},values={{count:{json.dumps(count)}}};
let pushes=0;recPush=()=>{{pushes++}};toast=()=>{{}};
assert.throws(()=>recFill(preset,values),/Сколько раз/);
recLibAdd(preset,values);assert.equal(pushes,0);
""")


def test_default_and_frontend_form_preserve_integer_contract():
    row = preset('scroll_down')
    assert presets.fill(row, {})[0]['args']['times'] == '3'
    run_js(['recorder.js'], f"""
REC.lib=[{json.dumps(row, ensure_ascii=False)}];modalSheet=()=>{{}};node('lib_count').focus=()=>{{}};
recLibPick(0);assert.ok(node('mBody').innerHTML.includes('step="1"'));assert.ok(node('mBody').innerHTML.includes('min="1"'));assert.ok(node('mBody').innerHTML.includes('max="100"'));
assert.equal(recFill(REC.lib[0],{{}})[0].args.times,'3');
node('lib_count').value='1.5';node('lib_count').setAttribute=()=>{{}};
let adds=0;recLibAdd=()=>{{adds++}};recLibSubmit(0);assert.equal(adds,0);assert.equal(node('libError').hidden,false);assert.ok(node('libError').textContent.includes('Сколько раз'));
""")
