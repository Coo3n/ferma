"""Simulate the complete settings protocol without an attached Android device."""
import pytest
from types import SimpleNamespace
from fastapi import HTTPException

from farm import adb
from farm.api import devices
from farm.control import preparation as prep
from farm.devices.registry import Registry, Device


@pytest.fixture
def lab(monkeypatch):
    reg=Registry()
    device=reg._devices['lab']=Device(serial='lab', state='device')
    monkeypatch.setattr(devices,'registry',reg)
    monkeypatch.setattr(prep,'_sessions',{})
    fixture=SimpleNamespace(phone=device, user='10', values={'10':'0','12':'0'},
                            history=[], writes=[], rejected=False, switch=False, uncertain=False)

    def shell(serial, args, timeout):
        assert serial=='lab' and device.busy_action
        assert timeout in (3,4)
        fixture.history.append(args)
        if args==['am','get-current-user']:
            return fixture.user
        assert args[:2]==['settings','--user'] and args[4:6]==['system','show_touches']
        user,action=args[2:4]
        if action=='get':
            if fixture.switch:
                fixture.user='12'
            return fixture.values[user]
        assert action in ('put','delete')
        fixture.writes.append(args)
        if not fixture.rejected:
            fixture.values[user]=args[-1] if action=='put' else 'null'
        if fixture.uncertain:
            raise adb.AdbError('timeout')
        return ''
    monkeypatch.setattr(adb,'shell',shell)
    return fixture


def preview():
    return devices.preview_preparation('lab','record')


def apply(token):
    return devices.change_preparation('lab','record','apply',token)


def restore(token):
    return devices.change_preparation('lab','record','restore',token)


def conflict(action, *args):
    with pytest.raises(HTTPException) as exc:
        action(*args)
    assert exc.value.status_code==409


@pytest.mark.parametrize('before',['0','null'])
def test_touches_only_and_verified_undo(lab,before):
    lab.values['10']=before
    view=preview()
    assert view['rows']==[dict(key='show_touches',before=before,after='1',status='change')]
    assert not lab.writes
    result=apply(view['token'])
    assert result['rows'][0]['status']=='applied'
    assert lab.writes==[['settings','--user','10','put','system','show_touches','1']]
    assert lab.history[-2]==['settings','--user','10','get','system','show_touches']
    assert preview()['restore']==result['restore']
    assert preview()['rows'][0]['status']=='same'
    assert restore(result['restore'])['rows'][0]['status']=='restored'
    assert lab.values['10']==before and lab.values['12']=='0'
    assert lab.writes[-1][3]==('delete' if before=='null' else 'put')
    assert lab.history[-2][3]=='get'
    assert not preview()['restore']
    conflict(restore,result['restore'])


def test_user_change_prevents_application_or_restore(lab):
    token=preview()['token']
    lab.user='12'
    conflict(apply,token)
    assert not lab.writes
    undo=apply(preview()['token'])['restore']
    lab.user='10'
    assert not preview()['restore']
    conflict(restore,undo)
    assert len(lab.writes)==1 and lab.values['12']=='1'
    lab.user='12'
    assert restore(undo)['rows'][0]['status']=='restored'


def test_user_changes_between_last_read_and_write(lab):
    token=preview()['token']
    lab.switch=True
    conflict(apply, token)
    assert not lab.writes


def test_preexisting_value_and_stale_preview(lab):
    view=preview()
    lab.values['10']='1'
    conflict(apply,view['token'])
    result=apply(preview()['token'])
    assert not result['restore'] and not lab.writes
    assert result['rows'][0]['status']=='same'


@pytest.mark.parametrize('invalid',['','2','0.0','null; unknown','-1','denied'])
def test_bad_value_never_written(lab, invalid):
    lab.values['10']=invalid
    result=preview()
    assert result['rows'][0]['status']=='unknown'
    conflict(apply,result['token'])
    assert not lab.writes


def test_unknown_user_refuses_before_read(lab):
    lab.user='current?'
    conflict(preview)
    assert lab.history==[['am','get-current-user']]


def test_timeout_readback_and_rejection(lab):
    lab.rejected=True
    result=apply(preview()['token'])
    assert not result['restore'] and result['rows'][0]['status']=='failed'
    lab.rejected=False
    lab.uncertain=True
    result=apply(preview()['token'])
    assert result['restore'] and result['rows'][0]['status']=='applied'
    assert restore(result['restore'])['rows'][0]['status']=='restored'


def test_undo_excludes_settings_from_other_profiles(lab):
    other=dict(token='other',connection=lab.phone._connection_token,
               changes={'screen_off_timeout':('system','1000','1800000')})
    prep._sessions['lab']=other
    assert not preview()['restore']
    conflict(restore,'other')
    undo=apply(preview()['token'])['restore']
    conflict(devices.change_preparation,'lab','shoot','restore',undo)
    restore(undo)
    assert prep._sessions=={'lab':other}


def test_manual_change_is_preserved_and_device_reconnect_invalidates_undo(lab):
    undo=apply(preview()['token'])['restore']
    lab.values['10']='null'
    assert restore(undo)['rows'][0]['status']=='conflict'
    assert len(lab.writes)==1 and lab.values['10']=='null'
    undo=apply(preview()['token'])['restore']
    lab.phone._connection_token='different'
    conflict(restore,undo)
    assert not preview()['restore']



def test_recheck_active_user_after_write_keeps_original_undo(lab,monkeypatch):
    original=prep.write
    def switched(*args):
        original(*args)
        lab.user='12'
    monkeypatch.setattr(prep,'write',switched)
    conflict(apply,preview()['token'])
    assert len(lab.writes)==1 and lab.values['10']=='1' and lab.values['12']=='0'
    assert not preview()['restore']
    lab.user='10'
    assert preview()['restore']
