"""Large phone reports retain real row ids across pages, search and refresh."""
import subprocess
from pathlib import Path

from _node import require_node


def test_fleet_diagnostics_scale():
    frontend = Path(__file__).resolve().parents[2] / "frontend"
    script = r"""
const assert=require('node:assert/strict'),vm=require('node:vm'),fs=require('node:fs');
const strings=JSON.parse(fs.readFileSync('strings/ru.json','utf8'));
const c={t:k=>strings[k],esc:x=>String(x).replaceAll('<','&lt;'),ddIcon:()=>'',devCapabilityTime:String};
vm.createContext(c);
vm.runInContext(fs.readFileSync('js/fleet-diagnostics.js','utf8'),c);
const devices=Array.from({length:500},(_,index)=>({
    serial:'AX-'+index, name:'Телефон '+String(index+1).padStart(3,'0'),
    report_id:index+1,status:'completed',summary:{attention:index%2,measured:10,total:10}
}));
const job={devices,status:'completed',id:'a'};
const view={job,page:4,query:'',filter:'attention'};
let result=c.fdSlice(view);
assert.equal(result.total,250);
assert.equal(result.indices.length,20);
assert.equal(result.indices[0],161);
assert(c.fdPageHtml(view,result).includes('fdDetails(161)'));
assert(!c.fdPageHtml(view,result).includes('fdDetails(0)'));
view.query='телеФон   500';
assert.equal(c.fdSlice(view).total,1);
view.query='ax-499';
result=c.fdSlice(view);
assert.equal(result.total,1);
assert.equal(result.page,0);
assert.equal(result.indices[0],499);
assert(c.fdPageHtml(view,result).includes('fdDetails(499)'));
view.query='';
view.filter='missing';
devices[0]={name:'<img>',serial:'one',status:'queued'};
devices[1]={serial:'two',status:'error'};
devices[2]={serial:'three',status:'skipped'};
devices[3].summary={measured:0,unknown:8,setup_required:2,total:10};
result=c.fdSlice(view);
assert.equal(result.counts.missing,2);
assert.equal(result.counts.waiting,1);
assert.equal(result.counts.partial,1);
assert.equal(result.counts.error,1);
assert(!c.fdRowsHtml(job,[0]).includes('<img>'));
const noData={...job,devices:[devices[3]]};
assert(!c.fdEvidenceBrief(noData).includes('замечаний нет'));
assert(!c.fdRowsHtml(noData).includes('Замечаний'));
assert(c.fdRowsHtml(noData).includes('Нет измерений'));
assert(c.fdEvidenceBrief(noData).includes('Проверок без измерений: 10'));
c.fdJob(view,{...job});
assert.equal(view.filter,'missing');
c.fdJob(view,{...job,id:'b'});
assert.equal(view.filter,'all');
assert.equal(view.page,0);
let renders=0;
const panel={set innerHTML(value){renders++}};
c.fdSet(panel,'one');c.fdSet(panel,'one');c.fdSet(panel,'two');
assert.equal(renders,2);
const archive={id:'run',summary:{not_tested:1},cases:[{id:'one',status:'not_tested',title:'Пропущено'}]};
assert(c.fdResilienceResults({items:[archive]},archive).includes('Пропущено'));
assert(!c.fdResilienceResults({items:[archive],filter:'history'},archive).includes('Защита сработала</small>'));
"""
    result = subprocess.run([require_node(), "-e", script], cwd=frontend,
                            capture_output=True, text=True, timeout=15)
    assert result.returncode == 0, result.stderr
