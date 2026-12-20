#!/usr/bin/env python3
"""Convert Tamil-script words in text or SRT files to casual Romanized Tanglish."""

from __future__ import annotations

import argparse
import re
import unicodedata
from pathlib import Path

from aksharamukha import transliterate

TAMIL_RUN_RE = re.compile(r"[\u0B80-\u0BFF]+")

CASUAL_MAP = str.maketrans(
    {
        "ā": "aa",
        "ī": "ee",
        "ū": "oo",
        "ē": "e",
        "ō": "o",
        "ḻ": "zh",
        "ṭ": "t",
        "ḍ": "d",
        "ṇ": "n",
        "ṉ": "n",
        "ṟ": "r",
        "ṅ": "ng",
        "ñ": "nj",
        "ṣ": "sh",
        "ś": "sh",
        "ḥ": "h",
        "ṁ": "m",
        "ṃ": "m",
    }
)


def _strip_diacritics(text: str) -> str:
    nfkd = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in nfkd if not unicodedata.combining(ch))


def convert(text: str) -> str:
    """Convert only Tamil-script runs (U+0B80-U+0BFF) to casual lowercase Tanglish."""
    def _replace(match: re.Match[str]) -> str:
        tamil_word = match.group(0)
        iso = transliterate.process("Tamil", "ISO", tamil_word)
        casual = iso.lower().translate(CASUAL_MAP)
        return _strip_diacritics(casual)

    return TAMIL_RUN_RE.sub(_replace, text)


def convert_srt(srt_path: Path, out_path: Path | None = None) -> Path:
    """Write <name>.tanglish.srt keeping numbering and timestamps identical."""
    if out_path is None:
        out_path = srt_path.with_name(f"{srt_path.stem}.tanglish.srt")

    lines = srt_path.read_text(encoding="utf-8").splitlines()
    out_lines: list[str] = []
    ts_re = re.compile(r"^\d{2}:\d{2}:\d{2},\d{3}\s*-->\s*\d{2}:\d{2}:\d{2},\d{3}$")

    for line in lines:
        stripped = line.strip()
        if not stripped or stripped.isdigit() or ts_re.match(stripped):
            out_lines.append(line)
        else:
            out_lines.append(convert(line))

    out_path.write_text("\n".join(out_lines) + ("\n" if lines else ""), encoding="utf-8")
    return out_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Convert Tamil SRT to casual Tanglish SRT.")
    ap.add_argument("srt", help="Input .srt path")
    ap.add_argument("--out", default=None, help="Optional output .srt path")
    args = ap.parse_args()
    out = convert_srt(Path(args.srt).resolve(), Path(args.out).resolve() if args.out else None)
    print(f"Saved: {out}")
