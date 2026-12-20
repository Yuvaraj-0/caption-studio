"""Pillow per-word Highlight Box renderer (with graceful fallback to ASS BorderStyle=3)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont

from backend.config import TAMIL_FONT_PATH
from word_captions import group_words_into_lines

log = logging.getLogger("pillow_box")


def _ass_bgr_to_rgb(ass_color: str) -> tuple[int, int, int]:
    cleaned = ass_color.strip().lstrip("&Hh").rstrip("&")
    if len(cleaned) >= 6:
        tail = cleaned[-6:]
        bb, gg, rr = int(tail[0:2], 16), int(tail[2:4], 16), int(tail[4:6], 16)
        return (rr, gg, bb)
    return (255, 255, 0)


def render_highlight_box_pngs(
    project: dict[str, Any],
    seq_dir: Path,
) -> Path | None:
    """Render per-word rounded highlight-box RGBA PNG sequence + concat.txt.
    Returns concat.txt Path, or None if font/Pillow shaping is unavailable (caller uses ASS BorderStyle=3 fallback).
    """
    try:
        media = project["media"]
        cs = project["caption_settings"]
        w, h = int(media["width"]), int(media["height"])
        duration = float(media["duration"])
        fontsize = int(cs.get("font_size") or max(24, int(round(h / 16.0))))
        margin_pct = float(cs.get("margin_pct", 0.12))
        lang_mode = cs.get("language_mode", "tanglish")
        base_rgb = _ass_bgr_to_rgb(cs.get("base_color", "&H00FFFFFF&"))
        hi_rgb = _ass_bgr_to_rgb(cs.get("highlight_color", "&H0000FFFF&"))

        font_path = TAMIL_FONT_PATH if Path(TAMIL_FONT_PATH).exists() else None
        if font_path is None:
            return None
        font = ImageFont.truetype(font_path, fontsize)
    except Exception as exc:
        log.warning("Pillow Highlight Box unavailable (%s); falling back to ASS BorderStyle=3.", exc)
        return None

    seq_dir.mkdir(parents=True, exist_ok=True)
    blank_png = seq_dir / "0000000.png"
    Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(blank_png)

    raw_words = project["transcription"]["words"]
    words = [
        {**wd, "word": str(wd.get("tanglish") if lang_mode == "tanglish" else wd.get("word")).strip()}
        for wd in raw_words
    ]
    lines = group_words_into_lines(words)

    concat_lines: list[str] = []
    cur_t = 0.0
    png_idx = 1
    y_center = int(h * (1.0 - margin_pct))

    for line_words in lines:
        l_end = float(line_words[-1]["end"])
        for idx, active_w in enumerate(line_words):
            s_t = float(active_w["start"])
            e_t = float(line_words[idx + 1]["start"]) if idx + 1 < len(line_words) else l_end
            if e_t <= s_t:
                e_t = max(s_t + 0.05, float(active_w["end"]))
            if s_t > cur_t + 1e-3:
                concat_lines.append(f"file '{blank_png.name}'")
                concat_lines.append(f"duration {s_t - cur_t:.6f}")

            img = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            draw = ImageDraw.Draw(img)
            tokens = [str(x["word"]) for x in line_words]
            full_str = " ".join(tokens)
            bbox = draw.textbbox((0, 0), full_str, font=font)
            total_w = bbox[2] - bbox[0]
            x = max(20, (w - total_w) // 2)
            y = y_center - fontsize // 2

            for j, tok in enumerate(tokens):
                tb = draw.textbbox((0, 0), tok, font=font)
                tw = tb[2] - tb[0]
                if j == idx:
                    pad_x, pad_y = 10, 6
                    draw.rounded_rectangle(
                        [x - pad_x, y - pad_y, x + tw + pad_x, y + fontsize + pad_y],
                        radius=10,
                        fill=(*hi_rgb, 235),
                    )
                    draw.text((x, y), tok, font=font, fill=(0, 0, 0, 255))
                else:
                    draw.text((x, y), tok, font=font, fill=(*base_rgb, 255), stroke_width=2, stroke_fill=(0, 0, 0, 255))
                sp = draw.textbbox((0, 0), " ", font=font)
                x += tw + (sp[2] - sp[0])

            png_path = seq_dir / f"{png_idx:07d}.png"
            img.save(png_path)
            png_idx += 1
            concat_lines.append(f"file '{png_path.name}'")
            concat_lines.append(f"duration {e_t - s_t:.6f}")
            cur_t = e_t

    if duration > cur_t + 1e-3:
        concat_lines.append(f"file '{blank_png.name}'")
        concat_lines.append(f"duration {duration - cur_t:.6f}")

    concat_lines.append(f"file '{blank_png.name}'")
    concat_file = seq_dir / "concat.txt"
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")
    return concat_file
