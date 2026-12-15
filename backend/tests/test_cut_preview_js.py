"""Local rehearsal and UTF-8 subtitle export require neither a device nor a model."""
import subprocess
from pathlib import Path

from _node import require_node


def test_cut_timing_and_captions():
    js = Path(__file__).resolve().parents[2] / "frontend/js/cut-preview.js"
    source = r"""
const assert = require('node:assert/strict');
const fs = require('fs'), vm=require('vm');
const context={};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),context);
const {cutSrt,cutSegments,cutClock}=context;
const frames=[{seconds:4,line:' '},{seconds:1,line:'Тихий\n\nвечер 🎥'},
    {seconds:3,line:'Посмотри, как изменился город с тех пор, как мы здесь были в первый раз. И что дальше?'}];
const parts=cutSegments(frames), cues=parts.flatMap(p=>p.cues);
assert.equal(parts[0].cues.length,0);
assert.equal(parts[1].fast,false);
assert.equal(parts[2].fast,true);
assert.ok(parts[2].cues.length>1);
assert.ok(cutSrt(parts).startsWith('1\r\n00:00:04,000 --> 00:00:05,000\r\nТихий вечер 🎥\r\n\r\n2\r\n'));
assert.equal(cues.at(-1).end,8000);
assert.ok(cues.every((c,i)=>c.end>c.start&&(!i||c.start===cues[i-1].end)));
assert.equal(cutClock(3600555,true),'01:00:00,555');
assert.equal(cutSrt([]),'');
assert.equal(cutSrt(cutSegments([{seconds:3,line:'\n   \n'}])),'');
assert.equal(cutSegments([{seconds:1,line:'🎥'.repeat(15)}])[0].fast,false);
assert.equal(cutSegments([{seconds:1,line:'🎥'.repeat(16)}])[0].needed,2);
assert.equal(frames[1].line,'Тихий\n\nвечер 🎥');
"""
    subprocess.run([require_node(), "-e", source, str(js)], check=True, timeout=15)
