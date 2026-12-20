"""Живая клавиатура (livekeys.js): склейка текста, повтор клавиш, разбор событий."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "livekeys.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const ctx = {};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8')
    + ';this.api={liveKeyOp,liveKeyMerge,liveKeyActions,liveInputOp}', ctx);
const j = v => JSON.parse(JSON.stringify(v));
const {liveKeyOp, liveKeyMerge, liveKeyActions, liveInputOp} = ctx.api;

// буквы склеиваются в одно действие, порядок сохраняется
let q = [];
for (const ch of 'при') liveKeyMerge(q, liveKeyOp({key: ch}));
liveKeyMerge(q, liveKeyOp({key: 'Enter'}));
liveKeyMerge(q, liveKeyOp({key: 'в'}));
assert.deepStrictEqual(j(liveKeyActions(q)), [
    {type: 'text', value: 'при'}, {type: 'key', name: 'enter'}, {type: 'text', value: 'в'}]);

// удержанный Backspace — один запрос со счётчиком
q = [];
for (let i = 0; i < 5; i++) liveKeyMerge(q, liveKeyOp({key: 'Backspace'}));
assert.deepStrictEqual(j(liveKeyActions(q)), [{type: 'key', name: 'delete', count: 5}]);

// IME / неопознанное — отложить на input; Ctrl+буква — не наше
assert.strictEqual(liveKeyOp({key: 'Process'}), 'defer');
assert.strictEqual(liveKeyOp({key: 'a', isComposing: true}), 'defer');
assert.strictEqual(liveKeyOp({key: 'v', ctrlKey: true}), null);
assert.strictEqual(liveKeyOp({key: 'Shift'}), null);

// виртуальная клавиатура
assert.deepStrictEqual(j(liveInputOp('insertText', 'ы')), {k: 'text', v: 'ы'});
assert.deepStrictEqual(j(liveInputOp('deleteContentBackward', null)), {k: 'key', name: 'delete', n: 1});
assert.strictEqual(liveInputOp('historyUndo', null), null);
"""


def test_livekeys():
    node = require_node()
    r = subprocess.run([node, "-e", SCRIPT, str(JS)], capture_output=True, text=True)
    assert r.returncode == 0, r.stderr


def test_live_input_captures_method_and_phone_without_implicit_paste():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('node:assert/strict');
const calls=[],method={value:'keyboard'};
const c={S:{active:'one'},window:{},setTimeout:()=>1,canInteract:()=>true,
    $:id=>id==='kbCapture'?{checked:true}:method,act:async op=>calls.push(op)};
vm.createContext(c);
const code=fs.readFileSync(process.argv[2],'utf8');
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+'\n'+code.slice(
  code.indexOf('const LIVE_KEYS ='),code.indexOf('function liveKeysSink(')),c);
(async()=>{
 c.liveKeysPush({k:'text',v:'a'});c.liveKeysPush({k:'text',v:'b'});
 method.value='clipboard';
 c.liveKeysPush(c.liveInputOp('insertFromPaste',' cd'));
 await c.liveKeysFlush();
 assert.deepEqual(JSON.parse(JSON.stringify(calls)),[
   {type:'text',value:'ab',method:'keyboard'},{type:'text',value:' cd'}]);
 c.liveKeysPush({k:'text',v:'old'});
 c.S.active='two';
 c.liveKeysPush({k:'text',v:'new'});
 await c.liveKeysFlush();
 assert.equal(calls.length,3);assert.equal(calls[2].value,'new');
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    subprocess.run([require_node(), "-e", script, str(JS), str(JS.with_name("screen.js"))],
                   check=True, timeout=10)
