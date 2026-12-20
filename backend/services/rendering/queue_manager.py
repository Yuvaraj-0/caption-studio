"""Persistent per-project FIFO chunk queue with single-chunk execution and retries."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

log = logging.getLogger("queue_manager")


class ChunkQueueManager:
    """Manages <cache_dir>/chunk_queue.json for resumable, sequential chunk rendering."""

    def __init__(self, queue_path: Path, max_retries: int = 2) -> None:
        self.queue_path = queue_path
        self.max_retries = max_retries
        self.queue_path.parent.mkdir(parents=True, exist_ok=True)

    def init_or_load(self, chunks: list[dict[str, Any]]) -> dict[str, Any]:
        if self.queue_path.exists():
            try:
                data = json.loads(self.queue_path.read_text(encoding="utf-8"))
                if len(data.get("items", [])) == len(chunks):
                    # Reset any stale 'processing' item back to 'pending' on resume
                    for item in data["items"]:
                        if item["status"] == "processing":
                            item["status"] = "pending"
                    self._save(data)
                    return data
            except Exception:
                pass

        data = {
            "items": [
                {
                    **c,
                    "status": "pending",
                    "attempts": 0,
                    "output_path": None,
                    "error": None,
                }
                for c in chunks
            ]
        }
        self._save(data)
        return data

    def _save(self, data: dict[str, Any]) -> None:
        self.queue_path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def mark_processing(self, data: dict[str, Any], chunk_id: str) -> dict[str, Any]:
        for item in data["items"]:
            if item["id"] == chunk_id:
                item["status"] = "processing"
                item["attempts"] += 1
                item["error"] = None
                self._save(data)
                return item
        raise KeyError(f"Chunk not found: {chunk_id}")

    def mark_done(self, data: dict[str, Any], chunk_id: str, output_path: Path) -> None:
        for item in data["items"]:
            if item["id"] == chunk_id:
                item["status"] = "done"
                item["output_path"] = str(output_path)
                item["error"] = None
                self._save(data)
                return

    def mark_failed(self, data: dict[str, Any], chunk_id: str, error: str) -> bool:
        """Record failure. Returns True if retryable (attempts <= max_retries)."""
        for item in data["items"]:
            if item["id"] == chunk_id:
                item["error"] = error
                if item["attempts"] <= self.max_retries:
                    item["status"] = "pending"
                    self._save(data)
                    return True
                item["status"] = "failed"
                self._save(data)
                return False
        return False
