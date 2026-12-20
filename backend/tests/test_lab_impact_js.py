"""Lab impact checks schedule targeting."""
import subprocess
from pathlib import Path

from _node import require_node


def test_lab_impact():
    js = Path(__file__).resolve().parents[2] / "frontend/js/lab-impact.js"
    script = r"""
const assert = require('node:assert/strict'), vm = require('node:vm'), fs = require('node:fs');
const device={serial:'one',group:'studio',tags:['review'],online:false};
const cell={isConnected:true}, calls=[];
const task=(kind,value,scenario_name,enabled=true)=>({enabled,scenario_name,target:{kind,value},days:[0,1]});
const schedules=[task('group','studio','Группа'), task('all',null,'Общий <img>'),
    task('tag','review','Тег'), task('serials',['two','one'],'Телефон'), task('all',null,'лишний',false),
    task('group','Studio','лишний'),task('tag','view','лишний'),task('serials',['one1'],'лишний')];
const ctx={t:key=>key,esc:s=>s.replaceAll('<','&lt;'),api:async path=>{calls.push(path);return schedules}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const mount=(d=device)=>ctx.labImpactMount(cell,d);
(async()=>{
    await mount();
    assert.deepEqual(calls,['/api/schedules']);
    assert.match(cell.innerHTML,/расписаний — 4/);
    assert.doesNotMatch(cell.innerHTML,/лишний|<img|<script/);
    assert.match(cell.innerHTML,/Пн, Вт/);
    assert.match(cell.innerHTML,/заблокирован/);

    ctx.api=async()=>{throw Error('offline')};
    await mount();
    assert.match(cell.innerHTML,/расписаний — нет данных/);
    ctx.api=async()=>schedules;
    await mount({...device,lab_only:true});
    assert.match(cell.innerHTML,/После возврата/);

    let resolve;
    ctx.api=()=>new Promise(r=>resolve=r);
    const stale=mount();
    ctx.api=async()=>[];
    await mount();
    const latest=cell.innerHTML;
    assert.match(latest,/center.no_schedule/);
    resolve(schedules);
    await stale;
    assert.equal(cell.innerHTML,latest);

    ctx.api=async()=>schedules;
    const detached=mount();
    cell.isConnected=false;
    await detached;
    assert.equal(cell.innerHTML,latest);
})().catch(err=>{console.error(err);process.exitCode=1});
"""
    result = subprocess.run([require_node(), "-e", script, str(js)], text=True,
                            capture_output=True, timeout=15)
    assert result.returncode == 0, result.stderr
