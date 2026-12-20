"""Keep the output geometry in sync with the browser preview."""

import json
import math
import re

from backend.config import ROOT_DIR

FORMATS = json.loads((ROOT_DIR / "shared/formats.json").read_text())


def validate_output(options):
    if not isinstance(options, dict):
        raise ValueError("Invalid output settings")
    for key, choices in (
        ("ratio", tuple(FORMATS)),
        ("fit", ("contain", "cover")),
        ("resolution", (0, 720, 1080)),
        ("fps", (0, 24, 25, 30, 60)),
    ):
        if key in options and (
            type(options[key]) is not type(choices[0]) or options[key] not in choices
        ):
            raise ValueError("Invalid output " + key)
    for key in ("focusX", "focusY"):
        v = options.get(key, 0.5)
        if type(v) not in (int, float) or not 0 <= v <= 1:
            raise ValueError("Invalid focal point")
    color = options.get("background", "#0b0e13")
    if not isinstance(color, str) or not re.fullmatch(r"#[0-9a-fA-F]{6}", color):
        raise ValueError("Invalid frame color")


def composition(media, options):
    validate_output(options)
    width, height = media["width"], media["height"]
    ratio = options.get("ratio", "source")
    edge = options.get("resolution") or min(width, height)
    x, y = (width, height) if ratio == "source" else map(int, ratio.split(":"))
    if ratio == "source" and not options.get("resolution"):
        return media

    def even(n):
        return max(2, 2 * math.floor(n / 2 + 0.5))

    w, h = even(x * edge / min(x, y)), even(y * edge / min(x, y))
    if max(w, h) > 8192 or w * h > 34_000_000:
        raise ValueError("Select a smaller export resolution")
    return {**media, "width": w, "height": h, "designEdge": min(width, height)}


def frame_filter(media, options):
    """Apply crop or padding before painting captions. All values are validated."""
    validate_output(options)
    w, h = media["width"], media["height"]
    x, y = options.get("focusX", 0.5), options.get("focusY", 0.5)
    if options.get("fit") == "cover":
        chain = f"scale={w}:{h}:force_original_aspect_ratio=increase:force_divisible_by=2,crop={w}:{h}:(iw-ow)*{x:.6f}:(ih-oh)*{y:.6f}"
    elif "designEdge" in media:
        color = options.get("background", "#0b0e13")[1:]
        chain = f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2,pad={w}:{h}:(ow-iw)*{x:.6f}:(oh-ih)*{y:.6f}:color=0x{color}"
    else:
        chain = f"scale={w}:{h}"
    chain += ",setsar=1,setpts=PTS-STARTPTS"
    if options.get("fps"):
        chain += f",fps={options['fps']}"
    return chain
