"""Conservative, time-linked presentation edits. Never modify the raw transcript."""

from __future__ import annotations

import re
from bisect import bisect_left
from copy import deepcopy

from .tracks import roman

# English technical names commonly interleaved with spoken Tamil. Require
# context for ambiguous words such as Sheets, Teams, Docs, and hosting.
NAMES = {
    s.casefold(): s
    for s in (
        "Google",
        "Gmail",
        "Microsoft",
        "Slack",
        "YouTube",
        "WhatsApp",
        "Instagram",
        "LinkedIn",
        "ChatGPT",
        "OpenAI",
        "NVIDIA",
        "iPhone",
        "MacBook",
        "iPad",
        "GitHub",
        "JavaScript",
        "Python",
        "WordPress",
        "Shopify",
        "Canva",
        "Photoshop",
        "DaVinci",
        "Premiere",
        "Gemini",
        "PDF",
        "HTML",
        "CSS",
        "API",
        "USB",
        "SEO",
        "URL",
        "AI",
        "DM",
    )
}
UNITS = dict(
    zip(
        "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split(),
        range(20),
    )
)
UNITS.update(
    {
        "டூ": 2,
        "ஒன்று": 1,
        "ஒரு": 1,
        "இரண்டு": 2,
        "ரெண்டு": 2,
        "மூன்று": 3,
        "நான்கு": 4,
        "ஐந்து": 5,
        "ஆறு": 6,
        "ஏழு": 7,
        "எட்டு": 8,
        "ஒன்பது": 9,
        "பத்து": 10,
    }
)
TENS = dict(
    zip(
        "twenty thirty forty fifty sixty seventy eighty ninety".split(),
        range(20, 100, 10),
    )
)
SCALES = {"thousand": 1000, "ஆயிரம்": 1000, "ஆயிரத்து": 1000, "hundred": 100, "நூறு": 100}
INDIAN = {"lakh", "lakhs", "crore", "crores", "லட்சம்", "கோடி"}
STOP = re.compile(r"[.?!]$")
TERMINAL = re.compile(r"([.,!?]+)$")


def stem(text):
    return TERMINAL.sub("", text).partition("-")[0].casefold()


def replace_stem(text, new):
    head = TERMINAL.sub("", text).partition("-")[0]
    return new + text[len(head) :]


def align_alternatives(words, rows):
    """Only admit alternatives whose acoustic intervals substantially overlap."""
    starts = [w["start"] for w in rows]
    for w in words:
        lo = bisect_left(starts, w["start"] - 0.32)
        hi = bisect_left(starts, w["end"])
        best, score = None, 0
        for candidate in rows[lo:hi]:
            intersection = min(candidate["end"], w["end"]) - max(
                candidate["start"], w["start"]
            )
            union = max(candidate["end"], w["end"]) - min(
                candidate["start"], w["start"]
            )
            if intersection > 0 and intersection / union > score:
                best, score = candidate, intersection / union
        if score >= 0.40 and best["word"] != w["word"]:
            w["alternative"] = best["word"]


def number(words, i):
    """Consume an unambiguous expression without crossing a pause or suffix."""
    group = []
    for w in words[i : i + 10]:
        if group and (
            w.get("recovered_before")
            or w["start"] - group[-1]["end"] > 0.32
            or re.search(r"[-.,!?]", group[-1]["word"])
        ):
            break
        group.append(w)
    keys = [stem(w["word"]) for w in group]
    if (
        i
        and stem(words[i - 1]["word"])
        in {"microsoft", "xbox", "norton", "fusion", "autodesk"}
        and keys[:2] == ["three", "sixty"]
        and words[i]["word"].casefold() == "three"
    ):
        return 2, "360"
    if (
        len(keys) >= 4
        and keys[:2] == ["twenty", "four"]
        and keys[3] == "seven"
        and (keys[2] == "by" or stem(group[2].get("alternative", "")) == "by")
    ):
        return 4, "24/7"
    # Never reinterpret a suffix of a longer quantity we could not parse.
    if i:
        prev = words[i - 1]
        prior = prev["word"].casefold()
        if words[i]["start"] - prev["end"] <= 0.32 and (
            prior in UNITS or prior in TENS or prior in SCALES or prior.isdigit()
        ):
            return None
    if keys[0] in UNITS and len(keys) > 1 and keys[1] in INDIAN:
        return 1, str(UNITS[keys[0]])
    if keys[0] in {"thousand", "hundred"}:
        # Bare scales in speech need a price/range marker or following amount.
        if "-" not in group[0]["word"] and (
            len(keys) < 3 or keys[1] not in UNITS or keys[2] != "hundred"
        ):
            return None
    elif keys[0] not in UNITS and keys[0] not in TENS:
        return None
    # Retain the base-1000 groups separately so "one hundred twenty
    # three thousand" cannot be split into "one hundred 23,000".
    total = hundreds = 0
    part = None
    count = 0
    for k, key in enumerate(keys):
        if key in TENS and part is None:
            part = TENS[key]
        elif key in UNITS and part is None:
            part = UNITS[key]
        elif key in UNITS and part in TENS.values() and 0 < UNITS[key] < 10:
            part += UNITS[key]
        elif key in SCALES:
            if k == 0:
                part = 1
            if part == 0:
                return None
            if SCALES[key] == 100:
                if part is None or hundreds:
                    return None
                hundreds = part * 100
            else:
                if total or not (hundreds or part):
                    return None
                total = 1000 * (hundreds + (part or 0))
                hundreds = 0
            part = None
        elif key in UNITS or key in TENS or key in INDIAN:
            return None
        else:
            break
        count = k + 1
    if not (total or hundreds) or part == 0:
        return None
    return count, f"{total + hundreds + (part or 0):,}"


def group_phrases(words):
    """Balance cue size while preferring strong punctuation and larger pauses."""
    breaks = []
    for i, w in enumerate(words):
        if (
            i + 1 == len(words)
            or STOP.search(w["word"])
            or words[i + 1]["start"] - w["end"] > 0.6
        ):
            breaks.append(i + 1)
    first = 0
    group_id = 0
    for last in breaks:
        scores = {last: 0}
        choices = {}
        for i in range(last - 1, first - 1, -1):
            best = float("inf")
            width = 0
            for j in range(i + 1, min(i + 8, last) + 1):
                w = words[j - 1]
                width += len(w["tanglish"]) + 1
                duration = w["end"] - words[i]["start"]
                if j - i > 1 and (duration > 4.5 or width > 62):
                    break
                cost = (
                    2.8 + max(0, width - 38) ** 2 * 0.021 + max(0, 1.05 - duration) * 6
                )
                if j - i == 1:
                    cost += 5
                if j < last:
                    gap = words[j]["start"] - w["end"]
                    a, b = stem(w["word"]), stem(words[j]["word"])
                    cost -= min(2, 5 * max(0, gap))
                    if w["word"].endswith((",", ":")):
                        cost -= 2
                    if a in {
                        "a",
                        "an",
                        "the",
                        "to",
                        "of",
                        "and",
                        "for",
                        "இந்த",
                        "அந்த",
                        "ஒரு",
                        "உங்க",
                        "உங்களோட",
                        "என்ன",
                        "நான்",
                        "நம்ம",
                    }:
                        cost += 3
                    if (
                        a
                        in {"google", "microsoft", "adobe", "davinci", "high", "social"}
                        or (
                            re.search(r"\d$", a)
                            and b in INDIAN | {"kg", "gb", "km", "ml", "fps"}
                        )
                        or b in {"பண்ணி", "பண்ணுங்க", "பண்ணுவோம்", "பண்றது", "தான்"}
                    ):
                        cost += 5
                    if (a, b) in {
                        ("cold", "call"),
                        ("high", "ticket"),
                        ("interior", "design"),
                        ("ad", "run"),
                        ("first", "step"),
                        ("second", "step"),
                        ("third", "step"),
                        ("number", "of"),
                        ("content", "creation"),
                        ("sales", "team"),
                        ("project", "details"),
                        ("return", "on"),
                        ("thank", "you"),
                        ("பண்ணும்", "போது"),
                    }:
                        cost += 5
                    if a in {"so", "first", "next", "second", "third"}:
                        cost += 4
                    if b in {"so", "first", "second", "third", "next"}:
                        cost -= 1.6
                    if a == b and w["word"].endswith(","):
                        cost += 6
                if cost + scores[j] < best:
                    best = cost + scores[j]
                    choices[i] = j
            scores[i] = best
        while first < last:
            group_id += 1
            end = choices[first]
            for item in words[first:end]:
                item["segment_id"] = f"seg_{group_id:05}"
            first = end


def polish(raw, engine):
    """Use context plus timestamp-matched alternate readings only for safe changes."""
    words = deepcopy(raw)
    keys = [stem(w["word"]) for w in words]
    terms = set(keys)
    changes = []
    result = []
    i = 0
    while i < len(words):
        w = words[i]
        if extra := w.get("recovered_before"):
            t = extra["word"]
            if stem(t) == "meta" and keys[i] in {"ad", "ads"}:
                t = "Meta"
            if t in ("பயோல", "பயோலே") and keys[i] in {"link", "portfolio"}:
                t = "Bio-ல"
            result.append(
                dict(
                    id=w["id"] + "_extra",
                    word=t,
                    tanglish=roman(t),
                    refs=[w["id"]],
                    timing="provider",
                    flags=["Recovered word"],
                    start=extra["start"],
                    end=extra["end"],
                )
            )
            changes.append(
                dict(
                    refs=[w["id"]],
                    before="",
                    after=t,
                    reason="Two matching gap readings",
                )
            )
        before = w["word"]
        key = keys[i]
        previous = keys[i - 1] if i and w["start"] - words[i - 1]["end"] < 0.45 else ""
        following = (
            keys[i + 1]
            if i + 1 < len(keys) and words[i + 1]["start"] - w["end"] < 0.45
            else ""
        )
        context = {
            keys[j]
            for j in range(max(0, i - 24), min(len(keys), i + 25))
            if abs(words[j]["start"] - w["start"]) < 10
        }
        alt = w.get("alternative", "")
        alt_key = stem(alt)
        reason = "Capitalization"
        text = replace_stem(before, NAMES[key]) if key in NAMES else before
        length = 1
        qty = number(words, i) if engine == "kili" else None
        if qty:
            length, formatted = qty
            tail = words[i + length - 1]
            text = replace_stem(tail["word"], formatted)
            w["end"] = tail["end"]
            reason = "Spoken quantity"
        elif previous == "google" and key in {
            "drive",
            "meet",
            "docs",
            "sheets",
            "slides",
            "forms",
            "maps",
            "cloud",
            "ads",
        }:
            text = replace_stem(before, key.title())
        elif (
            key == "sheets"
            and "google" in context
            and ("gmail" in context or "docs" in context)
        ):
            text = replace_stem(before, "Sheets")
        elif previous == "microsoft" and key in {
            "word",
            "teams",
            "excel",
            "office",
            "edge",
            "outlook",
        }:
            text = replace_stem(before, key.title())
        elif engine == "kili":
            if key == "ஸோ":
                text = replace_stem(before, "So")
            elif key == "காமனா" and alt_key == "common":
                text = alt
                reason = "Second pass · English spelling"
            elif (
                previous == "google"
                and key in {"doc", "dogs", "dog", "டாக்ஸ்"}
                and (alt_key in {"docs", "doc"} or key == "doc")
            ):
                text = replace_stem(before, "Docs")
                reason = "Second pass · product name"
            elif (
                previous == "google"
                and key.endswith("னையும்")
                and alt_key.endswith("னையும்")
                and any(t in terms for t in ("ஜெமனை", "ஜெமினி", "ஜெமினை", "gemini"))
                and key.startswith("ஜ")
            ):
                text = replace_stem(before, "Gemini-யும்")
                reason = "Repeated product name"
            elif previous == "google" and re.fullmatch(
                r"ஜெ?ம[ிு]?(?:னி|னை|ினி|னையும்)|ஜ[ெ]?மினி", key
            ):
                text = replace_stem(
                    before, "Gemini-யும்" if key.endswith("யும்") else "Gemini"
                )
                reason = "Product spelling"
            elif (
                key == "clouding"
                and alt_key == "coding"
                and following
                in {"skills", "experience", "knowledge", "language", "course"}
            ):
                text = replace_stem(before, "coding")
                reason = "Second pass · technical term"
            elif (
                key == "posting"
                and "hosting" in terms
                and {"domain", "website"}.issubset(context)
                and not context.intersection(
                    {"social", "post", "content", "instagram", "video"}
                )
            ):
                text = replace_stem(before, "hosting")
                reason = "Domain and hosting terminology"
            elif (
                alt_key == key
                and alt.endswith("?")
                and before.endswith(".")
                and key.endswith(("ங்களா", "ீங்களா", "மா"))
            ):
                text = before[:-1] + "?"
                reason = "Second pass · question"
        members = words[i : i + length]
        w["refs"] = [m["id"] for m in members]
        original = " ".join(m["word"] for m in members)
        if (
            engine == "kili"
            and text.isascii()
            and text
            and (not result or STOP.search(result[-1]["word"]))
            and text[0].islower()
            and text[1:] == text[1:].lower()
        ):
            text = text[0].upper() + text[1:]
        if original != text:
            changes.append(
                dict(refs=w["refs"], before=original, after=text, reason=reason)
            )
        w["word"] = text
        w["tanglish"] = roman(text)
        w["flags"] = sorted({flag for m in members for flag in m.get("flags", [])})
        if any(m.get("timing") != "provider" for m in members):
            w["timing"] = "estimated"
        result.append(w)
        i += length
    group_phrases(result)
    return result, changes


def recover_gap(left, right, readings):
    """Require the same new word in two independently cropped speech windows."""
    candidates = []
    for rows in readings:
        found = [
            w
            for w in rows
            if left["end"] <= (w["start"] + w["end"]) / 2 < right["start"]
            and min(right["start"], w["end"]) - max(left["end"], w["start"]) >= 0.075
        ]
        if len(found) != 1:
            return None
        candidates.append(found[0])
    if len(candidates) != 2:
        return None
    first, second = candidates
    a, b = (TERMINAL.sub("", row["word"]).casefold() for row in candidates)
    if (
        len(a) < 2
        or a != b
        or re.search(r"\d", a)
        or stem(a) in {stem(left["word"]), stem(right["word"])}
    ):
        return None
    if (
        abs(first["start"] - second["start"]) > 0.12
        or abs(first["end"] - second["end"]) > 0.16
    ):
        return None
    start = max(left["end"], first["start"], second["start"])
    end = min(right["start"], first["end"], second["end"])
    if end - start < 0.075:
        return None
    return dict(word=first["word"], start=start, end=end)
