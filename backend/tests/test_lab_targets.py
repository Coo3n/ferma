"""Working account distribution, material transfer and launch selection must agree."""
import asyncio
import importlib
from pathlib import Path
import subprocess

import pytest

from _node import require_node
from farm import accounts
from farm.api import accounts as account_api, bulk
from farm.devices.registry import Registry, Device


@pytest.fixture
def phones(tmp_path, monkeypatch):
    reg_module = importlib.import_module('farm.devices.registry')
    monkeypatch.setattr(reg_module, 'LAB_FILE', tmp_path / 'lab_phones.json')
    reg = Registry()
    monkeypatch.setattr(account_api, 'registry', reg)
    monkeypatch.setattr(bulk, 'registry', reg)
    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(accounts, '_items', None)
    for serial in ['lab', 'unknown', 'work', 'second']:
        reg._devices[serial] = Device(serial, state='device')
    reg.set_lab_only('lab', True)
    reg.get('unknown').lab_state_error = True
    return reg


@pytest.mark.parametrize('targets,expected', [
    (['work', 'lab', 'second', 'unknown', 'forgotten'], ['work', 'second']),
    (None, ['second', 'work']),
    (['lab', 'unknown'], []),
])
def test_auto_bind_filters_lab_and_respects_order(phones, targets, expected):
    for i in range(5):
        accounts.create({'platform': 'vk', 'login': f'user{i}'})
    assert account_api.autobind('vk', targets)['count'] == len(expected)
    assert [a['serial'] for a in accounts.all_accounts() if a['serial']] == expected


def test_transfer_rechecks_isolation_after_upload(phones, tmp_path, monkeypatch):
    calls = []

    async def upload(request, name):
        phones.set_lab_only('work', True)
        return tmp_path / name

    def observe(*args, serial, **kwargs):
        assert phones.get(serial).busy_action
        calls.append(serial)

    monkeypatch.setattr(bulk, '_upload', upload)
    monkeypatch.setattr(bulk, '_discard', lambda path: None)
    monkeypatch.setattr(bulk.adb, 'raw', observe)
    monkeypatch.setattr(bulk.adb, 'shell', lambda serial, args: None)
    result = asyncio.run(bulk.bulk_push(None, 'lab,unknown,work,second', 'photo.jpg'))
    assert calls == ['second']
    assert result['done'] == 1
    for target in ['lab', 'unknown', 'work']:
        assert result['results'][target]['reason'] == 'lab_unavailable'
        assert not result['results'][target]['retryable']


def test_launch_recipient_picker_and_lab_exclusion():
    script = r"""
const assert=require('node:assert/strict'), vm=require('vm'), fs=require('fs');
const lab={serial:'lab',online:true,lab_only:true}, working={serial:'work',online:true};
const ctx={S:{devices:[lab,working,{serial:'unknown',online:true,lab_state_error:true}],hidden:new Set()},
    t:k=>k,esc:String,window:{},document:{addEventListener(){}}};
vm.createContext(ctx);
for(const file of ['rundialog','start'])
    vm.runInContext(fs.readFileSync(process.argv[1]+'/'+file+'.js','utf8'),ctx);
assert.equal(ctx.rdPickerRank(lab),2);
assert.match(ctx.rdPickerHtml(),/data-serial="lab" disabled/);
vm.runInContext("rdRenderWho=rdRefresh=()=>{};rdPickShown(true);this.picks=Array.from(RD.picked)",ctx);
assert.deepEqual(Array.from(ctx.picks),['work']);
assert.deepEqual(Array.from(ctx.rdTargets()),['work']);
working.lab_only=true;
assert.deepEqual(Array.from(ctx.rdTargets()),[]);
ctx.S.devicesLoaded=ctx.S.scenariosLoaded=true;
assert.equal(ctx.fleetFirstTaskEligible(),false);
"""
    path = Path(__file__).resolve().parents[2] / 'frontend/js'
    subprocess.run([require_node(), '-e', script, str(path)], check=True, timeout=10)
