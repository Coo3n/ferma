"""Selection must expose the same state visually and to assistive technology."""
import subprocess
from pathlib import Path

from _node import require_node


def test_scenario_selection_updates_pressed_state():
    script = r"""
const fs=require('fs'), vm=require('vm'), assert=require('assert');
function card(key, selected) {
  const classes=new Set(selected ? ['on'] : []), attrs={'aria-pressed':String(selected)};
  return {dataset:{key}, attrs, classes,
    classList:{add:k=>classes.add(k),remove:k=>classes.delete(k)},
    setAttribute:(k,v)=>{attrs[k]=v;}};
}
const cards=[card('a',true),card('b',false)];
const ctx={S:{scenario:'a',scenarios:[{key:'a'},{key:'b'}]},
  document:{querySelectorAll:()=>cards}};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1],'utf8')+
  ';renderParams=()=>{};this.pick=pickScenario;',ctx);
ctx.pick('b');
assert.equal(ctx.S.scenario,'b');
assert.equal(cards[0].classes.has('on'),false);
assert.equal(cards[1].classes.has('on'),true);
assert.equal(cards[0].attrs['aria-pressed'],'false','previous card is released');
assert.equal(cards[1].attrs['aria-pressed'],'true','selected card is pressed');
ctx.pick('a');
assert.equal(cards[0].attrs['aria-pressed'],'true');
assert.equal(cards[1].attrs['aria-pressed'],'false');
"""
    js = Path(__file__).resolve().parents[2] / "frontend/js/scenarios.js"
    out = subprocess.run([require_node(), "-e", script, str(js)], capture_output=True, text=True)
    assert out.returncode == 0, out.stderr
