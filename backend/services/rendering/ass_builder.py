"""Portable ASS approximations. Full artwork is composited by the shared canvas."""

from word_captions import _ass_time, _esc_ass


def bgr(color):
    if color.startswith("&H"):
        return color
    raw = bytes.fromhex(color.lstrip("#"))
    if len(raw) != 3:
        raise ValueError("Invalid color")
    return "&H00" + raw[::-1].hex().upper() + "&"


def runs(cue):
    if cue["timing"] in ("phrase-only", "estimated") or not cue["tokens"]:
        return [dict(text=cue["text"], start=cue["start"], end=cue["end"])]
    return cue["tokens"]


def karaoke(cue):
    parts = []
    cursor = round(cue["start"] * 100)
    for word in runs(cue):
        start, end = round(word["start"] * 100), round(word["end"] * 100)
        if start > cursor:
            parts.append("{\\k" + str(start - cursor) + "}\\h")
        elif parts:
            parts.append(" ")
        parts.append(
            "{\\kf"
            + str(max(1, end - max(start, cursor)))
            + "}"
            + _esc_ass(word["text"]).replace("\n", r"\N")
        )
        cursor = end
    return "".join(parts)


def build_ass_from_project(p, path):
    cs = p["caption_settings"]
    media = p["media"]
    cues = p["tracks"][cs["language_mode"]]
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {media["width"]}
PlayResY: {media["height"]}
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Default,{cs["font"]},{int(cs["font_size"])},{bgr(cs["highlight_color"])},{bgr(cs["base_color"])},&H00101010,&H88000000,-1,0,0,0,100,100,0,0,1,2,1,2,40,40,{int(media["height"] * cs["margin_pct"])},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = []
    for c in cues:
        s = {**cs, **c["style"]}
        if s["preset"] in ("karaoke", "aurora_sweep") and not s.get("reduceMotion"):
            text = karaoke(c)
        else:
            text = (
                "{\\c"
                + bgr(s["base_color"])
                + "}"
                + _esc_ass(c["text"]).replace("\n", r"\N")
            )
            if s["preset"] in (
                "pearl_fade",
                "clean_minimal",
                "ivory_cinema",
            ) and not s.get("reduceMotion"):
                text = r"{\fad(100,100)}" + text
        lines.append(
            f"Dialogue: 0,{_ass_time(c['start'])},{_ass_time(c['end'])},Default,,0,0,0,,{text}"
        )
    path.write_text(header + "\n".join(lines) + "\n", encoding="utf-8")
    return path, {"dialogue_count": len(lines)}
