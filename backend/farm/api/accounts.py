"""Аккаунты: список, правка, импорт пачкой, раздача по телефонам."""
from __future__ import annotations

import base64
import hashlib
from typing import Annotated

from fastapi import APIRouter, Body, HTTPException
from fastapi.responses import JSONResponse, Response

from .. import accounts
from ..devices import registry

router = APIRouter(prefix="/api/accounts")


def _avatar_version(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


def _public(item: dict) -> dict:
    """Секреты получают отдельно: список целиком хранится в браузере."""
    out = {k: v for k, v in item.items() if k not in {"password", "proxy"}}
    # Список загружается целиком. Миниатюры браузер запрашивает по мере прокрутки.
    if item.get("avatar"):
        out["avatar"] = f"/api/accounts/{item['id']}/avatar?v={_avatar_version(item['avatar'])}"
    out["has_password"] = bool(item.get("password"))
    out["has_proxy"] = bool(item.get("proxy"))
    return out


@router.get("")
def list_accounts():
    return [_public(a) for a in accounts.all_accounts()]


@router.get("/{account_id}/avatar")
def account_avatar(account_id: str, v: str):
    item = accounts.get(account_id)
    value = item.get("avatar", "") if item else ""
    if not value.startswith(accounts.AVATAR_PREFIX) or _avatar_version(value) != v:
        raise HTTPException(404, "Фото не найдено.")
    try:
        raw = base64.b64decode(value[len(accounts.AVATAR_PREFIX):], validate=True)
    except ValueError:
        raise HTTPException(404, "Фото не найдено.") from None
    return Response(raw, media_type="image/jpeg", headers={"Cache-Control": "no-store"})


@router.get("/{account_id}/password")
def account_password(account_id: str):
    item = accounts.get(account_id)
    if item is None:
        raise HTTPException(404, "аккаунт не найден")
    # no-store: пароль не должен оседать в дисковом кэше браузера
    return JSONResponse({"password": item.get("password", "")},
                        headers={"Cache-Control": "no-store"})


@router.get("/{account_id}/proxy")
def account_proxy(account_id: str):
    item = accounts.get(account_id)
    if item is None:
        raise HTTPException(404, "аккаунт не найден")
    return JSONResponse({"proxy": item.get("proxy", "")},
                        headers={"Cache-Control": "no-store"})


@router.post("")
def create_account(payload: dict = Body(...)):
    if not str(payload.get("login") or "").strip():
        raise HTTPException(400, "нужен логин")
    try:
        return _public(accounts.create(payload))
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/import")
def import_accounts(text: str = Body(...), platform: str = Body(...),
                    platform_name: Annotated[str, Body()] = ""):
    if not platform.strip():
        raise HTTPException(400, "укажите платформу")
    try:
        report = accounts.import_report(text, platform.strip(), platform_name)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "count": len(report["created"]),
            "duplicates": report["duplicates"], "bad_lines": report["bad_lines"]}


def _ids(ids) -> list[str]:
    if not isinstance(ids, list) or not all(isinstance(i, str) for i in ids):
        raise HTTPException(400, "нужен список ids")
    return ids


@router.post("/export")
def export_accounts(ids: list = Body(..., embed=True)):
    """Явный CSV-экспорт сохраняет прокси, но не пароли аккаунтов."""
    selected = set(_ids(ids))
    proxies = {item["id"]: item.get("proxy", "")
               for item in accounts.all_accounts() if item["id"] in selected}
    if selected != proxies.keys():
        raise HTTPException(404, "часть аккаунтов больше недоступна; обновите список")
    return JSONResponse({"proxies": proxies}, headers={"Cache-Control": "no-store"})


@router.post("/delete")
def delete_accounts(ids: list = Body(..., embed=True)):
    """Удалить выбранные одним запросом."""
    return {"ok": True, "deleted": accounts.delete_many(_ids(ids))}


@router.post("/unbind")
def unbind_accounts(ids: list = Body(..., embed=True)):
    """Отвязать выбранные от телефонов одним запросом."""
    return {"ok": True, "unbound": accounts.unbind_many(_ids(ids))}


@router.post("/autobind")
def autobind(platform: str = Body(...), serials: list[str] | None = Body(None),
             platform_name: Annotated[str, Body()] = ""):
    """Preserve explicit order, excluding unknown and laboratory devices."""
    # Keep the lab designation stable until bindings are committed.
    with registry._lock:
        eligible = {d.serial: d for d in registry.all()
                    if not getattr(d, "lab_only", False) and not getattr(d, "lab_state_error", False)}
        targets = list(eligible) if serials is None else [s for s in serials if s in eligible]
        try:
            return {"ok": True, "count": accounts.auto_bind(platform, targets, platform_name)}
        except ValueError as e:
            raise HTTPException(400, str(e))


@router.patch("/{account_id}")
def update_account(account_id: str, payload: dict = Body(...)):
    try:
        item = accounts.update(account_id, payload)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if item is None:
        raise HTTPException(404, "аккаунт не найден")
    return _public(item)


@router.delete("/{account_id}")
def delete_account(account_id: str):
    if not accounts.delete(account_id):
        raise HTTPException(404, "аккаунт не найден")
    return {"ok": True}
