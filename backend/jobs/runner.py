"""Dependency-free in-process job runner (asyncio.Queue + Semaphore(1) + 1-worker executor)."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from typing import Any

from backend.adapters.render import RenderAdapter
from backend.adapters.storage import StorageAdapter
from backend.adapters.transcription import (
    JobCancelledError,
    MemoryPressureError,
    TranscriptionAdapter,
)
from backend.jobs.db import JobDB
from backend.jobs.events import JobEventBus
from backend.services.projects.store import ProjectStore, select


class JobRunner:
    def __init__(
        self,
        db: JobDB,
        bus: JobEventBus,
        storage: StorageAdapter,
        store: ProjectStore,
        transcriber: TranscriptionAdapter,
        renderer: RenderAdapter,
    ) -> None:
        self.db = db
        self.bus = bus
        self.storage = storage
        self.store = store
        self.transcriber = transcriber
        self.renderer = renderer
        self._queue: asyncio.Queue[str] = asyncio.Queue()
        self._semaphore = asyncio.Semaphore(1)
        self._executor = ThreadPoolExecutor(max_workers=1)
        self._cancel_events: dict[str, Event] = {}
        self._worker_task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        requeued = self.db.recover_crashed_jobs()
        for jid in requeued:
            await self._queue.put(jid)
        self._worker_task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        if self._worker_task:
            self._worker_task.cancel()
        for ev in self._cancel_events.values():
            ev.set()
        self._executor.shutdown(wait=False)

    async def enqueue(self, job_id: str) -> None:
        self._cancel_events[job_id] = Event()
        await self._queue.put(job_id)

    def cancel(self, job_id: str) -> bool:
        ev = self._cancel_events.get(job_id)
        if ev:
            ev.set()
            return True
        job = self.db.get_job(job_id)
        if job and job["status"] == "queued":
            self.db.update_job(
                job_id, status="cancelled", message="Cancelled before start"
            )
            self.bus.publish(job_id, self.db.get_job(job_id) or {})
            return True
        return False

    async def _worker_loop(self) -> None:
        loop = asyncio.get_running_loop()
        while True:
            job_id = await self._queue.get()
            job = self.db.get_job(job_id)
            if not job or job["status"] == "cancelled":
                self._queue.task_done()
                continue

            async with self._semaphore:
                cancel_ev = self._cancel_events.setdefault(job_id, Event())
                self.db.update_job(
                    job_id,
                    status="running",
                    attempts=job["attempts"] + 1,
                    message="Starting...",
                )
                self.bus.publish(job_id, self.db.get_job(job_id) or {})

                try:
                    result = await loop.run_in_executor(
                        self._executor, self._execute_sync, job, loop, cancel_ev
                    )
                    self.db.update_job(
                        job_id,
                        status="done",
                        progress=1.0,
                        message="Complete",
                        result=result,
                    )
                except JobCancelledError as exc:
                    self.db.update_job(job_id, status="cancelled", message=str(exc))
                except MemoryPressureError as exc:
                    self.db.update_job(
                        job_id,
                        status="failed",
                        error=str(exc),
                        message="Paused due to memory pressure",
                    )
                except Exception as exc:
                    self.db.update_job(
                        job_id,
                        status="failed",
                        error=str(exc),
                        message=f"Failed: {exc}",
                    )
                finally:
                    self.bus.publish(job_id, self.db.get_job(job_id) or {})
                    self._cancel_events.pop(job_id, None)
                    self._queue.task_done()

    def _emit(
        self, job_id: str, loop: asyncio.AbstractEventLoop, progress: float, msg: str
    ) -> None:
        updated = self.db.update_job(job_id, progress=round(progress, 3), message=msg)
        if updated:
            loop.call_soon_threadsafe(self.bus.publish, job_id, updated)

    def _execute_sync(
        self, job: dict[str, Any], loop: asyncio.AbstractEventLoop, cancel_ev: Event
    ) -> dict[str, Any]:
        jid = job["id"]
        pid = job["project_id"]
        payload = job["payload"]
        jtype = job["job_type"]

        if cancel_ev.is_set():
            raise JobCancelledError("Cancelled before start")
        if jtype == "transcribe":
            from backend.services.transcription.alignment import sync_upload

            video = self.storage.get_upload_path(payload["video_path"])
            sync = payload.get("sync_words", True)
            recognition = 0.85 if sync else 1
            res = self.transcriber.transcribe(
                video,
                self.storage.cache_path(pid, "speech.json"),
                mode=payload.get("mode"),
                lang=payload.get("lang"),
                chunk_duration=float(payload.get("chunk_duration", 24)),
                overlap=float(payload.get("overlap", 2)),
                options=payload,
                force=bool(payload.get("force", False)),
                cancel_event=cancel_ev,
                progress_cb=lambda n, total, msg: self._emit(
                    jid, loop, recognition * n / total, msg
                ),
            )
            project = self.store.create_from_transcription(
                pid,
                payload.get("project_name", video.stem),
                f"uploads/{video.name}",
                res.width,
                res.height,
                res.fps,
                res.duration,
                res.model,
                res.language,
                res.words,
                res.segments,
                res.details,
                save=False,
            )
            # Build tracks and restore exact-audio edits first. Never publish a
            # half-synced project, even on cancellation or a resumed job.
            if sync:
                self._emit(jid, loop, recognition, "Checking word timing")
                sync_upload(
                    project,
                    video,
                    cancel_ev,
                    lambda frac, msg: self._emit(
                        jid, loop, recognition + 0.14 * frac, msg
                    ),
                )
            else:
                project["analysis"]["word_sync"] = {"enabled": False}
            if cancel_ev.is_set():
                raise JobCancelledError("Cancelled before saving captions")
            self.store.save_new(project)
            return dict(
                project_id=pid,
                word_count=len(res.words),
                engine=res.details.get("engine"),
                track=project["caption_settings"]["language_mode"],
                reused=bool(res.details.get("reused")),
                adjustments=len(res.details.get("corrections", [])),
                word_sync=project["analysis"]["word_sync"],
                review_count=len(res.details.get("issues", [])),
            )
        project = self.store.load(pid)
        if jtype == "align":
            from backend.services.transcription.alignment import align_project

            if project["revision"] != payload["revision"]:
                raise ValueError("Project changed before word sync started")
            result = align_project(
                project,
                self.storage.get_upload_path(project["media"]["path"]),
                cancel_ev,
                lambda frac, msg: self._emit(jid, loop, frac, msg),
            )
            if self.store.load(pid)["revision"] != payload["revision"]:
                raise ValueError("Project changed while syncing. Run word sync again.")
            return result
        select(project, payload)
        mode = payload.get("mode", "burn")
        ext = {"burn": "mp4", "matte": "mov", "alpha_seq": "mov"}[mode]
        name = f"{pid}.{project['caption_settings']['language_mode']}.r{project['revision']}.{mode}.{ext}"
        dest = self.storage.render_path(pid, name)
        self.renderer.render_video(
            project,
            self.storage.get_upload_path(project["media"]["path"]),
            dest,
            self.storage.cache_path(pid, "render"),
            mode,
            cancel_ev,
            lambda frac, msg: self._emit(jid, loop, frac, msg),
        )
        return {"file": name}
