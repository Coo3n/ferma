"""Dismiss duplicates must not hide an operation-specific cancellation."""
import shutil
import subprocess
from pathlib import Path
import pytest

def test_dismiss_controls_keep_operation_cancel(tmp_path):
    if not shutil.which("node"):
        pytest.skip("node required")
    script = tmp_path / "check.js"
    script.write_text("const fs=require('fs'),vm=require('vm'),assert=require('assert');\nconst src=fs.readFileSync(process.argv[2],'utf8');\nconst start=src.indexOf('function modalDismissDuplicates('),end=src.indexOf('\\nfunction openModal()',start);\nassert(start>=0,'dismiss dedup helper absent');\nconst closeModal=()=>{};\nconst button=(text,handler,fn)=>({textContent:text,hidden:false,onclick:fn,getAttribute:n=>n==='onclick'?handler:null});\nconst list=[button('Отмена','closeModal()'),button('Закрыть','closeModal();'),button('Cancel',null,closeModal),button('Отмена','cancelUpload()'),button('Отмена',null,()=>{}),button('Сохранить','save()')];\nlet header=true;\nconst ctx={closeModal,$:id=>id==='mActs'?{querySelectorAll:()=>list}:id==='modal'?{querySelector:()=>header?{hidden:false}:null}:null};vm.createContext(ctx);vm.runInContext(src.slice(start,end),ctx);\nctx.modalDismissDuplicates();assert.deepEqual(list.map(b=>b.hidden),[false,true,false,false,false,false]);\nheader=false;list.forEach(b=>b.hidden=false);ctx.modalDismissDuplicates();assert(list.every(b=>!b.hidden));\nconsole.log('dismiss identity and cross guards pass');\n")
    core = Path(__file__).resolve().parents[2] / "frontend/js/core.js"
    subprocess.run(["node", str(script), str(core)], check=True, capture_output=True, text=True)
