"""Fetch or verify the offline Vosk payload. Python standard library only.

Vosk API and the three Alpha Cephei models: Apache-2.0.
The Windows DLL set also contains GCC runtime and winpthreads libraries.
See docs/models.md and licenses/ for the component-specific notices.
"""

import argparse
import hashlib
import shutil
import sys
import time
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from zipfile import ZipFile

MODELS = Path(__file__).resolve().parent.parent / "models"
WHEEL_PATH = "packages/c0/4c/deb0861f7da9696f8a255f1731bb73e9412cca29c4b3888a3fcb2a930a59/"
DLLS = {"libvosk.dll", "libgcc_s_seh-1.dll", "libstdc++-6.dll", "libwinpthread-1.dll"}


@dataclass(frozen=True)
class Asset:
    name: str
    archive_sha256: str
    extracted_sha256: str


ASSETS = {
    "bin": Asset(
        "vosk-0.3.45-py3-none-win_amd64.whl",
        "6994ddc68556c7e5730c3b6f6bad13320e3519b13ce3ed2aa25a86724e7c10ac",
        "81a8026a626d3dfbd6fb61abfa2395cee212ab27e6a21c4cfd98b02dda57f4a8",
    ),
    "ja": Asset(
        "vosk-model-small-ja-0.22.zip",
        "efa092d280153a77615e9e0c7d7283e93e600de3d19d3bec686c57ef19d52eac",
        "f1d10efdaa674c7a4d488f8e92bd66ec9cb2b96dd419c1bbca63de97e9f9d70b",
    ),
    "en": Asset(
        "vosk-model-small-en-us-0.15.zip",
        "30f26242c4eb449f948e42cb302dd7a686cb29a3423a8367f99ff41780942498",
        "5c9c563ec18e9a7d176eacdb18788b1c7dde7decf40c92ee2c8374668ade9656",
    ),
    "zh": Asset(
        "vosk-model-small-cn-0.22.zip",
        "3af8b0e7e0f835ae9d414ce5df580237a3cfb08d586c9fbbb0f7ff29ad5b14ba",
        "783b1b996f988c96db93f9be3cdf9d26d655dcf5bbbfbb6efdef734fc8fbc87f",
    ),
}


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify(directory, asset):
    if not directory.is_dir():
        raise FileNotFoundError(f"缺少模型或运行库目录 {directory}")
    files = sorted(p.relative_to(directory).as_posix() for p in directory.rglob("*") if p.is_file())
    manifest = "".join(f"{sha256(directory / name)}  {name}\n" for name in files)
    if hashlib.sha256(manifest.encode("utf-8")).hexdigest() != asset.extracted_sha256:
        raise ValueError(
            f"{directory} 文件清单或校验值不符。请先将该目录移至其他位置，再重新运行。"
        )


def download(key, asset, destination, mirror_first):
    if key == "bin":
        urls = [
            "https://files.pythonhosted.org/" + WHEEL_PATH + asset.name,
            "https://pypi.tuna.tsinghua.edu.cn/" + WHEEL_PATH + asset.name,
        ]
    else:
        path = f"/rhasspy/vosk-models/resolve/main/{key}/{asset.name}"
        urls = [
            "https://alphacephei.com/vosk/models/" + asset.name,
            "https://huggingface.co" + path,
            "https://hf-mirror.com" + path,
        ]
    if mirror_first:
        urls.insert(0, urls.pop())
    for url in urls:
        print(f"下载 {url}", flush=True)
        try:
            request = Request(url, headers={"User-Agent": "YumeMitaTranslate-ModelFetcher/1.7"})
            try:
                response = urlopen(request, timeout=45)
            except HTTPError as error:
                if error.code not in {429, 503}:
                    raise
                time.sleep(2)
                response = urlopen(request, timeout=45)
            with response, destination.open("wb") as stream:
                if not response.geturl().startswith("https://"):
                    raise ValueError("下载地址必须使用 HTTPS")
                for chunk in iter(lambda response=response: response.read(1024 * 1024), b""):
                    if stream.tell() + len(chunk) > 50_000_000:
                        raise ValueError("下载文件超过预期大小")
                    stream.write(chunk)
            if sha256(destination) == asset.archive_sha256:
                return
            print("SHA-256 不符，忽略此下载。", file=sys.stderr)
        except (OSError, HTTPException, ValueError) as exc:
            print(f"下载失败：{exc}", file=sys.stderr)
    raise RuntimeError(f"未能获取有效文件 {asset.name}，可以通过 --cache 指定已下载的原始包目录。")


def extract(archive, directory, key, asset):
    prefix = "vosk/" if key == "bin" else Path(asset.name).stem + "/"
    with ZipFile(archive) as bundle:
        for item in bundle.infolist():
            if item.is_dir() or not item.filename.startswith(prefix):
                continue
            name = item.filename[len(prefix) :]
            if key == "bin" and name not in DLLS:
                continue
            if (
                "\\" in name
                or ":" in name
                or any(part in {"", ".", ".."} for part in name.split("/"))
            ):
                raise ValueError(f"无效的压缩包路径 {item.filename}")
            path = directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            with bundle.open(item) as src, path.open("xb") as dest:
                shutil.copyfileobj(src, dest)


def install(key, asset, cache, mirror_first):
    target = MODELS / key
    MODELS.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix=".vosk-", dir=MODELS) as tmp:
        archive = (cache if cache else Path(tmp)) / asset.name
        if cache:
            if not archive.is_file() or sha256(archive) != asset.archive_sha256:
                raise ValueError(f"缓存文件不存在或 SHA-256 不符：{archive}")
        else:
            download(key, asset, archive, mirror_first)
        staged = Path(tmp) / key
        extract(archive, staged, key, asset)
        verify(staged, asset)
        shutil.copytree(staged, target)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--verify", action="store_true", help="只校验本地文件，不联网")
    mode.add_argument("--cache", type=Path, help="从所给目录读取已下载的原始包，不联网")
    mode.add_argument("--mirror-first", action="store_true", help="优先使用国内镜像")
    parser.add_argument(
        "--languages",
        choices=("ja", "en", "zh"),
        nargs="+",
        default=["ja", "en", "zh"],
        help="只处理所选语言和 Vosk DLL",
    )
    args = parser.parse_args()
    for key in dict.fromkeys(["bin", *args.languages]):
        asset = ASSETS[key]
        if args.verify or (MODELS / key).exists():
            verify(MODELS / key, asset)
        else:
            install(key, asset, args.cache, args.mirror_first)
        print(f"已验证 {key}  {asset.name}", flush=True)


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, RuntimeError) as error:
        sys.exit(str(error))
