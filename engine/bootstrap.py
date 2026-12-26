"""Fetch the pinned, public inference artifacts once. Inference never calls this."""

import hashlib
import sys
import tempfile
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODELS = ROOT / ".models"
SPEECH = (
    "Systran/faster-whisper-base.en/resolve/3d3d5dee26484f91867d81cb899cfcf72b96be6c/"
)
TEXT = "sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41/"
FILES = {
    "base.en/config.json": (
        SPEECH + "config.json",
        2227,
        "f3bc3821e9fc76a27bae538e11ae5b677dcdd352b4600429ce7951d398569aeb",
    ),
    "base.en/tokenizer.json": (
        SPEECH + "tokenizer.json",
        2128466,
        "929c5252409436dce1b38a75d1abbcb5e132d170d8e324e4e04ed915fa2d22df",
    ),
    "base.en/vocabulary.txt": (
        SPEECH + "vocabulary.txt",
        422309,
        "ff77588746d3a2595d32ab5b69ffd7b95ce2441ac57533cb66fc3eb575a115cf",
    ),
    "base.en/model.bin": (
        SPEECH + "model.bin",
        145216508,
        "2a166925539a16005f14ff328359f9b9adb9dc4fb631bb3b227526862e93e2ef",
    ),
    "minilm/tokenizer.json": (
        TEXT + "tokenizer.json",
        466247,
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    ),
    "minilm/model.onnx": (
        TEXT + "onnx/model_quint8_avx2.onnx",
        23046789,
        "b941bf19f1f1283680f449fa6a7336bb5600bdcd5f84d10ddc5cd72218a0fd21",
    ),
}


def checked(name: str, path: Path, *, checksum: bool = True) -> bool:
    _, size, digest = FILES[name]
    if not path.is_file() or path.stat().st_size != size:
        return False
    if not checksum:
        return True
    with path.open("rb") as fp:
        return hashlib.file_digest(fp, "sha256").hexdigest() == digest


def prepare(check_only=False):
    for name, (source, expected, _) in FILES.items():
        dest = MODELS / name
        if checked(name, dest):
            print(f"Verified {name}")
            continue
        if check_only:
            raise SystemExit(
                f"Missing or damaged {name}. Run python engine/bootstrap.py"
            )
        print(f"Downloading {name} ({expected / 1e6:.1f} MB)", flush=True)
        dest.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
            part = Path(tmp) / "file"
            with (
                urllib.request.urlopen(
                    "https://huggingface.co/" + source, timeout=120
                ) as response,
                part.open("wb") as fp,
            ):
                while block := response.read(1024 * 1024):
                    fp.write(block)
                    if fp.tell() > expected:
                        raise ValueError(f"Unexpected download size for {name}")
            if not checked(name, part):
                raise ValueError(f"Checksum verification failed for {name}")
            part.replace(dest)
            print(f"Verified {name}")


if __name__ == "__main__":
    prepare(check_only="--check" in sys.argv[1:])
