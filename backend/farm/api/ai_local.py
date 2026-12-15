"""ИИ-мастер: железо фермы и локальная модель (Ollama). Установку Ollama не делаем сами."""
from __future__ import annotations

import importlib
from dataclasses import replace

from fastapi import APIRouter, Body, HTTPException

from ..localmodel import hardware, ollama
from ..vlm import settings
from .vlm import put_settings

router = APIRouter(prefix="/api/ai", tags=["ai-local"])


@router.get("/hardware")
def get_hardware():
    return hardware.collect()


def _existing(p: str) -> str:
    from pathlib import Path
    q = Path(p)
    while not q.exists() and q != q.parent:
        q = q.parent
    return str(q)


@router.get("/local/status")
def local_status():
    st = ollama.status()
    out = {"ollama": st, "models": ollama.list_models() if st["running"] else [],
           "recommended": ollama.recommend(hardware.collect(_existing(ollama.install_path()))),
           "install_path": ollama.install_path()}
    if not st["running"]:
        out["download_url"] = ollama.DOWNLOAD_URL
        out["next_step"] = ("Скачайте и запустите Ollama" if not st["installed"]
                            else "Запустите Ollama")
        out["recheck"] = "/api/ai/local/status"
    return out


def _model(body: dict) -> str:
    m = str((body or {}).get("model") or "").strip()
    if not m or len(m) > 100 or any(c.isspace() for c in m):
        raise HTTPException(400, "Не указана модель")
    return m


@router.post("/local/start")
def local_start():
    try:
        return {"state": ollama.start_server()}
    except FileNotFoundError as e:
        raise HTTPException(409, "Сначала установите Ollama на компьютер с фермой.") from e
    except OSError as e:
        raise HTTPException(503, "Не удалось открыть Ollama. Запустите её на компьютере с фермой.") from e


@router.post("/local/pull")
def local_pull(body: dict = Body(...)):
    model = _model(body)
    info = next((m for m in ollama.CURATED if m["id"] == model), None)
    if body.get("confirm") is not True:
        raise HTTPException(400, "Подтвердите скачивание: покажите размер и папку установки и повторите с confirm=true")
    if not ollama.status()["running"]:
        raise HTTPException(409, "Ollama не запущена. Запустите её и нажмите «Проверить снова»")
    tid = ollama.start_pull(model)
    return {"task_id": tid, "model": model,
            "download_gb": info["download_gb"] if info else None,
            "install_path": ollama.install_path()}


@router.get("/local/tasks/{tid}")
def local_task(tid: str):
    t = ollama.task(tid)
    if not t:
        raise HTTPException(404, "Задача не найдена")
    return t


@router.post("/local/tasks/{tid}/cancel")
def local_cancel(tid: str):
    t = ollama.cancel(tid)
    if not t:
        raise HTTPException(404, "Задача не найдена")
    return t


def _probe(cfg):
    try:
        mod = importlib.import_module("farm.vlm.probe")
    except ImportError:
        return None
    fn = getattr(mod, "run", None)
    if not callable(fn):
        return None
    try:
        return fn(cfg)
    except Exception as e:  # noqa: BLE001 — проба не должна ломать подключение
        return {"reachable": False, "detail": str(e)[:200]}


def _auto_connect(model: str):
    """Probe the local candidate without saving or sending a stored credential."""
    with settings._lock:
        before = settings.get()
        locks = set(settings.locked())
        if before.key or before.url not in ("", ollama.V1_URL) or before.model not in ("", model):
            raise HTTPException(409, "Есть другое подключение. Для замены откройте настройки ИИ.")
        patch = {"url": ollama.V1_URL, "model": model, "vision": "yes"}
        if any(name in locks and getattr(before, name) != value for name, value in patch.items()):
            raise HTTPException(409, "Подключение ограничено настройками сервера.")
    # Loading a model can take minutes. Keep other settings readers responsive.
    candidate = replace(before, url=ollama.V1_URL, model=model, key="", vision="unknown")
    result = _probe(candidate)
    if not isinstance(result, dict) or result.get("reachable") is not True or result.get("text_ok") is not True:
        raise HTTPException(409, "Модель не ответила на проверку текста. Проверьте Ollama и повторите.")
    if result.get("vision") != "yes":
        raise HTTPException(409, "Модель не прошла проверку картинки. Выберите другую модель для работы с экраном.")
    with settings._lock:
        if before != settings.get() or locks != set(settings.locked()):
            raise HTTPException(409, "Пока шла проверка, настройки изменились. Откройте настройки ИИ заново.")
        if "local_on_demand" not in locks:
            patch["local_on_demand"] = True
        settings.save({k: v for k, v in patch.items() if k not in locks})
    return {"url": candidate.url, "model": candidate.model, "probe": result}


@router.post("/local/connect")
def local_connect(body: dict = Body(...)):
    model = _model(body)
    if body.get("auto_setup") is True:
        return _auto_connect(model)
    patch = {"url": ollama.V1_URL, "model": model}
    # Use the same save policy as the settings form. The lock also keeps the
    # effective configuration snapshot paired with this connection change.
    with settings._lock:
        saved, locked = settings.get(), set(settings.locked())
        conflicts = [name for name, value in patch.items()
                     if name in locked and getattr(saved, name) != value]
        if saved.url != ollama.V1_URL and saved.key and "key" in locked:
            conflicts.append("key")
        if conflicts:
            raise HTTPException(409, "Локальное подключение заблокировано настройками сервера: "
                                + ", ".join(conflicts))
        if "key" not in locked:
            # Ollama needs no key. Also remove a leftover cloud key from an
            # earlier local connection made before the address-change guard.
            patch["key"] = ""
        put_settings(patch)
        connected = settings.get()
    result = _probe(connected)
    # A slow probe must not mark another connection as image-capable.
    with settings._lock:
        current = settings.get()
        same_connection = all(getattr(current, name) == getattr(connected, name)
                              for name in ("url", "model", "key"))
        if (same_connection and isinstance(result, dict)
                and result.get("vision") in ("yes", "no", "unknown")
                and "vision" not in settings.locked()):
            settings.save({"vision": result["vision"]})
        if not same_connection:
            result = None
    return {"url": connected.url, "model": connected.model, "probe": result}
