"""Thin StorageAdapter interface and LocalStorageAdapter implementation."""

from __future__ import annotations

import shutil
import uuid
from backend.util import identifier
from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO

from backend.config import (
    CACHE_DIR,
    PROJECTS_DIR,
    RENDERS_DIR,
    UPLOADS_DIR,
    ensure_data_dirs,
)


class StorageAdapter(ABC):
    @abstractmethod
    def save_upload(self, filename: str, stream: BinaryIO) -> Path: ...

    @abstractmethod
    def get_upload_path(self, rel_or_abs: str) -> Path: ...

    @abstractmethod
    def project_path(self, project_id: str) -> Path: ...

    @abstractmethod
    def list_project_paths(self) -> list[Path]: ...

    @abstractmethod
    def render_path(self, project_id: str, filename: str) -> Path: ...

    @abstractmethod
    def cache_path(self, project_id: str, filename: str) -> Path: ...


class LocalStorageAdapter(StorageAdapter):
    def __init__(self) -> None:
        ensure_data_dirs()

    def save_upload(self, filename: str, stream: BinaryIO) -> Path:
        safe_name = uuid.uuid4().hex + Path(filename).suffix.lower()
        if Path(safe_name).suffix not in {".mov", ".mp4", ".m4v", ".mkv", ".webm"}:
            raise ValueError("Unsupported media extension")
        dest = UPLOADS_DIR / safe_name
        with dest.open("xb") as out:
            shutil.copyfileobj(stream, out, length=1024 * 1024)
        return dest

    def get_upload_path(self, rel_or_abs: str) -> Path:
        p = Path(rel_or_abs)
        if p.parent not in (Path("."), Path("uploads")) or p.name in ("", ".", ".."):
            raise ValueError("Use an uploaded media path")
        resolved = (UPLOADS_DIR / p.name).resolve()
        if resolved.parent != UPLOADS_DIR.resolve():
            raise ValueError("Invalid media path")
        return resolved

    def project_path(self, project_id: str) -> Path:
        return PROJECTS_DIR / f"{identifier(project_id)}.json"

    def list_project_paths(self) -> list[Path]:
        return sorted(PROJECTS_DIR.glob("*.json"))

    def render_path(self, project_id: str, filename: str) -> Path:
        d = RENDERS_DIR / identifier(project_id)
        d.mkdir(parents=True, exist_ok=True)
        if (d / filename).resolve().parent != d or Path(filename).name != filename:
            raise ValueError("Invalid filename")
        return d / filename

    def cache_path(self, project_id: str, filename: str) -> Path:
        d = CACHE_DIR / identifier(project_id)
        d.mkdir(parents=True, exist_ok=True)
        if (d / filename).resolve().parent != d or Path(filename).name != filename:
            raise ValueError("Invalid filename")
        return d / filename
