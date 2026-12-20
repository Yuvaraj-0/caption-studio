"""One sample-clock pipeline for short clips and long recordings."""

import hashlib
import json
import math
import re
import shutil
import tempfile
import unicodedata
from pathlib import Path

import numpy as np
import soundfile as sf

from backend.adapters.transcription import (
    JobCancelledError,
    MemoryPressureError,
    TranscriptionAdapter,
    TranscriptionResult,
)
from backend.services.transcription.polish import align_alternatives, recover_gap
from backend.services.transcription.providers import Local, Sarvam, capabilities
from backend.services.transcription.routing import resolve
from backend.util import atomic, digest
from transcribe import (
    _chunk_has_speech,
    _get_memory_status,
    _load_vad_model,
    extract_audio,
    probe_video,
)

SR = 16000


def plan(audio, seconds, pad):
    """Disjoint ownership intervals. Look for the quietest 100ms just before each cut."""
    pos = 0
    cap = int(seconds * SR) - 2 * pad
    if cap < SR:
        raise ValueError("Window too short for overlap")
    while pos < len(audio):
        end = min(len(audio), pos + cap)
        if end < len(audio):
            n = min(cap // 2, 2 * SR) // 1600
            audio.seek(end - n * 1600)
            energy = np.abs(audio.read(n * 1600)).reshape(n, 1600).mean(axis=1)
            end -= (n - 1 - int(energy.argmin())) * 1600 + 800
        yield pos, end
        pos = end


def normalized(text):
    return re.sub(r"[.,!?\s]+", "", unicodedata.normalize("NFC", text).casefold())


def stitch(items, duration):
    """Reconcile collisions as a group so tied word onsets cannot erase a token."""
    words = []
    group = []
    last = 0.0

    def flush():
        if not group:
            return
        if len(group) > 1:
            left = group[0]["start"]
            durations = [max(0.02, w["end"] - w["start"]) for w in group]
            unit = (last - left) / sum(durations)
            for i, (w, weight) in enumerate(zip(group, durations)):
                w["start"] = left
                w["end"] = left = last if i == len(group) - 1 else left + unit * weight
                w["timing"] = "estimated"
        words.extend(group)
        group.clear()

    for item in sorted(items, key=lambda w: w["start"]):
        w = dict(item)
        w["start"] = max(0.0, round(w["start"], 3))
        w["end"] = min(duration, round(w["end"], 3))
        if not w["word"].strip() or w["end"] <= w["start"]:
            continue
        if group and w["start"] >= last:
            flush()
        last = max(last, w["end"])
        match = next(
            (
                prev
                for prev in reversed(group)
                if prev["end"] > w["start"]
                and prev["part"] != w["part"]
                and normalized(prev["word"]) == normalized(w["word"])
            ),
            None,
        )
        if match:
            match["end"] = max(match["end"], w["end"])
        else:
            group.append(w)
    flush()
    return words


def phrases(words):
    groups = []
    for w in words:
        prev = groups[-1][-1] if groups else None
        if (
            not prev
            or w["start"] - prev["end"] > 0.42
            or len(groups[-1]) >= 6
            or w["end"] - groups[-1][0]["start"] > 4.5
            or prev["word"].endswith((".", "?", "!"))
            or "phrase-only" in (prev["timing"], w["timing"])
        ):
            groups.append([])
        groups[-1].append(w)
    for idx, g in enumerate(groups):
        if (
            idx
            and len(g) == 1
            and len(groups[idx - 1]) >= 5
            and g[0]["start"] - groups[idx - 1][-1]["end"] < 0.28
        ):
            prior = groups[idx - 1]
            if (
                not prior[-1]["word"].endswith((".", "?", "!"))
                and g[0]["timing"] != "phrase-only"
            ):
                g[:0] = prior[-2:]
                del prior[-2:]
    for idx, g in enumerate(groups):
        for w in g:
            w["segment_id"] = f"seg_{idx + 1:05}"
    return [
        dict(
            id=g[0]["segment_id"],
            start=g[0]["start"],
            end=g[-1]["end"],
            text=" ".join(w["word"] for w in g),
        )
        for g in groups
    ]


def language(text):
    return (
        "mixed"
        if re.search("[஀-௿]", text) and re.search("[A-Za-z]", text)
        else ("ta" if re.search("[஀-௿]", text) else "en")
    )


class SpeechEngine(TranscriptionAdapter):
    def __init__(self, factory=None):
        self.factory = factory

    def transcribe(
        self,
        video_path,
        manifest_path,
        mode=None,
        lang=None,
        chunk_duration=24.0,
        overlap=2.0,
        force=False,
        progress_cb=None,
        cancel_event=None,
        options=None,
    ):
        options = options or {}
        lang, mode = resolve(lang, mode)
        cap = capabilities().get(mode)
        if not cap or not (cap["ready"] or self.factory):
            raise ValueError(f"Install and configure {mode} before transcribing")
        if mode == "sarvam" and options.get("cloud_consent") is not True:
            raise ValueError("Explicit consent required")
        index = int(options.get("audio_index", 0))
        meta = probe_video(video_path, index)
        if not meta["has_audio"]:
            raise ValueError("Video has no audio")
        if (
            shutil.disk_usage(video_path.parent).free
            < 32000 * meta["duration"] + 50_000_000
        ):
            raise OSError("Insufficient temporary disk space for decoded audio")
        checksum = digest(video_path)
        seconds = (
            600
            if mode == "sarvam"
            else min(6 if mode == "flex" else 30, max(4, chunk_duration))
        )
        pad = (
            0
            if mode in ("flex", "sarvam")
            else round(SR * max(0, min(overlap / 2, seconds / 4)))
        )
        stamp = [
            5,
            checksum,
            cap,
            lang,
            seconds,
            pad,
            index,
            0.45,
            options.get("glossary"),
            options.get("prompt"),
            options.get("cloud_mode"),
            options.get("romanized"),
        ]
        key = hashlib.sha256(json.dumps(stamp, sort_keys=True).encode()).hexdigest()
        cache = {"key": key, "parts": {}}
        if not force and manifest_path.exists():
            old = json.loads(manifest_path.read_text())
            if old.get("key") == key:
                cache = old
        provider = None
        vad = _load_vad_model()
        offset = meta["audio_offset"]
        enhance = mode in ("kili", "parakeet") and options.get("enhance", True)
        audio_digest = hashlib.sha256()
        alternate = []
        extra_windows = 0

        def check():
            if cancel_event and cancel_event.is_set():
                raise JobCancelledError("Cancelled. Completed intervals were saved.")

        check()
        with (
            tempfile.TemporaryDirectory() as tmp,
            sf.SoundFile(str(extract_audio(video_path, Path(tmp), index))) as audio,
        ):
            if not len(audio):
                raise ValueError("Empty audio stream")
            windows = list(plan(audio, seconds, pad))
            secondary = enhance and mode == "kili" and len(audio) > 10 * SR
            total = len(windows) + (
                math.ceil(len(audio) / (10 * SR)) if secondary else 0
            )
            peaks = []
            stride = max(1, len(audio) // 2500)
            for i, (a, b) in enumerate(windows):
                check()
                name = str(i)
                left = max(0, a - pad)
                right = min(b + pad, len(audio))
                audio.seek(left)
                wave = audio.read(right - left, dtype="float32")
                core = wave[a - left : b - left]
                audio_digest.update((core * 32768).astype("<i2").tobytes())
                peaks.extend(
                    np.maximum.reduceat(np.abs(core), np.arange(0, len(core), stride))
                    .round(3)
                    .tolist()
                )
                if shutil.disk_usage(video_path.parent).free < 250_000_000:
                    raise MemoryPressureError("Disk nearly full. Checkpoint saved.")
                if progress_cb:
                    progress_cb(i, total, f"{mode} · {a / SR:.1f}–{b / SR:.1f}s")
                if cache["parts"].get(name, {}).get("status") in (
                    "ok",
                    "silence",
                    "review",
                ):
                    continue
                part = cache["parts"][name] = dict(
                    start=a, end=b, words=[], issues=[], status="processing"
                )
                try:
                    regions = (
                        _chunk_has_speech(wave, SR, vad, 0.45)
                        if np.max(abs(core)) > 0.0001
                        else []
                    )
                    if not regions and np.max(abs(core)) > 0.003:
                        regions = _chunk_has_speech(wave, SR, vad, 0.23)
                    if not regions:
                        part["status"] = "silence"
                        continue
                    if (
                        mode in ("fast", "accurate")
                        and _get_memory_status()["pressure"] == "critical"
                    ):
                        raise MemoryPressureError(
                            "Critical memory pressure. Retry after freeing memory."
                        )
                    if provider is None:
                        provider = (
                            self.factory()
                            if self.factory
                            else (
                                Sarvam(lang, options)
                                if mode == "sarvam"
                                else Local(mode, lang, options)
                            )
                        )

                    def accept(rows, base):
                        for row in rows:
                            text = row["word"].strip()
                            start, end = (
                                float(row["start"]) + base,
                                float(row["end"]) + base,
                            )
                            if not math.isfinite(start + end):
                                raise ValueError("Non-finite timestamps")
                            if not text or re.fullmatch(r"[♪♫.\s]+", text):
                                continue
                            if end <= start:
                                end = start + 0.05
                                row["timing"] = "estimated"
                            if not a / SR <= (start + end) / 2 < b / SR:
                                continue
                            part["words"].append(
                                {
                                    **row,
                                    "word": text,
                                    "start": start + offset,
                                    "end": end + offset,
                                    "language": row.get("language") or language(text),
                                    "part": i,
                                    "timing": row.get("timing", "provider"),
                                }
                            )

                    accept(provider(wave), left / SR)
                    check()
                    for region in regions:
                        start = max(a / SR, region["start"] + left / SR)
                        end = min(b / SR, region["end"] + left / SR)
                        if end - start < 0.12:
                            continue
                        spans = sorted(
                            (
                                max(start, w["start"] - offset),
                                min(end, w["end"] - offset),
                            )
                            for w in part["words"]
                            if w["start"] < end + offset and w["end"] > start + offset
                        )
                        cursor = start
                        gaps = []
                        for ws, we in spans + [(end, end)]:
                            if ws - cursor >= 1.25 or not spans:
                                gaps.append((cursor, ws))
                            cursor = max(cursor, we)
                        for gs, ge in gaps:
                            check()
                            if mode != "sarvam":
                                lo = max(0, int((gs - 0.25) * SR) - left)
                                hi = min(len(wave), int((ge + 0.25) * SR) - left)
                                recovered = provider(wave[lo:hi])
                                rows = [
                                    r
                                    for r in recovered
                                    if gs
                                    <= (float(r["start"]) + float(r["end"])) / 2
                                    + (left + lo) / SR
                                    < ge
                                ]
                                accept(rows, (left + lo) / SR)
                            if not any(
                                w["start"] < ge + offset and w["end"] > gs + offset
                                for w in part["words"]
                            ):
                                part["issues"].append(
                                    dict(
                                        start=max(0, gs + offset),
                                        end=min(meta["duration"], ge + offset),
                                        reason="Speech without text",
                                    )
                                )
                    part["status"] = "review" if part["issues"] else "ok"
                except Exception:
                    part["status"] = "failed"
                    raise
                finally:
                    atomic(manifest_path, cache)
            if secondary:
                # Offset, shorter windows supply corroborating readings. They
                # never insert or remove a primary word or move its timestamps.
                checks = cache.setdefault("crosscheck_10s_v1", {})
                primary_index = 0
                for j, a in enumerate(range(0, len(audio), 10 * SR)):
                    check()
                    b = min(a + 10 * SR, len(audio))
                    while windows[primary_index][1] <= a:
                        primary_index += 1
                    k = primary_index
                    while (
                        k < len(windows)
                        and windows[k][0] < b
                        and not cache["parts"][str(k)]["words"]
                    ):
                        k += 1
                    if k == len(windows) or windows[k][0] >= b:
                        continue
                    if progress_cb:
                        progress_cb(
                            len(windows) + j,
                            total,
                            f"Kili · Checking words {a / SR:.1f}–{b / SR:.1f}s",
                        )
                    if str(j) not in checks:
                        if provider is None:
                            provider = (
                                self.factory()
                                if self.factory
                                else Local(mode, lang, options)
                            )
                        left = max(0, a - 20000)
                        right = min(len(audio), b + 20000)
                        audio.seek(left)
                        rows = []
                        for w in provider(audio.read(right - left, dtype="float32")):
                            start = w["start"] + left / SR
                            end = w["end"] + left / SR
                            if not math.isfinite(start + end):
                                raise ValueError("Invalid second pass timestamps")
                            if (
                                a / SR <= (start + end) / 2 < b / SR
                                and w["word"].strip()
                            ):
                                rows.append(
                                    dict(
                                        word=w["word"],
                                        start=start + offset,
                                        end=end + offset,
                                        part=j,
                                    )
                                )
                        checks[str(j)] = rows
                        atomic(manifest_path, cache)
                    alternate.extend(checks[str(j)])
                    extra_windows += 1
            parts = list(cache["parts"].values())
            words = stitch([w for p in parts for w in p["words"]], meta["duration"])
            if enhance and mode == "kili":
                # Probe energetic gaps too short to trigger the original 1.25s retry.
                gaps = cache.setdefault("short_gaps_v3", {})
                for prev, nxt in zip(words, words[1:]):
                    check()
                    a = round((prev["end"] - offset) * SR)
                    b = round((nxt["start"] - offset) * SR)
                    if not 0.28 * SR <= b - a < 1.25 * SR or a < 0 or b > len(audio):
                        continue
                    gap_key = f"{a}-{b}"
                    if gap_key not in gaps:
                        audio.seek(a)
                        gap_audio = audio.read(b - a, dtype="float32")
                        if np.mean(abs(gap_audio)) < 0.004:
                            continue
                        if provider is None:
                            provider = (
                                self.factory()
                                if self.factory
                                else Local(mode, lang, options)
                            )
                        readings = []
                        previous_crop = None
                        for margin in (1.1, 1.8):
                            check()
                            left = max(0, round(a - margin * SR))
                            right = min(len(audio), round(b + margin * SR))
                            audio.seek(left)
                            if (left, right) == previous_crop:
                                break
                            previous_crop = (left, right)
                            rows = provider(audio.read(right - left, dtype="float32"))
                            readings.append(
                                [
                                    dict(
                                        word=w["word"],
                                        start=w["start"] + left / SR + offset,
                                        end=w["end"] + left / SR + offset,
                                    )
                                    for w in rows
                                ]
                            )
                        gaps[gap_key] = recover_gap(prev, nxt, readings)
                        atomic(manifest_path, cache)
                    if gaps[gap_key]:
                        nxt["recovered_before"] = gaps[gap_key]
        check()
        if alternate:
            align_alternatives(words, stitch(alternate, meta["duration"]))
        issues = [q for p in parts for q in p["issues"] if q["end"] > q["start"]]
        for n, w in enumerate(words):
            w["id"] = f"w_{n:06}"
            flags = []
            if w["timing"] != "provider":
                flags.append(w["timing"])
            if w.get("probability", 1) < 0.35:
                flags.append(
                    "Check number" if re.search(r"\d", w["word"]) else "Uncertain"
                )
            if (
                n >= 3
                and len({normalized(x["word"]) for x in words[n - 3 : n + 1]}) == 1
            ):
                flags.append("Possible loop")
            if lang == "en" and language(w["word"]) == "ta":
                flags.append("Language conflict")
            if (
                lang in ("ta", "mixed")
                and w.get("language") in ("en", "en-IN")
                and mode in ("fast", "accurate")
            ):
                flags.append("Check language")
            w["flags"] = flags
        details = dict(
            media={**meta, "checksum": checksum},
            pcm_sha256=audio_digest.hexdigest(),
            enhanced=enhance,
            crosscheck_windows=extra_windows,
            short_gap_checks=len(cache.get("short_gaps_v3", {})) if enhance else 0,
            reuse_captions=options.get("reuse_captions", True)
            and mode in ("kili", "parakeet"),
            engine=mode,
            revision=cap["revision"],
            issues=issues,
            waveform=peaks,
            ledger=[{k: p[k] for k in ("start", "end", "status")} for p in parts],
            mode=options.get("cloud_mode") or lang or "auto",
            sample_rate=SR,
        )
        return TranscriptionResult(
            meta["fps"],
            meta["width"],
            meta["height"],
            meta["duration"],
            cap["model"],
            lang or "auto",
            phrases(words),
            words,
            details,
        )


MLXTranscriptionEngine = SpeechEngine
