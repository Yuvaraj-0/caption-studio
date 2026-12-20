"""One hour of time-coded synthetic Tamil speech, run without transmitting any data."""

import json
import os
import subprocess as sp
import sys
import time
from pathlib import Path

import numpy as np
import soundfile as sf

root = Path(sys.argv[1]).resolve()
root.mkdir(exist_ok=True, parents=True)
os.environ.update(CAPTION_DATA_DIR=str(root), HF_HUB_OFFLINE="1")
from backend.adapters.storage import LocalStorageAdapter
from backend.services.projects.store import ProjectStore
from backend.services.rendering.ffmpeg_renderer import FFmpegRenderAdapter
from backend.services.transcription.mlx_engine import SpeechEngine
from transcribe import probe_video

store = ProjectStore(LocalStorageAdapter())
src = root / "uploads/hour.mp4"
start = time.monotonic()
if not src.exists():
    sp.run(
        [
            "say",
            "-v",
            "Vani",
            "-o",
            str(root / "source.aiff"),
            "வணக்கம். இன்று நாம் தமிழ் மொழியில் பேசலாம்.",
        ],
        check=True,
    )
    sp.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(root / "source.aiff"),
            "-ar",
            "16000",
            "-ac",
            "1",
            str(root / "phrase.wav"),
        ],
        check=True,
    )
    voice, sr = sf.read(root / "phrase.wav", dtype="float32")
    with sf.SoundFile(root / "hour.wav", mode="w", channels=1, samplerate=sr) as wav:
        for i in range(180):
            arr = np.zeros(sr * 20, dtype=np.float32)
            pos = 0 if i == 0 else len(arr) - len(voice) if i == 179 else sr
            arr[pos : pos + len(voice)] = voice
            wav.write(arr)
    sp.run(
        [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=c=navy:s=240x136:r=24000/1001:d=3600",
            "-i",
            str(root / "hour.wav"),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            "-b:a",
            "48k",
            str(src),
        ],
        check=True,
    )
result = SpeechEngine().transcribe(
    src,
    root / "ledger.json",
    mode="kili",
    lang="ta",
    chunk_duration=24,
    progress_cb=lambda i, n, m: print(i, n, m, flush=True) if i % 25 == 0 else None,
)
p = store.create_from_transcription(
    "hour",
    "hour",
    "uploads/hour.mp4",
    result.width,
    result.height,
    result.fps,
    result.duration,
    result.model,
    result.language,
    result.words,
    result.segments,
    result.details,
    save=False,
)
elapsed = time.monotonic() - start
bins = {int(w["start"] / 20) for w in result.words}
reference = "வணக்கம் இன்று நாம் தமிழ் மொழியில் பேசலாம்".split() * 180
actual = [word["word"].rstrip(".") for word in result.words]
report = dict(
    words=len(result.words),
    matched_script=actual == reference,
    covered=len(bins),
    missing=sorted(set(range(180)) - bins),
    first=result.words[0]["start"],
    last=result.words[-1]["end"],
    intervals=len(result.details["ledger"]),
    issues=len(result.details["issues"]),
    seconds=elapsed,
)
print(report, flush=True)
(root / "metrics.json").write_text(json.dumps(report))
dest = root / "hour-captioned.mp4"
FFmpegRenderAdapter().render_video(p, src, dest, root / "cache", "burn")
report["render_seconds"] = time.monotonic() - start - elapsed
report["metadata"] = probe_video(dest)


def timestamps(f):
    raw = sp.check_output(
        [
            "ffprobe",
            "-v",
            "error",
            "-select_streams",
            "v:0",
            "-show_entries",
            "frame=best_effort_timestamp_time",
            "-of",
            "csv=p=0",
            str(f),
        ]
    )
    return [
        float(x.partition(b",")[0]) for x in raw.splitlines() if x and x[:1].isdigit()
    ]


before, after = timestamps(src), timestamps(dest)
assert before == after
report["frames"] = len(after)
assert not report["missing"]
assert report["matched_script"] and not report["issues"]
assert report["last"] > 3597 and report["first"] < 1
(root / "metrics.json").write_text(json.dumps(report, indent=2))
print(report)
