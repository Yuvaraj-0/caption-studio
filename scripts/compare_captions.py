"""Compare fresh text with local edits. Never label the edits as independent ground truth."""

import argparse
import json
from pathlib import Path

from backend.services.projects.store import subtitles
from scripts.score import distance, norm


def evaluate(fresh, reference, repeat=None):
    if fresh["analysis"].get("reused"):
        raise ValueError("Cannot measure recognition on reused captions")
    if fresh["media"]["checksum"] != reference["media"]["checksum"]:
        raise ValueError("Not the same recording")
    if repeat:
        if repeat["media"]["checksum"] != fresh["media"]["checksum"] or not repeat[
            "analysis"
        ].get("reused"):
            raise ValueError("Expected a repeat run with matching saved captions")
    out = {}
    for track, field in (("tamil", "word"), ("tanglish", "tanglish")):
        expected = norm(" ".join(c["text"] for c in reference["tracks"][track])).split()
        raw = norm(" ".join(w[field] for w in fresh["original"]["words"])).split()
        revised = norm(" ".join(c["text"] for c in fresh["tracks"][track])).split()
        out[track] = {
            "reference_words": len(expected),
            "raw_edits": distance(expected, raw)[0],
            "automatic_edits": distance(expected, revised)[0],
        }
    if repeat:
        out["repeat_srt_match"] = {
            lang: subtitles(cues) == subtitles(repeat["tracks"][lang])
            for lang, cues in reference["tracks"].items()
        }
    return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fresh", type=Path)
    parser.add_argument("reference", type=Path)
    parser.add_argument("--repeat", type=Path)
    args = parser.parse_args()

    def projects(folder):
        return {
            p["media"]["checksum"]: p
            for path in (folder / "projects").glob("*.json")
            for p in [json.loads(path.read_text())]
        }

    docs = projects(args.fresh)
    repeat = projects(args.repeat) if args.repeat else {}
    report = {}
    for f in sorted(args.reference.glob("*.project.json")):
        doc = json.loads(f.read_text())
        key = doc["media"]["checksum"]
        report[f.name] = evaluate(docs[key], doc, repeat[key] if args.repeat else None)
    if not report:
        raise ValueError("No references found")
    print(json.dumps(report, indent=2))
    if args.repeat and not all(
        all(row["repeat_srt_match"].values()) for row in report.values()
    ):
        raise SystemExit("Caption memory verification failed")


if __name__ == "__main__":
    main()
