"""Export private local benchmark copies for review. Never mutate source projects."""

import argparse
import json
from pathlib import Path

from backend.services.projects.store import subtitles
from backend.services.transcription.tracks import propose


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("bench", type=Path)
    parser.add_argument("destination", type=Path)
    opt = parser.parse_args()
    opt.destination.mkdir(exist_ok=True, parents=True)
    for path in sorted((opt.bench / "projects").glob("kili*.json")):
        p = json.loads(path.read_text())
        name = Path(p["media"]["path"]).stem
        for track in ("tamil", "tanglish"):
            txt = subtitles(p["tracks"][track])
            (opt.destination / f"{name}.{track}.srt").write_text(txt)
        english = p["tracks"]["english"]
        choices = propose(p, "english", [c["id"] for c in english])
        lookup = {r["id"]: r for r in choices}
        review = []
        for c in english:
            r = lookup.get(c["id"], {})
            if not r.get("after"):
                review.append(c["id"])
                continue
            c.update(text=r["after"], review=["Review translation"])
        if not review:
            (opt.destination / f"{name}.english-draft.srt").write_text(
                subtitles(english)
            )
        (opt.destination / f"{name}.translation-review.json").write_text(
            json.dumps(choices, indent=2, ensure_ascii=False)
        )
        print(
            name, len(choices), "suggestions. Missing or rejected", review, flush=True
        )


if __name__ == "__main__":
    main()
