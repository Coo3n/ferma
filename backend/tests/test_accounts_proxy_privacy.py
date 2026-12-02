"""Proxy secrets require explicit reveal/export, never the public collection."""
import json
import asyncio

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from farm import accounts
from farm.api import accounts as api
from farm import config, security


@pytest.fixture
def store(tmp_path, monkeypatch):
    monkeypatch.setattr(accounts, 'ACCOUNTS_FILE', tmp_path / 'accounts.json')
    monkeypatch.setattr(accounts, '_items', None)


@pytest.mark.parametrize('proxy', ['http://PROXY_USER:PROXY_SECRET@host:8080', 'host:8080:PROXY_USER:PROXY_SECRET', 'unstructured-PROXY_SECRET'])
def test_public_list_create_and_update_never_contain_proxy(store, proxy):
    created = api.create_account({'platform': 'vk', 'login': 'alice', 'password': 'ACCOUNT_SECRET', 'proxy': proxy})
    updated = api.update_account(created['id'], {'note': 'changed'})
    for item in [created, updated, *api.list_accounts()]:
        assert item['has_proxy'] is True
        assert 'proxy' not in item and 'password' not in item
        assert 'SECRET' not in json.dumps(item)
    assert accounts.get(created['id'])['proxy'] == proxy


def test_proxy_omit_clear_and_replace_are_distinct(store):
    item = accounts.create({'platform': 'vk', 'login': 'alice', 'proxy': 'user:secret@host:80'})
    api.update_account(item['id'], {'status': 'active'})
    assert accounts.get(item['id'])['proxy'] == item['proxy']
    assert api.update_account(item['id'], {'proxy': ''})['has_proxy'] is False
    assert accounts.get(item['id'])['proxy'] == ''
    assert api.update_account(item['id'], {'proxy': 'next:password@other:80'})['has_proxy'] is True
    assert accounts.get(item['id'])['proxy'] == 'next:password@other:80'


def test_proxy_reveal_is_single_record_and_not_cached(store):
    item = accounts.create({'platform': 'vk', 'login': 'alice', 'password': 'ACCOUNT_SECRET', 'proxy': 'user:PROXY_SECRET@host:80'})
    response = api.account_proxy(item['id'])
    assert json.loads(response.body) == {'proxy': item['proxy']}
    assert response.headers['cache-control'] == 'no-store'
    with pytest.raises(HTTPException) as error:
        api.account_proxy('missing')
    assert error.value.status_code == 404


def test_explicit_export_only_returns_requested_proxy_secrets(store):
    first = accounts.create({'platform': 'vk', 'login': 'alice', 'password': 'ACCOUNT_SECRET', 'proxy': 'EXPORTED_PROXY'})
    accounts.create({'platform': 'vk', 'login': 'bob', 'proxy': 'UNSELECTED_PROXY'})
    response = api.export_accounts(ids=[first['id'], first['id']])
    assert json.loads(response.body) == {'proxies': {first['id']: 'EXPORTED_PROXY'}}
    assert response.headers['cache-control'] == 'no-store'
    assert 'ACCOUNT_SECRET' not in response.body.decode() and 'UNSELECTED_PROXY' not in response.body.decode()
    with pytest.raises(HTTPException) as error:
        api.export_accounts(ids=[first['id'], 'missing'])
    assert error.value.status_code == 404
    with pytest.raises(HTTPException):
        api.export_accounts(ids='all')


@pytest.mark.parametrize('method,path', [('GET', '/api/accounts/demo/proxy'), ('POST', '/api/accounts/export')])
def test_secret_routes_require_token_and_same_origin(monkeypatch, method, path):
    monkeypatch.setattr(config, 'HOST', '127.0.0.1')
    monkeypatch.setenv('FARM_TOKEN', 'fixture-token')
    async def next_handler(request):
        return PlainTextResponse('authorized')
    def request(headers):
        return Request({'type': 'http', 'method': method, 'path': path, 'query_string': b'',
                        'scheme': 'http', 'server': ('127.0.0.1', 8777),
                        'headers': [(key.encode(), value.encode()) for key, value in headers.items()]})
    common = {'host': '127.0.0.1:8777'}
    assert asyncio.run(security.guard(request(common), next_handler)).status_code == 401
    authorized = {**common, 'x-farm-token': 'fixture-token'}
    assert asyncio.run(security.guard(request({**authorized, 'origin': 'http://evil.example'}), next_handler)).status_code == 403
    response = asyncio.run(security.guard(request({**authorized, 'origin': 'http://127.0.0.1:8777'}), next_handler))
    assert response.status_code == 200 and response.headers['cache-control'] == 'no-store'
