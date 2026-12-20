"""Concatenate rendered video chunks into a single final video and clean up on success."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

from backend.config import FFMPEG_BIN

log = logging.getLogger("joiner")


def join_rendered_chunks(chunk_outputs: list[Path], final_out: Path) -> Path:
    """Concatenate rendered chunk MP4s in order using ffmpeg concat demuxer (-c copy, fallback re-encode)."""
    if not chunk_outputs:
        raise ValueError("No rendered chunk outputs to join")

    final_out.parent.mkdir(parents=True, exist_ok=True)
    concat_txt = final_out.parent / f"{final_out.stem}.concat.txt"
    lines = [f"file '{p.resolve()}'" for p in chunk_outputs]
    concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

    try:
        copy_cmd = [
            FFMPEG_BIN,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c",
            "copy",
            str(final_out),
        ]
        res = subprocess.run(copy_cmd, capture_output=True, text=True)
        if res.returncode == 0 and final_out.exists():
            log.info("Joined %d chunks via stream copy -> %s", len(chunk_outputs), final_out.name)
            return final_out

        log.warning("Stream copy concat failed (%s); falling back to re-encode.", res.stderr.strip())
        enc_cmd = [
            FFMPEG_BIN,
            "-y",
            "-v",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_txt),
            "-c:v",
            "h264_videotoolbox",
            "-b:v",
            "12M",
            "-c:a",
            "aac",
            "-ar",
            "44100",
            "-ac",
            "2",
            str(final_out),
        ]
        res2 = subprocess.run(enc_cmd, capture_output=True, text=True)
        if res2.returncode != 0 or not final_out.exists():
            raise RuntimeError(f"Chunk join failed: {res2.stderr.strip()}")
        return final_out
    finally:
        if concat_txt.exists():
            concat_txt.unlink()


def cleanup_chunk_artifacts(chunks_dir: Path, rendered_dir: Path) -> None:
    """Delete intermediate chunk and rendered-chunk directories after successful join."""
    for d in (chunks_dir, rendered_dir):
        if d.exists():
            shutil.rmtree(d, ignore_errors=True)
