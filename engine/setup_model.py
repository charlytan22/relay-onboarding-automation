"""Fetch the exact ONNX weights used for the evaluation, verifying both files."""

import hashlib
import sys
import urllib.request
from pathlib import Path

REV = "751bff37182d3f1213fa05d7196b954e230abad9"
FILES = {
    "onnx/model_quantized.onnx": (
        22972370,
        "afdb6f1a0e45b715d0bb9b11772f032c399babd23bfc31fed1c170afc848bdb1",
    ),
    "tokenizer.json": (711661, "c17ed520ed8438736732a54957a69306b8822215"),
}


def fetch(path):
    path.mkdir(exist_ok=True, parents=True)
    for name, (size, digest) in FILES.items():
        target = path / Path(name).name
        data = (
            target.read_bytes()
            if target.exists()
            else urllib.request.urlopen(
                f"https://huggingface.co/Xenova/all-MiniLM-L6-v2/resolve/{REV}/{name}",
                timeout=100,
            ).read(size + 1)
        )
        actual = (
            hashlib.sha256(data).hexdigest()
            if len(digest) == 64
            else hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest()
        )
        if len(data) != size or actual != digest:
            raise ValueError(
                f"File verification failed for {target}. Check the model source before trying again."
            )
        if not target.exists():
            target.write_bytes(data)
        print("Verified", name, len(data))


if __name__ == "__main__":
    fetch(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(".runtime/model"))
