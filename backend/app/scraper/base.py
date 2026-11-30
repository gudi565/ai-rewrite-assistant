"""抓取结果数据结构与平台识别。"""
from dataclasses import dataclass, field


@dataclass
class FetchResult:
    ok: bool
    title: str = ""
    content: str = ""
    source_platform: str = "other"  # toutiao|wechat|other
    author: str = ""
    publish_time: str = ""
    fetch_engine: str = ""  # toutiao_render|wechat_ssr|trafilatura|gne|manual
    reason: str = ""  # 失败原因（ok=False 时给前端展示/日志）
    extra: dict = field(default_factory=dict)

    @property
    def word_count(self) -> int:
        return len(self.content)


# 平台域名特征
_TOUTIAO_HOSTS = ("toutiao.com", "toutiaoapi.com")
_WECHAT_HOSTS = ("mp.weixin.qq.com", "weixin.qq.com")


def detect_platform(url: str) -> str:
    """根据 URL 识别来源平台：toutiao | wechat | other。"""
    u = url.lower()
    if any(h in u for h in _WECHAT_HOSTS):
        return "wechat"
    if any(h in u for h in _TOUTIAO_HOSTS):
        return "toutiao"
    return "other"
