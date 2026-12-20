"""Media upload and HTTP Range streaming endpoints."""

from __future__ import annotations

import mimetypes
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse

router = APIRouter(prefix="/api/media", tags=["media"])


@router.post("/upload")
def upload_media(request: Request, file: UploadFile = File(...)) -> dict[str, str]:
    storage = request.app.state.storage
    if not file.filename:
        raise HTTPException(status_code=400, detail="Missing filename")
    dest = storage.save_upload(file.filename, file.file)
    return {"filename": dest.name, "path": f"uploads/{dest.name}"}


@router.get("/{project_id}")
async def stream_media(project_id: str, request: Request):
    store = request.app.state.store
    storage = request.app.state.storage
    try:
        proj = store.load(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    media_path: Path = storage.get_upload_path(proj["media"]["path"])
    if not media_path.exists():
        raise HTTPException(
            status_code=404, detail=f"Media file missing: {media_path.name}"
        )

    # Starlette handles suffix ranges, invalid requests and partial responses.
    return FileResponse(
        media_path, media_type=mimetypes.guess_type(media_path.name)[0] or "video/mp4"
    )
