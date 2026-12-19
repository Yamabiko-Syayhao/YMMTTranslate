"""Produce an independent, relocatable 64-bit Windows desktop release."""

import argparse
import hashlib
import json
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
BASE = ROOT.parent
VERSION = "1.7.1"
NAME = "YumeMitaTranslate"
RELEASE = BASE / "release"
OUTPUT = RELEASE / f"{NAME}-{VERSION}-Windows-x64"
# 明确列出运行依赖。测试、Git 文件、个人设置和构建脚本均不进应用目录。
MODULES = [
    "desktop",
    "ui",
    "appearance",
    "backgrounds",
    "preferences",
    "term_editor",
    "data_dialogs",
    "settings",
    "resources",
    "market",
    "glossary",
    "capture",
    "recognition",
    "corrector",
    "fetch_reazon",
    "whisper_asr",
    "refinement",
    "pipeline",
    "speech_guard",
    "speaker_tracker",
    "overlap_separator",
    "translate",
]


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def compile_desktop(folder):
    compiler = (
        Path(os.environ["SystemRoot"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319" / "csc.exe"
    )
    with tempfile.TemporaryDirectory(dir=BASE) as tmp:
        icon = Path(tmp) / "icon.ico"
        image = (ROOT / "assets" / "yumemita.png").read_bytes()
        w, h = struct.unpack(">II", image[16:24])
        icon.write_bytes(
            struct.pack("<HHH", 0, 1, 1)
            + struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(image), 22)
            + image
        )
        version = Path(tmp) / "Version.cs"
        version.write_text(
            "using System.Reflection;\n"
            f'[assembly: AssemblyTitle("{NAME}")]\n'
            f'[assembly: AssemblyProduct("{NAME}")]\n'
            f'[assembly: AssemblyVersion("{VERSION}.0")]\n',
            "utf-8-sig",
        )
        subprocess.run(
            [
                str(compiler),
                "/nologo",
                "/target:winexe",
                "/platform:x64",
                "/optimize+",
                "/codepage:65001",
                "/reference:System.Windows.Forms.dll",
                f"/win32icon:{icon}",
                f"/out:{folder / (NAME + '.exe')}",
                str(ROOT / "Launcher.cs"),
                str(version),
            ],
            check=True,
            cwd=tmp,
        )


def prepare():
    subprocess.run([sys.executable, "-B", str(ROOT / "fetch_models.py")], check=True)
    from fetch_reazon import fetch

    fetch()
    from resources import BUNDLED, install_whisper

    install_whisper(target=BUNDLED, cache=BASE / ".cache" / "whisper-small")
    for line in (ROOT / "docs" / "mt.sha256").read_text().splitlines():
        digest, name = line.split()
        if sha(ROOT / "local_mt" / name) != digest:
            raise RuntimeError(f"Unexpected translation asset {name}")


def build():
    prepare()
    engine = BASE / "engine"
    if (engine / ".ready").read_text() != VERSION:
        raise RuntimeError("Check the embedded runtime version.")
    folder = OUTPUT
    if folder.exists():
        raise FileExistsError(f"Move the old release before rebuilding: {folder}")
    app = folder / "app"
    app.mkdir(parents=True)
    compile_desktop(folder)
    # 用同一个启动器进入独立清理向导，避免维护两套清理逻辑。
    shutil.copy2(folder / (NAME + ".exe"), folder / "清理数据.exe")
    for module in MODULES:
        shutil.copy2(ROOT / (module + ".py"), app)
    for subdir in ("assets", "browser_audio", "speaker_assets", "licenses", "local_mt"):
        shutil.copytree(
            ROOT / subdir, app / subdir, ignore=shutil.ignore_patterns("__pycache__", "*.pyc")
        )
    for subdir in ("bin", "en", "zh", "ja", "reazon", "whisper-small"):
        shutil.copytree(
            BASE / "models" / subdir,
            folder / "models" / subdir,
            ignore=shutil.ignore_patterns("*.part", "__pycache__"),
        )

    def exclude(directory, names):
        ignored = {"__pycache__", "Scripts"} | {n for n in names if n.endswith((".lib", ".pyc"))}
        if Path(directory).name == "site-packages":
            ignored.add("bin")
        return ignored

    shutil.copytree(engine, folder / "engine", ignore=exclude)
    (app / ".portable").write_text(VERSION)
    copy_docs(folder)
    manifest(folder)
    print(folder)


def copy_docs(folder):
    # 用户只需要这两份说明，第三方许可证随相应组件保留。
    for name in ("LICENSE", "README.md", "使用教程.md"):
        shutil.copy2(ROOT / name, folder / name)
    shutil.copytree(ROOT / "docs", folder / "docs", dirs_exist_ok=True)
    readme = folder / "README.md"
    body = readme.read_text("utf-8").replace("](licenses/", "](app/licenses/")
    readme.write_text(body, "utf-8")


def manifest(folder):
    files = {
        p.relative_to(folder).as_posix(): sha(p)
        for p in sorted(folder.rglob("*"))
        if p.is_file() and p != folder / "manifest.json"
    }
    (folder / "manifest.json").write_text(
        json.dumps({"version": VERSION, "sha256": files}, ensure_ascii=False, indent=2), "utf-8"
    )


def archive(folder):
    path = folder.with_suffix(folder.suffix + ".zip")
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED, compresslevel=3) as archive:
        for p in sorted(folder.rglob("*")):
            if p.is_file():
                archive.write(p, p.relative_to(folder.parent).as_posix())
    with zipfile.ZipFile(path) as archive:
        if bad := archive.testzip():
            raise ValueError(f"Corrupt archive member {bad}")
    print(sha(path), path.name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--no-zip", action="store_true")
    args = parser.parse_args()
    if args.prepare_only:
        prepare()
    else:
        build()
        if not args.no_zip:
            archive(OUTPUT)
