"""Offline Tamil ↔ English translation using data-only M2M100 ONNX graphs."""

import json
from functools import lru_cache

import numpy as np

from scripts.install_translation import ROOT


@lru_cache(maxsize=1)
def load():
    import onnxruntime as ort
    from tokenizers import Tokenizer

    if not (ROOT / "tokenizer.json").exists():
        raise ValueError(
            "Install the offline translator with python -m scripts.install_translation or import SRT"
        )
    config = json.loads((ROOT / "tokenizer.json").read_text())
    # The published fast tokenizer contains merges referencing absent vocab entries.
    model = config["model"]
    vocab = model["vocab"]
    model["merges"] = [
        m
        for m in model["merges"]
        if all(x in vocab for x in m.split()) and m.replace(" ", "") in vocab
    ]
    tokenizer = Tokenizer.from_str(json.dumps(config, ensure_ascii=False))
    opts = ort.SessionOptions()
    opts.intra_op_num_threads = 4
    opts.enable_cpu_mem_arena = False
    return (
        tokenizer,
        *(
            ort.InferenceSession(
                str(ROOT / (name + "_model_quantized.onnx")),
                opts,
                providers=["CPUExecutionProvider"],
            )
            for name in ("encoder", "decoder")
        ),
    )


def run(texts, to_english):
    tok, encoder, decoder = load()
    ta, en = tok.token_to_id("__ta__"), tok.token_to_id("__en__")
    src, dst = (ta, en) if to_english else (en, ta)
    out = []
    for text in texts:
        if to_english and text.isascii():
            out.append(text)
            continue
        ids = [src, *tok.encode(text, add_special_tokens=False).ids, 2]
        if len(ids) > 256:
            raise ValueError("Split long phrases before translating")
        mask = np.ones((1, len(ids)), np.int64)
        states = encoder.run(
            None, {"input_ids": np.array([ids], np.int64), "attention_mask": mask}
        )[0]
        generated = [2, dst]
        for _ in range(min(90, len(ids) * 3 + 6)):
            logits = decoder.run(
                ["logits"],
                {
                    "input_ids": np.array([generated], np.int64),
                    "encoder_hidden_states": states,
                    "encoder_attention_mask": mask,
                },
            )[0][0, -1]
            token = int(logits.argmax())
            if token == 2:
                break
            generated.append(token)
            if (
                len(generated) > 9
                and generated[-3:] == generated[-6:-3] == generated[-9:-6]
            ):
                generated = generated[:-6]
                break
        out.append(tok.decode(generated[2:], skip_special_tokens=True).strip())
    return out
