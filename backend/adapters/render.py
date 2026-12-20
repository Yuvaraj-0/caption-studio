"""RenderAdapter interface (decouples API/Runner from FFmpeg/ASS/Pillow)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from pathlib import Path
from threading import Event
from typing import Any, Callable

RenderProgressCallback = Callable[[float, str], None]


class RenderAdapter(ABC):
    @abstractmethod
    def render_video(
        self,
        project: dict[str, Any],
        video_path: Path,
        out_path: Path,
        cache_dir: Path,
        mode: str = "burn",
        cancel_event: Event | None = None,
        progress_cb: RenderProgressCallback | None = None,
    ) -> Path:
        ...
