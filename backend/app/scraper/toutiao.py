"""头条 Adapter：统一走 m 域名通道（不碰 www 挑战页 ac_signature 逆向）。

原理（蓝图 §1 / 调研事实来源）：
- m.toutiao.com 文章页在移动 UA 下返回 SSR HTML，正文嵌在 `window._SSR_HYDRATED_DATA`
  或 `<script id="RENDER_DATA">`（URL-encoded JSON）中
- www.toutiao.com 长链先 302 到 m 域名，或直接改写 URL
- 正文 < 200 字判失败，转手动粘贴兜底
"""
import json
import logging
import re
import urllib.parse

from app.scraper.base import FetchResult
from app.scraper.http import fetch_html

logger = logging.getLogger(__name__)

MIN_CONTENT_LEN = 200

# RENDER_DATA 匹配：<script id="RENDER_DATA" type="application/json">...</script>
_RENDER_DATA_RE = re.compile(
    r'<script[^>]*id=["\']RENDER_DATA["\'][^>]*>(.*?)</script>', re.DOTALL
)
# _SSR_HYDRATED_DATA 匹配：window._SSR_HYDRATED_DATA = {...}
_SSR_DATA_RE = re.compile(r"window\._SSR_HYDRATED_DATA\s*=\s*(\{.*?\})\s*</script>", re.DOTALL)


def normalize_toutiao_url(url: str) -> str:
    """把 www.toutiao.com 长链改写为 m.toutiao.com 移动通道。"""
    # www.toutiao.com/article/7123456789/ → m.toutiao.com/group/7123456789/ 不行，
    # 实际 m 通道文章页为 https://m.toutiao.com/article/7123456789/ 或保留 group 路径
    u = url
    if "www.toutiao.com" in u:
        u = u.replace("www.toutiao.com", "m.toutiao.com")
    # 短链 m.toutiao.com/i7123456789/ 保持原样
    return u


def _extract_json_from_render_data(html: str) -> dict | None:
    """从 RENDER_DATA script 标签解析 URL-encoded JSON。"""
    m = _RENDER_DATA_RE.search(html)
    if m:
        raw = m.group(1).strip()
        try:
            decoded = urllib.parse.unquote(raw)
            return json.loads(decoded)
        except (json.JSONDecodeError, ValueError):
            logger.debug("RENDER_DATA decode failed")
    # 退化：尝试 _SSR_HYDRATED_DATA
    m2 = _SSR_DATA_RE.search(html)
    if m2:
        try:
            return json.loads(m2.group(1))
        except (json.JSONDecodeError, ValueError):
            logger.debug("_SSR_HYDRATED_DATA decode failed")
    return None


def _dig_article(data: dict) -> dict | None:
    """从水合 JSON 中递归找到含正文字段的 articleInfo 节点。"""
    if not isinstance(data, dict):
        return None
    # 常见路径：data.articleInfo / data.xxx.articleInfo
    if "articleInfo" in data and isinstance(data["articleInfo"], dict):
        return data["articleInfo"]
    for v in data.values():
        if isinstance(v, dict):
            found = _dig_article(v)
            if found:
                return found
    return None


_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")


def _html_to_text(content_html: str) -> str:
    """把正文 HTML 转纯文本：先剔除 script/style，再去标签、段落换行、压缩空白。"""
    text = re.sub(r"<script[\s\S]*?</script>", "", content_html, flags=re.IGNORECASE)
    text = re.sub(r"<style[\s\S]*?</style>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"</p\s*>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub("", text)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
    )
    lines = [_WS_RE.sub(" ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln).strip()


async def fetch_toutiao(url: str) -> FetchResult:
    m_url = normalize_toutiao_url(url)
    try:
        html = await fetch_html(m_url, mobile=True)
    except Exception as e:
        logger.info("toutiao fetch failed: %s %s", m_url, e)
        return FetchResult(ok=False, source_platform="toutiao", fetch_engine="toutiao_render",
                           reason=f"页面请求失败: {type(e).__name__}")

    data = _extract_json_from_render_data(html)
    if not data:
        return FetchResult(ok=False, source_platform="toutiao", fetch_engine="toutiao_render",
                           reason="RENDER_DATA 解析失败（页面结构可能已变更）")

    article = _dig_article(data)
    if not article:
        return FetchResult(ok=False, source_platform="toutiao", fetch_engine="toutiao_render",
                           reason="未找到文章数据节点")

    title = (article.get("title") or "").strip()
    content_html = article.get("content") or ""
    content = _html_to_text(content_html)
    author = (article.get("authorName") or article.get("author") or "").strip()
    publish_time = str(article.get("publishTime") or article.get("createTime") or "")

    if len(content) < MIN_CONTENT_LEN:
        return FetchResult(ok=False, source_platform="toutiao", fetch_engine="toutiao_render",
                           reason=f"正文过短({len(content)}字)，需手动粘贴")

    return FetchResult(
        ok=True,
        title=title,
        content=content,
        source_platform="toutiao",
        author=author,
        publish_time=publish_time,
        fetch_engine="toutiao_render",
    )
