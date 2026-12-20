"""Compare every video timestamp and sample audio sync and caption visibility."""

import argparse
import bisect
import json
import subprocess
from pathlib import Path

import numpy as np


def stream(file):
    cmd = [
        "ffprobe",
        "-v",
        "error",
        "-show_frames",
        "-show_entries",
        "frame=media_type,best_effort_timestamp_time,duration_time",
        "-of",
        "json",
        str(file),
    ]
    frames = json.loads(subprocess.check_output(cmd))["frames"]
    return {
        k: [
            float(f["best_effort_timestamp_time"])
            for f in frames
            if f["media_type"] == k
        ]
        for k in ["audio", "video"]
    }


def verify_cues(project, src, out, times):
    """Test fresh burn-ins at each cue midpoint against the same source frame."""
    track = project["caption_settings"]["language_mode"]
    cues = project["tracks"][track]
    assert cues and all(cue["text"].strip() for cue in cues)
    covered = {word for c in cues for word in c["refs"]}
    assert covered == {w["id"] for w in project["original"]["words"]}
    indices = []
    for c in cues:
        center = (c["start"] + c["end"]) / 2
        at = bisect.bisect_left(times, center)
        frame = min(
            range(max(0, at - 1), min(len(times), at + 1)),
            key=lambda i: abs(times[i] - center),
        )
        assert c["start"] <= times[frame] < c["end"], c["id"]
        indices.append(frame)

    def sample(file, selection):
        from backend.services.rendering.composition import composition, frame_filter

        output = project.get("export_settings", {})
        before = ""
        if file == src and output:
            before = frame_filter(composition(project["media"], output), output) + ","
        expr = "+".join(f"eq(n,{i})" for i in selection)
        data = subprocess.check_output(
            [
                "ffmpeg",
                "-v",
                "error",
                "-i",
                str(file),
                "-map",
                "0:v:0",
                "-vf",
                before + f"select='{expr}',scale=360:360:flags=area,format=gray",
                "-fps_mode",
                "passthrough",
                "-f",
                "rawvideo",
                "pipe:1",
            ]
        )
        return (
            np.frombuffer(data, dtype=np.uint8)
            .reshape(len(selection), -1)
            .astype(np.int16)
        )

    # Use a high luma threshold to reject normal encoding noise.
    counts = []
    for i in range(0, len(indices), 256):
        batch = indices[i : i + 256]
        delta = np.abs(sample(src, batch) - sample(out, batch))
        counts.extend(np.count_nonzero(delta > 55, axis=1).tolist())
    for cue, count in zip(cues, counts):
        assert count >= 10, f"No clear burn-in visible at {cue['id']}"
    return dict(
        cues=len(cues),
        source_words_covered=len(covered),
        min_changed_pixels=min(counts),
    )


def check(root, check_captions=False, ids=None):
    from backend.services.rendering.composition import composition
    from transcribe import probe_video

    measurements = []
    for path in sorted((root / "projects").glob("*.json")):
        if ids is not None and path.stem not in ids:
            continue
        p = json.loads(path.read_text())
        src = root / p["media"]["path"]
        out = next((root / "renders" / path.stem).glob(f"*.r{p['revision']}.burn.mp4"))
        expected = composition(p["media"], p.get("export_settings", {}))
        result = probe_video(out)
        assert (result["width"], result["height"]) == (
            expected["width"],
            expected["height"],
        )
        a, b = stream(src), stream(out)
        assert len(a["video"]) == len(b["video"])
        max_error = max(abs(u - v) for u, v in zip(a["video"], b["video"]))
        assert max_error < 1 / p["media"]["fps"]
        offsets = [
            abs(
                a["audio"][int(i * (len(a["audio"]) - 1))]
                - b["audio"][int(i * (len(b["audio"]) - 1))]
            )
            for i in (0, 0.5, 1)
        ]
        assert max(offsets) < 0.05
        row = dict(
            filename=src.name,
            width=result["width"],
            height=result["height"],
            frames=len(b["video"]),
            max_frame_drift=max_error,
            audio_drift=offsets,
        )
        if check_captions:
            row.update(verify_cues(p, src, out, b["video"]))
        print(row, flush=True)
        measurements.append(row)
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-y",
                "-i",
                str(out),
                "-vf",
                f"fps={10 / p['media']['duration']},scale=270:-2,tile=5x2",
                "-frames:v",
                "1",
                str(root / (path.stem + ".jpg")),
            ],
            check=True,
        )
    assert measurements, "No projects to verify"
    if ids is not None:
        assert len(measurements) == len(ids)
    (root / "verification.json").write_text(json.dumps(measurements, indent=2))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument(
        "--ids", type=Path, help="JSON list of same-frame-rate browser project IDs"
    )
    parser.add_argument(
        "--check-captions",
        action="store_true",
        help="Check all source references and sample each caption in a fresh MP4",
    )
    args = parser.parse_args()
    check(
        args.root,
        args.check_captions,
        json.loads(args.ids.read_text()) if args.ids else None,
    )
