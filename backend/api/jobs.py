"""Job submission, cancellation, status, and SSE progress endpoints."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from sse_starlette.sse import EventSourceResponse

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.post("/transcribe")
async def submit_transcribe(body: dict[str, Any], request: Request) -> dict[str, Any]:
    video_path = body.get("video_path")
    if not video_path:
        raise HTTPException(status_code=400, detail="video_path is required")
    from backend.services.transcription.routing import resolve
    from backend.util import identifier

    body["lang"], body["mode"] = resolve(body.get("lang"), body.get("mode"))
    body.setdefault("sync_words", True)
    for option in ("enhance", "reuse_captions", "sync_words"):
        if option in body and type(body[option]) is not bool:
            raise ValueError("Invalid " + option)

    if body.get("mode") == "sarvam" and body.get("cloud_consent") is not True:
        raise ValueError("Cloud consent required")
    request.app.state.storage.get_upload_path(video_path)
    if body.get("project_id"):
        identifier(body["project_id"])
    project_id = body.get("project_id") or f"proj_{uuid.uuid4().hex[:8]}"
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job = request.app.state.job_db.create_job(job_id, project_id, "transcribe", body)
    await request.app.state.runner.enqueue(job_id)
    return job


@router.post("/align")
async def submit_alignment(body: dict[str, Any], request: Request) -> dict[str, Any]:
    """Run local word sync as a cancellable proposal, never overwrite a live edit."""
    from backend.services.projects.store import Conflict
    from backend.util import identifier

    pid = identifier(body.get("project_id"))
    project = request.app.state.store.load(pid)
    if body.get("revision") != project["revision"]:
        raise Conflict("Project changed. Reload before syncing words.")
    from backend.services.transcription.alignment import spoken_tracks

    if not spoken_tracks(project):
        raise ValueError("Word sync requires a spoken-language track")
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job = request.app.state.job_db.create_job(
        job_id, pid, "align", {"revision": project["revision"]}
    )
    await request.app.state.runner.enqueue(job_id)
    return job


@router.post("/render")
async def submit_render(body: dict[str, Any], request: Request) -> dict[str, Any]:
    project_id = body.get("project_id")
    if not project_id:
        raise HTTPException(status_code=400, detail="project_id is required")
    if body.get("mode", "burn") not in ("burn", "alpha_seq", "matte"):
        raise ValueError("Unknown render mode")
    from backend.services.projects.store import select

    project = request.app.state.store.load(project_id)
    select(project, body)
    body["revision"] = project["revision"]
    job_type = "alpha_seq" if body.get("mode") == "alpha_seq" else "render"
    job_id = f"job_{uuid.uuid4().hex[:10]}"
    job = request.app.state.job_db.create_job(job_id, project_id, job_type, body)
    await request.app.state.runner.enqueue(job_id)
    return job


@router.get("")
async def list_jobs(
    request: Request, project_id: str | None = None
) -> list[dict[str, Any]]:
    return request.app.state.job_db.list_jobs(project_id)


@router.get("/{job_id}")
async def get_job(job_id: str, request: Request) -> dict[str, Any]:
    job = request.app.state.job_db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


@router.post("/{job_id}/cancel")
async def cancel_job(job_id: str, request: Request) -> dict[str, Any]:
    ok = request.app.state.runner.cancel(job_id)
    if not ok:
        raise HTTPException(
            status_code=400, detail="Job cannot be cancelled in current state"
        )
    return {"cancelled": True, "job_id": job_id}


@router.get("/{job_id}/stream")
async def stream_job(job_id: str, request: Request) -> EventSourceResponse:
    job = request.app.state.job_db.get_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="Job not found")

    async def event_gen():
        yield {"event": "progress", "data": json.dumps(job)}
        if job["status"] in ("done", "failed", "cancelled"):
            return
        async for ev in request.app.state.bus.subscribe(job_id):
            yield {"event": "progress", "data": json.dumps(ev)}

    return EventSourceResponse(event_gen())


@router.post("/{job_id}/retry")
async def retry_job(job_id: str, request: Request):
    db = request.app.state.job_db
    job = db.get_job(job_id)
    if not job or job["status"] not in ("failed", "cancelled"):
        raise ValueError("Only failed or cancelled jobs can resume")
    db.update_job(job_id, status="queued", error=None, message="Retrying")
    await request.app.state.runner.enqueue(job_id)
    return db.get_job(job_id)
