"""Install a pinned data-only INT8 translation model, separate from recognition."""

import subprocess
from pathlib import Path

from backend.util import digest

REVISION = "9c374f0b7aca709787cea97b047bfbbd1559d177"
ROOT = Path(__file__).resolve().parents[1] / ".models" / "m2m100"
HASHES = {
    "onnx/encoder_model_quantized.onnx": "13a94e354a9140764eb81102d77d3ec6952d796e6f113c651eeb3c3443da0386",
    "onnx/decoder_model_quantized.onnx": "6015e31c8976659aedb06058c4dadf0f400d087a3f9830f838e68f220d79bcb6",
    "tokenizer.json": "03d9e111731c2d71f39a2c2a88499743e4c251385d07f0384b4349a23ba54363",
}


def download(root, repo, revision, hashes):
    root.mkdir(exist_ok=True, parents=True)
    for name, sha in hashes.items():
        file = root / Path(name).name
        temp = file.with_suffix(".partial")
        if not file.exists():
            subprocess.run(
                [
                    "curl",
                    "-fsSL",
                    "--retry",
                    "3",
                    "--max-time",
                    "600",
                    "-o",
                    str(temp),
                    f"https://huggingface.co/{repo}/resolve/{revision}/{name}",
                ],
                check=True,
            )
            if sha and digest(temp) != sha:
                raise ValueError("Checksum mismatch")
            temp.replace(file)
        if digest(file) != sha:
            raise ValueError(f"Checksum mismatch for {name}")
        print(name, sha, flush=True)


if __name__ == "__main__":
    download(ROOT, "Xenova/m2m100_418M", REVISION, HASHES)
