"""TranscriptionAdapter interface (decouples API/Runner from MLX/faster-whisper)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from threading import Event
from typing import Any, Callable


class JobCancelledError(Exception):
    """Raised when a job is cancelled at a chunk boundary."""


class MemoryPressureError(Exception):
    """Raised when macOS reaches critical memory pressure."""


ProgressCallback = Callable[[int, int, str], None]


@dataclass
class TranscriptionResult:
    fps: float
    width: int
    height: int
    duration: float
    model: str
    language: str
    segments: list[dict[str, Any]]
    words: list[dict[str, Any]]
    details: dict[str, Any] = field(default_factory=dict)


class TranscriptionAdapter(ABC):
    @abstractmethod
    def transcribe(
        self,
        video_path: Path,
        manifest_path: Path,
        mode: str | None = None,
        lang: str | None = None,
        chunk_duration: float = 20.0,
        overlap: float = 2.0,
        force: bool = False,
        progress_cb: ProgressCallback | None = None,
        cancel_event: Event | None = None,
        options: dict | None = None,
    ) -> TranscriptionResult: ...
