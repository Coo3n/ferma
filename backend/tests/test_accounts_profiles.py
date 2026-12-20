"""Локальные профили. Все операции идут во временное хранилище."""
import base64
import io
import json
from types import SimpleNamespace
from urllib.parse import urlsplit

import pytest
from fastapi import HTTPException
from PIL import Image

from farm import accounts
from farm.api import accounts as api


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch):
    path = tmp_path / "accounts.json"
    monkeypatch.setattr(accounts, "ACCOUNTS_FILE", path)
    monkeypatch.setattr(accounts, "_items", None)
    return path


def avatar(color="blue", size=(128, 128), fmt="JPEG"):
    buffer = io.BytesIO()
    Image.new("RGB", size, color).save(buffer, fmt, exif=b"Exif\0\0private-data")
    return "data:image/jpeg;base64," + base64.b64encode(buffer.getvalue()).decode()


def load_photo(item):
    path = urlsplit(item["avatar"])
    assert path.path == f"/api/accounts/{item['id']}/avatar"
    return api.account_avatar(item["id"], path.query.removeprefix("v="))


def test_create_edit_and_remove_photo():
    item = api.create_account(dict(platform="WB", login="tester", password="secret", serial="A",
                                   proxy="other-secret", avatar=avatar()))
    assert item["platform"] == "wb"
    assert item["has_password"] and item["has_proxy"]
    accepted = accounts.snapshot_bindings(["A"])["A"]
    accounts._items = None
    assert api.list_accounts() == [item]
    for view in (item, api.list_accounts(), accounts.summary_for("A"), accepted):
        assert "data:image" not in json.dumps(view) and "secret" not in json.dumps(view)
    response = load_photo(item)
    assert response.media_type == "image/jpeg"
    assert response.headers["cache-control"] == "no-store"
    assert b"private-data" not in response.body
    assert Image.open(io.BytesIO(response.body)).size == (128, 128)
    assert api.update_account(item["id"], {"note": "OK"})["avatar"] == item["avatar"]
    changed = api.update_account(item["id"], {"avatar": avatar("green")})
    assert load_photo(changed).body != response.body
    with pytest.raises(HTTPException) as exc:
        load_photo(item)
    assert exc.value.status_code == 404
    assert api.update_account(item["id"], {"avatar": ""})["avatar"] == ""
    assert accounts.get(item["id"])["password"] == "secret"
    assert accounts.snapshot_bindings(["A"])["A"] == accepted
    with pytest.raises(HTTPException) as exc:
        load_photo(changed)
    assert exc.value.status_code == 404


@pytest.mark.parametrize("value", [
    "https://example.test/a.jpg", "data:image/svg+xml,<svg/>", avatar(fmt="PNG"),
    "data:image/jpeg;base64,%%", "data:image/jpeg;base64," + "A" * 32769,
    avatar(size=(129, 1)), avatar()[:100], None, [], False,
])
def test_bad_photo_preserves_existing_profile(store, value):
    item = api.create_account({"platform": "youtube", "login": "alice", "avatar": avatar()})
    before = store.read_bytes()
    with pytest.raises(HTTPException) as error:
        api.update_account(item["id"], {"login": "bob", "avatar": value})
    assert error.value.status_code == 400
    assert api.list_accounts() == [item]
    assert store.read_bytes() == before


def test_custom_import_and_binding_are_scoped_by_platform_name(monkeypatch):
    old = api.create_account({"platform": "other", "platform_name": " First ", "login": "alice"})
    assert old["platform_name"] == "First"
    assert api.import_accounts("ALICE:pw", "other", "first")["duplicates"] == 1
    assert api.import_accounts("alice:pw", "other", "Second")["count"] == 1
    monkeypatch.setattr(api.registry, "all", lambda: [SimpleNamespace(serial="A")])
    assert api.autobind("other", ["A"], "second")["count"] == 1
    assert accounts.get(old["id"])["serial"] == ""
    assert accounts.for_device("A")["platform_name"] == "Second"
    assert api.update_account(old["id"], {"platform": "vk"})["platform_name"] == ""


@pytest.mark.parametrize("name", ["", "  ", "x" * 65, "a\nb", {}, None])
def test_invalid_custom_name_rejected(name):
    with pytest.raises(HTTPException) as error:
        api.create_account({"platform": "other", "platform_name": name, "login": "user"})
    assert error.value.status_code == 400
    assert not api.list_accounts()


def test_platform_change_invalidates_accepted_bindings():
    item = api.create_account(dict(platform="other", platform_name="One", login="user", serial="A"))
    accepted = accounts.snapshot_bindings(["A"])["A"]
    for change in ({"platform_name": "Two"}, {"platform": "vk"},
                   {"platform": "other", "platform_name": "One"}):
        api.update_account(item["id"], change)
        with pytest.raises(accounts.BindingChanged):
            accounts.validate_binding("A", accepted)
