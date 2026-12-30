"""Backend-owned company sections shared by the editor and Friday's prompts."""
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from fastapi import APIRouter, Header, HTTPException
from pydantic import BaseModel, Field

from .config import CONTEXT_DIR
from .connectors import _authorize

router = APIRouter(prefix="/context")
SECTIONS = ("company-profile", "products-services", "strategy", "team")
STORE = Path(os.environ.get("COMPANY_CONTEXT_DIR") or CONTEXT_DIR / ".edits")


class Section(BaseModel):
    content: str = Field(min_length=1, max_length=100000)
    filename: str | None = Field(default=None, max_length=255)


def read_section(slug):
    if slug in SECTIONS:
        try:
            return json.loads((STORE / (slug + ".json")).read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
    return {"content": (CONTEXT_DIR / (slug + ".md")).read_text(encoding="utf-8")}


@router.get("/company")
def company_sections(x_connector_secret: str = Header("")):
    _authorize(x_connector_secret)
    try:
        meta = json.loads((CONTEXT_DIR / ".upload-meta.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        meta = {}
    return {"files": [{"slug": slug, "uploadInfo": meta.get(slug), **read_section(slug)}
                      for slug in SECTIONS]}


@router.put("/company/{slug}")
def save_section(slug: str, section: Section, x_connector_secret: str = Header("")):
    _authorize(x_connector_secret)
    if slug not in SECTIONS:
        raise HTTPException(404, "Unknown company section.")
    upload = {"filename": section.filename, "uploadedAt": datetime.now(timezone.utc).isoformat()} if section.filename else None
    # One atomic replacement keeps the text and its upload metadata consistent.
    STORE.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=STORE, delete=False, mode="w", encoding="utf-8") as tmp:
        json.dump({"content": section.content, "uploadInfo": upload}, tmp)
    Path(tmp.name).replace(STORE / (slug + ".json"))
    return {"status": "ok", "uploadInfo": upload}
