"""Fake emulator console only. Never invoke ADB, a real AVD or a worker."""
from types import SimpleNamespace
import json
import threading
import importlib

import pytest
from fastapi import FastAPI, HTTPException, Response
import asyncio

from farm.api import lab_snapshots as lab

SERIAL = 'emulator-5554'


@pytest.fixture
def fake(monkeypatch, tmp_path):
    module = importlib.import_module('farm.devices.registry')
    monkeypatch.setattr(module, 'LAB_FILE', tmp_path / 'lab.json')
    registry = module.Registry()
    device = module.Device(serial=SERIAL, state='device', lab_only=True)
    registry._devices[SERIAL] = device
    ctx = SimpleNamespace(device=device, jobs={}, trials={}, bindings=[], calls=[], snapshots=[],
                          name='Farm_Test', response=None)
    def transport(args, serial, timeout):
        assert serial == SERIAL and device.busy_action
        assert args[:2] == ['emu', 'avd'] and timeout <= 60
        ctx.calls.append(args)
        if ctx.response:
            reply = ctx.response(args)
            if reply is not None:
                return reply
        if args[2:] == ['name']:
            return ctx.name + '\r\nOK\r\n'
        if args[2:] == ['snapshot','list']:
            return 'ID TAG VM SIZE\n' + ''.join('1 '+s+' 1M\n' for s in ctx.snapshots)+'OK\n'
        assert args[2]=='snapshot' and args[3] in ('save','load') and len(args)==5
        if args[3]=='save':
            assert args[4] not in ctx.snapshots
            ctx.snapshots.append(args[4])
        else:
            assert args[4] in ctx.snapshots
        return 'OK\n'
    monkeypatch.setattr(lab.adb, 'raw', transport)
    monkeypatch.setattr(lab.adb, 'shell', lambda *a, **k: pytest.fail('shell denied'))
    monkeypatch.setattr(lab, 'registry', registry)
    monkeypatch.setattr(lab, 'runner', SimpleNamespace(_lock=threading.RLock(), jobs=ctx.jobs,trials=ctx.trials))
    monkeypatch.setattr(lab.accounts, 'snapshot_bindings', lambda serials: {SERIAL:ctx.bindings})
    monkeypatch.setattr(lab.accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(lab.config, 'DATA_DIR', tmp_path)
    return ctx


def view():
    return lab.inspect(SERIAL, Response())


def action(v, point=None):
    return lab.Action(action='restore' if point else 'save', avd=v['avd'], session=v['session'],
                      confirm=True, point_id=point)


def test_save_before_restore_and_stale_double_submit(fake):
    first = view()
    assert first['can_save'] and not first['can_restore'] and first['remaining']==8
    saved = lab.change(SERIAL, action(first))
    assert saved['points'][0]['kind']=='manual' and saved['can_restore']
    assert saved['saved_id'] == saved['points'][0]['id']
    with pytest.raises(HTTPException): lab.change(SERIAL, action(first))
    loaded = lab.change(SERIAL, action(saved,saved['saved_id']))
    assert loaded['remaining']==6 and loaded['points'][0]['kind']=='return'
    assert view()['points'] == loaded['points']
    assert [a[3:] for a in fake.calls if len(a)==5] == [
        ['save','farm_'+saved['saved_id']],['save','farm_'+loaded['saved_id']],['load','farm_'+saved['saved_id']]]
    assert not fake.device.busy_action


@pytest.mark.parametrize('bad', ['physical', 'emulator-5555','emulator-5552','emulator-5684','emulator-5554\n',
                                  'emulator-5554:5555','127.0.0.1:5555','emulator-05554'])
def test_non_avd_never_contacted(fake,bad):
    assert not lab.inspect(bad,Response())['available'] and not fake.calls


@pytest.mark.parametrize('block', ['offline','disabled','lab','occupied','job','trial','accounts','busy_action'])
def test_no_console_with_active_work_or_bindings(fake,block):
    if block=='offline':fake.device.state='offline'
    elif block=='disabled':fake.device.enabled=False
    elif block=='lab':fake.device.lab_only=False
    elif block=='occupied':fake.device.busy_job='current'
    elif block=='job':fake.jobs['x']=SimpleNamespace(serial=SERIAL,status='parked')
    elif block=='trial':fake.trials['x']=SimpleNamespace(serial='a',rest=[SERIAL],state='pending',_launch_pending=True)
    elif block=='accounts':fake.bindings.append({'id':'private'})
    elif block=='busy_action':fake.device.busy_action=True
    assert not view()['available'] and not fake.calls


@pytest.mark.parametrize('bad', ['{', '{}', '[null]', '[{"serial":"emulator-5554"}]'])
def test_unknown_or_conflicting_account_state_blocks_console(fake, bad):
    lab.accounts.ACCOUNTS_FILE.write_text(bad)
    assert not view()['available'] and not fake.calls
    assert lab.accounts.ACCOUNTS_FILE.read_text() == bad


def test_identity_change_before_save_preserves_quota(fake):
    first = view()
    def swapped(args):
        if len(fake.calls) == 3:
            return 'Different_AVD\nOK\n'
    fake.response = swapped
    with pytest.raises(HTTPException):
        lab.change(SERIAL, action(first))
    assert not fake.snapshots and view()['remaining'] == first['remaining']


def test_wrong_owner_and_missing_local_snapshot_never_save_or_restore(fake):
    saved = lab.change(SERIAL,action(view()))
    fake.snapshots.clear()
    with pytest.raises(HTTPException):lab.change(SERIAL,action(saved,saved['saved_id']))
    fake.snapshots.append('farm_'+'a'*32)
    with pytest.raises(HTTPException):lab.change(SERIAL,action(saved,'a'*32))
    fake.name='New_Emulator'
    assert not view()['points']
    with pytest.raises(HTTPException):lab.change(SERIAL,action(saved))
    fake.name='Farm_Test'
    fake.device._connection_token='different'
    with pytest.raises(HTTPException):lab.change(SERIAL,action(saved))
    assert len([a for a in fake.calls if len(a)==5])==1


@pytest.mark.parametrize('bad',['KO: error\nOK\n','OK\nKO','', 'Failed\nOK','wrong'])
def test_uncertain_return_point_stops_restore(fake,bad):
    saved=lab.change(SERIAL,action(view()))
    fake.response=lambda args:bad if len(args)==5 else None
    with pytest.raises(HTTPException) as exc:lab.change(SERIAL,action(saved,saved['saved_id']))
    assert exc.value.status_code==503 and not any('load' in a for a in fake.calls)
    assert view()['points']==saved['points'] and not fake.device.busy_action


def test_connection_changed_during_save(fake):
    def disconnected(args):
        if len(args)==5:fake.device._connection_token='new'
    fake.response=disconnected
    with pytest.raises(HTTPException):lab.change(SERIAL,action(view()))
    assert not view()['points'] and not any('load' in a for a in fake.calls)


def test_failed_load_keeps_return_receipt(fake):
    saved=lab.change(SERIAL, action(view()))
    fake.response=lambda args:'KO' if 'load' in args else None
    with pytest.raises(HTTPException):lab.change(SERIAL,action(saved,saved['saved_id']))
    assert view()['points'][0]['kind']=='return' and not fake.device.busy_action


def test_snapshot_capacity_and_invalid_store(fake,tmp_path):
    current=view()
    for _ in range(7):
        current=lab.change(SERIAL,action(current))
    assert not current['can_save'] and current['can_restore']
    with pytest.raises(HTTPException): lab.change(SERIAL,action(current))
    current=lab.change(SERIAL,action(current,current['saved_id']))
    assert current['remaining']==0 and not current['can_restore']
    path=next((tmp_path/'lab-snapshots').glob('*.json'))
    path.write_text(json.dumps([{'id':'../foo'}]))
    assert not view()['available']


def test_http_requires_exact_confirmation(fake):
    app=FastAPI()
    app.include_router(lab.router)
    async def request(payload=None):
        messages = []
        scope = {"type":"http","path":"/api/devices/"+SERIAL+"/lab-snapshots",
                 "method":"GET" if payload is None else "POST", "scheme":"http",
                 "http_version":"1.1","query_string":b"", "headers":[(b"content-type", b"application/json")]}
        async def receive():
            return {"type":"http.request","body":json.dumps(payload).encode()}
        async def send(message):
            messages.append(message)
        await app(scope,receive,send)
        return messages[0],json.loads(messages[-1]['body'])

    headers,data=asyncio.run(request())
    assert (b'cache-control',b'no-store') in headers['headers']
    body=action(data).model_dump()
    for change in ({'confirm':'true'},{'extra':True},{'point_id':'../../evil'},{'action':'delete'}):
        assert asyncio.run(request({**body,**change}))[0]['status']==422
    assert asyncio.run(request({**body,'confirm':False}))[0]['status']==409
    assert asyncio.run(request(body))[0]['status']==200
    assert len(fake.snapshots)==1


def _trial(v, frames=(), action='capture'):
    return lab.Rehearsal(action=action,scenario='test',avd=v['avd'],session=v['session'],
                         confirm=True,frames=list(frames))


def _xml(*labels):
    return '<hierarchy>'+''.join(f'<node text="{l}" bounds="[0,0][80,20]" />' for l in labels)+'</hierarchy>'


def _tap(label):
    return {'kind':'click','selector':{'call':'click','args':f'text="{label}"'}}


@pytest.fixture
def practice(fake, monkeypatch, tmp_path):
    import hashlib
    fake.device.width, fake.device.height = 400, 800
    monkeypatch.setattr(lab.config,'SCENARIOS_DIR',tmp_path)
    script=b'raise AssertionError("script must never be imported")'
    (tmp_path/'test.py').write_bytes(script)
    assets=tmp_path/'test_assets'
    assets.mkdir()
    (assets/'recipe.json').write_text(json.dumps({'steps':[_tap('one'),_tap('two'),{'kind':'swipe'}],
                        'code_sha256':hashlib.sha256(script).hexdigest()}))
    yield fake
    for key in list(lab.rehearsal._FRAMES):
        lab.rehearsal._discard(key)


def test_rehearsal_order_no_gestures_and_offline_replay(practice, monkeypatch):
    state=view()
    xml=iter([_xml('one','two','private_text'), _xml('two')])
    monkeypatch.setattr(lab.control,'dump_hierarchy',lambda serial: next(xml))
    first=lab.change(SERIAL,_trial(state))
    assert [r['result'] for r in first['rows']]==['found','need_screen','unsupported']
    assert 'private_text' not in json.dumps(first)
    second=lab.change(SERIAL,_trial(state,first['frames']))
    assert second['matched']==2 and [r['screen'] for r in second['rows']]==[1,2,None]
    assert not practice.snapshots
    practice.device.state='offline'
    calls=len(practice.calls)
    repeat=_trial(state,second['frames'],'replay')
    assert lab.change(SERIAL,repeat)==second and len(practice.calls)==calls
    lab.change(SERIAL,_trial(state,second['frames'],'clear'))
    with pytest.raises(HTTPException):lab.change(SERIAL,repeat)
    assert not lab.rehearsal._FRAMES


@pytest.mark.parametrize('bad',['account','token','xml','password','version'])
def test_rehearsal_fails_closed(practice, monkeypatch, bad, tmp_path):
    state=view()
    def dump(serial):
        if bad=='password':return '<hierarchy><node password="true"/></hierarchy>'
        if bad=='xml':return '<!DOCTYPE xml><hierarchy/>'
        pytest.fail('must not capture')
    monkeypatch.setattr(lab.control,'dump_hierarchy',dump)
    if bad=='account':practice.bindings.append({'name':'test'})
    if bad=='token':practice.device._connection_token='other'
    if bad=='version':(tmp_path/'test.py').write_text('pass')
    with pytest.raises(HTTPException):lab.change(SERIAL,_trial(state))
    assert not lab.rehearsal._FRAMES


def test_rehearsal_scoped_and_expiring(practice, monkeypatch):
    state=view()
    monkeypatch.setattr(lab.control,'dump_hierarchy',lambda serial:_xml('one','one'))
    first=lab.change(SERIAL,_trial(state))
    assert first['rows'][0]['result']=='ambiguous'
    body=_trial(state,first['frames'],'replay')
    with pytest.raises(HTTPException):lab.change('emulator-5556',body)
    body.session='0'*64
    with pytest.raises(HTTPException):lab.change(SERIAL,body)
    body.session=state['session']
    lab.rehearsal._FRAMES[body.frames[0]].expires=0
    with pytest.raises(HTTPException):lab.change(SERIAL,body)


def _buttons(*labels):
    return lab.rehearsal.capture(_xml(*labels).replace('<node ', '<node clickable="true" '), 400, 800)


def test_virtual_run_stays_on_current_frame_and_stops_while_archive_can_find_later_match():
    report=lab.rehearsal.check([_tap('one'), _tap('two')], [_buttons('unrelated'), _buttons('one'), _buttons('two')])
    assert report['matched']==2
    sim=report['simulation']
    assert sim['completed']==0 and sim['stopped']==1 and sim['reason']=='missing' and len(sim['trace'])==1


def test_virtual_run_advances_after_click_only():
    steps=[{'kind':'wait','any':['text="one"']}, _tap('one'), _tap('two')]
    first=_buttons('one','two')
    interrupted=lab.rehearsal.simulate(steps,[first])
    assert interrupted['completed']==2 and interrupted['reason']=='need_screen'
    done=lab.rehearsal.simulate(steps,[first,_buttons('two')])
    assert [r['screen'] for r in done['trace']]==[1,1,2]
    assert done['completed']==3 and done['stopped'] is None


@pytest.mark.parametrize('step,reason', [
    ({'kind':'swipe'}, 'unsupported'),
    (_tap('twice'), 'ambiguous'),
    (_tap('hidden'), 'blocked'),
    ({'kind':'wait_gone','any':['text="twice"']}, 'present'),
])
def test_virtual_run_stops_without_inventing_later_steps(step,reason):
    frame=_buttons('twice','twice','hidden')
    frame[-1].clickable=False
    report=lab.rehearsal.simulate([step, _tap('hidden')],[frame])
    assert report['reason']==reason and report['trace'][0]['step']==1
    assert len(report['trace'])==1
