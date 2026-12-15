"""Anchoring a native details control must preserve its position and keyboard focus."""
from pathlib import Path
import subprocess

from _node import require_node


def test_disclosure_anchor_and_limited_scroll():
    source = Path(__file__).resolve().parents[2] / "frontend/js/disclosures.js"
    script = r"""
const assert = require("node:assert/strict");
let click, frame, anchor;
global.document = {addEventListener(type, cb, capture) {
    assert.equal(type, "click"); assert.equal(capture, true); click = cb;
}};
global.requestAnimationFrame = cb => {frame = cb};
require(process.argv[1]);
const classes = new Set();
const sheet = {
    matches: () => false,
    classList: classes,
    style: {setProperty: (key, y) => {assert.equal(key,"--sheet-anchor"); anchor = y}},
    getBoundingClientRect: () => ({top:175.5}),
};
classes.contains = key => classes.has(key);
const body = {scrollTop:0, getBoundingClientRect: () => ({top:210, bottom:500})};
const details = {isConnected:true, open:false, matches:()=>false, getBoundingClientRect:()=>({bottom:860})};
const summary = {
    parentElement: details, hasAttribute:()=>false,
    closest: key => key === '.sheet' ? sheet : key === '#mBody' ? body : null,
    getBoundingClientRect: () => ({top:445,bottom:485})
};
const event = {target:{closest:key=>key.includes("summary")?summary:null}};
click({...event,defaultPrevented:true});
assert.equal(anchor, undefined);
click(event);
assert.equal(anchor, "175.5px");
details.open = true;
frame();
assert.equal(body.scrollTop,61);
// Closing and reopening after a poll must reuse the original top.
sheet.getBoundingClientRect = () => ({top:50});
click(event);
details.open = false;
click(event);
details.open = true;
details.isConnected = false;
frame();
assert.equal(anchor,"175.5px");
assert.equal(body.scrollTop,61);
const list={scrollTop:0,querySelector:()=>({offsetHeight:48}),getBoundingClientRect:()=>({top:100,bottom:400})};
const step={open:false,isConnected:true,getBoundingClientRect:()=>({top:330,bottom:690})};
const toggle={parentElement:step,closest:()=>list};
click({target:{closest:key=>key.startsWith('#recSteps')?toggle:null}});
step.open=true;
frame();
assert.equal(list.scrollTop,182);
assert.equal(body.scrollTop,61);
"""
    subprocess.run([require_node(), "-e", script, str(source)], check=True)
