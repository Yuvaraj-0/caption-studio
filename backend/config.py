"""Centralized configuration for local-first Apple Silicon caption editor."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("CAPTION_DATA_DIR", ROOT_DIR / "data")).resolve()
UPLOADS_DIR = DATA_DIR / "uploads"
PROJECTS_DIR = DATA_DIR / "projects"
RENDERS_DIR = DATA_DIR / "renders"
CACHE_DIR = DATA_DIR / "cache"
JOBS_DB_PATH = DATA_DIR / "jobs.db"

FFMPEG_FULL_BIN = os.environ.get("FFMPEG_FULL_BIN", "/opt/homebrew/opt/ffmpeg-full/bin")
if FFMPEG_FULL_BIN and FFMPEG_FULL_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{FFMPEG_FULL_BIN}:{os.environ.get('PATH', '')}"

FFMPEG_BIN = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE_BIN = shutil.which("ffprobe") or "ffprobe"

DEFAULT_FONT = os.environ.get("CAPTION_DEFAULT_FONT", "Tamil Sangam MN")
TAMIL_FONT_PATH = "/System/Library/Fonts/Supplemental/Tamil Sangam MN.ttc"
MAX_MEMORY_GB = float(os.environ.get("CAPTION_MAX_MEMORY_GB", "8.0"))
JOB_CONCURRENCY = 1

PRESET_DEFAULTS = json.loads((ROOT_DIR / "shared/presets.json").read_text())["presets"]
PRESET_IDS = tuple(PRESET_DEFAULTS)


def ensure_data_dirs() -> None:
    for d in (DATA_DIR, UPLOADS_DIR, PROJECTS_DIR, RENDERS_DIR, CACHE_DIR):
        d.mkdir(parents=True, exist_ok=True)


def verify_ffmpeg_ass() -> None:
    """Verify ffmpeg has libass (`ass` filter); raise RuntimeError if missing."""
    try:
        res = subprocess.run(
            [FFMPEG_BIN, "-filters"], capture_output=True, text=True, check=False
        )
        if res.returncode != 0 or not re.search(r"\bass\b", res.stdout):
            raise RuntimeError("brew install ffmpeg-full (missing `ass` filter)")
    except FileNotFoundError as exc:
        raise RuntimeError("brew install ffmpeg-full (ffmpeg not found)") from exc
