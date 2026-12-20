#!/usr/bin/env python3
"""Generate word-highlighted ASS captions and render overlay/matte/burn outputs."""

from __future__ import annotations

import argparse
import json
import subprocess
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from tanglish_srt import convert as to_tanglish


def _ass_time(sec: float) -> str:
    cs_total = max(0, int(round(sec * 100)))
    hours, rem = divmod(cs_total, 360000)
    minutes, rem = divmod(rem, 6000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _esc_ass(text: str) -> str:
    return text.replace("\\", "\\\\").replace("{", "\\{").replace("}", "\\}")


def group_words_into_lines(words: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Group words: max 6 words, max 32 chars, break on pause >0.6s or sentence punctuation."""
    lines: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []

    for w in words:
        tok = str(w["word"]).strip()
        if not tok:
            continue
        if not cur:
            cur.append(w)
            continue

        prev = cur[-1]
        pause = float(w["start"]) - float(prev["end"])
        cand_len = len(" ".join(str(x["word"]).strip() for x in cur) + " " + tok)
        prev_punct = str(prev["word"]).strip().endswith((".", "?", "!"))

        if len(cur) >= 6 or cand_len > 32 or pause > 0.6 or prev_punct:
            lines.append(cur)
            cur = [w]
        else:
            cur.append(w)

    if cur:
        lines.append(cur)
    return lines


def build_ass(
    json_path: Path,
    ass_path: Path,
    style: str = "pop",
    tanglish: bool = False,
    font: str = "Tamil Sangam MN",
    color: str = "&H0000FFFF&",
    base: str = "&H00FFFFFF&",
    margin_pct: float = 0.12,
) -> tuple[Path, dict[str, Any]]:
    """Build ASS file from json['words']. Returns (ass_path, meta)."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    words = data.get("words", [])
    width = int(data.get("width") or 1080)
    height = int(data.get("height") or 1920)
    fps = float(data.get("fps") or 30.0)
    duration = float(data.get("duration") or (words[-1]["end"] + 0.5 if words else 1.0))

    if tanglish:
        words = [
            {**w, "word": to_tanglish(str(w["word"]))}
            for w in words
        ]

    fontsize = max(24, int(round(height / 16.0)))
    margin_v = max(10, int(round(height * margin_pct)))
    outline = max(2, int(round(fontsize / 16.0)))
    shadow = max(1, int(round(fontsize / 24.0)))

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, "
        "Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,{font},{fontsize},{base},{color},&H00000000&,&H80000000&,"
        f"-1,0,0,0,100,100,0,0,1,{outline},{shadow},2,40,40,{margin_v},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    lines = group_words_into_lines(words)
    events: list[str] = []
    first_caption_time: float | None = None

    for line_words in lines:
        l_start = float(line_words[0]["start"])
        l_end = float(line_words[-1]["end"])
        if first_caption_time is None:
            first_caption_time = (l_start + l_end) / 2.0

        if style == "fill":
            parts: list[str] = []
            for w in line_words:
                dur_cs = max(1, int(round((float(w["end"]) - float(w["start"])) * 100)))
                parts.append(f"{{\\kf{dur_cs}}}{_esc_ass(str(w['word']).strip())}")
            events.append(
                f"Dialogue: 0,{_ass_time(l_start)},{_ass_time(l_end)},Default,,0,0,0,,{' '.join(parts)}"
            )
        else:
            # "pop": emit one Dialogue per active word window so only current word highlights & scales 118%
            for idx, active_w in enumerate(line_words):
                w_start = float(active_w["start"])
                w_end = float(line_words[idx + 1]["start"]) if idx + 1 < len(line_words) else l_end
                if w_end <= w_start:
                    w_end = float(active_w["end"])
                if w_end <= w_start:
                    w_end = w_start + 0.05

                parts = []
                for j, w in enumerate(line_words):
                    txt = _esc_ass(str(w["word"]).strip())
                    if j == idx:
                        parts.append(f"{{\\c{color}\\fscx118\\fscy118}}{txt}{{\\c{base}\\fscx100\\fscy100}}")
                    else:
                        parts.append(txt)
                events.append(
                    f"Dialogue: 0,{_ass_time(w_start)},{_ass_time(w_end)},Default,,0,0,0,,{' '.join(parts)}"
                )

    ass_path.write_text(header + "\n".join(events) + "\n", encoding="utf-8")
    return ass_path, {
        "width": width,
        "height": height,
        "fps": fps,
        "duration": duration,
        "first_caption_time": first_caption_time or 0.5,
        "dialogue_count": len(events),
    }


def verify_overlay_alpha(overlay_mov: Path, sample_time: float, width: int, height: int) -> bool:
    """Extract one frame with alphaextract and verify it is not all-black or all-white."""
    with tempfile.TemporaryDirectory(prefix="alpha_check_") as tmp:
        raw_path = Path(tmp) / "alpha.gray"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{sample_time:.3f}",
            "-i",
            str(overlay_mov),
            "-frames:v",
            "1",
            "-vf",
            "alphaextract,format=gray",
            "-f",
            "rawvideo",
            str(raw_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0 or not raw_path.exists():
            print("Alpha check: FAIL (could not extract alpha frame) — use --render matte or burn")
            return False

        arr = np.frombuffer(raw_path.read_bytes(), dtype=np.uint8)
        if arr.size == 0:
            print("Alpha check: FAIL (empty frame) — use --render matte or burn")
            return False

        min_v, max_v = int(arr.min()), int(arr.max())
        if min_v == max_v:
            print(f"Alpha check: FAIL (uniform alpha={min_v}) — use --render matte or burn")
            return False

        print(f"Alpha check: PASS (min={min_v}, max={max_v})")
        return True


def render_captions(
    video_path: Path,
    ass_path: Path,
    meta: dict[str, Any],
    mode: str,
) -> Path:
    """Render overlay, matte, or burn output."""
    w, h, fps, dur = meta["width"], meta["height"], meta["fps"], meta["duration"]
    cwd = str(ass_path.parent)
    ass_name = ass_path.name

    if mode == "overlay":
        out_path = ass_path.with_name(f"{ass_path.stem}.overlay.mov")
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black@0.0:s={w}x{h}:r={fps}:d={dur},format=rgba",
            "-vf",
            f"ass={ass_name},format=yuva444p10le",
            "-c:v",
            "prores_ks",
            "-profile:v",
            "4444",
            "-alpha_bits",
            "16",
            "-vendor",
            "apl0",
            "-pix_fmt",
            "yuva444p10le",
            str(out_path),
        ]
        subprocess.run(cmd, cwd=cwd, check=True)
        verify_overlay_alpha(out_path, meta["first_caption_time"], w, h)
        return out_path

    if mode == "matte":
        out_path = ass_path.with_name(f"{ass_path.stem}.matte.mov")
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=black:s={w}x{h}:r={fps}:d={dur}",
            "-vf",
            f"ass={ass_name}",
            "-c:v",
            "prores_ks",
            "-profile:v",
            "3",
            "-pix_fmt",
            "yuv422p10le",
            str(out_path),
        ]
        subprocess.run(cmd, cwd=cwd, check=True)
        return out_path

    if mode == "burn":
        out_path = video_path.with_name(f"{video_path.stem}.captioned.mp4")
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-i",
            str(video_path.resolve()),
            "-vf",
            f"ass={ass_name}",
            "-c:v",
            "h264_videotoolbox",
            "-b:v",
            "12M",
            "-c:a",
            "copy",
            str(out_path),
        ]
        subprocess.run(cmd, cwd=cwd, check=True)
        return out_path

    raise ValueError(f"Unknown render mode: {mode}")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Generate ASS word captions and render.")
    ap.add_argument("video", help="Input video path")
    ap.add_argument("--json", default=None, help="Default: <video>.json")
    ap.add_argument("--style", choices=["pop", "fill"], default="pop")
    ap.add_argument("--tanglish", action="store_true")
    ap.add_argument("--font", default="Tamil Sangam MN")
    ap.add_argument("--color", default="&H0000FFFF&")
    ap.add_argument("--base", default="&H00FFFFFF&")
    ap.add_argument("--margin", type=float, default=0.12)
    ap.add_argument("--render", choices=["overlay", "matte", "burn", "none"], default="overlay")
    args = ap.parse_args()

    v_path = Path(args.video).resolve()
    j_path = Path(args.json).resolve() if args.json else v_path.with_suffix(".json")
    suffix = ".tanglish.ass" if args.tanglish else ".ass"
    a_path = v_path.with_name(f"{v_path.stem}{suffix}")

    ass_file, meta = build_ass(
        j_path,
        a_path,
        style=args.style,
        tanglish=args.tanglish,
        font=args.font,
        color=args.color,
        base=args.base,
        margin_pct=args.margin,
    )
    print(f"ASS: {ass_file} ({meta['dialogue_count']} Dialogue lines)")
    if args.render != "none":
        out = render_captions(v_path, ass_file, meta, args.render)
        print(f"Rendered: {out}")
