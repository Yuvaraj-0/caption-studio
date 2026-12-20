"""Run every file through the real job queue in an isolated directory."""

import argparse
import asyncio
import json
import os
import resource
import shutil
import tempfile
import time
from pathlib import Path


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("media", type=Path, nargs="+")
    parser.add_argument(
        "--engine",
        choices=["kili", "parakeet", "accurate", "fast", "flex"],
        default=None,
    )
    parser.add_argument("--lang", default="mixed")
    parser.add_argument("--render", action="store_true")
    parser.add_argument(
        "--reuse-captions",
        action="store_true",
        help="Allow exact-match caption memory. Disabled during fresh scoring.",
    )
    parser.add_argument(
        "--raw",
        action="store_true",
        help="Disable the second pass and text normalization.",
    )
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    out = args.out or Path(tempfile.mkdtemp(prefix="captions-bench-"))
    if out.resolve() == Path("data").resolve():
        raise ValueError("Use an isolated test directory")
    os.environ.update(CAPTION_DATA_DIR=str(out.resolve()), HF_HUB_OFFLINE="1")
    from backend.app import app, lifespan
    from backend.services.transcription.routing import resolve
    from backend.util import digest

    args.lang, engine = resolve(args.lang, args.engine)
    print("Artifacts", out, flush=True)
    async with lifespan(app):
        db = app.state.job_db

        async def submit(pid, kind, **payload):
            start = time.monotonic()
            jid = pid + "_" + kind + "_" + str(time.time_ns())
            db.create_job(jid, pid, kind, payload)
            await app.state.runner.enqueue(jid)
            while (j := db.get_job(jid))["status"] in ("queued", "running"):
                await asyncio.sleep(0.2)
            if j["status"] != "done":
                raise RuntimeError(j["error"] or j["message"])
            return round(time.monotonic() - start, 2)

        stats = []
        for i, path in enumerate(args.media):
            pid = engine + str(i)
            dest = out / "uploads" / path.name
            if not dest.exists():
                shutil.copyfile(path, dest)
            if digest(dest) != digest(path):
                raise ValueError(
                    "Different media at the same path. Use a new benchmark directory."
                )
            if not (out / "projects" / (pid + ".json")).exists():
                elapsed = await submit(
                    pid,
                    "transcribe",
                    mode=args.engine,
                    lang=args.lang,
                    enhance=not args.raw,
                    reuse_captions=args.reuse_captions,
                    video_path=dest.name,
                )
            else:
                elapsed = None
            p = app.state.store.load(pid)
            if (
                p["media"]["checksum"] != digest(dest)
                or p["original"]["language"] != args.lang
            ):
                raise ValueError(
                    "Input or language differs from previous job. Use a new benchmark directory."
                )
            w = p["transcription"]["words"]
            row = dict(
                file=path.name,
                engine=p["analysis"]["engine"],
                track=p["caption_settings"]["language_mode"],
                reused=bool(p["analysis"].get("reused")),
                adjustments=len(p["analysis"].get("corrections", [])),
                seconds=p["media"]["duration"],
                wall=elapsed,
                words=len(w),
                first=w[0]["start"] if w else None,
                last=w[-1]["end"] if w else None,
                issues=p["analysis"]["issues"],
                flagged_words=sum(bool(t.get("flags")) for t in w),
                revision=p["analysis"]["revision"],
                peak_rss=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            )
            ledger = p["analysis"]["ledger"]
            if row["reused"] and not args.reuse_captions:
                raise ValueError(
                    "Found a project that reused captions. Run with a new --out path."
                )
            if row["engine"] != engine or (
                engine in ("kili", "parakeet")
                and bool(p["analysis"].get("enhanced")) == args.raw
            ):
                raise ValueError(
                    "Existing benchmark has different settings. Use a new --out path."
                )
            assert ledger[0]["start"] == 0 and all(
                a["end"] == b["start"] for a, b in zip(ledger, ledger[1:])
            )
            assert all(v["status"] in ("ok", "silence", "review") for v in ledger)
            if args.render:
                row["render"] = await submit(pid, "render", mode="burn")
            stats.append(row)
            print(row, flush=True)
            (out / ("renders.json" if args.render else "benchmark.json")).write_text(
                json.dumps(stats, indent=2)
            )


if __name__ == "__main__":
    asyncio.run(main())
