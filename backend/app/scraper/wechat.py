"""公众号 Adapter：mp.weixin.qq.com 文章页 SSR 直取。

原理：
- 公众号文章页是服务端渲染，标题在 `var msg_title` / og:title，正文在 `<div id="js_content">`
- 桌面 UA 即可，无需登录态；正文 < 200 字判失败转手动粘贴
"""
import logging
import re

from app.scraper.base import FetchResult
from app.scraper.http import fetch_html

logger = logging.getLogger(__name__)

MIN_CONTENT_LEN = 200

_MSG_TITLE_RE = re.compile(r"var\s+msg_title\s*=\s*['\"](.*?)['\"]", re.DOTALL)
_OG_TITLE_RE = re.compile(r'<meta[^>]*property=["\']og:title["\'][^>]*content=["\'](.*?)["\']', re.DOTALL)
_MSG_AUTHOR_RE = re.compile(r"var\s+msg_author\s*=\s*['\"](.*?)['\"]", re.DOTALL)
_NICKNAME_RE = re.compile(r"var\s+nickname\s*=\s*['\"](.*?)['\"]", re.DOTALL)
_PUBLISH_TIME_RE = re.compile(r"var\s+createTime\s*=\s*['\"](.*?)['\"]", re.DOTALL)
# js_content div：非贪婪匹配到对应的闭合（简单场景够用，公众号正文结构稳定）
_CONTENT_RE = re.compile(
    r'<div[^>]*id=["\']js_content["\'][^>]*>(.*?)</div>\s*<script', re.DOTALL
)
_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"[ \t]+")


def _unescape(s: str) -> str:
    return (
        s.replace("\\x26", "&")
        .replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
        .replace("&nbsp;", " ")
        .strip()
    )


def _html_to_text(content_html: str) -> str:
    text = re.sub(r"<script[\s\S]*?</script>", "", content_html, flags=re.IGNORECASE)
    text = re.sub(r"<style[\s\S]*?</style>", "", text, flags=re.IGNORECASE)
    text = re.sub(r"</p\s*>", "\n\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</section\s*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = _TAG_RE.sub("", text)
    text = _unescape(text)
    lines = [_WS_RE.sub(" ", ln).strip() for ln in text.split("\n")]
    return "\n".join(ln for ln in lines if ln).strip()


def _search(pattern: re.Pattern, html: str) -> str:
    m = pattern.search(html)
    return _unescape(m.group(1)) if m else ""


async def fetch_wechat(url: str) -> FetchResult:
    try:
        html = await fetch_html(url, mobile=False)
    except Exception as e:
        logger.info("wechat fetch failed: %s %s", url, e)
        return FetchResult(ok=False, source_platform="wechat", fetch_engine="wechat_ssr",
                           reason=f"页面请求失败: {type(e).__name__}")

    title = _search(_MSG_TITLE_RE, html) or _search(_OG_TITLE_RE, html)
    author = _search(_MSG_AUTHOR_RE, html) or _search(_NICKNAME_RE, html)
    publish_time = _search(_PUBLISH_TIME_RE, html)

    m = _CONTENT_RE.search(html)
    if not m:
        return FetchResult(ok=False, source_platform="wechat", fetch_engine="wechat_ssr",
                           reason="未找到正文节点（页面结构可能已变更或文章已删除）")

    content = _html_to_text(m.group(1))
    if len(content) < MIN_CONTENT_LEN:
        return FetchResult(ok=False, source_platform="wechat", fetch_engine="wechat_ssr",
                           reason=f"正文过短({len(content)}字)，需手动粘贴")

    return FetchResult(
        ok=True,
        title=title,
        content=content,
        source_platform="wechat",
        author=author,
        publish_time=publish_time,
        fetch_engine="wechat_ssr",
    )
