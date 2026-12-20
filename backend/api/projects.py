"""Versioned project JSON CRUD + deletion + Whisper Turbo model deletion endpoints."""

from __future__ import annotations

import gc
import shutil
import uuid
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request

from transcribe import MODEL_REPOS

router = APIRouter(prefix="/api/projects", tags=["projects"])


@router.delete("/models/whisper-turbo")
async def delete_whisper_turbo_model(request: Request) -> dict[str, Any]:
    """Delete ONLY the Whisper Turbo model from the local HF cache."""
    if request.app.state.job_db.has_running_job(job_type="transcribe"):
        raise HTTPException(
            status_code=409,
            detail="Cannot delete Whisper Turbo while a transcription job is running or queued.",
        )

    gc.collect()
    try:
        import mlx.core as mx

        mx.clear_cache()
    except Exception:
        pass

    turbo_repo = MODEL_REPOS["fast"]  # "mlx-community/whisper-large-v3-turbo"
    cache_dir_name = "models--" + turbo_repo.replace("/", "--")
    hf_hub_dir = Path.home() / ".cache" / "huggingface" / "hub"
    target = (hf_hub_dir / cache_dir_name).resolve()

    if not target.exists():
        return {
            "deleted": False,
            "path": str(target),
            "message": "Model not present in cache.",
        }

    shutil.rmtree(target)
    return {"deleted": True, "path": str(target)}


@router.get("")
async def list_projects(request: Request) -> list[dict[str, Any]]:
    return request.app.state.store.list_projects()


@router.post("/import")
def import_project(body: dict, request: Request):
    """Create a new editable copy linked only to verified local footage."""
    from backend.services.projects.memory import fingerprint
    from backend.util import digest
    from transcribe import probe_video

    store = request.app.state.store
    try:
        p = body["document"]
        if p["schema_version"] != "2.0":
            raise ValueError("Open a Caption Studio v2 backup")
        media = p["media"]
        path = store.storage.get_upload_path(body.get("video_path") or media["path"])
        if not path.is_file() or digest(path) != media.get("checksum"):
            raise ValueError(
                "Select the matching original video, then open this project again"
            )
        media.update(
            probe_video(path, int(media.get("audio_index", 0))),
            path="uploads/" + path.name,
        )
        if (
            not isinstance(p["original"]["words"], list)
            or p["source_track"] not in p["tracks"]
        ):
            raise ValueError("Invalid original transcript")
        # Bind remembered captions to the verified stream, even for older
        # backups or documents containing a stale or edited fingerprint.
        analysis = p.get("analysis", {})
        analysis.pop("pcm_sha256", None)
        if analysis.get("engine") in ("kili", "parakeet") and analysis.get("revision"):
            analysis["pcm_sha256"] = fingerprint(path, media["audio_index"])
        p["project_id"] = "proj_" + uuid.uuid4().hex
        p["revision"] = 0
        with store.lock:
            store.save(p)
        return {"project_id": p["project_id"]}
    except (KeyError, AttributeError, TypeError) as exc:
        raise ValueError("Invalid Caption Studio backup") from exc


@router.get("/{project_id}")
async def get_project(project_id: str, request: Request) -> dict[str, Any]:
    try:
        return request.app.state.store.load(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/{project_id}")
async def patch_project(
    project_id: str, body: dict[str, Any], request: Request
) -> dict[str, Any]:
    try:
        return request.app.state.store.apply_patch(project_id, body)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.delete("/{project_id}")
async def delete_project(project_id: str, request: Request) -> dict[str, Any]:
    if request.app.state.job_db.has_running_job(project_id=project_id):
        raise HTTPException(
            status_code=409,
            detail="Project has a running or queued job. Cancel it before deleting.",
        )
    try:
        request.app.state.store.delete_project(project_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    request.app.state.job_db.delete_jobs_for_project(project_id)
    return {"deleted": True, "project_id": project_id}


@router.post("/{project_id}/suggest")
def suggest(project_id: str, body: dict, request: Request):
    from backend.services.projects.store import Conflict
    from backend.services.transcription.tracks import propose

    p = request.app.state.store.load(project_id)
    if body.get("revision", p["revision"]) != p["revision"]:
        raise Conflict("Project changed. Reload before translating.")
    return propose(p, body["track"], body["ids"])


@router.post("/{project_id}/memory")
def caption_memory(project_id: str, body: dict, request: Request):
    from backend.services.projects.memory import forget, remember
    from backend.services.projects.store import Conflict

    store = request.app.state.store
    with store.lock:
        p = store.load(project_id)
        if body.get("revision") != p["revision"]:
            raise Conflict("Project changed. Reload before saving captions.")
        if body.get("action") == "forget":
            forget(p)
            return {"tracks": []}
        if body.get("action") != "remember":
            raise ValueError("Unknown caption memory action")
        return {"tracks": remember(p)}
