#!/usr/bin/env python3
"""CLI entry point for DaVinci Resolve FCPXML + real-alpha overlay export."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from resolve_export import ensure_srt, export_alpha_sequence, export_fcpxml


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description="Export editable DaVinci Resolve FCPXML titles and optional real-alpha overlay."
    )
    ap.add_argument("video", help="Input video file path")
    lang_grp = ap.add_mutually_exclusive_group()
    lang_grp.add_argument("--tanglish", action="store_true", help="Export Tanglish version (default)")
    lang_grp.add_argument("--tamil", action="store_true", help="Export Tamil-script version")
    lang_grp.add_argument("--both", action="store_true", help="Export both Tanglish and Tamil-script")

    ap.add_argument("--fcpxml-mode", choices=["line", "word"], default="word")
    ap.add_argument("--style", choices=["pop", "fill"], default="pop")
    ap.add_argument("--color", default="&H0000FFFF&")
    ap.add_argument("--base", default="&H00FFFFFF&")
    ap.add_argument("--font", default="Tamil Sangam MN")
    ap.add_argument("--margin", type=float, default=0.12)
    ap.add_argument("--alpha-seq", action="store_true", help="Render real-alpha PNG sequence + ProRes 4444 .mov")
    ap.add_argument("--no-fcpxml", action="store_true", help="Skip FCPXML export")
    ap.add_argument("--json", default=None, help="Path to <name>.json (default: next to video)")
    ap.add_argument("--out", default=None, help="Output directory (default: next to video)")
    return ap


def main() -> int:
    args = build_parser().parse_args()
    video_path = Path(args.video).expanduser().resolve()
    if not video_path.exists():
        print(f"Error: Video not found: '{video_path}'", file=sys.stderr)
        return 1

    json_path = Path(args.json).expanduser().resolve() if args.json else video_path.with_suffix(".json")
    if not json_path.exists():
        print(
            f"Error: JSON not found: '{json_path}'. Run transcribe.py / reel.py first.",
            file=sys.stderr,
        )
        return 1

    out_dir = Path(args.out).expanduser().resolve() if args.out else video_path.parent
    out_dir.mkdir(parents=True, exist_ok=True)
    data = json.loads(json_path.read_text(encoding="utf-8"))

    versions = [True, False] if args.both else ([False] if args.tamil else [True])
    outputs: list[Path] = []

    for is_tanglish in versions:
        outputs.append(ensure_srt(video_path, data, tanglish=is_tanglish, out_dir=out_dir))
        if not args.no_fcpxml:
            outputs.append(
                export_fcpxml(
                    video_path,
                    json_path,
                    out_dir,
                    tanglish=is_tanglish,
                    fcpxml_mode=args.fcpxml_mode,
                    font=args.font,
                    color=args.color,
                    base=args.base,
                    margin_pct=args.margin,
                )
            )
        if args.alpha_seq:
            seq_dir, mov_path = export_alpha_sequence(
                video_path,
                json_path,
                out_dir,
                tanglish=is_tanglish,
                style=args.style,
                font=args.font,
                color=args.color,
                base=args.base,
                margin_pct=args.margin,
            )
            outputs.extend([seq_dir, mov_path])

    print("\n=== Resolve Export Outputs ===")
    for p in outputs:
        print(p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
