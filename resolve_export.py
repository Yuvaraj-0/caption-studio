#!/usr/bin/env python3
"""DaVinci Resolve export: editable FCPXML 1.10 titles + real-alpha PNG/ProRes 4444 overlay."""

from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import urllib.parse
import xml.etree.ElementTree as ET
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np

from tanglish_srt import convert as to_tanglish
from word_captions import build_ass, group_words_into_lines

FFMPEG_FULL_BIN = "/opt/homebrew/opt/ffmpeg-full/bin"
if FFMPEG_FULL_BIN not in os.environ.get("PATH", ""):
    os.environ["PATH"] = f"{FFMPEG_FULL_BIN}:{os.environ.get('PATH', '')}"


def ass_bgr_to_rgba_str(ass_color: str) -> str:
    """Convert ASS &HAABBGGRR& or &HBBGGRR& to FCPXML 'R G B A' floats."""
    cleaned = ass_color.strip().lstrip("&Hh").rstrip("&")
    if len(cleaned) == 6:
        aa = 0
        bb, gg, rr = int(cleaned[0:2], 16), int(cleaned[2:4], 16), int(cleaned[4:6], 16)
    elif len(cleaned) == 8:
        aa = int(cleaned[0:2], 16)
        bb, gg, rr = int(cleaned[2:4], 16), int(cleaned[4:6], 16), int(cleaned[6:8], 16)
    else:
        return "1 1 1 1"
    alpha = 1.0 - (aa / 255.0)
    return f"{rr / 255.0:.4f} {gg / 255.0:.4f} {bb / 255.0:.4f} {alpha:.4f}"


def fps_to_frame_duration(fps: float) -> Fraction:
    """Map fps to exact rational frameDuration (e.g. 25 -> 1/25, 29.97 -> 1001/30000)."""
    if abs(fps - 23.976) < 0.02:
        return Fraction(1001, 24000)
    if abs(fps - 29.97) < 0.02:
        return Fraction(1001, 30000)
    if abs(fps - 59.94) < 0.02:
        return Fraction(1001, 60000)
    if abs(fps - round(fps)) < 0.01:
        return Fraction(1, int(round(fps)))
    return Fraction(1000, int(round(fps * 1000)))


def sec_to_frames(sec: float, frame_dur: Fraction) -> int:
    return max(0, int(round(sec / float(frame_dur))))


def frames_to_fcpxml_time(frames: int, frame_dur: Fraction) -> str:
    if frames == 0:
        return "0s"
    t = frames * frame_dur
    return f"{t.numerator}/{t.denominator}s"


def _file_url(path: Path) -> str:
    return "file://" + urllib.parse.quote(str(path.resolve()), safe="/:")


def _format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def ensure_srt(
    video_path: Path,
    data: dict[str, Any],
    tanglish: bool,
    out_dir: Path,
) -> Path:
    """Reuse existing SRT next to video if present, else write from json subtitles."""
    suffix = ".tanglish.srt" if tanglish else ".srt"
    existing = video_path.with_name(f"{video_path.stem}{suffix}")
    target = out_dir / f"{video_path.stem}{suffix}"

    if existing.exists():
        if existing.resolve() != target.resolve():
            target.write_text(existing.read_text(encoding="utf-8"), encoding="utf-8")
        return target

    subs = data.get("subtitles", [])
    lines: list[str] = []
    for idx, s in enumerate(subs, start=1):
        txt = to_tanglish(str(s["text"])) if tanglish else str(s["text"])
        lines.append(
            f"{idx}\n{_format_srt_time(float(s['start']))} --> {_format_srt_time(float(s['end']))}\n{txt}\n"
        )
    target.write_text("\n".join(lines), encoding="utf-8")
    return target


def export_fcpxml(
    video_path: Path,
    json_path: Path,
    out_dir: Path,
    tanglish: bool = True,
    fcpxml_mode: str = "word",
    font: str = "Tamil Sangam MN",
    color: str = "&H0000FFFF&",
    base: str = "&H00FFFFFF&",
    margin_pct: float = 0.12,
) -> Path:
    """Write FCPXML 1.10 with V1 video+audio and V2 editable <title> elements."""
    data = json.loads(json_path.read_text(encoding="utf-8"))
    words = list(data.get("words", []))
    width = int(data.get("width") or 1080)
    height = int(data.get("height") or 1920)
    fps = float(data.get("fps") or 30.0)
    duration = float(data.get("duration") or (words[-1]["end"] + 0.5 if words else 1.0))

    if tanglish:
        words = [{**w, "word": to_tanglish(str(w["word"]))} for w in words]

    frame_dur = fps_to_frame_duration(fps)
    total_frames = max(1, sec_to_frames(duration, frame_dur))
    total_dur_str = frames_to_fcpxml_time(total_frames, frame_dur)
    frame_dur_str = f"{frame_dur.numerator}/{frame_dur.denominator}s"

    base_rgba = ass_bgr_to_rgba_str(base)
    hi_rgba = ass_bgr_to_rgba_str(color)
    base_size = max(24, int(round(height / 16.0)))
    hi_size = int(round(base_size * 1.18))
    # Bottom-center vertical offset in FCPXML (% of height from center, negative = down)
    y_pos = round(-(0.5 - margin_pct) * 100.0, 2)

    fcpxml = ET.Element("fcpxml", version="1.10")
    resources = ET.SubElement(fcpxml, "resources")
    ET.SubElement(
        resources,
        "format",
        id="r1",
        name=f"FFVideoFormat{width}x{height}p{int(round(fps))}",
        frameDuration=frame_dur_str,
        width=str(width),
        height=str(height),
    )
    ET.SubElement(
        resources,
        "asset",
        id="r2",
        name=video_path.name,
        src=_file_url(video_path),
        start="0s",
        duration=total_dur_str,
        hasVideo="1",
        hasAudio="1",
        format="r1",
    )
    ET.SubElement(
        resources,
        "effect",
        id="r3",
        name="Basic Title",
        uid=".../Titles.localized/Bumper:Opener.localized/Basic Title.localized/Basic Title.moti",
    )

    library = ET.SubElement(fcpxml, "library")
    event = ET.SubElement(library, "event", name="Reel Captions")
    project = ET.SubElement(event, "project", name=video_path.stem)
    sequence = ET.SubElement(project, "sequence", format="r1", duration=total_dur_str, tcStart="0s", tcFormat="NDF")
    spine = ET.SubElement(sequence, "spine")

    asset_clip = ET.SubElement(
        spine,
        "asset-clip",
        ref="r2",
        offset="0s",
        name=video_path.name,
        duration=total_dur_str,
        start="0s",
        format="r1",
    )

    lines = data.get('caption_groups') or group_words_into_lines(words)
    title_spans: list[tuple[int, int, list[tuple[str, bool]]]] = []

    if fcpxml_mode == "line":
        for line_words in lines:
            s_f = sec_to_frames(float(line_words[0]["start"]), frame_dur)
            e_f = sec_to_frames(float(line_words[-1]["end"]), frame_dur)
            if e_f <= s_f:
                e_f = s_f + 1
            runs = [(" ".join(str(w["word"]).strip() for w in line_words), False)]
            title_spans.append((s_f, e_f, runs))
    else:
        for line_words in lines:
            l_end_f = sec_to_frames(float(line_words[-1]["end"]), frame_dur)
            for idx, active_w in enumerate(line_words):
                s_f = sec_to_frames(float(active_w["start"]), frame_dur)
                e_f = (
                    sec_to_frames(float(line_words[idx + 1]["start"]), frame_dur)
                    if idx + 1 < len(line_words)
                    else l_end_f
                )
                if e_f <= s_f:
                    e_f = max(s_f + 1, sec_to_frames(float(active_w["end"]), frame_dur))
                runs = []
                for j, w in enumerate(line_words):
                    txt = str(w["word"]).strip()
                    prefix = " " if j > 0 else ""
                    runs.append((prefix + txt, j == idx))
                title_spans.append((s_f, e_f, runs))

    # Clamp to timeline duration and prevent any overlap on lane 1
    prev_end_f = 0
    valid_titles = 0
    for idx, (s_f, e_f, runs) in enumerate(title_spans, start=1):
        s_f = max(s_f, prev_end_f)
        if s_f >= total_frames:
            break
        e_f = min(e_f, total_frames)
        if e_f <= s_f:
            continue
        prev_end_f = e_f
        valid_titles += 1

        title_el = ET.SubElement(
            asset_clip,
            "title",
            ref="r3",
            lane="1",
            offset=frames_to_fcpxml_time(s_f, frame_dur),
            name=f"Caption {idx}",
            start="0s",
            duration=frames_to_fcpxml_time(e_f - s_f, frame_dur),
        )
        ET.SubElement(title_el, "param", name="Position", key="9999/999166631/999166633/1/100/101", value=f"0 {y_pos}")
        ET.SubElement(title_el, "param", name="Alignment", key="9999/999166631/999166633/2/354/999169573/401", value="1 (Center)")

        text_el = ET.SubElement(title_el, "text")
        for r_idx, (run_txt, is_hi) in enumerate(runs, start=1):
            style_id = f"ts_{idx}_{r_idx}"
            ts_el = ET.SubElement(text_el, "text-style", ref=style_id)
            ts_el.text = run_txt

            ts_def = ET.SubElement(title_el, "text-style-def", id=style_id)
            ET.SubElement(
                ts_def,
                "text-style",
                font=font,
                fontSize=str(hi_size if is_hi else base_size),
                bold="1",
                fontColor=hi_rgba if is_hi else base_rgba,
                strokeColor="0 0 0 1",
                strokeWidth="-2",
                shadowColor="0 0 0 0.75",
                shadowOffset="2 315",
                alignment="center",
            )

    suffix = ".tanglish.fcpxml" if tanglish else ".fcpxml"
    out_path = out_dir / f"{video_path.stem}{suffix}"
    tree = ET.ElementTree(fcpxml)
    ET.indent(tree, space="  ")
    tree.write(out_path, encoding="utf-8", xml_declaration=True)

    # Validate well-formed XML and non-overlapping titles on lane 1
    parsed = ET.parse(out_path)
    lane1_titles = parsed.findall(".//title[@lane='1']")
    print(
        f"[FCPXML] {out_path.name}: {len(lane1_titles)} titles | "
        f"duration={duration:.2f}s | fps={fps} | XML valid"
    )
    return out_path


def _render_ass_frame_raw(ass_dir: Path, ass_name: str, w: int, h: int, bg: str, t: float) -> np.ndarray:
    """Render a single ASS frame at timestamp t on solid `bg` ('black' or 'white') as RGB uint8."""
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "lavfi",
        "-i",
        f"color=c={bg}:s={w}x{h}:r=30:d=0.1",
        "-vf",
        f"setpts=PTS+{t:.4f}/TB,ass={ass_name},format=rgb24",
        "-frames:v",
        "1",
        "-f",
        "rawvideo",
        "-",
    ]
    res = subprocess.run(cmd, cwd=str(ass_dir), capture_output=True)
    if res.returncode != 0 or len(res.stdout) != w * h * 3:
        raise RuntimeError(f"ffmpeg frame render failed at t={t}: {res.stderr.decode(errors='ignore')}")
    return np.frombuffer(res.stdout, dtype=np.uint8).reshape((h, w, 3))


def export_alpha_sequence(
    video_path: Path,
    json_path: Path,
    out_dir: Path,
    tanglish: bool = True,
    style: str = "pop",
    font: str = "Tamil Sangam MN",
    color: str = "&H0000FFFF&",
    base: str = "&H00FFFFFF&",
    margin_pct: float = 0.12,
) -> tuple[Path, Path]:
    """Double-render (black + white) with libass to compute true RGBA PNGs + ProRes 4444 .mov."""
    from PIL import Image

    suffix = ".tanglish" if tanglish else ""
    ass_path = out_dir / f"{video_path.stem}{suffix}.ass"
    _, meta = build_ass(
        json_path,
        ass_path,
        style=style,
        tanglish=tanglish,
        font=font,
        color=color,
        base=base,
        margin_pct=margin_pct,
    )
    w, h, fps, dur = meta["width"], meta["height"], meta["fps"], meta["duration"]

    # Parse Dialogue start/end times to render only when caption state changes
    intervals: list[tuple[float, float]] = []
    for ln in ass_path.read_text(encoding="utf-8").splitlines():
        if ln.startswith("Dialogue:"):
            parts = ln.split(",", 9)
            s_t = _parse_ass_time(parts[1])
            e_t = _parse_ass_time(parts[2])
            if e_t > s_t:
                intervals.append((s_t, e_t))

    boundaries = sorted({0.0, dur} | {t for iv in intervals for t in iv if 0.0 <= t <= dur})
    seq_dir = out_dir / f"{video_path.stem}{suffix}.alpha"
    seq_dir.mkdir(parents=True, exist_ok=True)

    blank_png = seq_dir / "0000000.png"
    Image.new("RGBA", (w, h), (0, 0, 0, 0)).save(blank_png)

    concat_lines: list[str] = []
    png_idx = 1
    for i in range(len(boundaries) - 1):
        t0, t1 = boundaries[i], boundaries[i + 1]
        seg_dur = t1 - t0
        if seg_dur <= 1e-4:
            continue
        mid_t = (t0 + t1) / 2.0
        active = any(s <= mid_t <= e for s, e in intervals)
        if not active:
            png_path = blank_png
        else:
            b_rgb = _render_ass_frame_raw(out_dir, ass_path.name, w, h, "black", mid_t).astype(np.float32)
            w_rgb = _render_ass_frame_raw(out_dir, ass_path.name, w, h, "white", mid_t).astype(np.float32)
            alpha_f = np.clip(1.0 - np.mean((w_rgb - b_rgb) / 255.0, axis=2), 0.0, 1.0)
            alpha_f[alpha_f < 0.02] = 0.0
            rgb_f = np.zeros_like(b_rgb)
            mask = alpha_f > (1.0 / 255.0)
            rgb_f[mask] = np.clip(b_rgb[mask] / alpha_f[mask, None], 0.0, 255.0)
            rgba = np.dstack([rgb_f, alpha_f * 255.0]).astype(np.uint8)
            png_path = seq_dir / f"{png_idx:07d}.png"
            Image.fromarray(rgba, mode="RGBA").save(png_path)
            png_idx += 1

        concat_lines.append(f"file '{png_path.name}'")
        concat_lines.append(f"duration {seg_dur:.6f}")

    concat_lines.append(f"file '{blank_png.name}'")
    concat_file = seq_dir / "concat.txt"
    concat_file.write_text("\n".join(concat_lines) + "\n", encoding="utf-8")

    mov_path = out_dir / f"{video_path.stem}{suffix}.alpha.mov"
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-f",
        "concat",
        "-safe",
        "0",
        "-i",
        str(concat_file),
        "-vf",
        f"fps={fps},format=yuva444p10le",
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
        str(mov_path),
    ]
    subprocess.run(cmd, check=True)
    _verify_alpha_corner(mov_path, meta["first_caption_time"], w, h)
    return seq_dir, mov_path


def _parse_ass_time(ts: str) -> float:
    h, m, s_cs = ts.strip().split(":")
    s, cs = s_cs.split(".")
    return int(h) * 3600 + int(m) * 60 + int(s) + int(cs) / 100.0


def _verify_alpha_corner(mov_path: Path, sample_time: float, w: int, h: int) -> bool:
    with tempfile.TemporaryDirectory(prefix="alpha_verify_") as tmp:
        raw_path = Path(tmp) / "alpha.gray"
        cmd = [
            "ffmpeg",
            "-y",
            "-v",
            "error",
            "-ss",
            f"{sample_time:.3f}",
            "-i",
            str(mov_path),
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
            print("Alpha check: FAIL (could not extract alpha frame)")
            return False
        arr = np.frombuffer(raw_path.read_bytes(), dtype=np.uint8).reshape((h, w))
        min_v, max_v = int(arr.min()), int(arr.max())
        corner_v = int(arr[0, 0])
        if min_v == max_v or corner_v != 0:
            print(f"Alpha check: FAIL (min={min_v}, max={max_v}, corner={corner_v})")
            return False
        print(f"Alpha check: PASS (min={min_v}, max={max_v}, corner={corner_v})")
        return True
