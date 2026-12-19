"""OpenAI 兼容模型目录。查询不执行聊天生成，不传送音频、字幕或词库。"""

import json
from dataclasses import dataclass
from urllib.parse import urlsplit

# 只预置公开服务地址。模型 ID 由用户的服务端实时返回，避免上线、下线后列表过期。
PROVIDERS = {
    "OpenRouter": "https://openrouter.ai/api/v1",
    "DeepSeek": "https://api.deepseek.com",
    "硅基流动": "https://api.siliconflow.cn/v1",
    "OpenAI": "https://api.openai.com/v1",
    "Ollama · 本机": "http://127.0.0.1:11434/v1",
    "自定义接口": "",
}


def service_base(url):
    """接受常见的完整地址，但不把 API 密钥、URL 查询参数或用户信息带入请求。"""
    base = url.strip().rstrip("/")
    for suffix in ("/chat/completions", "/models"):
        if base.endswith(suffix):
            base = base[: -len(suffix)].rstrip("/")
            break
    try:
        parsed = urlsplit(base)
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("请检查服务地址及端口。") from exc
    if not host or port == 0 or parsed.scheme not in ("https", "http"):
        raise ValueError("请填写兼容的服务地址。")
    if any(ch.isspace() or ch in "\\?#" for ch in base) or parsed.username is not None:
        raise ValueError("服务地址不能包含登录信息、空格或查询参数。")
    if parsed.scheme == "http" and host not in ("localhost", "127.0.0.1", "::1"):
        raise ValueError("远程模型服务需要 HTTPS。本机服务可使用 HTTP。")
    return base


@dataclass(frozen=True)
class Model:
    id: str
    title: str = ""


def model_list(payload):
    """解析 API 返回的模型，跳过明确不接受文本输入或不能生成文本的模型。"""
    if isinstance(payload, dict):
        payload = payload.get("data", payload.get("models"))
    if not isinstance(payload, list):
        raise ValueError("服务没有返回模型列表，可以直接填写模型 ID。")
    available = {}
    for item in payload:
        if isinstance(item, str):
            item = {"id": item}
        if not isinstance(item, dict):
            continue
        key = item.get("id") or item.get("name")
        if not isinstance(key, str) or not key.strip() or len(key) > 256 or not key.isprintable():
            continue
        architecture = item.get("architecture")
        if isinstance(architecture, dict):
            types = [architecture.get(tag) for tag in ("input_modalities", "output_modalities")]
            if any(isinstance(t, list) and "text" not in t for t in types):
                continue
        key = key.strip()
        name = item.get("name")
        title = name if isinstance(name, str) and name != key and name.isprintable() else ""
        available[key] = Model(key, title[:100])
    if not available:
        raise ValueError("没有可选的文本模型，可以直接填写模型 ID。")
    return sorted(available.values(), key=lambda m: m.id.casefold())


def fetch_models(url, key, *, transport=None):
    """仅由“获取模型”按钮调用。拒绝重定向，服务端错误内容也不会显示在界面上。"""
    import httpx

    endpoint = service_base(url) + "/models"
    headers = {"Accept": "application/json"}
    if key:
        if not key.isascii() or not key.isprintable():
            raise ValueError("请检查 API 密钥格式。")
        headers["Authorization"] = "Bearer " + key
    try:
        with httpx.Client(
            transport=transport,
            trust_env=False,
            follow_redirects=False,
            timeout=httpx.Timeout(10, connect=5),
        ) as client:
            with client.stream("GET", endpoint, headers=headers) as response:
                if response.status_code in (401, 403):
                    raise ValueError("服务拒绝访问，请检查密钥和模型权限。")
                if response.status_code == 429:
                    raise ValueError("查询过于频繁，请稍后重试。")
                if not response.is_success:
                    raise ValueError(
                        f"获取失败（HTTP {response.status_code}），也可以直接填写模型 ID。"
                    )
                body = bytearray()
                for chunk in response.iter_bytes():
                    body.extend(chunk)
                    if len(body) > 8 * 1024 * 1024:
                        raise ValueError("模型列表过大，请直接填写模型 ID。")
        return model_list(json.loads(body))
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ValueError("模型列表格式不兼容，请直接填写模型 ID。") from None
    except (httpx.HTTPError, httpx.InvalidURL):
        raise ValueError("无法访问模型服务，请检查网络和服务地址。") from None
