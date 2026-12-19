"""Local settings; import a legacy model only on a user action."""

import base64
import ctypes as c
import json
import os
from copy import deepcopy
from pathlib import Path

from glossary import effective_glossary, normalize_terms
from whisper_asr import CATALOG

DEFAULT = dict(
    language="ja",
    source="system",
    speakers="off",
    target="简体中文",
    engine="local",
    api_base="",
    model="",
    api_key="",
    glossary="",
    translate=True,
    overlay=False,
    asr="balanced",
    whisper_variant="small",
    appearance={},
    profiles=[],
    terms=[],
    disabled_categories=[],
)


def home():
    root = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "YumeMitaTranslate-1.7.1"
    return Path(os.environ.get("YMMT17_HOME", root))


class Blob(c.Structure):
    _fields_ = [("length", c.c_uint32), ("data", c.c_void_p)]


def protect(data, decrypt=False):
    src = Blob(len(data), c.cast(c.c_char_p(data), c.c_void_p))
    dest = Blob()
    crypt = c.windll.crypt32
    fn = crypt.CryptUnprotectData if decrypt else crypt.CryptProtectData
    if not fn(c.byref(src), None, None, None, None, 1, c.byref(dest)):
        raise OSError("Windows 凭据保护不可用")
    try:
        return c.string_at(dest.data, dest.length)
    finally:
        c.windll.kernel32.LocalFree(c.c_void_p(dest.data))


def _store_key(record):
    # 收藏和当前连接都要加密。绝不能直接把对话框返回的整个字典写入磁盘。
    secret = record.pop("api_key", "")
    if secret:
        record["protected"] = base64.b64encode(protect(secret.encode())).decode()


def _read_key(record, report):
    """每条密钥独立恢复。更换 Windows 用户或单条密文损坏时仍可使用其余配置。"""
    value = record.get("protected", "")
    if value == "":
        return ""
    try:
        return protect(base64.b64decode(value, validate=True), True).decode()
    except (OSError, TypeError, ValueError):
        # 只向界面报告需要重填，不记录密钥、密文或系统错误内容。
        report["credential_warning"] = True
        return ""


def _profile(item):
    return {k: str(item.get(k) or "").strip() for k in ("name", "api_base", "model")}


def save(settings):
    directory = home()
    directory.mkdir(parents=True, exist_ok=True)
    data = {k: deepcopy(settings.get(k, v)) for k, v in DEFAULT.items()}
    _store_key(data)
    data["profiles"] = []
    for item in settings.get("profiles", []):
        profile = dict(_profile(item), api_key=item.get("api_key"))
        _store_key(profile)
        data["profiles"].append(profile)
    data["terms"] = normalize_terms(settings)
    data.pop("glossary")  # 运行时由词库生成，避免禁用的条目通过旧文本重新生效
    path = directory / f"settings.{os.getpid()}.tmp"
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), "utf-8")
    os.replace(path, directory / "settings.json")


def load():
    path = home() / "settings.json"
    if not path.exists():
        return deepcopy(DEFAULT)
    data = json.loads(path.read_text("utf-8"))
    if not isinstance(data, dict):
        raise ValueError("损坏的设置")
    result = {
        k: data[k] if isinstance(data.get(k), type(v)) else deepcopy(v) for k, v in DEFAULT.items()
    }
    result["api_key"] = _read_key(data, result)
    result["profiles"] = [
        dict(_profile(p), api_key=_read_key(p, result))
        for p in result["profiles"]
        if isinstance(p, dict)
    ]
    result["disabled_categories"] = [s for s in result["disabled_categories"] if isinstance(s, str)]
    result["terms"] = normalize_terms(result)
    result["glossary"] = effective_glossary(result)
    if result["whisper_variant"] not in CATALOG:
        result["whisper_variant"] = "small"
    if result["asr"] not in ("balanced", "fast", "whisper"):
        result["asr"] = "balanced"
    return result


def import_profile(local=None):
    """仅由导入按钮读取 1.6，复制模型连接和术语，不写入旧文件。"""
    root = Path(local or os.environ["LOCALAPPDATA"])
    recent = root / "YumeMitaTranslate-1.6" / "settings.json"
    data = json.loads(recent.read_text("utf-8-sig")) if recent.is_file() else {}
    if not isinstance(data, dict):
        raise ValueError("无法读取 1.6 配置。")
    profile = {}
    if terms := normalize_terms(data):
        profile.update(terms=terms, disabled_categories=[], glossary=effective_glossary(data))
    if all(isinstance(data.get(k), str) and data[k].strip() for k in ("model", "api_base")):
        profile.update(
            engine="api",
            api_key=_read_key(data, profile),
            api_base=data["api_base"].strip(),
            model=data["model"].strip(),
        )
    if not profile:
        raise ValueError("没有找到可导入的 1.6 模型或术语。")
    return profile
