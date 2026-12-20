"""Explicit local snapshots for repeat uploads. No fuzzy matching across videos."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import tempfile
from pathlib import Path

import soundfile as sf

from backend.config import DATA_DIR
from backend.util import atomic, digest
from transcribe import extract_audio


def fingerprint(video: Path, stream: int) -> str:
    h = hashlib.sha256()
    with tempfile.TemporaryDirectory() as tmp:
        wav = extract_audio(video, Path(tmp), stream)
        with sf.SoundFile(str(wav)) as f:
            for block in f.blocks(blocksize=160000, dtype="int16"):
                h.update(block.astype("<i2", copy=False).tobytes())
    return h.hexdigest()


def key(p):
    data = p["analysis"]
    media = p["media"]
    pcm = data.get("pcm_sha256", "")
    if data.get("engine") not in ("kili", "parakeet") or not re.fullmatch(
        "[0-9a-f]{64}", pcm
    ):
        return None
    # The same filename, or a similar sentence, never establishes a match.
    spec = [
        pcm,
        data["engine"],
        data["revision"],
        media["audio_index"],
        media["audio_offset"],
        media["duration"],
        media["width"],
        media["height"],
    ]
    return hashlib.sha256(json.dumps(spec).encode()).hexdigest()


def source_signature(p):
    rows = [(w["id"], w["word"], w["start"], w["end"]) for w in p["original"]["words"]]
    return hashlib.sha256(json.dumps(rows, ensure_ascii=False).encode()).hexdigest()


def remember(p, video=None):
    from backend.services.projects.store import validate

    validate(p)
    if video is not None:
        if digest(video) != p["media"].get("checksum"):
            raise ValueError("Original media checksum mismatch")
        p["analysis"]["pcm_sha256"] = fingerprint(video, p["media"]["audio_index"])
    name = key(p)
    if not name:
        raise ValueError(
            "Generate a Kili or Parakeet project with an audio fingerprint first"
        )
    tracks = {
        k: v for k, v in p["tracks"].items() if v and all(c["text"].strip() for c in v)
    }
    if p["source_track"] not in tracks:
        raise ValueError("Complete the source track before saving")
    doc = dict(
        version=1,
        source_signature=source_signature(p),
        tracks=tracks,
        glossary=p["glossary"],
        styles=p["styles"],
        style_overrides=p["style_overrides"],
        name=p["project_name"],
        revision=p["revision"],
    )
    path = DATA_DIR / "caption_memory" / (name + ".json")
    atomic(path, doc)
    return list(tracks)


def recall(p):
    from backend.services.projects.store import validate

    name = key(p)
    if not name or not p["analysis"].get("reuse_captions"):
        return
    path = DATA_DIR / "caption_memory" / (name + ".json")
    try:
        doc = json.loads(path.read_text())
        if doc.get("version") != 1 or doc.get("source_signature") != source_signature(
            p
        ):
            return
        candidate = {
            **p,
            "tracks": {**p["tracks"], **doc["tracks"]},
            "glossary": doc["glossary"],
            "styles": doc["styles"],
            "style_overrides": doc["style_overrides"],
        }
        metadata = {k: doc[k] for k in ("name", "revision")}
        if (
            not isinstance(metadata["name"], str)
            or type(metadata["revision"]) is not int
        ):
            raise ValueError("Invalid saved project metadata")
        validate(candidate)
    except FileNotFoundError:
        return
    except (OSError, KeyError, ValueError, TypeError, AttributeError, IndexError):
        # Unreadable or incompatible saved data must never discard a fresh job.
        logging.getLogger(__name__).warning("Skipped invalid caption memory %s", name)
        return
    p.update(candidate)
    p["analysis"]["reused"] = {**metadata, "tracks": list(doc["tracks"])}


def forget(p):
    name = key(p)
    if not name:
        raise ValueError("No caption memory for this project")
    (DATA_DIR / "caption_memory" / (name + ".json")).unlink(missing_ok=True)
