"""Fetch pinned INT8 data files for local English recognition."""

from pathlib import Path

from scripts.install_translation import download

REPO = "istupakov/parakeet-tdt-0.6b-v2-onnx"
REVISION = "41d4fb3bd557d47b9d48e0af8160f2fe7d3c05b9"
ROOT = Path(__file__).resolve().parents[1] / ".models" / "parakeet-en"
HASHES = {
    "config.json": "eaab520009b972fb278a2ecdadb80661031aac7d14cda8b23b6a89eefe1ddd1c",
    "vocab.txt": "ec182b70dd42113aff6c5372c75cac58c952443eb22322f57bbd7f53977d497d",
    "nemo128.onnx": "52a876971ab68a567d3654ae5790234601146ca2808381204e00fdc5b99a3c07",
    "decoder_joint-model.int8.onnx": "17de74bc12c87e81556d22d811a836cdab8ff271ea4aedb66c8122422e692804",
    "encoder-model.int8.onnx": "cae99be49f7c3534ca5325aa268a824cea7892041683d52e2827d6797b1da93f",
}
if __name__ == "__main__":
    download(ROOT, REPO, REVISION, HASHES)
    (ROOT / "revision").write_text(REVISION)
