"""Language and engine choices shared with the new-project form."""

import json

from backend.config import ROOT_DIR

ROUTES = json.loads((ROOT_DIR / "shared/recognition.json").read_text())
ALIASES = {"tamil": "ta", "tanglish": "mixed", "english": "en"}


def resolve(lang=None, mode=None):
    if lang is None:
        lang = (
            "en"
            if mode == "parakeet"
            else "mixed"
            if mode in (None, "default", "kili")
            else "auto"
        )
    if not isinstance(lang, str):
        raise ValueError("Unknown speech language")
    lang = ALIASES.get(lang.lower(), lang.lower())
    if lang not in ROUTES:
        raise ValueError("Unknown speech language")
    if mode in (None, "default"):
        mode = ROUTES[lang]["engine"]
    if mode == "kili" and lang == "en":
        raise ValueError("Select Parakeet, MLX or Saaras for English-only speech")
    if mode == "parakeet" and lang != "en":
        raise ValueError("Parakeet v2 requires English as the spoken language")
    return lang, mode
