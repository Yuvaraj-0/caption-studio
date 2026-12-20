"""Versioned local caption documents. Recognition is immutable after creation."""

from __future__ import annotations

import json
import re
from copy import deepcopy
from datetime import datetime, timezone
from threading import RLock
from typing import Any

from backend.config import PRESET_DEFAULTS, PRESET_IDS
from backend.services.projects.memory import recall
from backend.services.rendering.composition import validate_output
from backend.services.transcription.mlx_engine import phrases
from backend.services.transcription.polish import polish
from backend.services.transcription.routing import ROUTES
from backend.services.transcription.tracks import LANGUAGES, roman
from backend.util import atomic, identifier


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_vtt_time(seconds: float) -> str:
    return format_srt_time(seconds).replace(",", ".")


class Conflict(ValueError):
    pass


def color(s):
    if s.startswith("&H"):
        bgr = s.rstrip("&")[-6:]
        return "#" + bgr[4:] + bgr[2:4] + bgr[:2]
    return s


def settings(media, lang):
    return dict(
        **PRESET_DEFAULTS["ion_rail"],
        preset="ion_rail",
        language_mode=lang,
        font_size=round(min(media["width"], media["height"]) * 0.061),
        margin_pct=0.18 if media["height"] > media["width"] else 0.08,
    )


def build_tracks(p, display=None):
    words = p["transcription"]["words"] if display is None else display
    original = (
        "tamil" if any(re.search("[஀-௿]", w["word"]) for w in words) else "english"
    )
    if p.get("analysis", {}).get("mode") == "translit":
        original = "tanglish"
    p["source_track"] = original
    p["tracks"] = {l: [] for l in LANGUAGES}
    groups = {}
    for w in words:
        groups.setdefault(w["segment_id"], []).append(w)
    for wid, group in groups.items():
        for track, items in p["tracks"].items():
            translation = track != original and not (
                track == "tanglish" and original == "tamil"
            )
            ts = (
                []
                if translation
                else [
                    dict(
                        id=w["id"],
                        text=(w.get("romanized") or w["tanglish"])
                        if track == "tanglish"
                        else w["word"],
                        start=w["start"],
                        end=w["end"],
                    )
                    for w in group
                ]
            )
            timing = (
                "phrase-only"
                if translation or any(w.get("timing") == "phrase-only" for w in group)
                else (
                    "estimated"
                    if any(w.get("timing") == "estimated" for w in group)
                    else "provider"
                )
            )
            flags = sorted(
                {f for w in group for f in w.get("flags", []) if f != "phrase-only"}
            )
            items.append(
                dict(
                    id=wid,
                    refs=list(
                        dict.fromkeys(
                            ref for w in group for ref in w.get("refs", [w["id"]])
                        )
                    ),
                    text=" ".join(t["text"] for t in ts),
                    start=group[0]["start"],
                    end=group[-1]["end"],
                    tokens=ts,
                    timing=timing,
                    locked=False,
                    review=["Translation needed"] if translation else flags,
                    style={},
                )
            )
    if (
        p["caption_settings"]["language_mode"] == "tamil"
        and original == "english"
        and p.get("schema_version") == "1.0"
    ):
        p["caption_settings"]["language_mode"] = "english"
    p["original"] = deepcopy(p["transcription"])
    p["revision"] = 0
    p["schema_version"] = "2.0"
    p["glossary"] = {}
    p["favorites"] = []
    p["styles"] = {l: dict(p["caption_settings"], language_mode=l) for l in LANGUAGES}


def check_style(style):
    if not isinstance(style, dict):
        raise ValueError("Invalid caption style")
    if "font" in style and (
        not isinstance(style["font"], str) or not re.fullmatch(r"[\w .-]{1,90}", style["font"])
    ):
        raise ValueError("Invalid font")
    if style.get("preset", "ion_rail") not in PRESET_IDS:
        raise ValueError("Invalid style")
    limits = {
        "font_size": (1, 2000),
        "margin_pct": (0, 0.9),
        "weight": (100, 1000),
        "offsetX": (-16384, 16384),
        "offsetY": (-16384, 16384),
        "stroke": (0, 20),
        "speed": (0.1, 5),
        "opacity": (0, 1),
        "safeWidth": (0.3, 1),
        "shadow": (0, 100),
        "radius": (0, 150),
        "leading": (1, 3),
        "x": (0, 1),
        "intensity": (0, 3),
        "scale": (10, 250),
        "emojiScale": (0.5, 2),
    }
    for k, (a, b) in limits.items():
        if k in style and (
            type(style[k]) not in (int, float) or not a <= style[k] <= b
        ):
            raise ValueError("Invalid " + k)
    for k, options in (
        ("entrance", ("preset", "pop", "rise", "fade", "bounce")),
        ("emojiMotion", ("still", "pop", "float", "swing")),
        ("emojiPosition", ("above", "below")),
    ):
        if k in style and style[k] not in options:
            raise ValueError("Invalid " + k)
    for k in ("autoEmoji", "autoEmphasis", "caps", "activeColor", "emphasize"):
        if k in style and type(style[k]) is not bool:
            raise ValueError("Invalid " + k)
    if "pageWords" in style and (
        type(style["pageWords"]) is not int or not 0 <= style["pageWords"] <= 8
    ):
        raise ValueError("Invalid caption word count")
    for k in ("base_color", "highlight_color", "background"):
        if k in style and not re.fullmatch(
            r"(?:#[a-fA-F0-9]{6}|&H[a-fA-F0-9]{6,8}&)", style[k]
        ):
            raise ValueError("Invalid color")


def validate(p):
    identifier(p["project_id"])
    validate_output(p.get("export_settings", {}))
    if (
        not isinstance(p["project_name"], str)
        or p["source_track"] not in LANGUAGES
        or type(p["revision"]) is not int
        or p["revision"] < 0
        or not isinstance(p["analysis"], dict)
        or not isinstance(p["favorites"], list)
        or not isinstance(p["custom_presets"], list)
        or not isinstance(p["style_overrides"], dict)
        or not all(isinstance(v, str) for v in p["glossary"].values())
    ):
        raise ValueError("Invalid project fields")
    source_ids = {identifier(w["id"]) for w in p["original"]["words"]}
    if len(source_ids) != len(p["original"]["words"]):
        raise ValueError("Duplicate word ID")
    if p["schema_version"] != "2.0" or set(p["tracks"]) != set(LANGUAGES):
        raise ValueError("Invalid project schema")
    if set(p["styles"]) != set(LANGUAGES) or any(
        l != s["language_mode"] for l, s in p["styles"].items()
    ):
        raise ValueError("Invalid track settings")
    for cs in [p["caption_settings"], *p["styles"].values()]:
        check_style(cs)
        if not {
            "font",
            "font_size",
            "base_color",
            "highlight_color",
            "margin_pct",
        }.issubset(cs):
            raise ValueError("Incomplete caption style")
        if cs["preset"] not in PRESET_IDS or cs["language_mode"] not in LANGUAGES:
            raise ValueError("Unknown style or track")
    for cues in p["tracks"].values():
        seen = set()
        last = 0
        for cue in cues:
            if "emoji" in cue and (
                not isinstance(cue["emoji"], str) or len(cue["emoji"]) > 16
            ):
                raise ValueError("Invalid emoji")
            key = identifier(cue["id"])
            if (
                key in seen
                or not last
                <= cue["start"]
                < cue["end"]
                <= p["media"]["duration"] + 0.001
            ):
                raise ValueError(f"Check cue times or duplicate ID at {key}")
            check_style(cue["style"])
            if type(cue.get("ignoreSharedStyles", False)) is not bool:
                raise ValueError("Invalid cue style inheritance")
            for override in cue.get("wordStyles", {}).values():
                check_style(override)
            if cue["timing"] not in {
                "provider",
                "estimated",
                "manual",
                "phrase-only",
                "aligned",
            }:
                raise ValueError("Invalid timing source")
            if any(
                not 0 <= t["start"] < t["end"] <= p["media"]["duration"] + 0.001
                for t in cue["tokens"]
            ):
                raise ValueError("Invalid word timing")
            for token in cue["tokens"]:
                if "spoken" in token and (
                    not isinstance(token["spoken"], list)
                    or not 1 <= len(token["spoken"]) <= 16
                    or not all(
                        isinstance(s, str) and 0 < len(s) <= 256
                        for s in token["spoken"]
                    )
                ):
                    raise ValueError("Invalid spoken word group")
            if (
                not isinstance(cue["text"], str)
                or not isinstance(cue["refs"], list)
                or not set(cue["refs"]).issubset(source_ids)
                or type(cue["locked"]) is not bool
                or not isinstance(cue["review"], list)
                or not all(isinstance(v, str) for v in cue["review"])
            ):
                raise ValueError("Invalid cue")
            seen.add(key)
            last = cue["end"]


def select(p, body):
    if body.get("revision", p["revision"]) != p["revision"]:
        raise Conflict("Project changed. Reload before exporting.")
    track = body.get("track", p["caption_settings"]["language_mode"])
    if "tanglish" in body and "track" not in body:
        track = "tanglish" if body["tanglish"] else "tamil"
    if track not in LANGUAGES:
        raise ValueError("Invalid track")
    p["caption_settings"] = p["styles"][track]
    cues = p["tracks"][track]
    if body.get("format") != "json" and (
        not cues or any(not c["text"].strip() for c in cues)
    ):
        raise ValueError("Fill or import missing subtitles before exporting this track")
    return cues


class ProjectStore:
    def __init__(self, storage):
        self.storage = storage
        self.lock = RLock()

    def create_from_transcription(
        self,
        project_id,
        project_name,
        media_rel_path,
        width,
        height,
        fps,
        duration,
        model,
        language,
        raw_words,
        raw_subtitles,
        details=None,
        save=True,
    ):
        details = details or {}
        media = dict(
            path=media_rel_path, width=width, height=height, fps=fps, duration=duration
        )
        media.update(details.get("media", {}))
        words = deepcopy(raw_words)
        if not words:
            words = [
                dict(
                    word=s["text"], start=s["start"], end=s["end"], timing="phrase-only"
                )
                for s in raw_subtitles
            ]
        for i, w in enumerate(words):
            w.setdefault("id", f"w_{i:06}")
            w.setdefault("timing", "provider")
            w.setdefault("tanglish", roman(w["word"]))
        segments = phrases(words)
        for s in segments:
            s["tanglish_text"] = roman(s["text"])
        now = _utc_now()
        p = dict(
            project_id=project_id,
            project_name=project_name,
            media=media,
            created_at=now,
            updated_at=now,
            transcription=dict(
                model=model, language=language, words=words, segments=segments
            ),
            analysis=details,
            caption_settings=settings(media, "tanglish"),
            custom_presets=[],
            export_settings={},
            style_overrides={"per_segment": {}, "per_word": {}},
        )
        display = None
        if details.get("enhanced"):
            display, corrections = polish(words, details["engine"])
            p["analysis"]["corrections"] = corrections
        build_tracks(p, display)
        recall(p)
        track = "english" if p["source_track"] == "english" else "tanglish"
        if p["source_track"] == "tamil" and language in ROUTES:
            track = ROUTES[language]["track"] if language in ("ta", "mixed") else track
        p["caption_settings"] = p["styles"][track]
        if not save:
            return p
        return self.save_new(p)

    def save_new(self, p):
        """Publish a fully prepared upload without replacing a concurrent project."""
        with self.lock:
            if self.storage.project_path(p["project_id"]).exists():
                raise Conflict(
                    "Project already exists. Use a new project to preserve edits."
                )
            return self.save(p)

    def load(self, project_id):
        with self.lock:
            path = self.storage.project_path(project_id)
            raw = path.read_bytes()
            p = json.loads(raw)
            version = p.get("schema_version")
            if version == "2.0":
                if p.get("project_id") != project_id:
                    raise ValueError("Mismatched project ID")
                validate(p)
                return p
            if version not in (None, "0", "0.0", "1.0"):
                raise ValueError("Unsupported schema version")
            if version != "1.0":
                if "words" not in p and "subtitles" not in p:
                    raise ValueError("Unknown document")
                p = self.create_from_transcription(
                    project_id,
                    project_id,
                    f"uploads/{project_id}.mov",
                    p.get("width", 1080),
                    p.get("height", 1920),
                    p.get("fps", 30),
                    p.get("duration")
                    or max(
                        (w["end"] for w in p.get("words") or p.get("subtitles", [])),
                        default=0,
                    ),
                    p.get("model", "legacy"),
                    "auto",
                    p.get("words", []),
                    p.get("subtitles", []),
                    save=False,
                )
            else:
                if p["project_id"] != project_id:
                    raise ValueError("Mismatched project ID")
                p["analysis"] = {}
                cs = p["caption_settings"]
                for k in ("base_color", "highlight_color"):
                    cs[k] = color(cs[k])
                p.setdefault("custom_presets", [])
                p.setdefault("style_overrides", dict(per_word={}, per_segment={}))
                build_tracks(p)
            validate(p)
            return p

    def list_projects(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for p in self.storage.list_project_paths():
            try:
                proj = self.load(p.stem)
                out.append(
                    {
                        "project_id": proj["project_id"],
                        "project_name": proj["project_name"],
                        "duration": proj["media"]["duration"],
                        "preset": proj["caption_settings"]["preset"],
                        "updated_at": proj["updated_at"],
                    }
                )
            except Exception:
                continue
        return out

    def delete_project(self, project_id: str) -> None:
        """Delete project JSON, renders, cache, and unreferenced upload."""
        import shutil

        from backend.config import CACHE_DIR, RENDERS_DIR

        proj = self.load(project_id)
        media_rel = proj.get("media", {}).get("path", "")

        proj_file = self.storage.project_path(project_id)
        if proj_file.exists():
            proj_file.unlink()

        for folder in (RENDERS_DIR / project_id, CACHE_DIR / project_id):
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)

        # Delete uploaded video only if no other project references it
        if media_rel:
            still_used = False
            for other_path in self.storage.list_project_paths():
                try:
                    other = json.loads(other_path.read_text(encoding="utf-8"))
                    if other.get("media", {}).get("path") == media_rel:
                        still_used = True
                        break
                except Exception:
                    continue
            if not still_used:
                up = self.storage.get_upload_path(media_rel)
                if up.exists() and up.is_file():
                    up.unlink()

    def save(self, p):
        validate(p)
        path = self.storage.project_path(p["project_id"])
        if path.exists():
            old = path.read_bytes()
            if json.loads(old).get("schema_version") != "2.0":
                backup = path.with_suffix(".before-v2.bak")
                if not backup.exists():
                    atomic(backup, old)
        p["updated_at"] = _utc_now()
        atomic(path, p)
        return p

    def apply_patch(self, project_id, patch):
        with self.lock:
            p = self.load(project_id)
            if patch.get("revision", p["revision"]) != p["revision"]:
                raise Conflict("Newer project revision exists. Reload to compare.")
            for field in (
                "project_name",
                "custom_presets",
                "favorites",
                "glossary",
                "export_settings",
                "styles",
                "tracks",
            ):
                if field in patch:
                    p[field] = patch[field]
            cs = patch.get("caption_settings", {})
            track = cs.get("language_mode", p["caption_settings"]["language_mode"])
            if track not in LANGUAGES:
                raise ValueError("Unknown track")
            p["styles"][track].update(cs)
            p["caption_settings"] = p["styles"][track]
            for k, v in patch.get("style_overrides", {}).items():
                p["style_overrides"][k].update(v)
            for level in ("word", "segment"):
                key = patch.get("reset_override", {}).get(level + "_id")
                if key:
                    p["style_overrides"]["per_" + level].pop(key, None)
            if "words" in patch and "tracks" in patch:
                raise ValueError("Use either a legacy word edit or track edits")
            if "words" in patch:
                tr = p["transcription"]
                mapping = {w["id"]: w for w in tr["words"]}
                changed = set()
                for changes in patch["words"]:
                    w = mapping.get(changes.get("id"))
                    if w is None or w["id"] in changed:
                        raise ValueError("Missing or unknown word ID")
                    changed.add(w["id"])
                    for key in ("word", "tanglish", "start", "end"):
                        if key in changes:
                            w[key] = changes[key]
                for lang, cues in p["tracks"].items():
                    for cue in cues:
                        if not changed.intersection(cue["refs"]):
                            continue
                        if cue["locked"] or not cue["tokens"]:
                            cue["review"] = sorted(
                                set(cue["review"] + ["Source changed"])
                            )
                            continue
                        for token in cue["tokens"]:
                            w = mapping.get(token["id"])
                            if w and w["id"] in changed:
                                token.update(
                                    text=w[
                                        "tanglish" if lang == "tanglish" else "word"
                                    ],
                                    start=w["start"],
                                    end=w["end"],
                                )
                        cue.update(
                            text=" ".join(t["text"] for t in cue["tokens"]),
                            start=cue["tokens"][0]["start"],
                            end=cue["tokens"][-1]["end"],
                        )
                for seg in tr["segments"]:
                    members = [w for w in tr["words"] if w["segment_id"] == seg["id"]]
                    if members:
                        seg.update(
                            text=" ".join(w["word"] for w in members),
                            tanglish_text=" ".join(w["tanglish"] for w in members),
                            start=members[0]["start"],
                            end=members[-1]["end"],
                        )
            p["revision"] += 1
            try:
                return self.save(p)
            except (TypeError, KeyError, AttributeError) as exc:
                raise ValueError("Invalid project edit") from exc


def subtitles(cues, vtt=False):
    clock = format_vtt_time if vtt else format_srt_time
    blocks = [
        f"{n}\n{clock(c['start'])} --> {clock(c['end'])}\n{c['text']}\n"
        for n, c in enumerate(cues, 1)
    ]
    return ("WEBVTT\n\n" if vtt else "") + "\n".join(blocks)
