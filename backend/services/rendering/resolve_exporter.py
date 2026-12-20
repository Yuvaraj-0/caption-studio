"""Wraps resolve_export.py with explicit output paths for StorageAdapter."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from resolve_export import export_alpha_sequence, export_fcpxml


def export_project_fcpxml(
    project: dict[str, Any],
    video_path: Path,
    out_path: Path,
    cache_dir: Path,
    fcpxml_mode: str = "word",
) -> Path:
    """Write a temporary v0-compatible json in cache_dir and call resolve_export.export_fcpxml."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    cs = project["caption_settings"]
    tanglish = cs.get("language_mode", "tanglish") == "tanglish"

    tmp_json = cache_dir / f"{project['project_id']}.resolve.json"
    tmp_json.write_text(
        json.dumps(
            {
                "width": project["media"]["width"],
                "height": project["media"]["height"],
                "fps": project["media"]["fps"],
                "duration": project["media"]["duration"],
                "words": [
                    {
                        "word": w["word"],
                        "start": w["start"],
                        "end": w["end"],
                    }
                    for w in project["transcription"]["words"]
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    generated = export_fcpxml(
        video_path=video_path,
        json_path=tmp_json,
        out_dir=out_path.parent,
        tanglish=tanglish,
        fcpxml_mode=fcpxml_mode,
        font=cs.get("font", "Tamil Sangam MN"),
        color=cs.get("highlight_color", "&H0000FFFF&"),
        base=cs.get("base_color", "&H00FFFFFF&"),
        margin_pct=float(cs.get("margin_pct", 0.12)),
    )
    if generated.resolve() != out_path.resolve():
        generated.replace(out_path)
    return out_path


def export_project_alpha(
    project: dict[str, Any],
    video_path: Path,
    out_mov_path: Path,
    cache_dir: Path,
) -> Path:
    cache_dir.mkdir(parents=True, exist_ok=True)
    out_mov_path.parent.mkdir(parents=True, exist_ok=True)
    cs = project["caption_settings"]
    tanglish = cs.get("language_mode", "tanglish") == "tanglish"
    style = "fill" if cs.get("preset") == "karaoke" else "pop"

    tmp_json = cache_dir / f"{project['project_id']}.alpha.json"
    tmp_json.write_text(
        json.dumps(
            {
                "width": project["media"]["width"],
                "height": project["media"]["height"],
                "fps": project["media"]["fps"],
                "duration": project["media"]["duration"],
                "words": [
                    {"word": w["word"], "start": w["start"], "end": w["end"]}
                    for w in project["transcription"]["words"]
                ],
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )

    _, mov_path = export_alpha_sequence(
        video_path=video_path,
        json_path=tmp_json,
        out_dir=out_mov_path.parent,
        tanglish=tanglish,
        style=style,
        font=cs.get("font", "Tamil Sangam MN"),
        color=cs.get("highlight_color", "&H0000FFFF&"),
        base=cs.get("base_color", "&H00FFFFFF&"),
        margin_pct=float(cs.get("margin_pct", 0.12)),
    )
    if mov_path.resolve() != out_mov_path.resolve():
        mov_path.replace(out_mov_path)
    return out_mov_path
