"""Local model adapters. Only the explicit Sarvam adapter transmits speech."""

import importlib.util
import json
import os
import sys
import tempfile
from pathlib import Path

import numpy as np
import soundfile as sf

from scripts import install_english as english
from scripts.install_kili import REVISION
from scripts.install_kili import ROOT as KILI
from transcribe import MODEL_REPOS, _configure_mlx_memory

MODELS = {
    **MODEL_REPOS,
    "kili": "shrirajh/parakeet-tamil-kili",
    "parakeet": english.REPO,
    "flex": "bodhan-ai/indic-transcribe-flex",
    "sarvam": "saaras:v4",
}


def snapshot(model):
    base = Path(os.environ.get("HF_HUB_CACHE", Path.home() / ".cache/huggingface/hub"))
    repo = base / ("models--" + model.replace("/", "--"))
    ref = repo / "refs/main"
    return repo / "snapshots" / (ref.read_text().strip() if ref.exists() else "missing")


def capabilities():
    options = {}
    for name, model in MODELS.items():
        revision = "unavailable"
        if name in MODEL_REPOS:
            folder = snapshot(model)
            ready = (
                any(
                    (folder / f).is_file()
                    for f in ("weights.npz", "weights.safetensors")
                )
                and importlib.util.find_spec("mlx_whisper") is not None
            )
            revision = folder.name
        elif name == "kili":
            revision = REVISION
            ready = (
                (KILI / "revision").exists()
                and (KILI / "revision").read_text() == REVISION
                and all(
                    (KILI / f).is_file()
                    for f in (
                        "meta.json",
                        "frontend.npz",
                        "encoder_int8.onnx",
                        "encoder_int8.onnx.data",
                        "pred.onnx",
                        "joint.onnx",
                    )
                )
                and importlib.util.find_spec("onnxruntime") is not None
            )
        elif name == "parakeet":
            revision = english.REVISION
            marker = english.ROOT / "revision"
            ready = bool(
                marker.is_file()
                and marker.read_text() == revision
                and all((english.ROOT / f).is_file() for f in english.HASHES)
                and importlib.util.find_spec("onnx_asr") is not None
            )
        elif name == "flex":
            revision = os.getenv("FLEX_REVISION", "")
            ready = bool(
                revision
                and os.getenv("FLEX_DIR")
                and Path(os.environ["FLEX_DIR"]).resolve().name == revision
                and any(
                    (Path(os.environ["FLEX_DIR"]) / name).exists()
                    for name in ("indic_transcribe.py", "indic_transcribe/__init__.py")
                )
            )
        else:
            revision = "v4"
            ready = bool(
                os.environ.get("SARVAM_API_KEY")
                and importlib.util.find_spec("sarvamai")
            )
        options[name] = dict(
            model=model,
            ready=ready,
            revision=revision,
            cloud=name == "sarvam",
            word_timing=name != "flex",
        )
    return options


class Kili:
    """Greedy TDT inference using the pinned export's feature parameters and vocabulary."""

    def __init__(self):
        import onnxruntime as ort

        self.meta = json.loads((KILI / "meta.json").read_text())
        with np.load(KILI / "frontend.npz", allow_pickle=False) as arrays:
            self.filters = arrays["fb"]
            self.window = np.pad(arrays["window"], 56)

        def load(name, threads):
            options = ort.SessionOptions()
            options.intra_op_num_threads = threads
            options.inter_op_num_threads = 1
            options.enable_cpu_mem_arena = False
            return ort.InferenceSession(
                str(KILI / (name + ".onnx")),
                options,
                providers=["CPUExecutionProvider"],
            )

        self.encoder = load("encoder_int8", 4)
        self.pred = load("pred", 1)
        self.joint = load("joint", 1)

    @staticmethod
    def run(session, *inputs):
        return session.run(
            None, dict(zip((i.name for i in session.get_inputs()), inputs))
        )

    def __call__(self, samples):
        cfg = self.meta["features"]
        audio = samples.copy()
        audio[1:] -= cfg["preemph"] * samples[:-1]
        count = len(audio) // cfg["hop_length"]
        if count < 2:
            return []
        frames = np.lib.stride_tricks.sliding_window_view(np.pad(audio, 256), 512)[
            ::160
        ]
        power = (abs(np.fft.rfft(frames * self.window)) ** 2).astype("float32")
        mel = np.log(self.filters @ power.T + cfg["log_guard"])
        valid = mel[:, :count]
        mel = (mel - valid.mean(1, keepdims=True)) / (
            valid.std(1, ddof=1, keepdims=True) + cfg["std_eps"]
        )
        mel[:, count:] = 0
        encoded, length = self.run(
            self.encoder, mel[None].astype("float32"), np.array([count], np.int64)
        )
        blank = self.meta["blank"]
        state = np.zeros(self.pred.get_inputs()[1].shape, dtype="float32")
        prediction, h, c = self.run(
            self.pred, np.array([[blank]], np.int64), state, state
        )
        frame = repeats = 0
        words = []
        while frame < int(length.flat[0]):
            logits = self.run(self.joint, encoded[0, frame][None, :], prediction)[
                0
            ].ravel()
            token = int(logits[: blank + 1].argmax())
            step = self.meta["durations"][logits[blank + 1 :].argmax()]
            if token != blank:
                prediction, h, c = self.run(
                    self.pred, np.array([[token]], np.int64), h, c
                )
                piece = self.meta["pieces"][token]
                if piece.startswith("▁") or not words:
                    words.append(dict(word="", start=frame * 0.08, end=frame * 0.08))
                words[-1]["word"] += piece.replace("▁", "")
                words[-1]["end"] = (frame + max(step, 1)) * 0.08
                repeats += 1
            if token == blank or repeats >= self.meta["max_symbols"]:
                step = max(1, step)
            if step:
                repeats = 0
            frame += step
        return [w for w in words if w["word"].strip()]


class Parakeet:
    def __init__(self):
        import onnx_asr
        import onnxruntime as ort

        opts = ort.SessionOptions()
        opts.intra_op_num_threads = 4
        opts.enable_cpu_mem_arena = False
        self.model = onnx_asr.load_model(
            "nemo-parakeet-tdt-0.6b-v2",
            path=english.ROOT,
            quantization="int8",
            providers=["CPUExecutionProvider"],
            sess_options=opts,
        ).with_timestamps()

    def __call__(self, samples):
        result = self.model.recognize(samples)
        if not result.text.strip():
            return []
        if (
            not result.timestamps
            or not result.tokens
            or len(result.tokens) != len(result.timestamps)
        ):
            return [
                dict(
                    word=result.text,
                    start=0,
                    end=len(samples) / 16000,
                    timing="phrase-only",
                )
            ]
        # The provider emits subword onsets on an 80 ms grid. Stop at the last
        # subword frame rather than holding a word through a following pause.
        words = []
        boundary = True
        for token, t in zip(result.tokens, result.timestamps):
            if token.startswith(" "):
                boundary = True
            if not token.strip():
                continue
            if boundary:
                words.append(dict(word="", start=float(t), language="en"))
            words[-1]["word"] += token.strip()
            words[-1]["end"] = min(float(t) + 0.08, len(samples) / 16000)
            boundary = False
        return words


class Local:
    def __init__(self, engine, lang, options):
        self.lang = lang if lang in ("ta", "en") else None
        self.engine = engine
        self.options = options
        if engine == "kili":
            self.model = Kili()
        elif engine == "parakeet":
            self.model = Parakeet()
        elif engine == "flex":
            folder = Path(os.environ["FLEX_DIR"]).resolve()
            if folder.name != os.environ["FLEX_REVISION"]:
                raise ValueError(
                    "Use a reviewed snapshot directory named by FLEX_REVISION"
                )
            sys.path.insert(0, str(folder))
            try:
                from indic_transcribe import IndicTranscribe

                self.model = IndicTranscribe.from_pretrained(str(folder))
            finally:
                sys.path.pop(0)
        else:
            _configure_mlx_memory(8, True)

    def __call__(self, samples):
        if self.engine in ("kili", "parakeet"):
            return self.model(samples)
        if self.engine == "flex":
            with tempfile.TemporaryDirectory() as temp:
                wav = str(Path(temp) / "part.wav")
                sf.write(wav, samples, 16000)
                args = {"lang": self.lang} if self.lang else {}
                text = self.model(wav, mode="mixed", **args)
                item = dict(
                    word=text, start=0, end=len(samples) / 16000, timing="phrase-only"
                )
                if self.options.get("romanized"):
                    item["romanized"] = self.model(wav, mode="romanized", **args)
                return [item] if text.strip() else []
        import mlx_whisper

        result = mlx_whisper.transcribe(
            samples,
            path_or_hf_repo=str(snapshot(MODELS[self.engine])),
            language=self.lang,
            task="transcribe",
            word_timestamps=True,
            condition_on_previous_text=False,
            initial_prompt=self.options.get("prompt") or None,
            temperature=0.0,
        )
        out = []
        for seg in result["segments"]:
            words = seg.get("words") or [
                dict(
                    word=seg["text"],
                    start=seg["start"],
                    end=seg["end"],
                    timing="phrase-only",
                )
            ]
            for w in words:
                out.append({**w, "language": result.get("language")})
        return out


class Sarvam:
    def __init__(self, lang, options):
        if options.get("cloud_consent") is not True:
            raise ValueError("Explicit cloud consent required")
        from sarvamai import SarvamAI

        self.client = SarvamAI(api_subscription_key=os.environ["SARVAM_API_KEY"])
        self.mode = options.get("cloud_mode") or (
            "transcribe" if lang == "en" else "codemix"
        )
        if self.mode not in ("codemix", "transcribe", "translate", "translit"):
            raise ValueError("Invalid Sarvam mode")
        self.language = {"ta": "ta-IN", "en": "en-IN"}.get(lang, "unknown")

    def __call__(self, samples):
        granularity = "segment" if self.mode == "translate" else "word"
        opts = dict(
            model="saaras:v4",
            language_code=self.language,
            mode=self.mode,
            timestamp_granularity=granularity,
        )
        with tempfile.TemporaryDirectory() as temp:
            wav = Path(temp) / "speech.wav"
            sf.write(wav, samples, 16000)
            try:
                if len(samples) < 30 * 16000:
                    with wav.open("rb") as f:
                        data = self.client.speech_to_text.transcribe(
                            file=f, **opts
                        ).model_dump()
                else:
                    job = self.client.speech_to_text_job.create_job(**opts)
                    job.upload_files(file_paths=[str(wav)])
                    job.start()
                    job.wait_until_complete()
                    job.download_outputs(output_dir=temp)
                    data = json.loads(next(Path(temp).glob("*.json")).read_text())
                rows = data[granularity + "s"]
                if not isinstance(rows, list):
                    raise ValueError()
                # The service can return words with null times. Retain their
                # wording and mark an affected phrase for timing review.
                result = []
                pending = []

                def flush_untimed(right):
                    if not pending:
                        return
                    left = result[-1]["end"] if result else 0
                    if right <= left and result:
                        result[-1].update(
                            word=" ".join([result[-1]["word"], *pending]),
                            timing="estimated",
                        )
                    else:
                        result.append(
                            dict(
                                word=" ".join(pending),
                                start=left,
                                end=max(left + 0.01, right),
                                timing="estimated",
                            )
                        )
                    pending.clear()

                for w in rows:
                    if w["start"] is None or w["end"] is None:
                        pending.append(w["text"])
                        continue
                    flush_untimed(w["start"])
                    result.append(
                        dict(
                            word=w["text"],
                            start=w["start"],
                            end=w["end"],
                            language=data.get("language_code"),
                            timing="provider"
                            if granularity == "word"
                            else "phrase-only",
                        )
                    )
                flush_untimed(len(samples) / 16000)
                return result
            except Exception:
                raise RuntimeError(
                    "Sarvam request failed. Check connectivity, SDK, quota and job status before retrying."
                ) from None
