"""Download only the pinned Kili ONNX artifacts and verify publisher hashes."""

import hashlib
import os
import shutil
import subprocess
from pathlib import Path

REVISION = "9601f5f6d330745ba308f77eb7021d65ae4a9ca9"
ROOT = Path(
    os.environ.get("KILI_DIR", Path(__file__).resolve().parents[1] / ".models" / "kili")
)
BASE = f"https://huggingface.co/shrirajh/parakeet-tamil-kili/resolve/{REVISION}/"


def fetch(name, target):
    subprocess.run(
        [
            "curl",
            "--retry",
            "3",
            "--max-time",
            "600",
            "-fsSL",
            BASE + name,
            "-o",
            str(target),
        ],
        check=True,
    )


def install():
    ROOT.mkdir(parents=True, exist_ok=True)
    fetch("SHA256SUMS", ROOT / "SHA256SUMS")
    sums = {
        n.removeprefix("./"): h
        for h, n in (
            line.split()
            for line in (ROOT / "SHA256SUMS").read_text().splitlines()
            if line.strip()
        )
    }
    for file in (
        "meta.json",
        "frontend.npz",
        "pred.onnx",
        "joint.onnx",
        "encoder_int8.onnx",
        "encoder_int8.onnx.data",
    ):
        expected = sums["onnx/" + file]
        path = ROOT / file
        tmp = path.with_suffix(path.suffix + ".partial")
        print(file, flush=True)
        if not path.exists():
            if file.endswith(".data") and shutil.disk_usage(ROOT).free < 1_400_000_000:
                raise RuntimeError("Insufficient space for model and render buffers")
            fetch("onnx/" + file, tmp)
        digest = hashlib.sha256()
        with (path if path.exists() else tmp).open("rb") as stream:
            for block in iter(lambda: stream.read(1024**2), b""):
                digest.update(block)
        if digest.hexdigest() != expected:
            raise ValueError("Checksum mismatch for " + file)
        if not path.exists():
            tmp.replace(path)
    (ROOT / "revision").write_text(REVISION)


if __name__ == "__main__":
    install()
