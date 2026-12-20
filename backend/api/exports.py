"""Synchronous text/FCPXML exports and rendered file downloads."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, Response

from backend.services.rendering.ass_builder import build_ass_from_project

router = APIRouter(prefix="/api/exports", tags=["exports"])


@router.post("/{project_id}/text")
async def export_text(
    project_id: str, body: dict[str, Any], request: Request
) -> Response:
    import tempfile

    from backend.services.fonts import desktop_font
    from backend.services.projects.store import select, subtitles
    from backend.services.rendering.ass_builder import bgr, runs
    from backend.util import atomic
    from resolve_export import export_fcpxml

    fmt = body.get("format", "srt")
    if fmt not in ("srt", "vtt", "json", "ass", "fcpxml"):
        raise ValueError("Unsupported export")
    storage = request.app.state.storage
    p = request.app.state.store.load(project_id)
    cues = select(p, body)
    cs = p["caption_settings"]
    if fmt in ("ass", "fcpxml"):
        cs["font"] = desktop_font(cs["font"])
    filename = f"{project_id}.{cs['language_mode']}.r{p['revision']}.{fmt}"
    dest = storage.render_path(project_id, filename)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        target = Path(tmp) / filename
        if fmt in ("srt", "vtt"):
            target.write_text(subtitles(cues, fmt == "vtt"), encoding="utf-8")
        elif fmt == "json":
            atomic(target, p)
        elif fmt == "ass":
            build_ass_from_project(p, target)
        else:
            mode = body.get("fcpxml_mode", "line")
            groups = [
                [
                    dict(word=t["text"], start=t["start"], end=t["end"])
                    for t in (runs(c) if mode == "word" else [c])
                ]
                for c in cues
            ]
            src = Path(tmp) / "titles.json"
            atomic(
                src,
                {
                    **p["media"],
                    "caption_groups": groups,
                    "words": [w for g in groups for w in g],
                },
            )
            target = export_fcpxml(
                storage.get_upload_path(p["media"]["path"]),
                src,
                Path(tmp),
                tanglish=False,
                fcpxml_mode=mode,
                font=cs["font"],
                color=bgr(cs["highlight_color"]),
                base=bgr(cs["base_color"]),
                margin_pct=cs["margin_pct"],
            )
        target.replace(dest)
    return FileResponse(dest, filename=filename)


@router.get("/{project_id}/download/{filename}")
async def download_render(
    project_id: str, filename: str, request: Request
) -> FileResponse:
    p = request.app.state.storage.render_path(project_id, filename)
    if not p.exists():
        raise HTTPException(status_code=404, detail="Rendered file not found")
    return FileResponse(p, filename=p.name)
