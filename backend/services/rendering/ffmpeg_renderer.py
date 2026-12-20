"""Stream the exact editor canvas to FFmpeg. Keep the original video time base."""

import hashlib
import json
import math
import shutil
import subprocess
import tempfile
import time
from fractions import Fraction
from pathlib import Path
from threading import Thread

from backend.adapters.render import RenderAdapter
from backend.adapters.transcription import JobCancelledError
from backend.config import FFMPEG_BIN, ROOT_DIR
from backend.services.fonts import FONT_DIR, render_fonts
from backend.services.rendering.composition import composition, frame_filter
from backend.util import atomic, digest
from transcribe import probe_video


def render_plan(project):
    settings = project["caption_settings"]
    output = project.get("export_settings", {})
    media = composition(project["media"], output)
    rate = Fraction(str(media.get("frame_rate", media["fps"]))).limit_denominator(
        100000
    )
    if media.get("vfr"):
        rate = Fraction(60)
    if output.get("fps"):
        rate = Fraction(output["fps"])
    return dict(
        media=media,
        cues=project["tracks"][settings["language_mode"]],
        settings=settings,
        overrides=project["style_overrides"],
        revision=project["revision"],
        frames=math.ceil(float(rate) * media["duration"] - 0.0001),
        rate=float(rate),
        fps=str(rate),
    )


class FFmpegRenderAdapter(RenderAdapter):
    def render_video(
        self,
        project,
        video_path,
        out_path,
        cache_dir,
        mode="burn",
        cancel_event=None,
        progress_cb=None,
    ):
        if mode not in ("burn", "matte", "alpha_seq"):
            raise ValueError("Invalid render mode")
        out_path.parent.mkdir(exist_ok=True, parents=True)
        meta = probe_video(video_path, project["media"].get("audio_index", 0))
        plan = render_plan({**project, "media": {**project["media"], **meta}})
        plan["customFonts"] = render_fonts(plan)
        front = ROOT_DIR / "frontend"
        key = hashlib.sha256(
            json.dumps(
                [
                    plan,
                    digest(front / "src/lib/paint.js"),
                    digest(front / "src/lib/fonts.mjs"),
                    digest(front / "render-fonts.mjs"),
                    digest(ROOT_DIR / "shared/fonts.json"),
                    [digest(f) for f in sorted((front / "public/fonts").glob("*.woff2"))],
                    digest(ROOT_DIR / "shared/presets.json"),
                ],
                sort_keys=True,
            ).encode()
        ).hexdigest()[:24]
        cache = cache_dir / key
        cache.mkdir(exist_ok=True, parents=True)
        atomic(cache / "plan.json", plan)
        w, h = plan["media"]["width"], plan["media"]["height"]
        cmd = [FFMPEG_BIN, "-v", "error", "-y"]
        if mode == "burn":
            cmd += ["-i", str(video_path)]
        cmd += [
            "-f",
            "image2pipe",
            "-framerate",
            plan["fps"],
            "-c:v",
            "png",
            "-i",
            "pipe:0",
        ]
        if mode == "burn":
            framing = frame_filter(plan["media"], project.get("export_settings", {}))
            filt = f"[0:v:0]{framing}[base];[base][1:v]overlay=eof_action=pass:repeatlast=0,pad=ceil(iw/2)*2:ceil(ih/2)*2[v]"
            cmd += [
                "-filter_complex",
                filt,
                "-map",
                "[v]",
                "-map",
                f"0:a:{meta['audio_index']}?",
                "-fps_mode",
                "passthrough",
                "-c:v",
                "libx264",
                "-threads",
                "4",
                "-crf",
                "18",
                "-preset",
                "veryfast",
                "-pix_fmt",
                "yuv420p",
                "-c:a",
                "aac",
                "-b:a",
                "192k",
                "-movflags",
                "+faststart",
            ]
        elif mode == "alpha_seq":
            cmd += [
                "-c:v",
                "prores_ks",
                "-profile:v",
                "4",
                "-pix_fmt",
                "yuva444p10le",
                "-threads",
                "3",
            ]
        else:
            cmd += [
                "-filter_complex",
                f"color=black:s={w}x{h}:r={plan['fps']}[bg];[bg][0:v]overlay=shortest=1",
                "-c:v",
                "prores_ks",
                "-profile:v",
                "3",
                "-pix_fmt",
                "yuv422p10le",
                "-threads",
                "3",
            ]
        if progress_cb:
            progress_cb(0.01, "Preparing typography")
        with tempfile.TemporaryDirectory(dir=out_path.parent) as tmp:
            dest = Path(tmp) / out_path.name
            with open(Path(tmp) / "errors", "w+b") as errors:
                src = subprocess.Popen(
                    [
                        "node",
                        str(front / "render.mjs"),
                        str(cache / "plan.json"),
                        str(cache),
                        str(FONT_DIR),
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                logs = []
                last = [time.monotonic()]

                def read_progress():
                    for line in src.stderr:
                        if line.startswith(b"FRAME "):
                            last[0] = time.monotonic()
                            if progress_cb:
                                progress_cb(
                                    0.03 + 0.94 * int(line.split()[1]) / plan["frames"],
                                    "Compositing captions",
                                )
                        elif len(logs) < 8:
                            logs.append(line.decode(errors="replace"))

                thread = Thread(target=read_progress, daemon=True)
                thread.start()
                ff = None
                try:
                    ff = subprocess.Popen(
                        cmd + [str(dest)], stdin=src.stdout, stderr=errors
                    )
                    src.stdout.close()
                    while ff.poll() is None:
                        if time.monotonic() - last[0] > 120:
                            raise RuntimeError(
                                "Renderer stalled. Verify the installed Playwright shell and retry."
                            )
                        if cancel_event and cancel_event.is_set():
                            raise JobCancelledError("Export cancelled")
                        try:
                            ff.wait(timeout=0.2)
                        except subprocess.TimeoutExpired:
                            pass
                    if ff.returncode or src.wait(timeout=30):
                        errors.seek(0)
                        raise RuntimeError(
                            "Render failed: "
                            + errors.read(1200).decode(errors="replace")
                            + "".join(logs)[:700]
                        )
                finally:
                    for proc in [ff, src]:
                        if proc and proc.poll() is None:
                            proc.terminate()
                            try:
                                proc.wait(timeout=5)
                            except subprocess.TimeoutExpired:
                                proc.kill()
                                proc.wait()
                    thread.join(timeout=3)
                    src.stderr.close()
            result = probe_video(dest)
            if abs(result["duration"] - meta["duration"]) > max(0.1, 2 / meta["fps"]):
                raise RuntimeError("Incomplete render. Previous export retained.")
            if cancel_event and cancel_event.is_set():
                raise JobCancelledError("Cancelled")
            dest.replace(out_path)
            shutil.rmtree(cache, ignore_errors=True)
        return out_path
