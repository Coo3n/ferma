"""VLM settings: readable modal, preserved controls and no writes on opening."""
import subprocess
from pathlib import Path

from _node import require_node

JS = Path(__file__).resolve().parents[2] / "frontend" / "js" / "vlm.js"

SCRIPT = r"""
const fs = require('fs'), vm = require('vm'), assert = require('assert');
const nodes = Object.fromEntries(['mTitle', 'mBody', 'mActs'].map(id => [id, {}]));
let modalOpen = false;
nodes.modal = {classList: {contains: name => name === 'on' && modalOpen}};
Object.defineProperty(nodes.mBody, 'innerHTML', {
  get() { return this.html; },
  set(value) { this.html = value; this.firstElementChild = {}; },
});
const calls = [];
let data = {enabled: false, configured: true, url: 'http://local/<server>',
  model: 'custom-vision', key: '********', max_per_job: 3, max_per_day: 80,
  used_today: 7, locked: ['url']};
const ctx = {
  $: id => nodes[id],
  esc: s => String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/>/g, '&gt;').replace(/"/g, '&quot;'),
  t: (key, vars) => key + (vars ? JSON.stringify(vars) : ''),
  api: async (url, options) => {
    assert.strictEqual(url, '/api/vlm');
    assert.strictEqual(options, undefined, 'opening settings must only read');
    return {...data};
  },
  modalSheet: (...classes) => calls.push(['size', ...classes]),
  openModal: () => { modalOpen = true; calls.push(['open']); },
  setText: (el, text) => { el.textContent = text; },
};
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(process.argv[1], 'utf8'), ctx);
(async () => {
  await ctx.vlmOpen();
  assert.ok(calls[0][0] === 'size' && calls[0].includes('wide'),
    'settings must request a wide sheet before opening');
  assert.deepStrictEqual(calls.at(-1), ['open']);
  let html = nodes.mBody.innerHTML;
  assert.ok(/<select[^>]*id="vlmPreset"[^>]*aria-label="vlm.preset"[^>]*>\s*<button type="button"><selectedcontent><\/selectedcontent><\/button>/.test(html),
    'customizable select needs an explicit shrinkable selected-content button and full accessible label');
  const ids = ['vlmOn', 'vlmUrl', 'vlmPreset', 'vlmPresetHint', 'vlmModel',
    'vlmKey', 'vlmStatus', 'vlmJob', 'vlmDay'];
  for (const id of ids) {
    assert.strictEqual((html.match(new RegExp('id="' + id + '"', 'g')) || []).length, 1, id);
  }
  for (const key of ['opisanie', 'vkl', 'vkl_podpis', 'privatnost', 'bezopasno',
    'gruppa_kuda', 'gruppa_limity', 'segodnya', 'ot_servera']) {
    assert.ok(html.includes('vlm.' + key), 'preserve copy: ' + key);
  }
  assert.ok(html.includes('role="switch"'), 'enable control exposes switch semantics');
  assert.ok(!/<input[^>]*id="vlmOn"[^>]*checked/.test(html));
  assert.ok(html.includes('http://local/&lt;server&gt;'), 'escape server values');
  assert.ok(html.includes('value="********"'), 'key stays masked');
  assert.ok(/<option value="other" selected>/.test(html), 'unknown model remains editable');
  assert.ok(html.includes('vlm.preset_other_hint'));
  assert.ok(html.includes('role="status" aria-live="polite"'));
  assert.ok(nodes.mActs.innerHTML.includes('onclick="vlmTest()"'));
  assert.ok(nodes.mActs.innerHTML.includes('onclick="vlmSave()"'));
  nodes.vlmOn = {checked: false}; nodes.vlmUrl = {value: 'http://local/v1'};
  nodes.vlmModel = {value: 'custom-vision'}; nodes.vlmKey = {value: '********'};
  nodes.vlmJob = {value: '0'}; nodes.vlmDay = {value: '80'};
  assert.deepStrictEqual(JSON.parse(JSON.stringify(ctx.vlmForm())), {
    enabled: false, url: 'http://local/v1', model: 'custom-vision', key: '********',
    max_per_job: 0, max_per_day: 80,
  });
  nodes.vlmPresetHint = {};
  ctx.vlmPick('autoglm');
  assert.strictEqual(nodes.vlmModel.value, 'autoglm-phone-9b');
  assert.strictEqual(nodes.vlmPresetHint.textContent, 'vlm.preset_autoglm_hint');
  ctx.vlmPick('other');
  assert.strictEqual(nodes.vlmModel.value, 'autoglm-phone-9b', 'other preserves typed model');
  data = {...data, enabled: true, model: 'qwen/qwen3-vl-30b', locked: []};
  await ctx.vlmOpen();
  html = nodes.mBody.innerHTML;
  assert.ok(/<input[^>]*id="vlmOn"[^>]*checked/.test(html));
  assert.ok(/<option value="qwen" selected>/.test(html));
  assert.ok(!html.includes('vlm.ot_servera'));
})().catch(e => { console.error(e); process.exitCode = 1; });
"""


def test_vlm_settings_ui_js():
    out = subprocess.run(
        [require_node(), "-e", SCRIPT, str(JS)], capture_output=True, text=True
    )
    assert out.returncode == 0, out.stderr
