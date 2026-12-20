"""FastAPI application entrypoint with lifespan crash recovery."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.adapters.storage import LocalStorageAdapter
from backend.api import exports, fonts, jobs, media, projects, templates
from backend.config import verify_ffmpeg_ass
from backend.jobs.db import JobDB
from backend.jobs.events import JobEventBus
from backend.jobs.runner import JobRunner
from backend.services.projects.store import Conflict, ProjectStore
from backend.services.rendering.ffmpeg_renderer import FFmpegRenderAdapter
from backend.services.transcription.mlx_engine import SpeechEngine
from backend.services.transcription.providers import capabilities


@asynccontextmanager
async def lifespan(app: FastAPI):
    verify_ffmpeg_ass()
    storage = LocalStorageAdapter()
    store = ProjectStore(storage)
    job_db = JobDB()
    bus = JobEventBus()
    transcriber = SpeechEngine()
    renderer = FFmpegRenderAdapter()
    runner = JobRunner(job_db, bus, storage, store, transcriber, renderer)

    app.state.storage = storage
    app.state.store = store
    app.state.job_db = job_db
    app.state.bus = bus
    app.state.runner = runner

    await runner.start()
    try:
        yield
    finally:
        await runner.stop()


app = FastAPI(title="AI Caption Editor API", version="2.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1):[0-9]+",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(media.router)
app.include_router(fonts.router)
app.include_router(projects.router)
app.include_router(jobs.router)
app.include_router(exports.router)
app.include_router(templates.router)


@app.get("/api/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.exception_handler(ValueError)
async def invalid_request(request, exc):
    return JSONResponse(
        {"detail": str(exc)}, status_code=409 if isinstance(exc, Conflict) else 422
    )


@app.get("/api/engines")
def engines():
    return capabilities()
