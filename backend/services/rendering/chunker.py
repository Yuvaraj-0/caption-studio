"""Silence-aware video chunking for long/large videos (MAX_CHUNK_MB=8 default)."""

from __future__ import annotations

import logging
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from backend.config import FFMPEG_BIN
from transcribe import probe_video

log = logging.getLogger("chunker")

MAX_CHUNK_MB = float(os.environ.get("MAX_CHUNK_MB", "8"))
TARGET_CHUNK_MB = float(os.environ.get("TARGET_CHUNK_MB", str(MAX_CHUNK_MB)))
MAX_CHUNK_SECONDS = float(os.environ.get("MAX_CHUNK_SECONDS", "30"))

_SILENCE_START_RE = re.compile(r"silence_start:\s*([0-9.]+)")
_SILENCE_END_RE = re.compile(r"silence_end:\s*([0-9.]+)")


def needs_chunking(
    video_path: Path,
    max_seconds: float = MAX_CHUNK_SECONDS,
    max_mb: float = MAX_CHUNK_MB,
) -> tuple[bool, float, float]:
    """Return (should_chunk, duration_sec, size_mb)."""
    meta = probe_video(video_path)
    duration = float(meta["duration"])
    size_mb = video_path.stat().st_size / (1024.0 * 1024.0)
    return (duration > max_seconds or size_mb > max_mb), duration, size_mb


def _detect_silences(video_path: Path) -> list[tuple[float, float]]:
    """Run ffmpeg silencedetect and return list of (start, end) silence intervals."""
    cmd = [
        FFMPEG_BIN,
        "-v",
        "info",
        "-i",
        str(video_path.resolve()),
        "-vn",
        "-af",
        "silencedetect=noise=-35dB:d=0.25",
        "-f",
        "null",
        "-",
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    silences: list[tuple[float, float]] = []
    cur_start: float | None = None
    for line in res.stderr.splitlines():
        m_s = _SILENCE_START_RE.search(line)
        if m_s:
            cur_start = float(m_s.group(1))
            continue
        m_e = _SILENCE_END_RE.search(line)
        if m_e and cur_start is not None:
            silences.append((cur_start, float(m_e.group(1))))
            cur_start = None
    return silences


def _snap_to_silence(target: float, silences: list[tuple[float, float]], window: float = 1.5) -> float:
    """Snap cut point to nearest silence midpoint within +-window seconds."""
    best_t = target
    best_dist = window + 1.0
    for s, e in silences:
        mid = (s + e) / 2.0
        dist = abs(mid - target)
        if dist <= window and dist < best_dist:
            best_dist = dist
            best_t = mid
    return round(best_t, 3)


def split_video_chunks(
    video_path: Path,
    chunks_dir: Path,
    max_seconds: float | None = None,
    max_mb: float | None = None,
) -> list[dict[str, Any]]:
    """Split video into sequential frame-accurate MP4 chunks snapped to silence."""
    chunks_dir.mkdir(parents=True, exist_ok=True)
    meta = probe_video(video_path)
    duration = float(meta["duration"])
    if duration <= 0:
        raise RuntimeError(f"Invalid video duration ({duration}s) for '{video_path.name}'")

    target_mb = max_mb if max_mb is not None else float(os.environ.get("MAX_CHUNK_MB", str(MAX_CHUNK_MB)))
    cap_sec = max_seconds if max_seconds is not None else float(os.environ.get("MAX_CHUNK_SECONDS", str(MAX_CHUNK_SECONDS)))

    size_mb = max(0.1, video_path.stat().st_size / (1024.0 * 1024.0))
    mb_per_sec = size_mb / duration
    est_sec_for_mb = max(8.0, target_mb / max(mb_per_sec, 0.01))
    step_sec = min(cap_sec, est_sec_for_mb)

    silences = _detect_silences(video_path)
    chunks: list[dict[str, Any]] = []
    start = 0.0
    idx = 1

    while start < duration - 0.05:
        raw_end = min(start + step_sec, duration)
        if raw_end < duration - 1.0:
            end = _snap_to_silence(raw_end, silences, window=1.5)
            end = max(start + 4.0, min(end, duration))
        else:
            end = duration

        chunk_id = f"chunk_{idx:03d}"
        out_file = chunks_dir / f"{chunk_id}.mp4"
        if not out_file.exists():
            log.info("Cutting %s (%.3fs -> %.3fs)", chunk_id, start, end)
            # Place -i BEFORE -ss/-to for exact frame-accurate start timestamps (zero keyframe drift)
            cmd = [
                FFMPEG_BIN,
                "-y",
                "-v",
                "error",
                "-i",
                str(video_path.resolve()),
                "-ss",
                f"{start:.3f}",
                "-to",
                f"{end:.3f}",
                "-c:v",
                "h264_videotoolbox",
                "-b:v",
                "12M",
                "-r",
                str(meta["fps"]),
                "-c:a",
                "aac",
                "-ar",
                "44100",
                "-ac",
                "2",
                "-avoid_negative_ts",
                "make_zero",
                str(out_file),
            ]
            res = subprocess.run(cmd, capture_output=True, text=True)
            if res.returncode != 0 or not out_file.exists():
                raise RuntimeError(f"Failed to cut {chunk_id}: {res.stderr.strip()}")
        chunks.append(
            {
                "index": idx,
                "id": chunk_id,
                "path": str(out_file),
                "start": round(start, 3),
                "end": round(end, 3),
            }
        )
        start = end
        idx += 1
    return chunks


def _cut_mp4_segment(
    video_path: Path, out_file: Path, start: float, end: float, fps: float
) -> None:
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-v",
        "error",
        "-i",
        str(video_path.resolve()),
        "-ss",
        f"{start:.3f}",
        "-to",
        f"{end:.3f}",
        "-c:v",
        "h264_videotoolbox",
        "-b:v",
        "12M",
        "-r",
        str(fps),
        "-c:a",
        "aac",
        "-ar",
        "44100",
        "-ac",
        "2",
        "-avoid_negative_ts",
        "make_zero",
        str(out_file),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not out_file.exists():
        raise RuntimeError(f"Failed to cut {out_file.name}: {res.stderr.strip()}")


def split_video_for_transcription(
    video_path: Path,
    chunks_dir: Path,
    target_mb: float | None = None,
) -> list[dict[str, Any]]:
    """Dynamically split any video into <target_mb (default 8MB) chunks with silence snap or 0.5s overlap."""
    import json

    chunks_dir.mkdir(parents=True, exist_ok=True)
    manifest_file = chunks_dir / "chunks.json"
    if manifest_file.exists():
        try:
            existing = json.loads(manifest_file.read_text(encoding="utf-8"))
            if existing and all(Path(c["path"]).exists() for c in existing):
                return existing
        except Exception:
            pass

    meta = probe_video(video_path)
    duration = float(meta["duration"])
    fps = float(meta["fps"])
    if duration <= 0:
        raise RuntimeError(f"Invalid video duration ({duration}s) for '{video_path.name}'")

    t_mb = target_mb if target_mb is not None else float(os.environ.get("TARGET_CHUNK_MB", str(TARGET_CHUNK_MB)))
    size_bytes = video_path.stat().st_size
    bitrate = max(100_000.0, (size_bytes * 8.0) / duration)
    chunk_seconds = (t_mb * 0.9 * 8.0 * 1024.0 * 1024.0) / bitrate
    chunk_seconds = max(5.0, min(60.0, chunk_seconds))

    silences = _detect_silences(video_path)
    raw_ranges: list[tuple[float, float, bool]] = []
    start = 0.0
    while start < duration - 0.05:
        raw_end = min(start + chunk_seconds, duration)
        if raw_end >= duration - 0.5:
            raw_ranges.append((start, duration, False))
            break
        snapped = _snap_to_silence(raw_end, silences, window=1.5)
        snapped_hit = abs(snapped - raw_end) <= 1.5 and snapped != raw_end
        end = max(start + 3.0, min(snapped if snapped_hit else raw_end, duration))
        raw_ranges.append((start, end, not snapped_hit))
        start = end if snapped_hit else max(start + 1.0, end - 0.5)

    # Cut and verify each chunk is strictly < t_mb (split in half if larger)
    final_chunks: list[dict[str, Any]] = []
    pending_ranges = list(raw_ranges)
    idx = 1
    while pending_ranges:
        s_t, e_t, has_ov = pending_ranges.pop(0)
        chunk_id = f"chunk_{idx:03d}"
        out_file = chunks_dir / f"{chunk_id}.mp4"
        _cut_mp4_segment(video_path, out_file, s_t, e_t, fps)
        c_mb = out_file.stat().st_size / (1024.0 * 1024.0)
        if c_mb >= t_mb and (e_t - s_t) > 2.5:
            out_file.unlink(missing_ok=True)
            mid = round((s_t + e_t) / 2.0, 3)
            pending_ranges.insert(0, (max(s_t, mid - 0.5), e_t, True))
            pending_ranges.insert(0, (s_t, mid, True))
            continue
        final_chunks.append(
            {
                "index": idx,
                "id": chunk_id,
                "path": str(out_file),
                "start": round(s_t, 3),
                "end": round(e_t, 3),
                "overlap": 0.5 if has_ov else 0.0,
                "size_mb": round(c_mb, 3),
            }
        )
        idx += 1

    manifest_file.write_text(json.dumps(final_chunks, indent=2), encoding="utf-8")
    return final_chunks
