"""1.7 管理的文件边界。清理按清单删文件，不对用户提供的路径做递归删除。"""

import os
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path
from threading import Event
from urllib.request import Request, urlopen

from fetch_reazon import _verified
from settings import home
from whisper_asr import CATALOG, FILES
from whisper_asr import REVISION as REVISION

APP = Path(__file__).resolve().parent
BUNDLED = APP.parent / "models" / "whisper-small"
CHUNK = 3 * 1024 * 1024
TOTAL = sum(size for size, _ in FILES.values())


def files_for(variant):
    return FILES if variant == "small" else CATALOG[variant]["files"]


def downloaded(variant="small"):
    if variant not in CATALOG:
        raise ValueError("未支持的 Whisper 规格")
    return home() / "models" / ("whisper-" + variant)


def complete(directory, variant="small"):
    """仅快速判断安装状态，原生库加载前仍需复核完整 SHA-256。"""
    try:
        return all(
            (directory / name).stat().st_size == size
            for name, (size, _) in files_for(variant).items()
        )
    except OSError:
        return False


def whisper_folder(variant="small"):
    folder = downloaded(variant)
    if complete(folder, variant):
        return folder
    # 允许把可选模型随解压目录带到离线电脑，发布 ZIP 默认只有 Small。
    portable = BUNDLED.parent / ("whisper-" + variant)
    if variant == "small" or ((APP / ".portable").is_file() and complete(portable, variant)):
        return portable
    return folder


def _safe(path):
    # 同时排除 Windows 目录联接，确保清理和下载不会沿链接跳出应用专属目录。
    for parent in (path, *path.parents):
        if parent.is_symlink() or parent.is_junction():
            return False
    return path.is_absolute() and ".." not in path.parts


def _fetch_part(name, start, stop, variant):
    model = CATALOG[variant]
    total = files_for(variant)[name][0]
    end = min(total, start + CHUNK) - 1
    count = end - start + 1
    for host in ("huggingface.co", "hf-mirror.com", "huggingface.co", "hf-mirror.com"):
        if stop.is_set():
            raise InterruptedError
        try:
            link = (
                f"https://{host}/{model['repo']}/resolve/{model['revision']}/{name}?download=true"
            )
            req = Request(
                link, headers={"Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"}
            )
            with urlopen(req, timeout=15) as r:
                if not (r.status == 200 and count == total):
                    if r.getheader("Content-Range") != f"bytes {start}-{end}/{total}":
                        raise OSError("分段范围不符")
                data = r.read(count + 1)
            if len(data) == count:
                return data
        except (HTTPException, OSError):
            continue
    raise OSError("连接失败，请检查网络后重试")


def install_whisper(
    target=None, *, progress=lambda count: None, stop=None, cache=None, variant="small", source=None
):
    """只从固定版本下载，支持取消和断点续传。分批发请求，限制内存中的分块数量。"""
    target = target or downloaded(variant)
    files = files_for(variant)
    if source is not None:
        source = Path(source)
        # 用户选择的目录始终只读。先检查三个文件都在，避免拷贝一半才发现选错版本。
        for name, (size, _) in files.items():
            src = source / name
            if not src.is_file() or src.stat().st_size != size:
                raise ValueError("文件缺失或大小错误，请检查 " + name)
    cache = cache or home() / "cache"
    stop = stop or Event()
    if not _safe(cache) or not _safe(target):
        raise OSError("请不要把下载目录设置为链接")
    target.mkdir(parents=True, exist_ok=True)
    cache.mkdir(parents=True, exist_ok=True)
    done = 0
    for name, (size, checksum) in files.items():
        if stop.is_set():
            raise InterruptedError
        dest = target / name
        part = cache / (name + (".import" if source is not None else ".part"))
        if not _safe(part) or not _safe(dest):
            raise OSError("检测到链接，已取消下载")
        if _verified(dest, size, checksum):
            done += size
            progress(done)
            continue
        if source is not None:
            # 下载缓存与导入分开，选错本地权重不会破坏原来的断点。
            if (source / name).resolve() == part.resolve():
                raise ValueError("请从单独的文件夹导入")
            try:
                with (source / name).open("rb") as stream, part.open("wb") as output:
                    while block := stream.read(CHUNK):
                        if stop.is_set():
                            raise InterruptedError
                        output.write(block)
                        progress(done + output.tell())
                if not _verified(part, size, checksum):
                    raise ValueError("文件校验未通过，请按教程重新下载 " + name)
                os.replace(part, dest)
                done += size
            finally:
                part.unlink(missing_ok=True)
            continue
        offset = part.stat().st_size if part.is_file() else 0
        if offset > size or (offset != size and offset % CHUNK):
            offset = 0
        # 只追加完整块。网络中断时下次从最后一个完整块继续。
        with part.open("ab" if offset else "wb") as output, ThreadPoolExecutor(5) as pool:
            progress(done + offset)
            for base in range(offset, size, 5 * CHUNK):
                futures = [
                    pool.submit(_fetch_part, name, i, stop, variant)
                    for i in range(base, min(size, base + 5 * CHUNK), CHUNK)
                ]
                for task in futures:
                    if stop.is_set():
                        raise InterruptedError
                    output.write(task.result())
                    progress(done + output.tell())
        if stop.is_set():
            raise InterruptedError
        if not _verified(part, size, checksum):
            part.unlink(missing_ok=True)
            raise OSError("资源校验失败，请重新下载")
        os.replace(part, dest)
        done += size


@dataclass(frozen=True)
class Entry:
    path: Path
    size: int
    modified: int
    inode: int


def _info(path):
    if _safe(path) and path.is_file():
        stat = path.stat()
        return Entry(path, stat.st_size, stat.st_mtime_ns, stat.st_ino)


def inventory():
    """仅纳入已知文件名，不读取翻译正文。排除任意外部导出、旧版本和开发目录。"""
    root = home()
    cache = root / "cache"
    translations = root / "translations"
    paths = {
        "history": [],
        "cache": [root / "streaming-check.json"],
        "settings": [root / "settings.json"],
        "backgrounds": [root / "backgrounds" / name for name in ("main.jpg", "caption.jpg")],
    }
    for variant in CATALOG:
        key = "download" if variant == "small" else "download:" + variant
        paths[key] = [downloaded(variant) / name for name in files_for(variant)]
        paths["cache"].extend(
            cache / (name + ext) for name in files_for(variant) for ext in (".part", ".import")
        )
    if _safe(root) and root.is_dir():
        paths["cache"].extend(
            p for p in root.glob("settings.*.tmp") if re.fullmatch(r"settings\.\d+\.tmp", p.name)
        )
    if _safe(translations) and translations.is_dir():
        paths["history"].extend(translations.glob("听译-*.txt"))
    if (APP / ".portable").is_file():
        for key in CATALOG:
            kind = "bundle" if key == "small" else "bundle:" + key
            paths[kind] = [BUNDLED.parent / ("whisper-" + key) / name for name in files_for(key)]
    return {kind: [entry for p in files if (entry := _info(p))] for kind, files in paths.items()}


def clean(snapshot, kinds):
    """确认后再次校验边界和文件身份，保留预览后新建或被换掉的文件。"""
    allowed = inventory()
    removed, errors = 0, []
    folders = set()
    for kind in kinds:
        for entry in snapshot.get(kind, []):
            try:
                if entry not in allowed.get(kind, []) or _info(entry.path) != entry:
                    errors.append(entry.path)
                    continue
                entry.path.unlink()
                folders.add(entry.path.parent)
                removed += entry.size
            except OSError:
                errors.append(entry.path)
    for folder in sorted(folders | {home() / "models", home()}, key=lambda p: -len(p.parts)):
        if _safe(folder):
            try:
                folder.rmdir()  # 只移除空的专属目录，不处理其他文件
            except OSError:
                pass
    return removed, errors


def size_text(size):
    if size >= 1024 * 1024:
        return f"{size / 1024**2:.1f} MiB"
    if size >= 1024:
        return f"{size / 1024:.1f} KiB"
    return f"{size} B"
