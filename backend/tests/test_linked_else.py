"""Linked branches use one observation. Adjacent legacy checks remain independent."""
import json
import subprocess
from pathlib import Path
from types import ModuleType, SimpleNamespace

import pytest

from _node import require_node
from farm.recorder import codegen, steps
from farm.stepflow import module_from_step


def pair(kind='if_seen', linked=True):
    def head(second):
        args = {'span': 1, 'negate': second}
        if linked:
            args['pair_id'] = 'pair_A'
            if second:
                args['otherwise'] = True
        if kind == 'if_phone':
            args.update(check='battery_below', percent=20)
            return {'kind': kind, 'args': args}
        return {'kind': kind, 'args': args, 'any': ['text="Save"']}
    return [head(False), {'kind': 'key', 'args': {'name': 'home'}},
            head(True), {'kind': 'key', 'args': {'name': 'back'}}]


def build(tmp_path, raw, start=0, stop=None):
    source, mapping = codegen.render_mapped(
        dict(name='Demo', description='', watch_popups=False, human=False), {},
        steps.normalize_steps(raw))
    path = tmp_path / 'branch.py'
    path.write_text(source)
    module = ModuleType('branch')
    exec(compile(source, str(path), 'exec'), module.__dict__)
    return module_from_step(SimpleNamespace(module=module, path=path), mapping, start, stop)


class Demo:
    def __init__(self, found):
        self.found = found
        self.checks = 0
        self.keys = []

    def seen(self, *args, **kwargs):
        self.checks += 1
        return self.found

    phone_is = seen

    def key(self, name):
        self.keys.append(name)
        self.found = not self.found


@pytest.mark.parametrize('kind', ['if_phone', 'if_seen'])
@pytest.mark.parametrize('found', [True, False])
def test_one_observation_even_if_screen_changes(tmp_path, kind, found):
    ctx = Demo(found)
    build(tmp_path, pair(kind)).run(ctx)
    assert ctx.checks == 1
    assert ctx.keys == ['home' if found else 'back']
    ctx = Demo(True)
    build(tmp_path, pair(kind, linked=False)).run(ctx)
    assert ctx.checks == 2 and ctx.keys == ['home', 'back']


@pytest.mark.parametrize('start,stop,found,keys', [
    (0, 1, False, ['back']), (0, 1, True, ['home']), (1, None, False, ['home']),
    (2, 3, True, []), (2, 3, False, ['back']), (3, 4, True, ['back']),
    (0, 4, False, ['back']), (0, 4, True, ['home'])])
def test_check_step_respects_arm_boundaries(tmp_path, start, stop, found, keys):
    ctx = Demo(found)
    build(tmp_path, pair(), start, stop).run(ctx)
    assert ctx.keys == keys


def test_nested_pairs_can_be_copied_but_not_split(tmp_path):
    raw = pair()
    raw[0]['args']['span'] = 4
    raw[1:2] = pair()
    ctx = Demo(True)
    build(tmp_path, raw).run(ctx)
    assert ctx.keys == ['home']
    steps.normalize_steps(pair() + pair())
    invalid = pair()
    invalid[2]['args']['pair_id'] = 'different'
    for broken in (pair()[2:], pair()[:2], invalid, [*pair()[:2], pair()[1], *pair()[2:]],
                   [{'kind': 'loop', 'args': {'times': 2, 'span': 2}}, *pair()]):
        with pytest.raises(steps.StepError):
            steps.normalize_steps(broken)


def test_stage_is_optional_and_validated():
    raw = pair()[1]
    assert 'stage' not in steps.normalize_step(raw)
    stage = dict(id='a'*64, title='Д'*100)
    assert steps.normalize_step(dict(raw, stage=stage))['stage'] == stage
    for bad in (None, '', {}, dict(stage, title=' '), dict(stage, id=1), dict(stage, id='a'*65),
                dict(stage, title='д'*101), dict(stage, other=0)):
        with pytest.raises(steps.StepError):
            steps.normalize_step(dict(raw, stage=bad))


@pytest.mark.parametrize("header", [1, 3])
def test_recorder_duplicates_and_deletes_both_arms(header):
    script = r"""
const fs = require('fs'), vm = require('vm'), assert = require('node:assert/strict');
const ctx = {document: {addEventListener() {}, querySelector:()=>null}, toast() {}, t:k=>k};
ctx.window = ctx;
vm.createContext(ctx);
for (const name of ['recorder.js', 'steptools.js', 'blocks.js'])
    vm.runInContext(fs.readFileSync(process.argv[1] + '/' + name, 'utf8'), ctx);
vm.runInContext(`
    recRender = () => recBlocksFix(); recSave = () => {};
    REC.nextId = 5; REC.sel = new Set();
    REC.steps = [
        {id: 1, kind: 'if_seen', args:{pair_id:'pair'}, any:['text="Yes"']},
        {id: 2, kind: 'key', args:{name:'home'}, parent:1},
        {id: 3, kind: 'if_seen', args:{pair_id:'pair', otherwise:true}},
        {id: 4, kind: 'key', args:{name:'back'}, parent:3}
    ];`, ctx);
const header = +process.argv[2];
ctx.recDup(header);
assert.equal(ctx.REC.steps.length, 8);
assert.equal(ctx.REC.steps[5].parent, 5);
assert.equal(ctx.REC.steps[7].parent, 7);
let confirmDelete;
ctx.confirmModal=(title,body,label,action)=>{confirmDelete=action};
ctx.recDelete(header);
assert.equal(ctx.REC.steps.length,8);
confirmDelete();
assert.equal(ctx.REC.steps.length, 4);
assert.equal(ctx.REC.steps[0].id, 5);
process.stdout.write(JSON.stringify(ctx.recPayload({}).steps));
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js"
    result = subprocess.run([require_node(), '-e', script, str(js), str(header)],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
    steps.normalize_steps(json.loads(result.stdout))
