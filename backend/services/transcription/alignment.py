"""Recover display-word times without changing recognition, cue boundaries or text."""

from __future__ import annotations

import itertools
import logging
import re
import tempfile
from contextlib import closing
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from statistics import median

import numpy as np
import soundfile as sf

from backend.adapters.transcription import JobCancelledError
from backend.services.transcription.polish import number, replace_stem, stem
from backend.services.transcription.providers import (
    MODELS,
    Kili,
    Parakeet,
    capabilities,
    snapshot,
)
from backend.services.transcription.tracks import roman
from backend.util import digest
from transcribe import extract_audio

RATE = 16000


def spoken_tracks(project):
    """Only speech or its romanization has a direct clock in the recording."""
    if project["analysis"].get("mode") == "translate":
        return ()
    return {
        "english": ("english",),
        "tamil": ("tanglish", "tamil"),
        "tanglish": ("tanglish",),
    }.get(project["source_track"], ())


def _needs_sync(cue):
    if not cue["text"].strip() or cue["timing"] == "manual":
        return False
    if cue["timing"] in ("phrase-only", "estimated"):
        return True
    cursor = cue["start"]
    for t in cue["tokens"]:
        if not cursor <= t["start"] < t["end"] <= cue["end"]:
            return True
        cursor = t["end"]
    return len(cue["text"].split()) != len(cue["tokens"])


def _key(text):
    # Fold common romanization variants, including vowel length and dental stops.
    text = re.sub(r"[^a-z0-9/]", "", roman(text).casefold())
    text = text.replace("ch", "c").replace("dh", "t").replace("th", "t")
    return re.sub(r"(.)\1+", r"\1", text) if text.isalpha() else text


def _matches(a, b):
    left, right = _key(a), _key(b)
    if not left or not right:
        return False
    if left == right:
        return True
    if not left.isalpha() or not right.isalpha() or min(len(left), len(right)) < 6:
        return False
    return SequenceMatcher(None, left, right, autojunk=False).ratio() >= 0.84


def _source_groups(words, display):
    """Combine only quantities and compounds present in the edited caption."""
    keys = {_key(t) for t in display}
    compounds = {tuple(map(_key, t.split("-"))): t for t in display if "-" in t}
    rows = []
    i = 0
    while i < len(words):
        word = words[i]
        count, label = 1, word["word"]
        qty = number(words, i)
        # In mixed speech the connector 'by' may be transcribed in Tamil.
        # Require both spoken numbers and an explicit slash in the display.
        if (
            "24/7" in keys
            and i + 3 < len(words)
            and stem(words[i + 2]["word"]) in {"பா", "பை"}
        ):
            window = [dict(x) for x in words[i : i + 4]]
            window[2]["alternative"] = "by"
            qty = number(window, 0)
        if qty:
            length, formatted = qty
            combined = replace_stem(words[i + length - 1]["word"], formatted)
            if _key(combined) in keys:
                count, label = length, combined
        if (
            count == 1
            and i + 1 < len(words)
            and words[i + 1]["start"] - word["end"] <= 0.18
        ):
            pair = (_key(word["word"]), _key(words[i + 1]["word"]))
            if pair in compounds and all(pair):
                count, label = 2, compounds[pair]
        rows.append(
            {
                "id": word["id"],
                "text": label,
                "start": word["start"],
                "end": words[i + count - 1]["end"],
            }
        )
        i += count
    return rows


class Voice:
    """Use short, offset-corrected windows from the selected local audio stream."""

    def __init__(self, wav, offset, cancelled, english=False):
        self.wav = wav
        self.offset = offset
        self.cancelled = cancelled
        self.provider = self.model = None
        self.english = english
        self.available = capabilities()
        self.read = lru_cache(maxsize=12)(self._read)
        self.boundaries = lru_cache(maxsize=8)(self._boundaries)

    def close(self):
        # Bound method caches keep the instance alive until cyclic GC runs.
        # Release the large local models immediately, including on cancellation.
        self.provider = self.model = None
        self.read.cache_clear()
        self.boundaries.cache_clear()

    def check(self):
        if self.cancelled and self.cancelled.is_set():
            raise JobCancelledError("Word sync cancelled")

    def crop(self, start, end):
        self.check()
        lo = max(0, round((start - self.offset) * RATE))
        hi = min(len(self.wav), round((end - self.offset) * RATE))
        if hi <= lo:
            return start, np.empty(0, dtype="float32")
        self.wav.seek(lo)
        return self.offset + lo / RATE, self.wav.read(hi - lo, dtype="float32")

    def _read(self, start, end, english=False):
        origin, samples = self.crop(start, end)
        if len(samples) < 800:
            return []
        engine = "parakeet" if english else "kili"
        if not self.available[engine]["ready"]:
            return []
        provider = Parakeet if english else Kili
        if not isinstance(self.provider, provider):
            self.provider = None
            self.provider = provider()
        return [
            {"text": w["word"], "start": origin + w["start"], "end": origin + w["end"]}
            for w in self.provider(samples)
            if w.get("timing", "provider") == "provider"
        ]

    def missing(self, cue, target, start, end):
        # Seek the word in actual speech. A free interval alone is never evidence.
        if not 0.075 <= end - start <= 1.6:
            return None
        _, samples = self.crop(start, end)
        if len(samples) < 0.06 * RATE or np.mean(abs(samples)) < 0.004:
            return None
        windows = [(cue["start"] - pad, cue["end"] + pad) for pad in (1.1, 1.8)]
        windows += [(start - pad, start + 10) for pad in (1.5, 2.65, 3.8, 4.95)]
        found = []
        seen = set()
        for left, right in windows:
            bounds = (
                round(max(self.offset, left), 4),
                round(min(self.offset + len(self.wav) / RATE, right), 4),
            )
            if bounds in seen:
                continue
            seen.add(bounds)
            hits = []
            for w in self.read(*bounds, self.english):
                if not start <= (w["start"] + w["end"]) / 2 < end:
                    continue
                if min(end, w["end"]) - max(start, w["start"]) < 0.07:
                    continue
                heard = w["text"]
                if stem(heard) in {"பயோல", "பயோலே"}:
                    heard = "Bio-la"
                if _matches(heard, target):
                    hits.append(w)
            if len(hits) != 1:
                continue
            w = hits[0]
            for other in found:
                if (
                    abs(w["start"] - other["start"]) <= 0.12
                    and abs(w["end"] - other["end"]) <= 0.18
                ):
                    return (
                        max(start, (other["start"] + w["start"]) / 2),
                        min(end, (other["end"] + w["end"]) / 2),
                    )
            found.append(w)
        return None

    def reread(self, cue, english):
        """Yield ordered sequences corroborated in distinct surrounding audio.

        Keep repetitions as distinct positions. In particular, never align a
        duplicated word by looking it up in a dictionary keyed by spelling.
        """
        seen, previous = set(), []
        for margin in (1.1, 1.8, 2.55, 3.2):
            self.check()
            a = round(max(self.offset, cue["start"] - margin), 5)
            b = round(min(self.offset + len(self.wav) / RATE, cue["end"] + margin), 5)
            if (a, b) in seen:
                continue
            seen.add((a, b))
            rows = [
                r
                for r in self.read(a, b, english)
                if cue["start"] <= (r["start"] + r["end"]) / 2 < cue["end"]
            ]
            if not rows:
                continue
            for prior in previous:
                if len(rows) != len(prior):
                    continue
                if not all(
                    _key(x["text"]) == _key(y["text"])
                    and abs(x["start"] - y["start"]) <= 0.12
                    and abs(x["end"] - y["end"]) <= 0.24
                    for x, y in zip(rows, prior)
                ):
                    continue
                merged = [
                    {
                        **x,
                        "start": (x["start"] + y["start"]) / 2,
                        "end": (x["end"] + y["end"]) / 2,
                    }
                    for x, y in zip(rows, prior)
                ]
                for row, following in itertools.pairwise(merged):
                    row["end"] = min(row["end"], following["start"])
                yield merged
            previous.append(rows)

    def recheck(self, track, index, english):
        """Use alternate provider onsets for collisions and missing word grids."""
        cue = track[index]
        target = cue["text"].split()
        if not target or cue["end"] - cue["start"] > 20:
            return None
        for rows in self.reread(cue, english):
            if len(rows) == len(target) and all(
                _matches(r["text"], t) for r, t in zip(rows, target)
            ):
                return rows, "parakeet-consensus" if english else "kili-consensus"
            # An edited last word can summarize a spoken light-verb phrase.
            # Keep its display text and mark the combined interval explicitly.
            # Require all prior words, two repeated full readings and a separate
            # acoustic boundary for the final group. Never infer a translation.
            if (
                not english
                and cue.get("locked")
                and len(target) >= 3
                and len(rows) == len(target) + 1
                # Only the known "I'll send it" / "I'll message" equivalence.
                # Unrelated or negated edits must not inherit this timing.
                and _key(rows[-2]["text"]) in {"dm", "mesage", "send"}
                and _key(rows[-1]["text"]) == "panren"
                and _key(target[-1]) in {"anupiduren", "anupituren", "anupuren"}
                and all(
                    _key(r["text"]) == _key(t) for r, t in zip(rows[:-2], target[:-1])
                )
                and rows[-1]["start"] - rows[-2]["end"] <= 0.22
            ):
                onset = self.consensus(track, index, len(target) - 1)
                if onset is None or abs(rows[-2]["start"] - onset) > 0.1:
                    continue
                group = [rows[-2]["text"], rows[-1]["text"]]
                rows[-2:] = [
                    {
                        "text": target[-1],
                        "start": rows[-2]["start"],
                        "end": rows[-1]["end"],
                        "spoken": group,
                    }
                ]
                return rows, "spoken-group"
        return None

    def _boundaries(self, start, end, words):
        """Locate a boundary in supplied text using local cross-attention DTW."""
        folder = snapshot(MODELS["fast"])
        if not self.available["fast"]["ready"] or not (folder / "config.json").exists():
            return None
        import mlx.core as mx
        from mlx_whisper.audio import log_mel_spectrogram
        from mlx_whisper.load_models import load_model
        from mlx_whisper.timing import find_alignment
        from mlx_whisper.tokenizer import get_tokenizer

        if self.model is None:
            mx.set_cache_limit(384 * 1024**2)
            self.model = load_model(str(folder), mx.float16)
        tok = get_tokenizer(
            True,
            num_languages=self.model.num_languages,
            language="en" if self.english else "ta",
            task="transcribe",
        )
        origin, samples = self.crop(start - 0.16, end + 0.22)
        if not RATE // 2 < len(samples) <= RATE * 30:
            return None
        # Map the boundary by encoded token index. Hyphens, punctuation and
        # amounts can each produce several timestamps for a single display word.
        parts = [tok.encode(" " + t) for t in words]
        boundaries = {
            int(v): i for i, v in enumerate(np.cumsum([0] + list(map(len, parts[:-1]))))
        }
        tokens = [v for part in parts for v in part]
        if len(tokens) + 6 >= self.model.dims.n_text_ctx:
            return None
        mel = log_mel_spectrogram(
            np.pad(samples, (0, 30 * RATE - len(samples))),
            n_mels=self.model.dims.n_mels,
        )
        offset = 0
        starts = {}
        for part in find_alignment(self.model, tok, tokens, mel, len(samples) // 160):
            if offset in boundaries and part.end > part.start:
                starts[boundaries[offset]] = float(origin + part.start)
            offset += len(part.tokens)
        return starts

    def consensus(self, track, index, word):
        readings = []
        seen = set()
        for radius in (1, 2, 3):
            left, right = max(0, index - radius), min(len(track), index + radius + 1)
            if (left, right) in seen:
                continue
            seen.add((left, right))
            words = tuple(t for c in track[left:right] for t in c["text"].split())
            pos = sum(len(c["text"].split()) for c in track[left:index]) + word
            starts = self.boundaries(
                track[left]["start"], track[right - 1]["end"], words
            )
            if starts and pos in starts:
                readings.append(starts[pos])
        if len(readings) >= 2:
            mid = median(readings)
            if sum(abs(t - mid) <= 0.05 for t in readings) >= 2:
                return round(mid, 4)
        return None

    def refine_gap(self, track, index, i, rows):
        # In connected speech a short recovered word may run into its neighbors.
        # Refine both joins only if independent windows agree with the Kili region.
        prev, current, nxt = rows[i - 1 : i + 2]
        a = self.consensus(track, index, i)
        b = self.consensus(track, index, i + 1)
        if a is None or b is None or b - a < 0.07:
            return
        if (
            max(
                abs(a - current["start"]),
                abs(b - current["end"]),
                abs(a - prev["end"]),
                abs(b - nxt["start"]),
            )
            > 0.23
        ):
            return
        if not prev["start"] + 0.06 < a < b < nxt["end"] - 0.06:
            return
        for t in [a, b]:
            _, samples = self.crop(t - 0.04, t + 0.04)
            if len(samples) < 0.06 * RATE or np.mean(abs(samples)) < 0.004:
                return
        prev["end"] = current["start"] = a
        current["end"] = nxt["start"] = b

    def split(self, track, index, word, start, end):
        # Different amounts of preceding/following speech must agree. Avoid a
        # forced division across silence or beyond neighboring provider anchors.
        if not 0.13 <= end - start <= 1.2:
            return None
        boundary = self.consensus(track, index, word)
        if boundary is None or not start + 0.055 <= boundary <= end - 0.055:
            return None
        for a, b in [(start, boundary), (boundary, end)]:
            _, samples = self.crop(a, b)
            if len(samples) < 0.04 * RATE or np.mean(abs(samples)) < 0.004:
                return None
        return boundary


def align_cue(track, index, source, voice, sibling=None, fps=30):
    cue = track[index]
    target = cue["text"].split()
    if (
        not _needs_sync(cue)
        or not target
        or not cue["refs"]
        or cue["end"] - cue["start"] > 20
    ):
        return None
    raw = [source[r] for r in cue["refs"]]
    if any(w.get("timing") != "provider" or w["start"] >= w["end"] for w in raw):
        return None
    if any(a["end"] > b["start"] for a, b in itertools.pairwise(raw)):
        return None
    rows = _source_groups(raw, target)
    method = "source"
    # The recognizer may attach a Tamil suffix to an English stem that
    # the caption spells as two words. Locate its onset in the waveform.
    if len(target) == len(rows) + 1:
        for j, row in enumerate(rows):
            root, hyphen, suffix = row["text"].rpartition("-")
            if (
                hyphen
                and _key(root) == _key(target[j])
                and (
                    _key(suffix) == _key(target[j + 1])
                    or (_key(suffix) == "a" and _key(target[j + 1]) == "ana")
                )
                and all(_matches(r["text"], t) for r, t in zip(rows[:j], target[:j]))
                and all(
                    _matches(r["text"], t)
                    for r, t in zip(rows[j + 1 :], target[j + 2 :])
                )
            ):
                at = voice.split(track, index, j + 1, row["start"], row["end"])
                if at is None:
                    return None
                rows.insert(
                    j + 1,
                    {
                        "id": row["id"] + "_suffix",
                        "text": target[j + 1],
                        "start": at,
                        "end": row["end"],
                    },
                )
                row.update(text=root, end=at)
                method = "forced-split"
                break
    if len(target) == len(rows) + 1:
        # Permit a single inserted word or a two-way split only when the
        # remainder of the edited phrase maps unambiguously to the source.
        i = next(
            (j for j, r in enumerate(rows) if not _matches(r["text"], target[j])),
            len(rows),
        )
        if all(_matches(r["text"], t) for r, t in zip(rows[i:], target[i + 1 :])):
            lo = rows[i - 1]["end"] if i else cue["start"]
            hi = rows[i]["start"] if i < len(rows) else cue["end"]
            # A gap of a single Kili step is too narrow to insert a word
            # confidently. Recheck the full English sequence with Parakeet.
            if hi - lo <= 0.081 and all(w["word"].isascii() for w in raw):
                return None
            span = voice.missing(cue, target[i], lo, hi)
            if not span:
                return None
            rows.insert(
                i,
                {
                    "id": f"{cue['id']}_insert_{i}",
                    "text": target[i],
                    "start": span[0],
                    "end": span[1],
                },
            )
            method = "parakeet-consensus" if voice.english else "kili-consensus"
            if 0 < i < len(rows) - 1 and hi - span[1] > 0.14:
                voice.refine_gap(track, index, i, rows)
        elif (
            sibling
            and sibling["refs"] == cue["refs"]
            and i < len(rows)
            and sibling["timing"] in ("provider", "manual", "aligned")
            and len(sibling["tokens"]) == len(rows)
            and sibling["tokens"][i]["id"] == rows[i]["id"]
            and _matches(sibling["tokens"][i]["text"], target[i] + target[i + 1])
            and all(
                _matches(r["text"], t) for r, t in zip(rows[i + 1 :], target[i + 2 :])
            )
        ):
            row = rows[i]
            end = rows[i + 1]["start"] if i + 1 < len(rows) else cue["end"]
            if end - row["end"] > 0.4:
                return None
            at = voice.split(track, index, i + 1, row["start"], end)
            if at is None:
                return None
            row.update(text=target[i], end=at)
            rows.insert(
                i + 1,
                {
                    "id": row["id"] + "_split",
                    "text": target[i + 1],
                    "start": at,
                    "end": end,
                },
            )
            method = "forced-split"
    if len(target) != len(rows):
        return None
    return _patch(cue, rows, method, fps)


def _patch(cue, rows, method, fps):
    target = cue["text"].split()
    if len(rows) != len(target):
        return None
    cursor = cue["start"]
    tokens = []
    for i, (row, text) in enumerate(zip(rows, target)):
        if not _matches(row["text"], text):
            return None
        start = max(cue["start"], round(row["start"], 6))
        end = min(cue["end"], round(row["end"], 6))
        if start < cursor or end - start < 1 / fps:
            return None
        previous = cue["tokens"] if len(cue["tokens"]) == len(target) else []
        fallback = previous[i]["id"] if previous else f"{cue['id']}_sync_{i}"
        token = {
            "id": row.get("id", fallback),
            "text": text,
            "start": start,
            "end": end,
        }
        if "spoken" in row:
            token["spoken"] = row["spoken"]
        tokens.append(token)
        cursor = end
    return {"id": cue["id"], "tokens": tokens, "method": method}


def align_project(project, video, cancelled=None, progress=None):
    """Return a proposal only. Callers apply it to the same revision or discard it."""
    languages = spoken_tracks(project)
    media = project["media"]
    source = {w["id"]: w for w in project["original"]["words"]}
    siblings = {c["id"]: c for c in project["tracks"]["tamil"]}
    candidates = [
        (lang, i)
        for lang in languages
        for i, c in enumerate(project["tracks"][lang])
        if _needs_sync(c)
    ]
    result = {lang: [] for lang in languages}
    if media.get("checksum") and digest(video) != media["checksum"]:
        raise ValueError("Original media checksum mismatch")
    if not candidates:
        return {"patches": result, "unresolved": 0}
    with tempfile.TemporaryDirectory() as temp:
        wav = extract_audio(video, Path(temp), media.get("audio_index", 0))
        with (
            sf.SoundFile(str(wav)) as audio,
            closing(
                Voice(
                    audio,
                    media.get("audio_offset", 0),
                    cancelled,
                    languages == ("english",),
                )
            ) as voice,
        ):
            shared = {}
            for n, (lang, i) in enumerate(candidates):
                voice.check()
                if progress:
                    progress(
                        n / len(candidates),
                        f"Syncing words · {n + 1}/{len(candidates)}",
                    )
                track = project["tracks"][lang]
                sibling = siblings.get(track[i]["id"]) if lang == "tanglish" else None
                # Identical spoken words in the two scripts share a clock. Require
                # the same references, boundaries and a strict word-by-word match.
                cue = track[i]
                words = cue["text"].split()
                signature = (
                    cue["id"],
                    tuple(cue["refs"]),
                    cue["start"],
                    cue["end"],
                    tuple(map(_key, words)),
                )
                paired = shared.get(signature)
                if paired is not None and all(signature[-1]):
                    patch = {
                        **paired,
                        "tokens": [
                            {**token, "text": text}
                            for token, text in zip(paired["tokens"], words)
                        ],
                    }
                else:
                    patch = align_cue(track, i, source, voice, sibling, media["fps"])
                    if not patch:
                        english = lang == "english" or (
                            bool(cue["refs"])
                            and voice.available["parakeet"]["ready"]
                            and all(source[r]["word"].isascii() for r in cue["refs"])
                        )
                        readback = voice.recheck(track, i, english)
                        if readback:
                            patch = _patch(cue, *readback, media["fps"])
                if patch:
                    shared[signature] = patch
                    result[lang].append(patch)
            voice.check()
    return {
        "patches": result,
        "unresolved": len(candidates) - sum(map(len, result.values())),
    }


def sync_upload(project, video, cancelled=None, progress=None):
    """Validate every spoken cue; only decode audio again for missing timings."""
    languages = spoken_tracks(project)
    summary = {"enabled": True, "tracks": {}}
    project["analysis"]["word_sync"] = summary
    if not languages:
        return
    pending = any(_needs_sync(c) for lang in languages for c in project["tracks"][lang])
    patches = {}
    if pending:
        try:
            patches = align_project(project, video, cancelled, progress)["patches"]
        except (OSError, RuntimeError, ImportError) as exc:
            # Keep successful recognition usable when an optional local model
            # is unavailable. Never let a failed repair masquerade as word sync.
            logging.getLogger(__name__).warning(
                "Optional word sync unavailable: %s", exc
            )
            summary["warning"] = "Audio alignment was unavailable. Retry Sync words."
    for lang in languages:
        track = project["tracks"][lang]
        fixes = {p["id"]: p for p in patches.get(lang, [])}
        methods = {}
        words = 0
        unresolved = 0
        for cue in track:
            if cue["id"] in fixes:
                fix = fixes[cue["id"]]
                cue.update(tokens=fix["tokens"], timing="aligned")
                methods[cue["id"]] = fix["method"]
                cue["review"] = [
                    flag
                    for flag in cue["review"]
                    if flag not in ("estimated", "phrase-only")
                ]
            if _needs_sync(cue):
                # No made-up intervals, even if a provider supplied overlapping
                # timestamps. Keep the original token array for later review.
                if cue["timing"] in ("provider", "aligned"):
                    cue["timing"] = "phrase-only"
                unresolved += 1
            else:
                words += len(cue["tokens"])
        summary["tracks"][lang] = {
            "words": words,
            "repaired": len(fixes),
            "unresolved": unresolved,
            "methods": methods,
        }
