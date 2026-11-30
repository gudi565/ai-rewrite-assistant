"""相似度计算：改写结果与原文的文本相似度（蓝图：>60% 警示「建议深度改写」）。

用字符级 n-gram Jaccard 相似度：中文场景下对语序调整/同义替换敏感，
比 difflib 快得多（长文 O(n)），且不需要分词依赖。
"""
import re

# 要剔除的标点与空白：中文标点 + 英文标点 + 空白。
# 用显式字符集合而非一坨正则字符类，避免转义歧义（'-' 放末尾无需转义）。
_PUNCT_CHARS = (
    " \t\n\r　"  # 空白（含全角空格）
    "，。！？；：、…—·"  # 中文标点
    "“”‘’（）《》【】「」"  # 中文成对符号
    ",.!?;:'\"()[]<>"  # 英文标点
    "-_/\\|@#$%^&*+=~`"  # 符号
)
_WS_PUNCT = re.compile("[" + re.escape(_PUNCT_CHARS) + "]+")


def _normalize(text: str) -> str:
    """去标点空白，只留文字（中文+字母数字）。"""
    return _WS_PUNCT.sub("", text.lower())


def _ngrams(text: str, n: int = 5) -> set[str]:
    if len(text) < n:
        return {text} if text else set()
    return {text[i:i + n] for i in range(len(text) - n + 1)}


def similarity(text_a: str, text_b: str, n: int = 5) -> float:
    """返回 0-1 相似度（1=完全相同）。"""
    a, b = _normalize(text_a), _normalize(text_b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    set_a, set_b = _ngrams(a, n), _ngrams(b, n)
    if not set_a or not set_b:
        return 0.0
    inter = len(set_a & set_b)
    union = len(set_a | set_b)
    return round(inter / union, 4) if union else 0.0
