"""Build the Japanese to Simplified Chinese CPU translation model. Build-only dependencies."""

import concurrent.futures
import hashlib
import shutil
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
REV = "0728b51b9be02330f7bce262a4d47f611fd3a2a4"
FILES = {
    "pytorch_model.bin": "9378b7a9f8b727fb6c501a6e6772c4634d73d8b529c5d4397689a1f7a1fed9f7",
    "config.json": "bda5a0d95427fb5d4df5eab54740a9b6b09fd9d6",
    "vocab.json": "0810d9f61d3c8af2b403aaecbc6bc7343e49acf4",
    "source.spm": "25103859c8bbbe317e69b07551c55c53dc7943eebf078c56fbf5bc7f96d63289",
    "target.spm": "fe81460cde65383464718c26789ff8c5d818719c3f2c2c3cd36f42532579c56e",
    "tokenizer_config.json": "441c4f23e3d5caa745db62cfae43dc6471fc5088",
    "special_tokens_map.json": "79ae7ea5bf033de69d0055820c57885e3d377bbb",
    "generation_config.json": "fb310d40bdacbc7ba7d23a4c65f9fd1b748a3d83",
}
CACHE = ROOT / ".cache" / "marian"
OUTPUT = ROOT / "models" / "mt"


def valid(p, digest):
    if not p.exists():
        return False
    if len(digest) == 40:
        data = p.read_bytes()
        return hashlib.sha1(f"blob {len(data)}\0".encode() + data).hexdigest() == digest
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest() == digest


def fetch(name):
    p = CACHE / name
    if valid(p, FILES[name]):
        return
    for host in ("huggingface.co", "hf-mirror.com"):
        try:
            url = f"https://{host}/shun89/opus-mt-ja-zh/resolve/{REV}/{name}"
            with urllib.request.urlopen(url, timeout=45) as r, p.open("wb") as out:
                shutil.copyfileobj(r, out, 1024 * 1024)
            if valid(p, FILES[name]):
                print(name, p.stat().st_size, flush=True)
                return
        except OSError as exc:
            print(host, name, exc, flush=True)
    raise ValueError("Download or verification failed for " + name)


if __name__ == "__main__":
    CACHE.mkdir(exist_ok=True, parents=True)
    with concurrent.futures.ThreadPoolExecutor(5) as pool:
        list(pool.map(fetch, FILES))
    import ctranslate2
    from ctranslate2.converters.transformers import BartLoader, register_loader

    @register_loader("MarianConfig")
    class FineTunedMarian(BartLoader):
        # This checkpoint learned a non-zero <pad> embedding during fine-tuning.
        # The standard Marian loader drops it and substitutes a zero vector.
        architecture_name = "MarianMTModel"

        def get_model_spec(self, model):
            model.config.normalize_before = False
            model.config.normalize_embedding = False
            return super().get_model_spec(model)

        def set_config(self, config, model, tokenizer):
            config.eos_token = tokenizer.eos_token
            config.unk_token = tokenizer.unk_token
            config.decoder_start_token = "<pad>"

    converter = ctranslate2.converters.TransformersConverter(str(CACHE), low_cpu_mem_usage=False)
    OUTPUT.parent.mkdir(exist_ok=True, parents=True)
    converter.convert(str(OUTPUT), quantization="int8", force=True)
    for name in ("source.spm", "target.spm"):
        shutil.copy2(CACHE / name, OUTPUT / name)
