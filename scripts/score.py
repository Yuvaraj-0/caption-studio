"""Score independently labelled clips against real engine output, without external services."""

import argparse
import json
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path

import numpy as np


def norm(text):
    return " ".join(
        "".join(
            c
            for c in unicodedata.normalize("NFC", text).casefold()
            if not unicodedata.category(c).startswith("P")
        ).split()
    )


def distance(ref, hyp):
    # Each tuple stores overall edit distance, substitutions, deletions and insertions.
    prev = [(i, 0, 0, i) for i in range(len(hyp) + 1)]
    for i, x in enumerate(ref, 1):
        cur = [(i, 0, i, 0)]
        for j, y in enumerate(hyp, 1):
            if x == y:
                cur.append(prev[j - 1])
            else:
                a, b, c, d = prev[j - 1]
                e, f, g, h = prev[j]
                k, l, m, n = cur[-1]
                cur.append(
                    min(
                        (a + 1, b + 1, c, d), (e + 1, f, g + 1, h), (k + 1, l, m, n + 1)
                    )
                )
        prev = cur
    return prev[-1]


def score(ref, hyp):
    a = [norm(w["word"]) for w in ref["words"]]
    b = [norm(w["word"]) for w in hyp]
    edits, sub, delete, insert = distance(a, b)
    ca = "".join(a)
    cer = distance(ca, "".join(b))[0] / max(len(ca), 1)
    pairs = SequenceMatcher(None, a, b, autojunk=False).get_matching_blocks()
    errors = [
        abs(ref["words"][i + k]["start"] - hyp[j + k]["start"]) * 1000
        for i, j, n in pairs
        for k in range(n)
    ]
    missing = [
        s for s in ref.get("protected", []) if s not in " ".join(w["word"] for w in hyp)
    ]
    return dict(
        words=len(a),
        wer=edits / max(1, len(a)),
        cer=cer,
        substitutions=sub,
        deletions=delete,
        insertions=insert,
        protected_missing=missing,
        matched=len(errors),
        unmatched=len(a) - len(errors),
        median_p95_ms=np.percentile(errors, [50, 95]).tolist() if errors else None,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("reference", type=Path)
    parser.add_argument("project", type=Path)
    args = parser.parse_args()
    ref = json.loads(args.reference.read_text())
    p = json.loads(args.project.read_text())
    if not ref.get("verified") or ref["checksum"] != p["media"]["checksum"]:
        raise SystemExit(
            "Require an independently verified reference for this exact recording"
        )
    print(json.dumps(score(ref, p["original"]["words"]), ensure_ascii=False, indent=2))
