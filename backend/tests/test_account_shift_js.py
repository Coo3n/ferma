"""One device measurement per free, bound phone. Do not equate root and a login."""
import subprocess
from pathlib import Path

from _node import require_node


def test_shift_independent_labels_and_deduplication():
    js=Path(__file__).resolve().parents[2]/'frontend/js/account-shift.js'
    script=r"""
const vm=require('node:vm'),assert=require('node:assert/strict'),fs=require('node:fs'),ctx={};
vm.runInNewContext(fs.readFileSync(process.argv[1],'utf8'),ctx);
const a=Array.from({length:100},(_,i)=>({id:String(i),login:'test'+i,serial:'d'+(i>>2),platform:['tg','vk','tiktok','inst'][i%4],status:'active'}));
const d=Array.from({length:25},(_,i)=>({serial:'d'+i,online:true,name:'unit '+i}));
const snapshot=obs=>ctx.shiftSnapshot(a,d,new Set(['10']),obs);
let x=snapshot(null);
assert.equal(x.targets.length,25);
assert.equal(x.rows.length,100);
assert.equal(x.rows.filter(r=>r.notes.length).length,1);
assert.equal(x.rows[0].id,'10');
assert.equal(x.rows.filter(r=>r.lab).length,0);
d[1].busy_job='x';d[2].online=false;d[3].enabled=false;
a[16].serial='';a[20].serial='d0';a[40].status='banned';
const obs=new Map([['d0',{status:'partial',report:{adb_shell_root:true}}],
 ['d5',{status:'measured',report:{adb_shell_root:false,su_present:true}}],
 ['d6',{status:'measured',report:{adb_shell_root:false,su_present:false}}],
 ['d7',{status:'error',report:{adb_shell_root:true}}]]);
x=snapshot(obs);
assert.equal(x.targets.length,22);
d[11].busy_action=true;d[12].available=false;d[13].rest='hot';d[14].power_observation_error='unknown';
assert.equal(snapshot(obs).targets.length,18);
assert(!snapshot(obs).targets.includes('d11'));
assert.equal(x.rows.filter(r=>r.lab).length,8);
assert(x.rows.find(r=>r.id==='20').notes.some(s=>s.includes('одной сети')));
assert.equal(x.rows.find(r=>r.id==='24').notes.length,0);
assert(x.rows.find(r=>r.id==='28').notes[0].includes('неизвестны'));
assert(x.rows.find(r=>r.id==='40').notes.some(s=>s.includes('ограничение')));
"""
    subprocess.run([require_node(),'-e',script,str(js)],check=True,timeout=10)
