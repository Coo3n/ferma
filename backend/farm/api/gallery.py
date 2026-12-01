"""Галерея готовых сюжетов: список карточек и «Добавить в мои»."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ConfigDict

from .. import gallery, config
from ..recorder import save as saver

router = APIRouter()


@router.get("/api/gallery")
def list_gallery():
    return gallery.items()


class GalleryAddBody(BaseModel):
    model_config = ConfigDict(extra="forbid")
    command_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")


@router.post("/api/gallery/{key}/add")
def add_to_mine(key: str, body: GalleryAddBody | None = None):
    try:
        target = gallery.add(key, command_id=body.command_id if body else None)
        return {"key": target, **({"missing": True} if not (config.SCENARIOS_DIR / f"{target}.py").is_file() else {})}
    except KeyError:
        raise HTTPException(404, "такого сюжета в галерее нет")
    except saver.Conflict as e:
        raise HTTPException(409, str(e))
    except saver.SaveIOError:
        raise HTTPException(500, "не удалось записать сюжет на диск")
    except saver.SaveError as e:
        raise HTTPException(400, str(e))
