"""抓取调度：平台识别 → 对应 Adapter → 全局限速。"""
import logging

from app.scraper.base import FetchResult, detect_platform
from app.scraper.general import fetch_general
from app.scraper.ratelimit import get_semaphore
from app.scraper.toutiao import fetch_toutiao
from app.scraper.wechat import fetch_wechat

logger = logging.getLogger(__name__)


async def fetch_article(url: str) -> FetchResult:
    """按平台分发到对应 Adapter，全程受全局限速约束。"""
    platform = detect_platform(url)
    async with get_semaphore():
        if platform == "toutiao":
            return await fetch_toutiao(url)
        if platform == "wechat":
            return await fetch_wechat(url)
        return await fetch_general(url)
