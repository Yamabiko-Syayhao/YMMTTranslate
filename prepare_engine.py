"""Assemble a relocatable CPU runtime from a uv-managed Windows Python 3.12."""

import json
import shutil
import sys
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name

ROOT = Path(__file__).resolve().parent
QT_MODULES = {
    "Core",
    "Gui",
    "Network",
    "Widgets",
    "Svg",
    "Test",
    "OpenGL",
    "OpenGLWidgets",
    "PrintSupport",
    "WebSockets",
}


def needed(path):
    name = path.as_posix()
    if "__pycache__" in path.parts or path.suffix in (".pyc", ".pyi") or "tests" in path.parts:
        return False
    if path.parts[0] in {"Scripts", "bin"} or path.suffix == ".lib":
        return False
    if path.name.startswith(
        ("avcodec-", "avformat-", "avutil-", "swscale-", "swresample-", "opengl32sw.")
    ):
        return False
    if name.startswith("PyQt6/Qt6/bin/") and path.name.startswith("Qt6"):
        return path.stem[3:] in QT_MODULES
    if name.startswith("PyQt6/Qt6/plugins/"):
        return path.parts[3] in {
            "platforms",
            "styles",
            "imageformats",
            "iconengines",
            "tls",
            "networkinformation",
        }
    if name.startswith("PyQt6/Qt6/"):
        return path.parts[2] in {"bin", "translations"}
    if name.startswith("PyQt6/") and path.suffix == ".pyd":
        return path.name.startswith("sip.") or path.stem[2:] in QT_MODULES
    if name.startswith(
        ("PyQt6/bindings/", "PyQt6/uic/", "onnxruntime/tools/", "onnxruntime/transformers/")
    ):
        return False
    if name.startswith("silero_vad/data/"):
        return path.name == "silero_vad.onnx"
    return path.name not in {"direct_url.json", "uv_cache.json", "uv_build.json"}


def assemble(out):
    if sys.version_info[:2] != (3, 12) or sys.platform != "win32":
        raise RuntimeError("Run in a Windows x64 Python 3.12 environment")
    base = Path(sys.base_prefix)
    out.mkdir(parents=True, exist_ok=False)
    for pattern in ("python*.exe", "*.dll", "LICENSE*"):
        for p in base.glob(pattern):
            shutil.copy2(p, out / p.name)
    for name in ("DLLs", "Lib"):
        shutil.copytree(
            base / name,
            out / name,
            ignore=shutil.ignore_patterns(
                "site-packages",
                "__pycache__",
                "idlelib",
                "tkinter",
                "turtledemo",
                "test",
                "ensurepip",
                "*.pyc",
            ),
        )
    site = out / "Lib" / "site-packages"
    requirements = (ROOT / "requirements-portable.txt").read_text().strip().splitlines()
    requirements.append("silero-vad==6.2.3")
    versions = {}
    while requirements:
        dep = Requirement(requirements.pop())
        name = canonicalize_name(dep.name)
        if dep.marker and not dep.marker.evaluate():
            continue
        if name in versions:
            continue
        dist = metadata.distribution(name)
        if dist.version not in dep.specifier:
            raise ValueError(f"Need {dep}, found {dist.version}")
        versions[name] = dist.version
        # We only use the Silero ONNX asset. No Python import or Torch required.
        if name != "silero-vad":
            requirements.extend(dist.requires or ())
        for item in dist.files or ():
            if ".." in item.parts or item.is_absolute() or not needed(item):
                continue
            src = Path(dist.locate_file(item))
            if src.is_file():
                if name == "capture-system-or-process-audio" and item.as_posix() in (
                    "README.md",
                    "THIRD_PARTY_NOTICES.md",
                ):
                    # 顶层通用文件名会和其他依赖冲突，保留 dist-info 下的原始授权文件。
                    continue
                dest = site / item
                dest.parent.mkdir(exist_ok=True, parents=True)
                shutil.copy2(src, dest)
    (out / "packages.json").write_text(json.dumps(versions, sort_keys=True, indent=2))

    (out / ".ready").write_text("1.7.1")
    print(f"Prepared {len(versions)} distributions in {out}")


if __name__ == "__main__":
    assemble(Path(sys.argv[1]).resolve())
