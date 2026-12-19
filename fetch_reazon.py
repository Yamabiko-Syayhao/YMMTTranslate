"""Download verified Japanese final-pass weights during packaging, never at runtime."""

import time
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from http.client import HTTPException
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.request import Request, urlopen

BASE = Path(__file__).resolve().parents[1]
MODEL = BASE / "models" / "reazon"
REPO = "reazon-research/reazonspeech-k2-v2"
REVISION = "291488c8151be24d7da4bf7af26e533fad96e407"
FILES = {
    "tokens.txt": (45754, "2c3ac659818a48a0c04010e0593bbc4d7c8a24a054340b01131499c05fd52def"),
    "decoder-epoch-99-avg-1.int8.onnx": (
        2959337,
        "8f0bff94d38797b03b762634ed03211a8e303d06cc4603cdd0cf4199d6eb1485",
    ),
    "joiner-epoch-99-avg-1.int8.onnx": (
        2696970,
        "49cc7ea1d3d35a40a27442db5e89996da64bf0e683a903dce76e99e57a12e4de",
    ),
    "encoder-epoch-99-avg-1.int8.onnx": (
        154670139,
        "2c7bd08a8a99f9ddd0d9e458456577b1f6279214e51426f114f9eced44c54e1d",
    ),
}
PART = 4 * 1024 * 1024


def _read_part(item):
    name, size, offset = item
    end = min(size, offset + PART) - 1
    count = end - offset + 1
    for attempt in range(6):
        host = ("huggingface.co", "huggingface.co", "hf-mirror.com")[attempt % 3]
        revision = REVISION if attempt % 3 == 0 else "main"
        url = f"https://{host}/{REPO}/resolve/{revision}/{name}?download=true"
        req = Request(
            url, headers={"Range": f"bytes={offset}-{end}", "Accept-Encoding": "identity"}
        )
        try:
            with urlopen(req, timeout=25) as response:
                if not (response.status == 200 and size == count):
                    if response.headers.get("Content-Range") != f"bytes {offset}-{end}/{size}":
                        raise OSError("Unexpected content range")
                data = response.read(count + 1)
            if len(data) != count:
                raise OSError("Incomplete range")
            return data
        except (OSError, HTTPException) as exc:
            if attempt == 5:
                raise OSError(f"Failed to download {name} at {offset}") from exc
            time.sleep(0.3 * (attempt + 1))


def _verified(path, size, checksum):
    if not path.is_file() or path.stat().st_size != size:
        return False
    digest = sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest() == checksum


def fetch(destination=MODEL):
    destination.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(max_workers=8) as pool:
        for name, (size, checksum) in FILES.items():
            target = destination / name
            if _verified(target, size, checksum):
                continue
            tmp = NamedTemporaryFile(dir=destination, suffix=".part", delete=False)
            path = Path(tmp.name)
            try:
                requests = [(name, size, i) for i in range(0, size, PART)]
                with tmp:
                    for data in pool.map(_read_part, requests):
                        tmp.write(data)
                        print(f"{name}  {tmp.tell()}/{size}", flush=True)
                if not _verified(path, size, checksum):
                    raise ValueError(f"{name} SHA-256 mismatch")
                path.replace(target)
            finally:
                path.unlink(missing_ok=True)


if __name__ == "__main__":
    fetch()
