"""向已启动的本机兼容接口发送测试短句，不读取密钥或用户配置。"""

import argparse
import json
import re
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from market import fetch_models
from translate import Api, validate

QUESTIONS = {
    "ja": "図書館はどこですか？",
    "zh": "图书馆在哪里？",
    "en": "Where is the library?",
}
TARGETS = {
    "简体中文": ("zh", "图书馆", "哪|何处|什么地方"),
    "繁體中文": ("zh-Hant", "圖書館", "哪|何處|什麼地方"),
    "日语": ("ja", "図書館", "どこ|何処|場所"),
    "英语": ("en", "library", "where|location"),
    "韩语": ("ko", "도서관", "어디|위치"),
}


def evaluate(port, model):
    """验证模型目录、正式翻译请求及其增量回调。所有请求仅发往本机。"""
    endpoint = f"http://127.0.0.1:{port}/v1"
    available = {item.id for item in fetch_models(endpoint, "")}
    if model not in available:
        raise ValueError("模型未出现在本机服务的模型列表中，请确认模型 ID。")
    rows = []
    for lang, question in QUESTIONS.items():
        for target, (code, term, intent) in TARGETS.items():
            if lang == code:
                continue
            options = dict(
                engine="api",
                api_base=endpoint,
                model=model,
                api_key="",
                language=lang,
                target=target,
                translate=True,
            )
            validate(options)
            api = Api(options)
            segments = []
            start = time.monotonic()
            try:
                value = api(
                    "A", question, [], True, lambda s, sink=segments: sink.append(s) or True
                )
            finally:
                api.client.close()
            count = len(set(s for s in segments if s))
            # 一个短句的自动检查只覆盖关键字、问句意图和流式回调，仍需人工检查语法。
            ok = bool(
                re.search(term, value, re.I)
                and re.search(intent, value, re.I)
                and count > 1
                and segments[-1] == value
            )
            row = dict(
                source=lang,
                target=target,
                input=question,
                output=value,
                parts=count,
                seconds=round(time.monotonic() - start, 3),
                passed=ok,
            )
            rows.append(row)
            print(json.dumps(row, ensure_ascii=False), flush=True)
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--model", required=True, help="本机已加载或已安装的模型 ID")
    args = parser.parse_args()
    results = evaluate(args.port, args.model)
    passed = sum(row["passed"] for row in results)
    print(f"{passed}/{len(results)} 项满足自动检查条件。")
    sys.exit(int(passed != len(results)))
