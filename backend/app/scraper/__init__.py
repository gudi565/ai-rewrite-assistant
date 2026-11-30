"""抓取服务：平台 Adapter + 全局限速 + 结果缓存。

三层降级（蓝图 §1）：
- L1 自建 Adapter：头条 m 域名通道 / 公众号 SSR / 通用 trafilatura+GNE 双引擎
- 失败或正文 < 200 字 → 前端弹「手动粘贴标题+全文」编辑框（永远可用的产品兜底承诺）
- L2 Playwright 无头浏览器池（V2）/ L3 第三方解析 API（V1 不做）
"""
from app.scraper.base import FetchResult, detect_platform
from app.scraper.dispatcher import fetch_article

__all__ = ["FetchResult", "detect_platform", "fetch_article"]
