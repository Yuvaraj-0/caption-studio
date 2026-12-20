"""Source-linked caption tracks. Translation operates only on supplied text."""

import os
import re
import unicodedata
from collections import Counter
from functools import lru_cache
from pathlib import Path

from tanglish_srt import convert

LANGUAGES = ("tamil", "tanglish", "english")
CASUAL = {
    "அததான்": "adhadhaan",
    "அதுதான்": "adhudhaan",
    "அத": "adha",
    "அதாவது": "adhaavadhu",
    "இதுதான்": "idhudhaan",
    "இத": "idha",
    "எங்க": "enga",
    "நாங்க": "naanga",
    "உங்களோட": "ungaloda",
    "ஓட": "oda",
    "பண்ணுவாங்க": "pannuvaanga",
    "பண்ணிக்கோங்க": "pannikkonga",
    "பண்ணிக்கலாம்": "pannikkalaam",
    "பண்றீங்கன்னா": "panreenganna",
    "பண்றதுக்கு": "panradhukku",
    "பண்றேன்": "panren",
    "பண்றோம்னா": "panromna",
    "பண்ணணும்னா": "pannanumna",
    "எல்லாருக்கும்": "ellarukkum",
    "எவ்வளவு": "evvalavu",
    "வரைக்கும்": "varaikkum",
    "இருக்கீங்களா": "irukkeengala",
    "இருக்காது": "irukkaadhu",
    "வச்சிருக்கேன்": "vachirukken",
    "வச்சிருக்கும்": "vachirukkum",
    "மாதிரியான": "maadhiriyaana",
    "வாங்கணும்": "vaanganum",
    "தருவோம்": "tharuvom",
    "சொன்ன": "sonna",
    "சேர்ந்து": "serndhu",
    "சேர்த்து": "serthu",
    "செலவாகும்": "selavaagum",
    "ரொம்ப": "romba",
    "கொடுத்த": "kodutha",
    "கொடுத்திருக்காங்க": "koduthirukkaanga",
    "குடுத்து": "kuduthu",
    "வந்தா": "vandha",
    "போது": "podhu",
    "தேவையில்ல": "thevaiyilla",
    "போதும்": "podhum",
    "ஆகும்": "aagum",
    "ஆன": "aana",
    "தெரியும்": "theriyum",
    "தெரியாது": "theriyaadhu",
    "உங்க": "unga",
    "பண்ணும்போது": "pannumbodhu",
    "பண்ணும்": "pannum",
    "எப்படி": "eppadi",
    "வந்து": "vandhu",
    "அந்த": "andha",
    "இது": "idhu",
    "இருந்து": "irundhu",
    "மாதிரி": "maadhiri",
    "அதான்": "adhaan",
    "சொல்லி": "solli",
    "சொல்ல": "solla",
    "தரேன்": "tharen",
    "இருக்கு": "irukku",
    "உங்களுக்கு": "ungalukku",
    "நம்ம": "namma",
    "இதுக்கு": "idhukku",
    "இல்ல": "illa",
    "பண்ணி": "panni",
    "வேணும்னா": "venumna",
    "குடுத்துட்டு": "kuduthuttu",
    "அவங்க": "avanga",
    "வீடியோ": "video",
    "நல்லா": "nalla",
    "பாருங்க": "paarunga",
    "போல": "pola",
    "ஆனா": "aana",
    "கூட": "kooda",
    "எனக்கு": "enakku",
    "பண்றது": "panradhu",
    "இருந்தா": "irundha",
    "அப்படின்னா": "appadinna",
    "இன்னைக்கு": "innaikku",
    "நாம": "naama",
    "பண்ணலாம்": "pannalaam",
    "இந்த": "indha",
    "பண்ணாதீங்க": "pannaadheenga",
    "ஆமா": "aamaa",
    "அது": "adhu",
    "தான்": "dhaan",
    "ல": "la",
    "க்கு": "ku",
    "பண்ணுங்க": "pannunga",
    "என்ன": "enna",
    "வணக்கம்": "vanakkam",
    "இப்போ": "ippo",
    "ஒரு": "oru",
    "நீங்க": "neenga",
    "நான்": "naan",
    "பற்றி": "patri",
}


@lru_cache(maxsize=8192)
def roman_word(word):
    return CASUAL.get(word) or convert(word)


def roman(text, glossary=None):
    glossary = {unicodedata.normalize("NFC", k): v for k, v in (glossary or {}).items()}

    def word(m):
        token = m.group()
        return glossary.get(token) or roman_word(token)

    return re.sub("[஀-௿]+", word, unicodedata.normalize("NFC", text))


@lru_cache(maxsize=1)
def translator(to_english):
    key = "INDIC_EN" if to_english else "EN_INDIC"
    folder = Path(os.getenv(key + "_DIR", ""))
    if (
        not os.getenv(key + "_REVISION")
        or folder.name != os.getenv(key + "_REVISION")
        or not (folder / "config.json").is_file()
    ):
        raise ValueError(
            f"Set up the reviewed {key} IndicTrans2 snapshot or import subtitles"
        )
    from IndicTransToolkit.processor import IndicProcessor
    from transformers import AutoModelForSeq2SeqLM, AutoTokenizer

    kw = dict(trust_remote_code=True, local_files_only=True)
    return (
        AutoTokenizer.from_pretrained(str(folder), **kw),
        AutoModelForSeq2SeqLM.from_pretrained(str(folder), **kw).eval(),
        IndicProcessor(inference=True),
    )


def translate(texts, to_english):
    if not os.getenv("INDIC_EN_DIR" if to_english else "EN_INDIC_DIR"):
        from .m2m import run

        return run(texts, to_english)
    tok, model, processor = translator(to_english)
    import torch

    src, tgt = ("tam_Taml", "eng_Latn") if to_english else ("eng_Latn", "tam_Taml")
    result = []
    for i in range(0, len(texts), 8):
        batch = processor.preprocess_batch(texts[i : i + 8], src_lang=src, tgt_lang=tgt)
        with torch.inference_mode():
            tokens = model.generate(
                **tok(batch, padding=True, return_tensors="pt"),
                max_new_tokens=192,
                num_beams=3,
            )
        decoded = tok.batch_decode(tokens, skip_special_tokens=True)
        result.extend(processor.postprocess_batch(decoded, lang=tgt))
    if len(result) != len(texts):
        raise ValueError("Translation count mismatch")
    return result


def translation_risk(source, value, glossary):
    if not value.strip():
        return "Empty or incomplete translation"

    def quantities(text):
        return Counter(re.findall(r"[₹$€£]?\d+(?:[.,:/]\d+)*(?:%|[a-zA-Z]+)?", text))

    if quantities(source) != quantities(value):
        return "Check changed quantity"
    terms = re.findall(r"\b[A-Z][a-z]+[A-Z]\w*|\b[A-Z]{2,}\b", source)
    terms.extend(t for t in glossary if t.isascii() and t in source)
    if any(t not in value for t in terms):
        return "Check missing name"

    def negative(text):
        return bool(
            re.search(
                r"இல்ல|ா[தட]ீங்க|ா[தட]ு|கூடாது|வேண்டா|\b(?:no|never|not|without|cannot)\b|n['’]t\b",
                text,
                re.I,
            )
        )

    if negative(source) != negative(value):
        return "Check changed negation"
    for size in range(1, 5):
        words = value.casefold().split()
        for i in range(len(words) - 3 * size + 1):
            if (
                words[i : i + size] * 3 == words[i : i + size * 3]
                and " ".join(words[i : i + size * 3]) not in source.casefold()
            ):
                return "Check repeated translation"
    return None


def propose(p, track, ids):
    if track not in LANGUAGES:
        raise ValueError("Unknown track")
    src = "english" if p["source_track"] == "english" and track == "tamil" else "tamil"
    source = p["tracks"][src]
    if len(set(ids)) != len(ids) or set(ids) - {c["id"] for c in p["tracks"][track]}:
        raise ValueError("Duplicate or unknown cue")
    ids = set(ids)
    by_word = {}
    for idx, c in enumerate(source):
        for ref in c["refs"]:
            by_word.setdefault(ref, set()).add(idx)
    proposals = []
    for cue in p["tracks"][track]:
        if cue["locked"] or cue["id"] not in ids:
            continue
        linked = [
            source[i]
            for i in sorted({j for r in cue["refs"] for j in by_word.get(r, ())})
        ]
        text = " ".join(c["text"] for c in linked).strip()
        if text:
            proposals.append(dict(id=cue["id"], source=text, before=cue["text"]))
    if not proposals:
        return []
    src_text = [r["source"] for r in proposals]
    if track == "tanglish":
        values = [roman(t, p["glossary"]) for t in src_text]
    elif src != track:
        values = translate(src_text, track == "english")
    else:
        raise ValueError("Edit original speech directly")
    if len(values) != len(proposals):
        raise ValueError("Translation count mismatch")
    for row, value in zip(proposals, values):
        risk = (
            None
            if track == "tanglish"
            else translation_risk(row["source"], value, p["glossary"])
        )
        if risk:
            row["warning"] = risk + ". Previous text retained."
            row["after"] = row["before"]
            continue
        row["after"] = value
    return proposals
