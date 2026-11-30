"""通用站点 Adapter：trafilatura + GNE 双引擎。

- trafilatura 优先（对新闻/博客正文抽取效果好，自带元数据）
- GNE（GeneralNewsExtractor）兜底（中文新闻站点专项优化）
- 正文 < 200 字判失败转手动粘贴
"""
import logging

from app.scraper.base import FetchResult
from app.scraper.http import fetch_html

logger = logging.getLogger(__name__)

MIN_CONTENT_LEN = 200


def _try_trafilatura(html: str) -> tuple[str, str, str, str]:
    """返回 (title, content, author, publish_time)，失败返回空串组。"""
    try:
        import trafilatura

        content = trafilatura.extract(html, include_comments=False, include_tables=False) or ""
        title = author = publish_time = ""
        meta = trafilatura.extract_metadata(html)
        if meta:
            title = meta.title or ""
            author = meta.author or ""
            publish_time = str(meta.date or "")
        return title.strip(), content.strip(), author.strip(), publish_time
    except Exception as e:
        logger.debug("trafilatura extract failed: %s", e)
        return "", "", "", ""


def _try_gne(html: str) -> tuple[str, str, str, str]:
    try:
        from gne import GeneralNewsExtractor

        extractor = GeneralNewsExtractor()
        result = extractor.extract(html)
        title = (result.get("title") or "").strip()
        content = (result.get("content") or "").strip()
        author = (result.get("author") or "").strip()
        publish_time = str(result.get("publish_time") or "")
        return title, content, author, publish_time
    except Exception as e:
        logger.debug("gne extract failed: %s", e)
        return "", "", "", ""


async def fetch_general(url: str) -> FetchResult:
    try:
        html = await fetch_html(url, mobile=False)
    except Exception as e:
        logger.info("general fetch failed: %s %s", url, e)
        return FetchResult(ok=False, source_platform="other", fetch_engine="trafilatura",
                           reason=f"页面请求失败: {type(e).__name__}")

    title, content, author, publish_time = _try_trafilatura(html)
    engine = "trafilatura"
    if len(content) < MIN_CONTENT_LEN:
        t2, c2, a2, p2 = _try_gne(html)
        if len(c2) > len(content):
            title, content, author, publish_time = t2 or title, c2, a2 or author, p2 or publish_time
            engine = "gne"

    if len(content) < MIN_CONTENT_LEN:
        return FetchResult(ok=False, source_platform="other", fetch_engine=engine,
                           reason=f"正文过短({len(content)}字)，该站点可能不支持自动抓取，请手动粘贴")

    return FetchResult(
        ok=True,
        title=title,
        content=content,
        source_platform="other",
        author=author,
        publish_time=publish_time,
        fetch_engine=engine,
    )
