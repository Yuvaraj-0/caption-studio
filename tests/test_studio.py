import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import MagicMock, patch
from xml.etree import ElementTree as ET

tmp = tempfile.TemporaryDirectory()
root = Path(tmp.name)
os.environ.update(CAPTION_DATA_DIR=str(root), HF_HUB_OFFLINE="1")
import numpy as np
from fastapi.testclient import TestClient

from backend.adapters.storage import LocalStorageAdapter
from backend.adapters.transcription import JobCancelledError, MemoryPressureError
from backend.app import app
from backend.config import PRESET_IDS
from backend.services.projects.store import ProjectStore
from backend.services.rendering.ass_builder import karaoke
from backend.services.rendering.composition import composition, validate_output
from backend.services.rendering.ffmpeg_renderer import FFmpegRenderAdapter
from backend.services.transcription.mlx_engine import SR, SpeechEngine, plan, stitch
from backend.services.transcription.polish import (
    align_alternatives,
    polish,
    recover_gap,
)
from backend.services.transcription.providers import Local, Sarvam
from backend.services.transcription.routing import resolve
from backend.services.transcription.tracks import propose, roman, translation_risk
from backend.util import digest
from transcribe import INITIAL_PROMPT, clean_segments, probe_video


def ff(*args):
    subprocess.run(["ffmpeg", "-v", "error", "-y", *map(str, args)], check=True)


def tokens():
    return [
        dict(id="a", word="தமிழ்", start=0.05, end=0.4),
        dict(id="b", word="Resolve-ல", start=0.65, end=1.0),
    ]


def make_project(name):
    return store.create_from_transcription(
        name, name, "uploads/a.mp4", 320, 180, 30, 1.5, "fixture", "mixed", tokens(), []
    )


def setUpModule():
    global store, clip
    store = ProjectStore(LocalStorageAdapter())
    clip = root / "uploads/a.mp4"
    ff(
        "-f",
        "lavfi",
        "-i",
        "testsrc2=size=320x180:rate=30:duration=1.5",
        "-f",
        "lavfi",
        "-i",
        "sine=duration=1.5",
        "-c:v",
        "libx264",
        "-c:a",
        "aac",
        clip,
    )


def tearDownModule():
    tmp.cleanup()


class FontTests(unittest.TestCase):
    source = Path(__file__).resolve().parents[1] / "frontend/public/fonts"

    def test_local_library_and_desktop_export(self):
        raw = (self.source / "kavivanar-tamil-400-normal.woff2").read_bytes()
        p = make_project("uploaded_font")
        with TestClient(app) as client:
            def upload(name):
                return client.post("/api/fonts", files={"file": (name, raw)})

            result = upload("handwriting.woff2")
            self.assertEqual(result.status_code, 200, result.text)
            face = result.json()
            self.assertTrue(face["tamil"])
            self.assertEqual(face["name"], "Kavivanar")
            self.assertEqual(upload("renamed.WOFF2").json(), face)
            self.assertEqual(client.get("/api/fonts").json().count(face), 1)
            key = face["family"]
            self.assertEqual(client.get("/api/fonts/" + key).content, raw)
            self.assertEqual(client.get("/api/fonts/unknown").status_code, 404)
            self.assertEqual(upload("handwriting.otf").status_code, 422)
            saved = store.apply_patch(
                p["project_id"], {"caption_settings": {"font": key}}
            )
            self.assertEqual(saved["tracks"], p["tracks"])
            ass = client.post(
                "/api/exports/uploaded_font/text",
                json={"track": "tanglish", "format": "ass"},
            )
            self.assertIn("Style: Default,Kavivanar,", ass.text)
            self.assertEqual(store.load(p["project_id"])["caption_settings"]["font"], key)

    def test_bad_font_and_missing_render_assets(self):
        from backend.services.fonts import MAX_BYTES, add_font, render_fonts
        from backend.services.rendering.ffmpeg_renderer import render_plan

        for raw in [b"not a font", b"wOF2" + bytes(100), bytes(MAX_BYTES + 1)]:
            with self.assertRaises(ValueError):
                add_font("broken.woff2", raw)
        p = make_project("font_plan")
        raw = (self.source / "oswald-latin-700-normal.woff2").read_bytes()
        face = add_font("headline.woff2", raw)
        c = p["tracks"]["tanglish"][0]
        c["wordStyles"] = {"0": {"font": face["family"]}}
        self.assertEqual(render_fonts(render_plan(p)), [face])
        c.update(tokens=[], timing="phrase-only")
        self.assertEqual(render_fonts(render_plan(p)), [face])
        c["style"]["font"] = "CCFont_" + "0" * 64
        with self.assertRaisesRegex(ValueError, "unavailable"):
            render_fonts(render_plan(p))
        p["caption_settings"] = p["styles"]["tamil"]
        self.assertEqual(render_fonts(render_plan(p)), [])


class CreatorTests(unittest.TestCase):
    def test_single_word_appearance(self):
        p = make_project("word_appearance")
        cue = p["tracks"]["tanglish"][0]
        original_tokens = list(cue["tokens"])
        style = dict(font="Poppins", weight=800, font_size=42, offsetX=-12, offsetY=32)
        cue["wordStyles"] = {"0": style}
        with TestClient(app) as client:
            path = "/api/projects/word_appearance"
            data = {"revision": 0, "tracks": p["tracks"]}
            result = client.patch(path, json=data)
            self.assertEqual(result.status_code, 200, result.text)
            saved = client.get(path).json()
            self.assertEqual(saved["tracks"], p["tracks"])
            self.assertEqual(saved["tracks"]["tanglish"][0]["tokens"], original_tokens)
            data["revision"] = saved["revision"]
            for key, invalid in (
                ("offsetX", False),
                ("offsetX", "1"),
                ("offsetY", -16385),
                ("offsetX", 16385),
                ("weight", 1001),
                ("font_size", 0),
                ("font", []),
            ):
                cue["wordStyles"]["0"] = {**style, key: invalid}
                self.assertEqual(client.patch(path, json=data).status_code, 422)
            self.assertEqual(client.get(path).json()["revision"], data["revision"])

    def test_framing(self):
        media = {"width": 1920, "height": 1080}
        for ratio, size in {
            "9:16": (1080, 1920),
            "4:5": (1080, 1350),
            "1:1": (1080, 1080),
            "16:9": (1920, 1080),
            "source": (1920, 1080),
        }.items():
            out = composition(media, {"ratio": ratio})
            self.assertEqual((out["width"], out["height"]), size)
        self.assertIs(composition(media, {}), media)
        for bad in (
            {"fps": True},
            {"fps": 31},
            {"resolution": -1},
            {"focusX": 2},
            {"background": "red;crop"},
            {"fit": "stretch"},
            {"ratio": "9:17"},
        ):
            with self.assertRaises(ValueError):
                validate_output(bad)

    def test_template_and_saved_output(self):
        p = make_project("look")
        cue = p["tracks"]["tanglish"][0]
        cue["emoji"] = "💡"
        p["caption_settings"].update(
            autoEmphasis=True, emojiMotion="float", pageWords=3
        )
        with TestClient(app) as c:
            body = {
                "tracks": p["tracks"],
                "caption_settings": p["caption_settings"],
                "export_settings": {"ratio": "9:16", "resolution": 720, "fps": 25},
                "revision": 0,
            }
            r = c.patch("/api/projects/look", json=body)
            self.assertEqual(r.status_code, 200, r.text)
            doc = c.get("/api/projects/look").json()
            self.assertEqual(doc["export_settings"], body["export_settings"])
            self.assertEqual(doc["tracks"]["tanglish"][0]["emoji"], "💡")
            label = {"project_id": "look", "revision": 0, "name": "Launch"}
            self.assertEqual(c.post("/api/templates", json=label).status_code, 409)
            item = c.post("/api/templates", json=dict(label, revision=1)).json()
            self.assertTrue(item["settings"]["autoEmphasis"])
            self.assertEqual(item["edge"], 180)
            self.assertNotIn("tracks", item)
            self.assertNotIn("language_mode", item["settings"])
            self.assertIn(item, c.get("/api/templates").json())
            self.assertTrue(c.delete("/api/templates/" + item["id"]).json()["deleted"])
            self.assertNotIn(item, c.get("/api/templates").json())
            self.assertEqual(
                c.patch(
                    "/api/projects/look", json={"caption_settings": {"pageWords": -1}}
                ).status_code,
                422,
            )
            self.assertEqual(
                c.patch(
                    "/api/projects/look",
                    json={"export_settings": {"background": "red,crop"}},
                ).status_code,
                422,
            )
            self.assertEqual(c.get("/api/projects/look").json()["revision"], 1)
            srt = c.post(
                "/api/exports/look/text", json={"track": "tanglish", "format": "srt"}
            ).text
            self.assertIn(cue["text"], srt)
            self.assertNotIn("💡", srt)

    @unittest.skipUnless(
        os.getenv("CAPTION_RENDER_TESTS"), "opt-in Chromium export test"
    )
    def test_social_renders(self):
        p = make_project("social")
        p["tracks"]["tanglish"][0]["emoji"] = "🎬"
        p["caption_settings"].update(
            entrance="rise", emojiMotion="pop", activeColor=True
        )
        for ratio, fit, mode, w, h in [
            ("9:16", "cover", "burn", 720, 1280),
            ("4:5", "contain", "burn", 720, 900),
            ("1:1", "contain", "alpha_seq", 720, 720),
            ("16:9", "cover", "matte", 1280, 720),
        ]:
            p["export_settings"] = dict(
                ratio=ratio,
                fit=fit,
                resolution=720,
                fps=24,
                focusX=0.2,
                background="#243340",
            )
            dst = root / (
                ratio.replace(":", "x") + (".mp4" if mode == "burn" else ".mov")
            )
            FFmpegRenderAdapter().render_video(
                p, clip, dst, root / "social-cache", mode
            )
            result = probe_video(dst)
            self.assertEqual((result["width"], result["height"]), (w, h))
            self.assertEqual(result["fps"], 24)
            self.assertEqual(result["has_audio"], mode == "burn")
            self.assertAlmostEqual(result["duration"], 1.5, places=2)


class DataTests(unittest.TestCase):
    def test_language_selection(self):
        self.assertEqual(resolve(), ("mixed", "kili"))
        for name in ("tamil", "ta", "tanglish", "mixed"):
            self.assertEqual(resolve(name)[1], "kili")
        self.assertEqual(resolve("english"), ("en", "parakeet"))
        self.assertEqual(resolve("ta", "accurate"), ("ta", "accurate"))
        self.assertEqual(resolve("auto"), ("auto", "fast"))
        with self.assertRaises(ValueError):
            resolve("ta", "parakeet")
        with self.assertRaises(ValueError):
            resolve("en", "kili")

    def test_presentation_is_separate(self):
        raw = [
            dict(id=f"w{i}", start=0.25 * i, end=0.25 * (i + 1), word=word)
            for i, word in enumerate(
                "தமிழ் two thousand-ல இருந்து fifty thousand Google dogs".split()
            )
        ]
        raw[-1]["alternative"] = "doc"
        p = store.create_from_transcription(
            "profile",
            "sample",
            "uploads/a.mp4",
            320,
            180,
            30,
            2.0,
            "test",
            "ta",
            raw,
            [],
            dict(enhanced=True, engine="kili"),
        )
        self.assertEqual(p["caption_settings"]["language_mode"], "tamil")
        self.assertEqual(p["original"]["words"][-1]["word"], "dogs")
        self.assertEqual(
            " ".join(c["text"] for c in p["tracks"]["tamil"]),
            "தமிழ் 2,000-ல இருந்து 50,000 Google Docs",
        )
        self.assertEqual(
            [r for c in p["tracks"]["tamil"] for r in c["refs"]], [w["id"] for w in raw]
        )
        self.assertIn("2,000-la", " ".join(c["text"] for c in p["tracks"]["tanglish"]))

    def test_boundaries_and_counterexamples(self):
        for text in (
            "Two dogs posting videos",
            "Google dogs",
            "I hate clouding the issue",
            "One two three",
            "Zero hundred",
            "One two thousand",
            "Twenty four seven",
            "500 thousand",
            "Don't delete this clip.",
            "Yes, yes.",
            "₹1,500 4K-ல",
        ):
            words = [
                dict(id=str(i), word=x, start=i, end=i + 0.95)
                for i, x in enumerate(text.split())
            ]
            processed, _ = polish(words, "kili")
            self.assertEqual(" ".join(x["word"] for x in processed), text)
        first = dict(word="dogs", start=0, end=0.2)
        align_alternatives([first], [dict(word="Docs", start=0.21, end=0.37)])
        self.assertNotIn("alternative", first)

    def test_compound_quantities(self):
        for phrase, expected in [
            ("One hundred twenty three thousand four hundred fifty six.", "123,456."),
            ("Fifty thousand-க்கு", "50,000-க்கு"),
            ("Twenty four by seven", "24/7"),
            ("Three lakhs", "3 lakhs"),
            ("Thousand five hundred", "1,500"),
        ]:
            words = [
                dict(id=str(i), word=x, start=i, end=i + 0.95)
                for i, x in enumerate(phrase.split())
            ]
            processed, _ = polish(words, "kili")
            self.assertEqual(" ".join(x["word"] for x in processed), expected)
            self.assertEqual(
                [r for w in processed for r in w["refs"]], [w["id"] for w in words]
            )

    def test_two_matching_readings(self):
        left = dict(word="our", end=0.4)
        right = dict(word="ad", start=0.8)
        middle = dict(word="Meta", start=0.42, end=0.72)
        self.assertEqual(recover_gap(left, right, [[middle], [middle]]), middle)
        for suspect in ("ad", "dog", "50"):
            self.assertIsNone(
                recover_gap(left, right, [[middle], [dict(middle, word=suspect)]])
            )
        self.assertIsNone(recover_gap(left, right, [[middle], []]))
        next_onset = dict(word="add", start=0.74, end=0.82)
        self.assertEqual(
            recover_gap(left, right, [[middle, next_onset], [middle]]), middle
        )
        self.assertIsNone(
            recover_gap(left, right, [[middle], [dict(middle, word="Meta-ல")]])
        )

    def test_legacy_edit_revision(self):
        p = make_project("migration")
        p["schema_version"] = "1.0"
        path = store.storage.project_path("migration")
        path.write_text(json.dumps(p))
        old = path.read_bytes()
        doc = store.apply_patch(
            "migration", dict(revision=0, words=[dict(id="a", word="வாழ்க்கை")])
        )
        self.assertEqual(path.with_suffix(".before-v2.bak").read_bytes(), old)
        self.assertEqual(len(doc["transcription"]["words"]), 2)
        self.assertIn("வாழ்க்கை", doc["transcription"]["segments"][0]["text"])
        self.assertEqual(doc["original"]["words"][0]["word"], "தமிழ்")
        with self.assertRaises(ValueError):
            store.apply_patch("migration", dict(revision=0, project_name="old"))
        with self.assertRaises(ValueError):
            store.apply_patch("migration", dict(words=[dict(word="bad")]))
        self.assertEqual(store.load("migration"), doc)

    def test_unrecognized_schema(self):
        path = store.storage.project_path("future")
        path.write_text('{"schema_version":"3.1"}')
        with self.assertRaises(ValueError):
            store.load("future")
        self.assertEqual(json.loads(path.read_text())["schema_version"], "3.1")

    def test_v0(self):
        path = store.storage.project_path("vzero")
        path.write_text(json.dumps(dict(duration=2, words=tokens())))
        self.assertEqual(store.load("vzero")["schema_version"], "2.0")
        path.write_text(json.dumps(dict(words=tokens())))
        self.assertEqual(store.load("vzero")["media"]["duration"], 1)

    def test_legacy_lock(self):
        doc = make_project("legacylock")
        cue = doc["tracks"]["tanglish"][0]
        cue.update(text="Keep my edit", locked=True)
        store.save(doc)
        p = store.apply_patch(
            "legacylock", dict(words=[dict(id="a", tanglish="Hello")])
        )
        self.assertEqual(p["tracks"]["tanglish"][0]["text"], "Keep my edit")

    def test_translation_guardrails(self):
        for before, after in [
            ("₹1,500", "₹1,500 and ₹400"),
            ("₹500", "₹5000"),
            ("இந்த clip-ஐ delete பண்ணாதீங்க.", "Delete this clip"),
            ("reply draft", "Reply Reply Reply Reply"),
            ("Use QuickTime", "Use the player"),
        ]:
            self.assertTrue(translation_risk(before, after, {}))
        self.assertIsNone(
            translation_risk("இந்த clip-ஐ delete பண்ணாதீங்க.", "Don’t delete this clip.", {})
        )
        self.assertIsNone(
            translation_risk(
                "ஆமா, ஆமா, அது ₹1,500 தான்.", "Yes, yes, it's only ₹1,500.", {}
            )
        )
        p = make_project("badids")
        for ids in (["missing"], ["seg_00001"] * 2):
            with self.assertRaises(ValueError):
                propose(p, "english", ids)

    def test_indic_text_only(self):
        from backend.services.transcription.tracks import translate

        tok, model, processor = MagicMock(), MagicMock(), MagicMock()
        tok.return_value = {}
        tok.batch_decode.return_value = ["Don't delete this clip."]
        processor.postprocess_batch.side_effect = lambda entries, lang: entries
        with (
            patch.dict(os.environ, INDIC_EN_DIR="fixture", EN_INDIC_DIR="fixture"),
            patch(
                "backend.services.transcription.tracks.translator",
                return_value=(tok, model, processor),
            ),
        ):
            self.assertEqual(
                translate(["இந்த clip-ஐ delete பண்ணாதீங்க."], True),
                ["Don't delete this clip."],
            )
            self.assertEqual(
                processor.preprocess_batch.call_args.kwargs,
                {"src_lang": "tam_Taml", "tgt_lang": "eng_Latn"},
            )
            tok.batch_decode.return_value = ["வணக்கம்"]
            self.assertEqual(translate(["Hello"], False), ["வணக்கம்"])
            self.assertEqual(
                processor.preprocess_batch.call_args.kwargs,
                {"src_lang": "eng_Latn", "tgt_lang": "tam_Taml"},
            )
            tok.batch_decode.return_value = []
            with self.assertRaises(ValueError):
                translate(["Hello"], False)

    def test_invalid_refs_and_save(self):
        p = make_project("refs")
        p["tracks"]["english"][0]["refs"] = ["bad"]
        with self.assertRaises(ValueError):
            store.apply_patch("refs", {"tracks": p["tracks"]})
        self.assertEqual(store.load("refs")["revision"], 0)

    def test_shared_style_inheritance_is_track_local(self):
        p = make_project("style_inheritance")
        cue = p["tracks"]["tanglish"][0]
        cue["ignoreSharedStyles"] = "false"
        with self.assertRaisesRegex(ValueError, "style inheritance"):
            store.apply_patch(p["project_id"], {"tracks": p["tracks"]})
        cue["ignoreSharedStyles"] = True
        store.apply_patch(p["project_id"], {"tracks": p["tracks"]})
        saved = store.load(p["project_id"])
        self.assertTrue(saved["tracks"]["tanglish"][0]["ignoreSharedStyles"])
        self.assertNotIn("ignoreSharedStyles", saved["tracks"]["tamil"][0])

    def test_atomic_and_paths(self):
        doc = make_project("atomic")
        with (
            patch("os.fsync", side_effect=OSError("no space")),
            self.assertRaises(OSError),
        ):
            store.apply_patch("atomic", dict(project_name="bad"))
        self.assertEqual(store.load("atomic"), doc)
        for path in ("../a.mp4", "/etc/passwd", "uploads/../file"):
            with self.assertRaises(ValueError):
                store.storage.get_upload_path(path)
        with self.assertRaises(ValueError):
            store.storage.project_path("../x")
        with self.assertRaises(ValueError):
            store.storage.render_path("a", "../x")

    def test_dialect_and_protection(self):
        self.assertEqual(
            roman("இன்னைக்கு நாம 4K-ல export பண்ணலாம்."),
            "innaikku naama 4K-la export pannalaam.",
        )
        self.assertEqual(
            roman("இந்த clip-ஐ delete பண்ணாதீங்க."), "indha clip-ai delete pannaadheenga."
        )
        self.assertEqual(
            roman("ஆமா, ஆமா, அது ₹1,500 தான்."), "aamaa, aamaa, adhu ₹1,500 dhaan."
        )
        self.assertEqual(
            roman("தமிழ் Resolve-ல", {"தமிழ்": "Tamizh"}), "Tamizh Resolve-la"
        )
        p = make_project("locked")
        p["tracks"]["tamil"][0]["text"] = "₹1,500"
        c = p["tracks"]["english"][0]
        with patch(
            "backend.services.transcription.tracks.translate", return_value=["500"]
        ):
            self.assertIn("warning", propose(p, "english", [c["id"]])[0])
        c["locked"] = True
        self.assertEqual(propose(p, "english", [c["id"]]), [])

    def test_karaoke_gaps(self):
        p = make_project("karaoke")
        cue = p["tracks"]["tamil"][0]
        self.assertIn(r"{\k25}", karaoke(cue))
        self.assertEqual(len(PRESET_IDS), 45)
        self.assertEqual(p["tracks"]["english"][0]["timing"], "phrase-only")

    def test_clean(self):
        texts = ["thanks for watching", "please subscribe", "yes", "yes"]
        self.assertEqual(len(clean_segments([dict(text=t) for t in texts])), 4)
        self.assertIsNone(INITIAL_PROMPT)
        a = dict(word="yes", start=0.2, end=0.45, part=0)
        w = stitch(
            [a, {**a, "part": 1, "start": 0.22}, {**a, "start": 0.46, "end": 1}], 0.8
        )
        self.assertEqual(len(w), 2)
        self.assertEqual(w[-1]["end"], 0.8)

    def test_tied_onsets(self):
        out = stitch(
            [
                dict(part=1, word=t, start=1.4, end=e)
                for t, e in zip(("you", "can", "check"), (1.45, 1.45, 1.54))
            ],
            2,
        )
        self.assertEqual(len(out), 3)
        self.assertTrue(
            all(w["start"] < w["end"] and w["timing"] == "estimated" for w in out)
        )
        self.assertAlmostEqual(out[-1]["end"], 1.54)


class WordSyncTests(unittest.TestCase):
    @staticmethod
    def phrase(raw, display):
        rows = {
            str(i): dict(id=str(i), word=word, start=a, end=b, timing="provider")
            for i, (word, a, b) in enumerate(raw)
        }
        cue = dict(
            id="test",
            text=display,
            start=0,
            end=2,
            refs=list(rows),
            timing="phrase-only",
            tokens=[],
            locked=True,
        )
        return [cue], rows

    def test_sync_spoken_number_and_unchanged_source(self):
        from backend.services.transcription.alignment import align_cue

        track, words = self.phrase(
            [("fifty", 0, 0.32), ("thousand", 0.38, 0.75), ("வரைக்கும்", 0.93, 1.4)],
            "50,000 varaikkum.",
        )
        original = json.dumps([track, words])
        proposal = align_cue(track, 0, words, None)
        self.assertEqual(
            [(t["start"], t["end"]) for t in proposal["tokens"]],
            [(0, 0.75), (0.93, 1.4)],
        )
        self.assertEqual(json.dumps([track, words]), original)
        track[0]["text"] = "5,000 varaikkum."
        self.assertIsNone(align_cue(track, 0, words, None))

    def test_sync_ratio_with_tamil_connector(self):
        from backend.services.transcription.alignment import align_cue

        track, words = self.phrase(
            [
                ("twenty", 0.1, 0.3),
                ("four", 0.3, 0.45),
                ("பா", 0.45, 0.55),
                ("seven", 0.55, 1.1),
            ],
            "24/7",
        )
        self.assertEqual(align_cue(track, 0, words, None)["tokens"][0]["end"], 1.1)
        track[0]["timing"] = "manual"
        self.assertIsNone(align_cue(track, 0, words, None))

    def test_sync_gap_requires_two_audio_readings(self):
        from backend.services.transcription.alignment import Voice, align_cue

        track, words = self.phrase([("portfolio", 0.5, 0.9)], "Bio-la portfolio")
        voice = Voice(np.zeros(16000 * 16), 0, None)
        voice.crop = MagicMock(return_value=(0, np.ones(5000)))
        voice.read = MagicMock(
            side_effect=[[dict(text="பயோல", start=0.02, end=0.4)]] + [[]] * 5
        )
        self.assertIsNone(align_cue(track, 0, words, voice))
        voice.read = MagicMock(return_value=[dict(text="பயோல", start=0.02, end=0.4)])
        result = align_cue(track, 0, words, voice)
        self.assertEqual(result["tokens"][0]["start"], 0.02)
        self.assertEqual(result["tokens"][0]["end"], 0.4)
        voice.crop = MagicMock(return_value=(0, np.zeros(5000)))
        self.assertIsNone(align_cue(track, 0, words, voice))

    def test_sync_compound_requires_matching_sibling_and_measured_split(self):
        from backend.services.transcription.alignment import align_cue

        track, words = self.phrase(
            [("எல்லாமே", 0.1, 0.2), ("charge", 0.55, 0.95)], "etha maadhiri charge"
        )
        sibling = dict(
            refs=list(words),
            timing="manual",
            tokens=[dict(id="0", text="ஏத்தமாதிரி"), dict(id="1", text="charge")],
        )
        voice = MagicMock()
        self.assertIsNone(align_cue(track, 0, words, voice))
        voice.split.return_value = None
        self.assertIsNone(align_cue(track, 0, words, voice, sibling))
        voice.split.return_value = 0.25
        tokens = align_cue(track, 0, words, voice, sibling)["tokens"]
        self.assertEqual([t["start"] for t in tokens], [0.1, 0.25, 0.55])
        self.assertEqual(tokens[1]["end"], 0.55)

    def test_english_overlap_repeated_words_and_silence(self):
        from backend.services.transcription.alignment import Voice, sync_upload

        track, words = self.phrase([("yes", 0, 0.42), ("yes", 0.38, 0.7)], "yes yes")
        cue = track[0]
        cue.update(
            timing="provider",
            review=["name"],
            tokens=[
                dict(id=k, text=w["word"], start=w["start"], end=w["end"])
                for k, w in words.items()
            ],
        )
        p = make_project("eng_sync")
        p["source_track"] = "english"
        p["original"]["words"] = list(words.values())
        p["tracks"]["english"] = track
        original = json.dumps(p["original"])
        untouched = json.dumps(p["tracks"]["tamil"])
        # Supply two distinct audio windows for consensus, even on this short fixture.
        rows = [
            dict(text="yes", start=0.04, end=0.29),
            dict(text="yes", start=0.39, end=0.7),
        ]
        with (
            patch.object(Voice, "_read", return_value=rows) as read,
            patch("backend.services.transcription.alignment.sf.SoundFile") as sound,
        ):
            sound.return_value.__enter__.return_value = np.ones(16000 * 8)
            sync_upload(p, clip)
        self.assertEqual(read.call_count, 2)
        self.assertTrue(all(args.args[-1] for args in read.call_args_list))
        self.assertEqual(cue["timing"], "aligned")
        self.assertEqual([w["start"] for w in cue["tokens"]], [0.04, 0.39])
        self.assertEqual(cue["review"], ["name"])
        self.assertTrue(cue["locked"])
        self.assertEqual(json.dumps(p["tracks"]["tamil"]), untouched)
        self.assertEqual(json.dumps(p["original"]), original)
        self.assertEqual(p["analysis"]["word_sync"]["tracks"]["english"]["repaired"], 1)
        with patch.object(Voice, "_read", return_value=[]):
            cue.update(timing="estimated")
            sync_upload(p, clip)
        self.assertEqual(
            p["analysis"]["word_sync"]["tracks"]["english"]["unresolved"], 1
        )

    def test_reject_unrelated_paraphrase_and_unconfirmed_boundary(self):
        from backend.services.transcription.alignment import Voice

        voice = Voice(np.zeros(16000 * 10), 0, None)
        rows = [
            dict(text=s, start=i * 0.3, end=i * 0.3 + 0.25)
            for i, s in enumerate(["ungalukku", "naan", "DM", "பண்றேன்."])
        ]
        voice.read = MagicMock(return_value=rows)
        voice.consensus = MagicMock(return_value=0.6)
        track, _ = self.phrase([], "ungalukku naan pesuren.")
        self.assertIsNone(voice.recheck(track, 0, False))
        track[0]["text"] = "ungalukku naan anuppiduren."
        voice.consensus.return_value = 0.9
        self.assertIsNone(voice.recheck(track, 0, False))
        voice.consensus.return_value = 0.6
        grouped, method = voice.recheck(track, 0, False)
        self.assertEqual(method, "spoken-group")
        self.assertEqual(grouped[-1]["spoken"], ["DM", "பண்றேன்."])

    def test_upload_keeps_manual_and_translation_and_honors_cancel(self):
        from backend.services.transcription.alignment import sync_upload

        p = make_project("preserve")
        c = p["tracks"]["tanglish"][0]
        c.update(timing="manual", locked=True)
        saved = json.dumps(p["tracks"])
        with patch("backend.services.transcription.alignment.align_project") as align:
            sync_upload(p, clip)
            self.assertEqual(json.dumps(p["tracks"]), saved)
            c.update(timing="phrase-only")
            p["analysis"]["mode"] = "translate"
            sync_upload(p, clip)
            self.assertEqual(p["analysis"]["word_sync"]["tracks"], {})
            align.assert_not_called()
            p["analysis"].pop("mode")
            align.side_effect = JobCancelledError()
            with self.assertRaises(JobCancelledError):
                sync_upload(p, clip)

    def test_sync_excludes_translations_and_rejects_stale_jobs(self):
        from backend.services.transcription.alignment import align_project

        p = make_project("sync")
        p["analysis"]["engine"] = "kili"
        p["media"]["checksum"] = digest(clip)
        store.save(p)
        self.assertEqual(
            align_project(p, clip)["patches"], {"tamil": [], "tanglish": []}
        )
        with TestClient(app) as client:
            r = client.post(
                "/api/jobs/align", json={"project_id": "sync", "revision": 50}
            )
            self.assertEqual(r.status_code, 409)
        with self.assertRaises(ValueError):
            p["media"]["checksum"] = "changed"
            align_project(p, clip)


class RecognitionTests(unittest.TestCase):
    def setUp(self):
        self.vad = patch(
            "backend.services.transcription.mlx_engine._load_vad_model",
            return_value=None,
        )
        self.vad.start()
        self.addCleanup(self.vad.stop)

    def test_large_and_small(self):
        clone = clip.with_name("padded.mp4")
        shutil.copy(clip, clone)
        with clone.open("ab") as f:
            f.write((9 * 1024**2).to_bytes(4, "big") + b"free" + bytes(9 * 1024**2 - 8))
        fake = MagicMock(return_value=tokens())
        with (
            TestClient(app) as client,
            patch("socket.socket.connect", side_effect=AssertionError("network")),
        ):
            app.state.runner.transcriber = SpeechEngine(lambda: fake)
            for path in (clip, clone):
                j = client.post(
                    "/api/jobs/transcribe", json=dict(video_path=path.name, mode="kili")
                ).json()
                for _ in range(100):
                    job = client.get("/api/jobs/" + j["id"]).json()
                    if job["status"] in ("done", "failed"):
                        break
                    time.sleep(0.05)
                self.assertEqual(job["status"], "done", job.get("error"))
                self.assertEqual(job["result"]["word_count"], 2)
        self.assertEqual(fake.call_count, 2)

    def test_default_api_and_memory(self):
        with TestClient(app) as client:
            fake = MagicMock(return_value=tokens())
            app.state.runner.transcriber = SpeechEngine(lambda: fake)

            def run(**opts):
                response = client.post(
                    "/api/jobs/transcribe", json={"video_path": clip.name, **opts}
                )
                job = response.json()
                for _ in range(120):
                    job = client.get("/api/jobs/" + job["id"]).json()
                    if job["status"] in ("done", "failed"):
                        break
                    time.sleep(0.04)
                self.assertEqual(job["status"], "done", job.get("error"))
                return store.load(job["project_id"])

            p = run(lang="tanglish")
            self.assertTrue(p["analysis"]["word_sync"]["enabled"])
            self.assertEqual(
                set(p["analysis"]["word_sync"]["tracks"]), {"tamil", "tanglish"}
            )
            self.assertEqual(
                client.post(
                    "/api/jobs/transcribe",
                    json={"video_path": clip.name, "sync_words": "false"},
                ).status_code,
                422,
            )
            self.assertEqual(p["analysis"]["engine"], "kili")
            self.assertEqual(p["caption_settings"]["language_mode"], "tanglish")
            cue = p["tracks"]["tanglish"][0]
            cue.update(
                text="A saved correction", locked=True, tokens=[], timing="phrase-only"
            )
            store.save(p)
            url = "/api/projects/" + p["project_id"] + "/memory"
            self.assertEqual(
                client.post(
                    url, json={"revision": 1, "action": "remember"}
                ).status_code,
                409,
            )
            self.assertEqual(
                client.post(
                    url, json={"revision": 0, "action": "remember"}
                ).status_code,
                200,
            )
            with patch(
                "backend.services.transcription.alignment.Voice._read", return_value=[]
            ):
                repeat = run(lang="ta")
            self.assertEqual(
                repeat["analysis"]["word_sync"]["tracks"]["tanglish"]["unresolved"], 1
            )
            with patch("backend.services.transcription.alignment.sync_upload") as sync:
                disabled = run(lang="ta", sync_words=False)
                sync.assert_not_called()
                self.assertEqual(disabled["analysis"]["word_sync"], {"enabled": False})
            self.assertEqual(
                repeat["tracks"]["tanglish"][0]["text"], "A saved correction"
            )
            self.assertEqual(repeat["caption_settings"]["language_mode"], "tamil")
            self.assertNotIn("reused", run(reuse_captions=False)["analysis"])
            fake.return_value = [dict(word="changed", start=0, end=0.6)]
            self.assertNotIn("reused", run()["analysis"])
            en = run(lang="en")
            self.assertEqual(set(en["analysis"]["word_sync"]["tracks"]), {"english"})
            self.assertEqual(
                (en["analysis"]["engine"], en["caption_settings"]["language_mode"]),
                ("parakeet", "english"),
            )
            fake.return_value = tokens()
            saved = next((root / "caption_memory").glob("*.json"))
            broken = json.loads(saved.read_text())
            broken["tracks"]["tamil"][0]["end"] = 1000
            saved.write_text(json.dumps(broken))
            fresh = run()
            self.assertNotIn("reused", fresh["analysis"])
            self.assertNotEqual(
                fresh["tracks"]["tanglish"][0]["text"], "A saved correction"
            )
            self.assertEqual(
                client.post(url, json={"revision": 0, "action": "forget"}).status_code,
                200,
            )
            self.assertFalse(saved.exists())
            self.assertNotIn("reused", run()["analysis"])

    def test_cache_cancel_resume(self):
        fake = MagicMock(return_value=tokens())
        cache = root / "resume.json"
        engine = SpeechEngine(lambda: fake)
        ev = Event()
        ev.set()
        with self.assertRaises(JobCancelledError):
            engine.transcribe(clip, cache, "kili", cancel_event=ev)
        engine.transcribe(clip, cache, "kili")
        engine.transcribe(clip, cache, "kili")
        self.assertEqual(fake.call_count, 1)
        engine.transcribe(clip, cache, "kili", options={"prompt": "changed"})
        self.assertEqual(fake.call_count, 2)
        with (
            patch(
                "backend.services.transcription.mlx_engine._get_memory_status",
                return_value={"pressure": "critical"},
            ),
            self.assertRaises(MemoryPressureError),
        ):
            engine.transcribe(clip, cache, "fast")

    def test_bad_provider_checkpoints_failure(self):
        cache = root / "invalid.json"
        engine = SpeechEngine(
            lambda: lambda samples: [dict(word="text", start=float("nan"), end=1)]
        )
        with self.assertRaises(ValueError):
            engine.transcribe(clip, cache, "kili")
        self.assertEqual(
            json.loads(cache.read_text())["parts"]["0"]["status"], "failed"
        )

    def test_silent_missing_corrupt(self):
        fake = MagicMock(return_value=[])
        engine = SpeechEngine(lambda: fake)
        silent = root / "silent.mp4"
        ff("-i", clip, "-an", "-c:v", "copy", silent)
        with self.assertRaises(ValueError):
            engine.transcribe(silent, root / "silent", "kili")
        ff("-i", clip, "-af", "volume=0", "-c:v", "copy", silent)
        self.assertFalse(engine.transcribe(silent, root / "silent", "kili").words)
        fake.assert_not_called()
        self.assertTrue(engine.transcribe(clip, root / "gap", "kili").details["issues"])
        silent.write_bytes(b"corrupt")
        with self.assertRaises(ValueError):
            probe_video(silent)

    def test_cloud_limit_and_partial(self):
        class Audio:
            def __len__(self):
                return SR * 7500 + 81

            def read(self, n):
                return np.zeros(n)

            def seek(self, n):
                pass

        spans = list(plan(Audio(), 600, 0))
        self.assertTrue(all(b - a <= 600 * SR for a, b in spans))
        self.assertTrue(all(a[1] == b[0] for a, b in zip(spans, spans[1:])))
        self.assertEqual(spans[-1][1], len(Audio()))

    def test_cloud_modes(self):
        with self.assertRaises(ValueError):
            Sarvam("ta", {})
        instance = Sarvam.__new__(Sarvam)
        instance.language = "unknown"
        instance.mode = "translate"
        instance.client = MagicMock()
        submit = instance.client.speech_to_text.transcribe
        submit.return_value.model_dump.return_value = {
            "segments": [dict(text="test", start=0, end=1)]
        }
        self.assertEqual(instance(np.ones(SR))[0]["timing"], "phrase-only")
        self.assertEqual(submit.call_args.kwargs["timestamp_granularity"], "segment")
        for exc in (TimeoutError(), ValueError("429"), KeyError("bad")):
            submit.side_effect = exc
            with self.assertRaisesRegex(RuntimeError, "Sarvam"):
                instance(np.ones(SR))
        instance.mode = "codemix"
        submit.side_effect = None
        submit.return_value.model_dump.return_value = {
            "words": [
                dict(text="Tamil", start=0, end=0.3),
                dict(text="English", start=None, end=None),
            ]
        }
        row = instance(np.ones(SR))[-1]
        self.assertEqual((row["word"], row["timing"]), ("English", "estimated"))
        create = instance.client.speech_to_text_job.create_job

        def download(output_dir):
            (Path(output_dir) / "0.json").write_text(
                '{"words":[{"text":"yes","start":0,"end":0.4}]}'
            )

        create.return_value.download_outputs.side_effect = download
        self.assertEqual(instance(np.ones(32 * SR))[0]["timing"], "provider")
        self.assertEqual(create.call_args.kwargs["timestamp_granularity"], "word")

    def test_flex_contract(self):
        sdk = MagicMock()
        model = sdk.IndicTranscribe.from_pretrained.return_value
        model.side_effect = ["தமிழ் Resolve", "tamizh Resolve"]
        with (
            patch.dict("sys.modules", {"indic_transcribe": sdk}),
            patch.dict(os.environ, FLEX_DIR=str(root), FLEX_REVISION=root.name),
        ):
            row = Local("flex", "mixed", {"romanized": True})(np.ones(SR))[0]
        self.assertEqual(row["timing"], "phrase-only")
        self.assertEqual(row["romanized"], "tamizh Resolve")
        self.assertEqual(
            [call.kwargs["mode"] for call in model.call_args_list],
            ["mixed", "romanized"],
        )

    def test_rate_rotation_offsets(self):
        for rate in ("24000/1001", "25", "30000/1001", "30", "60"):
            dest = root / "rate.mov"
            ff("-i", clip, "-r", rate, "-an", dest)
            self.assertAlmostEqual(
                probe_video(dest)["fps"],
                float(__import__("fractions").Fraction(rate)),
                places=2,
            )
        dest = root / "rotate.mov"
        ff("-display_rotation:v:0", "90", "-i", clip, "-c", "copy", dest)
        self.assertEqual(probe_video(dest)["width"], 180)
        ff(
            "-i",
            clip,
            "-itsoffset",
            "0.25",
            "-i",
            clip,
            "-map",
            "0:v",
            "-map",
            "1:a",
            "-c",
            "copy",
            dest,
        )
        self.assertGreater(probe_video(dest)["audio_offset"], 0.18)
        ff(
            "-i",
            clip,
            "-vf",
            "select=if(lt(n\\,20)\\,1\\,mod(n\\,2))",
            "-fps_mode",
            "vfr",
            dest,
        )
        self.assertTrue(probe_video(dest)["vfr"])


class ExportTests(unittest.TestCase):
    def test_import_copy(self):
        p = make_project("roundtrip")
        p["media"]["checksum"] = digest(clip)
        p["analysis"].update(engine="kili", revision="test", pcm_sha256="0" * 64)
        with TestClient(app) as client:
            result = client.post("/api/projects/import", json=dict(document=p))
            self.assertEqual(result.status_code, 200, result.text)
            new = result.json()["project_id"]
            self.assertNotEqual(new, p["project_id"])
            self.assertEqual(store.load(new)["tracks"], p["tracks"])
            self.assertNotEqual(store.load(new)["analysis"]["pcm_sha256"], "0" * 64)
            p["media"]["checksum"] = "bad"
            self.assertEqual(
                client.post("/api/projects/import", json=dict(document=p)).status_code,
                422,
            )
            self.assertEqual(
                client.get(
                    "/api/media/" + new, headers={"Range": "bytes=0-12"}
                ).status_code,
                206,
            )

    @unittest.skipUnless(
        os.getenv("CAPTION_RENDER_TESTS"), "opt-in Chromium export test"
    )
    def test_rotation_and_vfr_output(self):
        from scripts.check_video import stream

        p = make_project("mobile")
        vfr = root / "variable.mov"
        ff(
            "-i",
            clip,
            "-vf",
            r"select=if(lt(n\,20)\,1\,mod(n\,2))",
            "-fps_mode",
            "vfr",
            vfr,
        )
        src = root / "phone.mov"
        ff("-display_rotation:v:0", "90", "-i", vfr, "-c", "copy", src)
        dst = root / "result.mp4"
        FFmpegRenderAdapter().render_video(p, src, dst, root / "phone-render", "burn")
        meta = probe_video(dst)
        self.assertEqual((meta["width"], meta["height"]), (180, 320))
        np.testing.assert_allclose(
            stream(src)["video"], stream(dst)["video"], atol=0.001
        )

    def test_formats(self):
        p = make_project("forms")
        with TestClient(app) as client:
            url = "/api/exports/forms/text"
            for fmt in ("srt", "vtt", "ass", "fcpxml", "json"):
                r = client.post(url, json=dict(format=fmt, revision=0, track="tamil"))
                self.assertEqual(r.status_code, 200, r.text[:120])
                self.assertIn("தமிழ்", r.content.decode())
                if fmt == "json":
                    self.assertEqual(r.json()["tracks"], p["tracks"])
                if fmt == "fcpxml":
                    self.assertTrue(ET.fromstring(r.content).findall(".//title"))
            self.assertEqual(
                client.post(url, json=dict(format="srt", revision=4)).status_code, 409
            )
            self.assertEqual(
                client.post(url, json=dict(format="srt", track="english")).status_code,
                422,
            )
            self.assertNotIn(
                "தமிழ்", client.post(url, json=dict(format="srt", tanglish=True)).text
            )

    @unittest.skipUnless(
        os.getenv("CAPTION_RENDER_TESTS"), "opt-in Chromium export test"
    )
    def test_render(self):
        p = make_project("render")
        renderer = FFmpegRenderAdapter()
        for mode in ("alpha_seq", "matte", "burn"):
            dst = root / (mode + (".mp4" if mode == "burn" else ".mov"))
            renderer.render_video(p, clip, dst, root / "render-test", mode)
            self.assertAlmostEqual(probe_video(dst)["duration"], 1.5, places=2)
            if mode == "alpha_seq":

                def decode(f):
                    return np.frombuffer(
                        subprocess.check_output(
                            [
                                "ffmpeg",
                                "-v",
                                "error",
                                "-i",
                                str(dst),
                                "-ss",
                                "0.3",
                                "-vf",
                                f,
                                "-frames:v",
                                "1",
                                "-pix_fmt",
                                "gray",
                                "-f",
                                "rawvideo",
                                "-",
                            ]
                        ),
                        np.uint8,
                    )

                alpha = decode("alphaextract")
                self.assertEqual(alpha.min(), 0)
                self.assertGreater(alpha.max(), 240)
                for color in ("black", "white"):
                    ff(
                        "-f",
                        "lavfi",
                        "-i",
                        "color=" + color + ":s=320x180",
                        "-i",
                        dst,
                        "-filter_complex",
                        "overlay=shortest=1",
                        "-frames:v",
                        "1",
                        "-ss",
                        "0.3",
                        root / (color + ".png"),
                    )


if __name__ == "__main__":
    unittest.main()
