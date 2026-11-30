"""通用 HTTP 抓取工具：移动 UA + 超时控制。"""
import httpx

from app.config import get_settings

settings = get_settings()

# 移动 UA：头条 m 域名通道要求移动端 UA 才返回 RENDER_DATA
MOBILE_UA = (
    "Mozilla/5.0 (iPhone; CPU iPhone OS 17_0 like Mac OS X) "
    "AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.0 Mobile/15E148 Safari/604.1"
)
DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


async def fetch_html(url: str, *, mobile: bool = True, extra_headers: dict | None = None) -> str:
    """抓取页面 HTML，抛 httpx 异常由调用方处理。"""
    headers = {
        "User-Agent": MOBILE_UA if mobile else DESKTOP_UA,
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        "Accept-Language": "zh-CN,zh;q=0.9",
    }
    if extra_headers:
        headers.update(extra_headers)
    async with httpx.AsyncClient(
        timeout=settings.fetch_timeout_seconds,
        follow_redirects=True,
        max_redirects=5,
    ) as client:
        resp = await client.get(url, headers=headers)
        resp.raise_for_status()
        return resp.text
