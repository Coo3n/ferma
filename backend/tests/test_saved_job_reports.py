"""Возврат к отчётам без живого журнала и подключённых телефонов."""
import json
import os
import subprocess
from pathlib import Path

import pytest
from fastapi import HTTPException
from starlette.routing import Match

from _node import require_node
from farm import config, failure_replay
from farm.api import jobs


@pytest.fixture
def root(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "ARTIFACTS_DIR", tmp_path)
    return tmp_path


def save(root, jid, **changes):
    path = root / jid / "report.json"
    path.parent.mkdir()
    report = dict(job=jid, scenario="Поиск", finished_at=30, serial="private serial",
                  status="passed", steps=[{"label": "private text"}], error="private error")
    path.write_text(json.dumps({**report, **changes}), "utf-8")
    return path


def test_reports_without_runtime(root):
    scope = {"type": "http", "method": "GET", "path": "/api/jobs/reports"}
    route = next(r for r in jobs.router.routes if r.matches(scope)[0] == Match.FULL)
    assert route.endpoint is jobs.saved_reports
    assert jobs.saved_reports() == []
    save(root, "000001", finished_at=10)
    save(root, "000002", status="failed")
    result = jobs.saved_reports()
    assert [r["id"] for r in result] == ["000002", "000001"]
    assert result[0] == dict(id="000002", scenario="Поиск", finished_at=30,
                             step_count=1, status="failed")
    assert jobs.job_report("000002").status_code == 200


def test_failed_report_links_to_first_step_without_private_text(root):
    save(root, "001234", status="failed", steps=[{"i": 0, "status": "ok"},
        {"i": 5, "status": "failed", "error": "private text"}, {"i": 6, "status": "failed"}])
    result = jobs.saved_reports()
    assert result[0]["failed_index"] == 5
    assert "private" not in json.dumps(result)


def test_reports_bad_data(root):
    save(root, "000001", job="000002")
    save(root, "000002", steps=[42])
    save(root, "000003", finished_at=float("nan"))
    save(root, "000004", scenario="\ud800")
    save(root, "000005", status="running")
    save(root, "000006").write_bytes(b"x" * (jobs._REPORT_BYTES + 1))
    save(root, "000007").write_bytes(b"{")
    save(root, "000008").write_bytes(b"[]")
    save(root, "not-an-id")
    save(root, "000009")
    assert [r["id"] for r in jobs.saved_reports()] == ["000009"]
    with pytest.raises(HTTPException):
        jobs.job_report("000001")


def test_reports_ignore_symlinks(root):
    source = save(root, "other", job="000001")
    try:
        (root / "000001").symlink_to(source.parent, target_is_directory=True)
    except OSError:
        pytest.skip("Symlinks unavailable")
    (root / "000002").mkdir()
    (root / "000002" / "report.json").symlink_to(save(root, "other2", job="000002"))
    save(root, "000003", steps=[{"shot": "step.jpg"}])
    (root / "000003" / "step.jpg").symlink_to(source)
    assert [r["id"] for r in jobs.saved_reports()] == ["000003"]
    assert jobs.load_shots("000003", jobs.load_report("000003")) == {}
    for jid in ["000001", "000002"]:
        with pytest.raises(HTTPException):
            jobs.job_report(jid)


def test_reports_bound_file_reads(root, monkeypatch):
    monkeypatch.setattr(jobs, "_REPORT_LIMIT", 2)
    reads = []
    original = failure_replay._json

    def track(directory, *args, **kwargs):
        reads.append(directory.name)
        return original(directory, *args, **kwargs)

    monkeypatch.setattr(failure_replay, "_json", track)
    for i in range(1, 6):
        path = save(root, f"{i:06}", finished_at=100-i)
        os.utime(path, (i, i))
    assert [r["id"] for r in jobs.saved_reports()] == ["000004", "000005"]
    assert reads == ["000005", "000004"]


def test_reports_group_links_and_cache():
    js = Path(__file__).resolve().parents[2] / "frontend/js/jobs.js"
    script = r"""
const assert = require('node:assert/strict');
const fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync(process.argv[1],'utf8');
let reads = 0, renders = 0;
const reports = ['<WB>', 'Test', '<WB>'].map((scenario,i) => ({
    id:'00000'+i, scenario, status:'passed', finished_at:120-i, step_count:2
}));
const ctx = { t:key=>key, esc:s=>s.replaceAll('<','&lt;'), jobStatusWord:s=>s,
   api:async url=>{assert.equal(url,'/api/jobs/reports');reads++;return reports},
   renderJobs:()=>renders++, S:{jobs:[],view:'jobs'} };
vm.runInNewContext(source.slice(source.indexOf('function savedJobReportsHTML'),
    source.indexOf('function jobFiltersEnsure')),ctx);
assert.equal(ctx.savedJobReportsHTML([]),'');
const failed={...reports[0],status:'failed',failed_index:0};
assert.match(ctx.savedJobReportsHTML([failed]),/report.html#step-0/);
assert(!ctx.savedJobReportsHTML([{...failed,failed_index:null}]).includes('#step-'));
assert.match(ctx.savedJobReportsPanel(),/common.loading/);
ctx.savedJobReportsPanel();
setImmediate(()=>{
   const html=ctx.savedJobReportsPanel();
   assert.equal(reads,1);
   assert.equal(renders,1);
   assert(!html.includes('<WB>'));
   assert.equal(html.match(/job-report-group/g).length,2);
   assert.equal(html.match(/target="_blank" rel="noopener"/g).length,3);
   assert.match(html,/000000\/report.html[\s\S]*<details>[\s\S]*000002\/report.html[\s\S]*<\/details>/);
});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True)


def test_scenario_key_for_persisted_runs_only(root):
    save(root, "001111", scenario_key="story", finished_at=100)
    save(root, "001112", scenario_key="story", origin="recorder_draft", finished_at=101)
    draft, saved = jobs.saved_reports()
    assert "scenario_key" not in draft
    assert saved["scenario_key"] == "story"


def test_archive_uses_stable_key_and_explicit_legacy_fallback():
    js = Path(__file__).resolve().parents[2] / "frontend/js/scenario-reports.js"
    script = r"""
const assert = require('node:assert/strict'), vm=require('vm'), fs=require('fs');
let owner={isConnected:true}, resolve, reads=0;
const ctx = {S:{scenario:'one'}, $:()=>owner,t:key=>key,esc:String,
  api:()=>{reads++;return new Promise(done=>resolve=done)}};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const sc={key:'one',name:'WB'}, other={scenario_key:'two',scenario:'WB'};
const row={scenario_key:'one',scenario:'Old WB'},old={scenario:'WB'};
let hit=ctx.scArchiveFor(sc,[other,old,row]);
assert.equal(hit.byName,false);assert.equal(hit.rows.length,1);assert.equal(hit.rows[0],row);
hit=ctx.scArchiveFor(sc,[other,old]);assert.equal(hit.byName,true);assert.equal(hit.rows.length,1);
const work=ctx.scArchiveMount(sc); const previous=owner;owner={isConnected:true};
ctx.S.scenario='two';const next=ctx.scArchiveMount({key:'two',name:'Two'});
resolve([row]);Promise.all([work,next]).then(()=>{
  assert.equal(reads,1);assert.equal(previous.innerHTML,undefined);
  assert.equal(owner.textContent,'scenario.no_history');
});
"""
    subprocess.run([require_node(), "-e", script, str(js)], check=True)
