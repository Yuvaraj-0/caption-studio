#!/usr/bin/env python3
"""Single entry point: video -> Tamil SRT, Tanglish SRT, and word-highlighted captions."""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys
from pathlib import Path

# Prepend ffmpeg-full so libass (`ass` filter) is available
FFMPEG_FULL_BIN = "/opt/homebrew/opt/ffmpeg-full/bin"
os.environ["PATH"] = f"{FFMPEG_FULL_BIN}:{os.environ.get('PATH', '')}"

from tqdm import tqdm

from tanglish_srt import convert_srt
from transcribe import run_transcribe
from word_captions import build_ass, render_captions

VIDEO_EXTENSIONS = {".mp4", ".mov", ".mkv", ".m4v"}


def verify_ffmpeg_ass() -> None:
    """Verify ffmpeg has the `ass` filter (from ffmpeg-full)."""
    try:
        res = subprocess.run(
            ["ffmpeg", "-filters"], capture_output=True, text=True, check=False
        )
        if res.returncode != 0 or not re.search(r"\bass\b", res.stdout):
            print("brew install ffmpeg-full", file=sys.stderr)
            sys.exit(1)
    except FileNotFoundError:
        print("brew install ffmpeg-full", file=sys.stderr)
        sys.exit(1)


def process_video(video_path: Path, args: argparse.Namespace) -> list[Path]:
    outputs: list[Path] = []
    srt_path, json_path = run_transcribe(
        video_path,
        mode=args.mode,
        lang=args.lang,
        force=args.force,
    )
    outputs.extend([srt_path, json_path])

    tanglish_srt_path = convert_srt(srt_path)
    outputs.append(tanglish_srt_path)

    render_modes = ["overlay", "matte", "burn"] if args.render == "all" else [args.render]

    # Tanglish word captions (default)
    t_ass_path = video_path.with_name(f"{video_path.stem}.tanglish.ass")
    t_ass, t_meta = build_ass(
        json_path,
        t_ass_path,
        style=args.style,
        tanglish=True,
        font=args.font,
        color=args.color,
        margin_pct=args.margin,
    )
    outputs.append(t_ass)
    for rm in render_modes:
        outputs.append(render_captions(video_path, t_ass, t_meta, rm))

    # Optional Tamil-script word captions
    if args.tamil:
        ta_ass_path = video_path.with_name(f"{video_path.stem}.ass")
        ta_ass, ta_meta = build_ass(
            json_path,
            ta_ass_path,
            style=args.style,
            tanglish=False,
            font=args.font,
            color=args.color,
            margin_pct=args.margin,
        )
        outputs.append(ta_ass)
        for rm in render_modes:
            outputs.append(render_captions(video_path, ta_ass, ta_meta, rm))

    return outputs


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Transcribe + Tanglish SRT + word-highlighted captions for DaVinci Resolve."
    )
    ap.add_argument("video", help="Video file or folder of videos")
    ap.add_argument("--mode", choices=["accurate", "fast"], default="accurate")
    ap.add_argument("--lang", choices=["ta", "en"], default=None)
    ap.add_argument("--style", choices=["pop", "fill"], default="pop")
    ap.add_argument("--color", default="&H0000FFFF&")
    ap.add_argument("--font", default="Tamil Sangam MN")
    ap.add_argument("--margin", type=float, default=0.12)
    ap.add_argument(
        "--render",
        choices=["overlay", "matte", "burn", "all"],
        default="overlay",
    )
    ap.add_argument("--tamil", action="store_true", help="Also generate Tamil-script captions")
    ap.add_argument("--force", action="store_true", help="Re-transcribe even if .json exists")
    return ap


def main() -> int:
    verify_ffmpeg_ass()
    args = build_parser().parse_args()
    target = Path(args.video).expanduser().resolve()

    if not target.exists():
        print(f"Error: Path not found: '{target}'", file=sys.stderr)
        return 1

    if target.is_dir():
        videos = sorted(
            p for p in target.iterdir()
            if p.is_file() and p.suffix.lower() in VIDEO_EXTENSIONS
        )
        if not videos:
            print(f"Error: No videos found in '{target}'", file=sys.stderr)
            return 1
    else:
        if target.suffix.lower() not in VIDEO_EXTENSIONS:
            print(f"Error: Unsupported file '{target.name}'", file=sys.stderr)
            return 1
        videos = [target]

    all_outputs: list[Path] = []
    for vid in tqdm(videos, desc="Videos", unit="video", disable=len(videos) == 1):
        try:
            outs = process_video(vid, args)
            all_outputs.extend(outs)
        except Exception as exc:
            print(f"[error] {vid.name}: {exc}", file=sys.stderr)
            return 1

    print("\n=== Output Files ===")
    for p in all_outputs:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
