"""An edited login must never reuse acceptance of a different user."""
import json

import pytest

from farm import accounts


@pytest.fixture
def account_store(tmp_path, monkeypatch):
    path = tmp_path / 'accounts.json'
    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', path)
    monkeypatch.setattr(accounts, '_items', None)
    return path


def original():
    return accounts.create({'platform': 'vk', 'login': 'original-private-user',
                            'password': 'private-password', 'serial': 'A'})


@pytest.mark.parametrize('restore_login', [False, True])
def test_login_change_invalidates_accepted_identity_even_if_restored(account_store, restore_login):
    item = original()
    accepted = accounts.snapshot_bindings(['A'])['A']
    accounts.update(item['id'], {'login': 'replacement-private-user'})
    if restore_login:
        accounts.update(item['id'], {'login': item['login']})
    with pytest.raises(accounts.BindingChanged):
        accounts.bound_account('A', accepted, 'vk')
    with pytest.raises(accounts.BindingChanged):
        accounts.validate_binding('A', accepted, [])
    # A deliberate new acceptance works; no username/password leaks into jobs.
    current = accounts.snapshot_bindings(['A'])['A']
    assert accounts.bound_account('A', current, 'vk')['id'] == item['id']
    assert 'private' not in json.dumps(current)
    accounts._items = None
    assert accounts.bound_account('A', current, 'vk')['id'] == item['id']
    with pytest.raises(accounts.BindingChanged):
        accounts.validate_binding('A', accepted)


def test_password_rotation_and_normalized_same_login_keep_acceptance(account_store):
    item = original()
    accepted = accounts.snapshot_bindings(['A'])['A']
    accounts.update(item['id'], {'login': ' ' + item['login'] + ' ', 'password': 'rotated'})
    assert accounts.bound_account('A', accepted, 'vk')['password'] == 'rotated'


def test_failed_identity_edit_preserves_accepted_user_and_generation(account_store, monkeypatch):
    item = original()
    accepted = accounts.snapshot_bindings(['A'])['A']
    generation = accounts.binding_generation()
    disk = account_store.read_bytes()
    def fail(*args):
        raise OSError('disk unavailable')
    monkeypatch.setattr(accounts.os, 'replace', fail)
    with pytest.raises(accounts.SaveError):
        accounts.update(item['id'], {'login': 'replacement-private-user'})
    assert accounts.binding_generation() == generation
    assert account_store.read_bytes() == disk
    assert accounts.bound_account('A', accepted, 'vk')['login'] == item['login']


def test_client_cannot_reset_identity_revision(account_store):
    item = original()
    accepted = accounts.snapshot_bindings(['A'])['A']
    accounts.update(item['id'], {'login': 'replacement-private-user', 'identity_revision': ''})
    accounts.update(item['id'], {'identity_revision': ''})
    with pytest.raises(accounts.BindingChanged):
        accounts.validate_binding('A', accepted)
