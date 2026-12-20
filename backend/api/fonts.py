"""Manage fonts inside Caption Studio without installing them system-wide."""

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from backend.services.fonts import CUSTOM, FONT_DIR, MAX_BYTES, add_font, font_info

router = APIRouter(prefix="/api/fonts", tags=["fonts"])


@router.get("")
def fonts():
    return [
        font_info(p.stem) for p in sorted(FONT_DIR.glob("*.json"))
        if CUSTOM.fullmatch(p.stem) and (FONT_DIR / p.stem).is_file()
    ]


@router.post("")
def upload(file: UploadFile = File(...)):
    return add_font(file.filename or "", file.file.read(MAX_BYTES + 1))


@router.get("/{key}")
def download(key: str):
    if not CUSTOM.fullmatch(key) or not (FONT_DIR / key).is_file():
        raise HTTPException(status_code=404, detail="Font not found")
    face = font_info(key)
    return FileResponse(
        FONT_DIR / key,
        media_type="font/" + face["format"],
        headers={"Cache-Control": "private, max-age=31536000, immutable", "X-Content-Type-Options": "nosniff"},
    )
