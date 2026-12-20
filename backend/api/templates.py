"""Cross-project visual presets on this machine, independent of caption text."""

import json
import uuid

from fastapi import APIRouter, Request

from backend.config import DATA_DIR
from backend.services.projects.store import Conflict
from backend.util import atomic, identifier

router = APIRouter(prefix="/api/templates", tags=["templates"])
root = DATA_DIR / "templates"


@router.get("")
def templates():
    return [json.loads(path.read_text()) for path in sorted(root.glob("*.json"))]


@router.post("")
def create_template(body: dict, request: Request):
    name = body.get("name")
    if not isinstance(name, str) or not 1 <= len(name.strip()) <= 56:
        raise ValueError("Give the template a name of up to 56 characters")
    p = request.app.state.store.load(identifier(body.get("project_id")))
    if p["revision"] != body.get("revision"):
        raise Conflict("Save the latest changes before making a template")
    settings = dict(p["caption_settings"])
    settings.pop("language_mode")
    template = dict(
        id=uuid.uuid4().hex,
        name=name.strip(),
        settings=settings,
        edge=min(p["media"]["width"], p["media"]["height"]),
    )
    atomic(root / (template["id"] + ".json"), template)
    return template


@router.delete("/{template_id}")
def remove_template(template_id: str):
    (root / (identifier(template_id) + ".json")).unlink(missing_ok=True)
    return {"deleted": True}
