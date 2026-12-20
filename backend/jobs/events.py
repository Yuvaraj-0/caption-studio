"""In-memory per-job SSE event bus."""

from __future__ import annotations

import asyncio
from collections import defaultdict
from typing import Any, AsyncIterator


class JobEventBus:
    def __init__(self) -> None:
        self._subscribers: dict[str, list[asyncio.Queue[dict[str, Any]]]] = defaultdict(list)

    def publish(self, job_id: str, event: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(job_id, [])):
            q.put_nowait(event)

    async def subscribe(self, job_id: str) -> AsyncIterator[dict[str, Any]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self._subscribers[job_id].append(q)
        try:
            while True:
                ev = await q.get()
                yield ev
                if ev.get("status") in ("done", "failed", "cancelled"):
                    break
        finally:
            if q in self._subscribers[job_id]:
                self._subscribers[job_id].remove(q)
