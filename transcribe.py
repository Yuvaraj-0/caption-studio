#!/usr/bin/env python3
"""Memory-efficient, chunk-based MLX-Whisper transcription with Silero VAD and resume manifest."""

from __future__ import annotations

import argparse
import gc
import hashlib
import json
import logging
import os
import re
import resource
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import numpy as np
import soundfile as sf
from tqdm import tqdm

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("transcribe")

MODEL_REPOS = {
    "accurate": "mlx-community/whisper-large-v3-mlx",
    "fast": "mlx-community/whisper-large-v3-turbo",
}

INITIAL_PROMPT = os.environ.get("CAPTION_WHISPER_PROMPT") or None
JUNK_PATTERNS = [re.compile(r"^[♪♫.\s]+$")]


def _get_memory_status() -> dict[str, Any]:
    """Read process RSS, MLX Metal memory, and macOS memory pressure."""
    rss_mb = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024)
    mlx_active_mb = 0.0
    mlx_cache_mb = 0.0
    try:
        import mlx.core as mx

        mlx_active_mb = mx.get_active_memory() / (1024 * 1024)
        mlx_cache_mb = mx.get_cache_memory() / (1024 * 1024)
    except Exception:
        pass

    pressure = "normal"
    try:
        res = subprocess.run(
            ["memory_pressure", "-Q"],
            capture_output=True,
            text=True,
            timeout=2,
        )
        out = (res.stdout + res.stderr).lower()
        if "critical" in out:
            pressure = "critical"
        elif "warn" in out:
            pressure = "warn"
    except Exception:
        pass

    return {
        "rss_mb": round(rss_mb, 1),
        "mlx_active_mb": round(mlx_active_mb, 1),
        "mlx_cache_mb": round(mlx_cache_mb, 1),
        "pressure": pressure,
    }


def _configure_mlx_memory(max_memory_gb: float, memory_safe: bool) -> None:
    """Cap MLX Metal cache to prevent unified memory exhaustion on 8GB Macs."""
    try:
        import mlx.core as mx

        if memory_safe or max_memory_gb <= 8.5:
            # Cap Metal cache at 512 MB so model weights + OS stay within 8GB
            mx.set_cache_limit(512 * 1024 * 1024)
    except Exception:
        pass


def probe_video(video_path: Path, audio_index: int = 0) -> dict[str, Any]:
    from fractions import Fraction
    proc = subprocess.run(["ffprobe", "-v", "error", "-show_streams", "-show_format",
                           "-of", "json", str(video_path.resolve())], capture_output=True, text=True)
    if proc.returncode:
        raise ValueError("Unreadable media")
    meta = json.loads(proc.stdout)
    streams = meta["streams"]
    v = next((s for s in streams if s["codec_type"] == "video" and not s.get("disposition",{}).get("attached_pic")), None)
    if not v:
        raise ValueError("No video stream")
    audio = [s for s in streams if s["codec_type"] == "audio"]
    if audio and not 0 <= audio_index < len(audio):
        raise ValueError("Invalid audio stream")
    rotation = next((int(row["rotation"]) for row in v.get("side_data_list",[]) if "rotation" in row),
                    int(v.get("tags",{}).get("rotate",0))) % 360
    def ratio(key, fallback):
        try:
            val = Fraction(v[key].replace(":", "/"))
            return val if val > 0 else fallback
        except (ValueError, KeyError, ZeroDivisionError):
            return fallback
    sar = ratio("sample_aspect_ratio", Fraction(1))
    width, height = round(v["width"] * sar), v["height"]
    if rotation in (90,270):
        width, height = height, width
    rate = ratio("r_frame_rate", Fraction(30))
    avg = ratio("avg_frame_rate", rate)
    vfr = abs(float(avg-rate)) > 0.01
    rate = avg if vfr or rate > 240 else rate
    duration = float(v.get("duration") or meta["format"].get("duration") or 0)
    if duration <= 0:
        raise ValueError("Missing media duration")
    start = float(v.get("start_time",0))
    return dict(width=width, height=height, rotation=rotation, sar=str(sar), video_start=start,
                duration=duration, has_audio=bool(audio), audio_index=audio_index,
                audio_offset=float(audio[audio_index].get("start_time",0))-start if audio else 0,
                time_base=v.get("time_base"), fps=float(rate), frame_rate=str(rate), vfr=vfr)


def extract_audio(video_path: Path, temp_dir: Path, audio_index: int = 0) -> Path:
    """Extract mono 16kHz PCM WAV via ffmpeg without loading video into RAM."""
    wav_path = temp_dir / f"{video_path.stem}_16k.wav"
    cmd = [
        "ffmpeg",
        "-y",
        "-v",
        "error",
        "-i",
        str(video_path),
        "-map", f"0:a:{audio_index}",
        "-vn",
        "-ac",
        "1",
        "-ar",
        "16000",
        "-c:a",
        "pcm_s16le",
        str(wav_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0 or not wav_path.exists():
        raise RuntimeError(
            f"ffmpeg audio extraction failed for '{video_path}': {res.stderr.strip()}"
        )
    return wav_path


def _load_vad_model() -> Any | None:
    try:
        from silero_vad import load_silero_vad

        return load_silero_vad()
    except Exception as exc:
        log.warning("Silero VAD unavailable (%s); treating all chunks as speech.", exc)
        return None


def _chunk_has_speech(
    chunk_audio: np.ndarray,
    sr: int,
    vad_model: Any | None,
    threshold: float,
) -> list[dict[str, float]]:
    """Run Silero VAD on a single chunk. Returns speech regions in chunk-relative seconds."""
    dur = len(chunk_audio) / float(sr)
    if vad_model is None:
        return [{"start": 0.0, "end": dur}]
    try:
        import torch
        from silero_vad import get_speech_timestamps

        wav_tensor = torch.from_numpy(chunk_audio)
        raw_ts = get_speech_timestamps(
            wav_tensor,
            vad_model,
            sampling_rate=sr,
            threshold=threshold,
            min_speech_duration_ms=100 if threshold<0.3 else 200,
            min_silence_duration_ms=300,
            speech_pad_ms=150,
            return_seconds=False,
        )
        return [
            {"start": float(r["start"])/sr, "end": float(r["end"])/sr}
            for r in raw_ts
            if float(r["end"]) > float(r["start"])
        ]
    except Exception as exc:
        log.warning("VAD failed on chunk (%s); treating chunk as speech.", exc)
        return [{"start": 0.0, "end": dur}]


def _overlaps_any(start: float, end: float, regions: list[dict[str, float]]) -> bool:
    return any(min(end, r["end"]) > max(start, r["start"]) for r in regions)


def _compute_fingerprint(
    video_path: Path,
    model_repo: str,
    lang: str | None,
    chunk_duration: float,
    overlap: float,
    use_vad: bool,
    vad_threshold: float,
) -> str:
    st = video_path.stat()
    raw = json.dumps(
        {
            "name": video_path.name,
            "size": st.st_size,
            "mtime_ns": st.st_mtime_ns,
            "model": model_repo,
            "lang": lang or "auto",
            "chunk_duration": chunk_duration,
            "overlap": overlap,
            "use_vad": use_vad,
            "vad_threshold": vad_threshold,
        },
        sort_keys=True,
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]


def clean_segments(raw_segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop hallucinations, repeats, and low-confidence segments."""
    kept: list[dict[str, Any]] = []

    for seg in raw_segments:
        text = seg.get("text", "").strip()
        norm = re.sub(r"\s+", " ", text.lower())
        if not norm:
            continue
        if float(seg.get("no_speech_prob", 0)) > 0.95 and float(seg.get("avg_logprob", 0)) < -1.5:
            continue
        if any(pat.search(text) for pat in JUNK_PATTERNS):
            continue

        kept.append(seg)
    return kept


def collect_clean_words(segments: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Build flat, sorted, deduped top-level words list."""
    words: list[dict[str, Any]] = []
    for seg in segments:
        seg_words = seg.get("words") or []
        if seg_words:
            for w in seg_words:
                txt = str(w.get("word", "")).strip()
                if txt:
                    s = round(float(w["start"]), 3)
                    e = round(max(float(w["end"]), s + 0.05), 3)
                    words.append({"word": txt, "start": s, "end": e})
        else:
            tokens = seg.get("text", "").strip().split()
            if not tokens:
                continue
            s = float(seg["start"])
            e = max(float(seg["end"]), s + 0.1)
            step = (e - s) / len(tokens)
            for idx, tok in enumerate(tokens):
                words.append(
                    {
                        "word": tok,
                        "start": round(s + idx * step, 3),
                        "end": round(s + (idx + 1) * step, 3),
                    }
                )

    words.sort(key=lambda w: (w["start"], w["end"]))
    deduped: list[dict[str, Any]] = []
    for w in words:
        if deduped:
            prev = deduped[-1]
            if w["word"] == prev["word"] and w["start"] == prev["start"] and w["end"] == prev["end"]:
                continue
            if w["start"] < prev["end"]:
                w["start"] = prev["end"]
                if w["end"] <= w["start"]:
                    w["end"] = round(w["start"] + 0.05, 3)
        deduped.append(w)
    return deduped


def _wrap_two_lines(tokens: list[str], max_chars: int) -> list[str] | None:
    full = " ".join(tokens)
    if len(full) <= max_chars:
        return [full]
    best: tuple[int, list[str]] | None = None
    for i in range(1, len(tokens)):
        l1, l2 = " ".join(tokens[:i]), " ".join(tokens[i:])
        if len(l1) <= max_chars and len(l2) <= max_chars:
            diff = abs(len(l1) - len(l2))
            if best is None or diff < best[0]:
                best = (diff, [l1, l2])
    return best[1] if best else None


def split_subtitles(
    words: list[dict[str, Any]], max_chars: int = 42, fps: float = 30.0
) -> list[dict[str, Any]]:
    """Split words into <=2-line subtitles (1-6s, punctuation/pause >0.4s, 1-frame gap)."""
    if not words:
        return []
    min_gap = 1.0 / max(fps, 1.0)
    punct_end = (".", "?", "!", ",", ";", ":", "।")

    raw_subs: list[dict[str, Any]] = []
    cur: list[dict[str, Any]] = []

    def flush() -> None:
        if not cur:
            return
        lines = _wrap_two_lines([w["word"] for w in cur], max_chars)
        if lines is None:
            lines = [" ".join(w["word"] for w in cur)]
        raw_subs.append({"start": cur[0]["start"], "end": cur[-1]["end"], "text": "\n".join(lines)})
        cur.clear()

    for w in words:
        if not cur:
            cur.append(w)
            continue
        prev = cur[-1]
        pause = w["start"] - prev["end"]
        new_dur = w["end"] - cur[0]["start"]
        fits = _wrap_two_lines([c["word"] for c in cur] + [w["word"]], max_chars) is not None
        hit_punct = prev["word"].endswith(punct_end) and (prev["end"] - cur[0]["start"] >= 1.0)
        if pause > 0.4 or new_dur > 6.0 or not fits or hit_punct:
            flush()
        cur.append(w)
    flush()

    final_subs: list[dict[str, Any]] = []
    for i, sub in enumerate(raw_subs):
        start = max(0.0, float(sub["start"]))
        end = float(sub["end"])
        if final_subs:
            start = max(start, final_subs[-1]["end"] + min_gap)
        if end - start < 1.0:
            target = start + 1.0
            if i + 1 < len(raw_subs):
                end = max(end, min(target, raw_subs[i + 1]["start"] - min_gap))
            else:
                end = target
        if end - start > 6.0:
            end = start + 6.0
        if end <= start:
            end = start + 0.5
        final_subs.append(
            {
                "index": len(final_subs) + 1,
                "start": round(start, 3),
                "end": round(end, 3),
                "text": sub["text"].strip(),
            }
        )

    for i in range(len(final_subs) - 1):
        max_end = round(final_subs[i + 1]["start"] - min_gap, 3)
        if final_subs[i]["end"] > max_end:
            final_subs[i]["end"] = max(round(final_subs[i]["start"] + 0.1, 3), max_end)

    return final_subs


def format_srt_time(seconds: float) -> str:
    ms_total = max(0, int(round(seconds * 1000)))
    hours, rem = divmod(ms_total, 3600_000)
    minutes, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def format_vtt_time(seconds: float) -> str:
    return format_srt_time(seconds).replace(",", ".")


def write_srt(subtitles: list[dict[str, Any]], srt_path: Path) -> None:
    lines = [
        f"{idx}\n{format_srt_time(s['start'])} --> {format_srt_time(s['end'])}\n{s['text']}\n"
        for idx, s in enumerate(subtitles, start=1)
    ]
    srt_path.write_text("\n".join(lines), encoding="utf-8")


def write_vtt(subtitles: list[dict[str, Any]], vtt_path: Path) -> None:
    lines = ["WEBVTT\n"]
    for idx, s in enumerate(subtitles, start=1):
        lines.append(
            f"{idx}\n{format_vtt_time(s['start'])} --> {format_vtt_time(s['end'])}\n{s['text']}\n"
        )
    vtt_path.write_text("\n".join(lines), encoding="utf-8")


def write_txt(subtitles: list[dict[str, Any]], txt_path: Path) -> None:
    text = " ".join(s["text"].replace("\n", " ") for s in subtitles).strip()
    txt_path.write_text(text + ("\n" if text else ""), encoding="utf-8")


def run_transcribe(
    video_path: Path,
    mode: str = "accurate",
    lang: str | None = None,
    max_chars: int = 42,
    force: bool = False,
    chunk_duration: float = 30.0,
    overlap: float = 2.0,
    use_vad: bool = True,
    vad_threshold: float = 0.5,
    model_override: str | None = None,
    memory_safe: bool = True,
    max_memory_gb: float = 8.0,
    monitor_memory: bool = False,
    resume: bool = False,
) -> tuple[Path, Path]:
    """Stream-transcribe video in chunks with persistent manifest, memory monitor, & resume."""
    import mlx.core as mx
    import mlx_whisper

    _configure_mlx_memory(max_memory_gb, memory_safe)

    srt_path = video_path.with_suffix(".srt")
    vtt_path = video_path.with_suffix(".vtt")
    txt_path = video_path.with_suffix(".txt")
    json_path = video_path.with_suffix(".json")
    manifest_path = video_path.with_suffix(".manifest.json")

    if json_path.exists() and not force and not resume:
        log.info("Using cached %s (pass --force to re-transcribe)", json_path.name)
        data = json.loads(json_path.read_text(encoding="utf-8"))
        subs = data.get("subtitles", [])
        if not srt_path.exists():
            write_srt(subs, srt_path)
        if not vtt_path.exists():
            write_vtt(subs, vtt_path)
        if not txt_path.exists():
            write_txt(subs, txt_path)
        return srt_path, json_path

    meta = probe_video(video_path)
    if not meta["has_audio"]:
        raise RuntimeError(f"Video has no audio stream: '{video_path}'")

    model_repo = model_override or MODEL_REPOS[mode]
    fingerprint = _compute_fingerprint(
        video_path, model_repo, lang, chunk_duration, overlap, use_vad, vad_threshold
    )

    print(
        f"\nVideo: {video_path.name} | Duration: {meta['duration']:.1f}s\n"
        f"Mode: {mode} | Model: {model_repo} | Lang: {lang or 'auto'}\n"
        f"Chunk: {chunk_duration}s | Overlap: {overlap}s | VAD: {'on' if use_vad else 'off'} (th={vad_threshold}) | Memory-safe: {memory_safe}"
    )

    # Load or initialize persistent manifest
    manifest: dict[str, Any] = {"fingerprint": fingerprint, "chunks": {}}
    if manifest_path.exists() and (resume or not force):
        try:
            loaded = json.loads(manifest_path.read_text(encoding="utf-8"))
            if loaded.get("fingerprint") == fingerprint:
                manifest = loaded
                log.info(
                    "Resuming from manifest (%d chunks already completed).",
                    len(manifest["chunks"]),
                )
        except Exception:
            pass

    vad_model = _load_vad_model() if use_vad else None

    with tempfile.TemporaryDirectory(prefix="transcribe_") as tmp:
        t_extract = time.time()
        wav_path = extract_audio(video_path, Path(tmp))
        log.info("Audio extracted in %.2fs", time.time() - t_extract)

        with sf.SoundFile(str(wav_path), mode="r") as sf_file:
            sr = sf_file.samplerate
            total_frames = len(sf_file)
            if total_frames == 0:
                raise RuntimeError(f"Extracted audio is empty: '{video_path}'")

            total_sec = total_frames / float(sr)
            step_sec = max(1.0, chunk_duration - overlap)

            chunks: list[tuple[int, float, float]] = []
            pos = 0.0
            cid = 0
            while pos < total_sec:
                end = min(pos + chunk_duration, total_sec)
                chunks.append((cid, pos, end))
                cid += 1
                if end >= total_sec:
                    break
                pos += step_sec

            total_chunks = len(chunks)
            t0 = time.time()

            try:
                pbar = tqdm(chunks, desc="Transcribing", unit="chunk")
                for c_id, c_start, c_end in pbar:
                    c_key = str(c_id)
                    if c_key in manifest["chunks"]:
                        pbar.set_postfix(status="cached", chunk=f"{c_id + 1}/{total_chunks}")
                        continue

                    mem = _get_memory_status()
                    if mem["pressure"] == "critical":
                        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                        log.error(
                            "Critical macOS memory pressure (RSS=%.0fMB, MLX=%.0fMB). "
                            "Saved checkpoint to %s. Re-run with --resume.",
                            mem["rss_mb"],
                            mem["mlx_active_mb"],
                            manifest_path.name,
                        )
                        sys.exit(2)

                    if mem["pressure"] == "warn" or mem["mlx_cache_mb"] > 450.0:
                        mx.clear_cache()
                        gc.collect()
                        time.sleep(0.3)

                    start_frame = int(c_start * sr)
                    end_frame = int(c_end * sr)
                    sf_file.seek(start_frame)
                    chunk_audio = sf_file.read(end_frame - start_frame, dtype="float32")
                    if chunk_audio.ndim > 1:
                        chunk_audio = np.mean(chunk_audio, axis=1)

                    if len(chunk_audio) < int(0.2 * sr):
                        manifest["chunks"][c_key] = []
                        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                        continue

                    speech_regions = _chunk_has_speech(chunk_audio, sr, vad_model, vad_threshold)
                    if not speech_regions:
                        manifest["chunks"][c_key] = []
                        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                        pbar.set_postfix(status="silence", chunk=f"{c_id + 1}/{total_chunks}")
                        del chunk_audio
                        continue

                    pbar.set_postfix(
                        status="infer",
                        chunk=f"{c_id + 1}/{total_chunks}",
                        mem=f"{mem['rss_mb']:.0f}MB" if monitor_memory else mem["pressure"],
                    )
                    result = mlx_whisper.transcribe(
                        chunk_audio,
                        path_or_hf_repo=model_repo,
                        task="transcribe",
                        language=lang,
                        condition_on_previous_text=False,
                        word_timestamps=True,
                        temperature=0.0,
                        initial_prompt=INITIAL_PROMPT,
                    )

                    cutoff = c_start + (overlap / 2.0) if c_id > 0 else 0.0
                    chunk_segs: list[dict[str, Any]] = []

                    for seg in result.get("segments", []):
                        rel_s = float(seg.get("start", 0.0))
                        rel_e = float(seg.get("end", 0.0))
                        if rel_e <= rel_s or not _overlaps_any(rel_s, rel_e, speech_regions):
                            continue

                        seg_s = c_start + rel_s
                        seg_e = c_start + rel_e
                        words_out: list[dict[str, Any]] = []
                        for w in seg.get("words", []) or []:
                            ws = c_start + float(w.get("start", rel_s))
                            we = c_start + float(w.get("end", rel_e))
                            wt = str(w.get("word", "")).strip()
                            if not wt or we <= ws:
                                continue
                            if cutoff > 0.0 and ws < cutoff:
                                continue
                            words_out.append({"word": wt, "start": round(ws, 3), "end": round(we, 3)})

                        if cutoff > 0.0 and seg_e <= cutoff:
                            continue

                        if words_out:
                            seg_s = words_out[0]["start"]
                            seg_e = words_out[-1]["end"]
                            seg_text = " ".join(w["word"] for w in words_out).strip()
                        else:
                            if cutoff > 0.0 and seg_s < cutoff:
                                continue
                            seg_text = str(seg.get("text", "")).strip()

                        if seg_text:
                            chunk_segs.append(
                                {
                                    "start": round(seg_s, 3),
                                    "end": round(seg_e, 3),
                                    "text": seg_text,
                                    "no_speech_prob": float(seg.get("no_speech_prob", 0.0)),
                                    "avg_logprob": float(seg.get("avg_logprob", 0.0)),
                                    "words": words_out,
                                }
                            )

                    manifest["chunks"][c_key] = chunk_segs
                    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                    del chunk_audio, result

                mem_end = _get_memory_status()
                log.info(
                    "Finished %d chunks in %.1fs | RSS=%.1fMB | MLX=%.1fMB | pressure=%s",
                    total_chunks,
                    time.time() - t0,
                    mem_end["rss_mb"],
                    mem_end["mlx_active_mb"],
                    mem_end["pressure"],
                )
            except KeyboardInterrupt:
                manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
                print(
                    f"\n[interrupted] Progress saved to {manifest_path.name}. "
                    "Re-run with --resume to continue.",
                    file=sys.stderr,
                )
                sys.exit(130)

    # Merge chunks chronologically
    raw_segments: list[dict[str, Any]] = []
    for c_id in sorted(manifest["chunks"].keys(), key=int):
        raw_segments.extend(manifest["chunks"][c_id])

    kept_segments = clean_segments(raw_segments)
    words = collect_clean_words(kept_segments)
    subtitles = split_subtitles(words, max_chars=max_chars, fps=meta["fps"])

    write_srt(subtitles, srt_path)
    write_vtt(subtitles, vtt_path)
    write_txt(subtitles, txt_path)

    payload = {
        "fps": meta["fps"],
        "width": meta["width"],
        "height": meta["height"],
        "duration": meta["duration"],
        "model": model_repo,
        "chunk_duration": chunk_duration,
        "overlap": overlap,
        "words": words,
        "subtitles": subtitles,
    }
    json_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return srt_path, json_path


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description="Chunk-based MLX-Whisper transcription.")
    ap.add_argument("video", help="Input video path")
    ap.add_argument("--mode", choices=["accurate", "fast"], default="accurate")
    ap.add_argument("--model", default=None, help="Override Whisper HuggingFace repo")
    ap.add_argument("--lang", "--language", dest="lang", choices=["ta", "en"], default=None)
    ap.add_argument("--max-chars", type=int, default=42)
    ap.add_argument("--chunk-duration", type=float, default=20.0)
    ap.add_argument("--overlap", type=float, default=2.0)
    ap.add_argument("--no-vad", action="store_true")
    ap.add_argument("--vad-threshold", type=float, default=0.5)
    ap.add_argument("--memory-safe", action="store_true", default=True)
    ap.add_argument("--max-memory-gb", type=float, default=8.0)
    ap.add_argument("--monitor-memory", action="store_true")
    ap.add_argument("--resume", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args()
    run_transcribe(
        Path(args.video).resolve(),
        mode=args.mode,
        lang=args.lang,
        max_chars=args.max_chars,
        force=args.force,
        chunk_duration=args.chunk_duration,
        overlap=args.overlap,
        use_vad=not args.no_vad,
        vad_threshold=args.vad_threshold,
        model_override=args.model,
        memory_safe=args.memory_safe,
        max_memory_gb=args.max_memory_gb,
        monitor_memory=args.monitor_memory,
        resume=args.resume,
    )
