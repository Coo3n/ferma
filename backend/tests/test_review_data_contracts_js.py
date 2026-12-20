"""Independent data regression review; no real service or persisted data used."""
import subprocess
from pathlib import Path

from _node import require_node

ROOT = Path(__file__).resolve().parents[2]


def test_account_patch_preserves_every_omitted_field_after_restart(tmp_path, monkeypatch):
    from farm import accounts
    from farm.api import accounts as api

    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(accounts, '_items', None)
    original = dict(platform='tg', login='review-user', password=' secret ',
                    phone='+1234', proxy='host:8080:user:pw', note='original note',
                    serial='review-phone', status='active', platform_name='', avatar='')
    created = api.create_account(original)
    updated = api.update_account(created['id'], {'note': 'edited note'})
    assert 'password' not in updated
    assert updated['has_password'] is True
    accounts._items = None
    actual = accounts.get(created['id'])
    assert {field: actual[field] for field in accounts.FIELDS} == {
        **original, 'note': 'edited note',
    }


def test_reopened_account_form_cannot_resubmit_inflight_draft():
    script = r"""
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const node=()=>({value:'',disabled:false,dataset:{},hidden:true,textContent:'',
  focus(){},setAttribute(){},removeAttribute(){},querySelectorAll(){return []},
  classList:{contains:()=>true}});
const nodes=new Proxy({}, {get:(o,k)=>o[k] ||= node()});
// Model replacement of modal contents: reopening creates NEW inputs and button.
nodes.mBody={set innerHTML(html){
  for(const id of ['accNewForm','accNewPlatform','accNewLogin','accNewPassword','accNewProxy','accNewError'])nodes[id]=node();
}};
nodes.mActs={set innerHTML(html){nodes.accNewGo=node();}};
const requests=[];
const c={window:{addEventListener(){}},document:{addEventListener(){}},setInterval(){},
  S:{devices:[],view:'accounts'},PLATFORM_NAMES:{vk:'VK'},$:id=>nodes[id],
  t:k=>k,esc:String,toast(){},openModal(){},closeModal(){},
  setText:(el,v)=>el.textContent=v,
  post:(url,payload)=>new Promise(resolve=>requests.push({url,payload,resolve}))};
vm.createContext(c);vm.runInContext(fs.readFileSync(process.argv[1],'utf8'),c);
vm.runInContext('loadAccounts=async()=>{};',c);
(async()=>{
  c.accAdd();nodes.accNewLogin.value='review-alice';nodes.accNewPassword.value=' secret ';
  c.accRememberNew();const first=c.accAddGo(nodes.accNewGo);
  assert.equal(requests.length,1);
  c.closeModal();c.accAdd(); // normal user action, no edits to restored draft
  assert.equal(nodes.accNewLogin.value,'review-alice');
  const second=c.accAddGo(nodes.accNewGo);
  const submitted=requests.length;
  for(const [i,r] of requests.entries())r.resolve({id:'account-'+i});
  await Promise.all([first,second]);
  assert.equal(submitted,1,'reopening the pending add allowed two POSTs for the same restored draft');
})().catch(e=>{console.error(e);process.exitCode=1});
"""
    result = subprocess.run(
        [require_node(), '-e', script, str(ROOT / 'frontend/js/accounts.js')],
        capture_output=True, text=True,
    )
    assert result.returncode == 0, result.stderr
