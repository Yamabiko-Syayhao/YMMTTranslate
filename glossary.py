"""术语的数据边界。持久化完整词库，翻译器仅接收启用后的原文与译文。"""

DEFAULT_CATEGORY = "未分类"


def parse_line(line):
    source, _, target = line.partition("=")
    return source.strip(), target.strip()


def make_term(source, target, category="", enabled=True):
    source = str(source or "").strip()
    target = str(target or "").strip()
    category = str(category or "").strip() or DEFAULT_CATEGORY
    if not source or not target:
        raise ValueError("请填写原文和译文。")
    if "=" in source or any(len(x.splitlines()) != 1 for x in (source, target, category)):
        raise ValueError("单条术语不能换行，原文也不能含有等号。")
    if len(source) > 80 or len(target) > 100:
        raise ValueError("原文最多 80 字，译文最多 100 字。")
    return dict(source=source, target=target, category=category, enabled=bool(enabled))


def normalize_terms(values):
    """旧版可能只有多行文本，也可能提供结构化词条。空字符串不生成任何条目。"""
    entries = values.get("terms") or values.get("glossary") or []
    if isinstance(entries, str):
        entries = [
            dict(zip(("source", "target"), parse_line(line), strict=True))
            for line in entries.splitlines()
        ]
    if not isinstance(entries, list):
        return []
    result = []
    for item in entries:
        if not isinstance(item, dict):
            continue
        try:
            result.append(
                make_term(
                    item.get("source"),
                    item.get("target"),
                    item.get("category"),
                    item.get("enabled", True),
                )
            )
        except ValueError:
            continue
    return result


def effective_glossary(values):
    """分类开关优先；关闭分类时保留每条自己的开关，重新打开即可恢复。"""
    disabled = set(values.get("disabled_categories") or [])
    return "\n".join(
        f"{item['source']}={item['target']}"
        for item in normalize_terms(values)
        if item["enabled"] and item["category"] not in disabled
    )
