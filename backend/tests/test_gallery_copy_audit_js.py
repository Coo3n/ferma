"""Open the actual server-reported copy after a page reload (Node, no browser)."""
import subprocess
from pathlib import Path

import pytest
from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend/js/gallery.js"


@pytest.mark.parametrize("kind", ["code", "recipe"])
@pytest.mark.parametrize("mode", ["reload", "session", "stale_session", "legacy"])
def test_open_copy(kind, mode):
    script = r'''
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const [file, kind, mode] = process.argv.slice(1);
let opened,view;
const ctx = {
  document: {querySelector: () => null},
  S: {scenarios: [{key:'sample'}, {key:'sample_2'}, {key:'sample_3'}]},
  showView: key => {view=key}, loadScenarios: async () => {},
  pickScenario: key => {opened=key}, editScenario: async () => assert.fail('opening a copy must not enter the phone editor'),
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(file, 'utf8') + ';this.G=GALLERY', ctx);
ctx.G.list = [{key:'sample', kind, added:true, ...(mode==='legacy'?{}:{added_key:'sample_2'})}];
if (mode==='session') ctx.G.mine.sample='sample_3';
if (mode==='stale_session') ctx.G.mine.sample='sample_4'; // deleted after adding
ctx.galleryOpenMine('sample').then(() => {
  assert.strictEqual(view,'scen');
  assert.strictEqual(opened, mode==='session'?'sample_3':mode==='legacy'?'sample':'sample_2');
}).catch(e => { console.error(e); process.exitCode=1; });
'''
    result = subprocess.run([require_node(), "-e", script, str(JS), kind, mode],
                            capture_output=True, text=True)
    assert result.returncode == 0, result.stderr
