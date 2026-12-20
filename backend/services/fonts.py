"""App-local font library. Projects reference immutable font assets by content."""
from __future__ import annotations

import hashlib
import io
import json
import re
from pathlib import Path

from backend.config import DATA_DIR
from backend.util import atomic, digest

FONT_DIR = DATA_DIR / "fonts"
MAX_BYTES = 8 * 1024 * 1024
FORMATS = {b"\0\1\0\0": "ttf", b"OTTO": "otf", b"wOFF": "woff", b"wOF2": "woff2"}
CUSTOM = re.compile(r"CCFont_[0-9a-f]{64}")


def inspect_font(raw: bytes) -> dict:
    from fontTools.ttLib import TTFont

    with TTFont(io.BytesIO(raw), lazy=True) as face:
        if not any(tag in face for tag in ("glyf", "CFF ", "CFF2")):
            raise ValueError("Missing outlines")
        names = face["name"]
        family = names.getBestFamilyName()
        label = names.getDebugName(4) or family
        chars = face.getBestCmap()
        if not family or not chars or not face["maxp"].numGlyphs:
            raise ValueError("Missing font metadata")
        weight = face["OS/2"].usWeightClass if "OS/2" in face else 400
        axis = next((a for a in face["fvar"].axes if a.axisTag == "wght"), None) if "fvar" in face else None
        # Keep raw metadata out of CSS, filenames, ASS and XML markup.
        def clean(s):
            return re.sub(r'[,\x00-\x1f\x7f{}\\]+', ' ', s).strip()[:90]

        return {
            "name": clean(family),
            "label": clean(label),
            "weight": max(100, min(1000, int(weight))),
            "tamil": all(ord(c) in chars for c in "தமிழ்"),
            "variable": f"{int(axis.minValue)} {int(axis.maxValue)}" if axis else None,
        }


def add_font(filename: str, raw: bytes) -> dict:
    ext = FORMATS.get(raw[:4])
    if len(raw) > MAX_BYTES:
        raise ValueError("Choose a font up to 8 MB")
    if not ext or Path(filename).suffix.lower() != "." + ext:
        raise ValueError("Choose a valid TTF, OTF, WOFF or WOFF2 font")
    if ext in ("woff", "woff2") and int.from_bytes(raw[16:20], "big") > 32 * 1024**2:
        raise ValueError("Expanded font is too large")
    key = "CCFont_" + hashlib.sha256(raw).hexdigest()
    info = FONT_DIR / (key + ".json")
    asset = FONT_DIR / key
    if info.exists() and asset.exists() and digest(asset) == key[7:]:
        return json.loads(info.read_text())
    try:
        meta = inspect_font(raw)
    except Exception as exc:
        raise ValueError("This font is damaged or unsupported. Try another file.") from exc
    meta.update(family=key, format=ext)
    atomic(asset, raw)
    atomic(info, meta)
    return meta


def font_info(key: str) -> dict:
    if not CUSTOM.fullmatch(key):
        raise ValueError("Invalid custom font ID")
    try:
        return json.loads((FONT_DIR / (key + ".json")).read_text())
    except FileNotFoundError as exc:
        raise ValueError("Custom font unavailable. Add the original font file again.") from exc


def desktop_font(family: str) -> str:
    return font_info(family)["name"] if CUSTOM.fullmatch(family) else family


def render_fonts(plan: dict) -> list[dict]:
    """Include only fonts used by the exported language, including word overrides."""
    shared = plan["overrides"]
    names = {plan["settings"]["font"]}
    for cue in plan["cues"]:
        linked = {} if cue.get("ignoreSharedStyles") else shared
        style = linked.get("per_segment", {}).get(cue["id"], {})
        names.add(cue["style"].get("font", style.get("font")))
        local = cue.get("wordStyles", {})
        # Translated and imported phrases may have styles but no timed tokens.
        tokens = cue["tokens"]
        for i in range(len(cue["text"].split())):
            word = linked.get("per_word", {}).get(tokens[i]["id"], {}) if i < len(tokens) else {}
            names.add(local.get(str(i), {}).get("font", word.get("font")))
    files = []
    for key in sorted(n for n in names if n and CUSTOM.fullmatch(n)):
        face = font_info(key)
        path = FONT_DIR / key
        if not path.is_file() or digest(path) != key[7:]:
            raise ValueError(f"Add the original font file for {face['label']} before exporting")
        files.append(face)
    return files
