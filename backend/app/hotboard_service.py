"""热榜服务：定时拉取头条 hot-board → 天行数据备源 → LLM 打标入库。

蓝图 §3.3 / M4：
- 每 10-15 分钟拉取（默认 12 分钟，可配）
- 超时/异常自动切天行数据备源（免费 100 次/天足够）
- 入库时完成 LLM 领域打标（闲时/免费模型跑，批量一次调用打 50 条）
- 接口读自家缓存库，与上游解耦
"""
import json
import logging
from datetime import datetime

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.llm import chat_completion, pick_model_chain
from app.models import HotTopic

logger = logging.getLogger(__name__)
settings = get_settings()

TOUTIAO_HOTBOARD_URL = "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc"
TIANAPI_URL = "https://apis.tianapi.com/toutiaohot/index"

# 领域标签集合（蓝图：全部/热点/财经/情感/文旅/三农…）
VALID_TAGS = ["热点", "财经", "情感", "文旅", "三农", "科技", "娱乐", "体育", "社会", "教育", "健康", "汽车"]

_DESKTOP_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def _extract_image_url(image_field) -> str:
    """头条 Image 字段是嵌套结构：{"image_type":1,"url":"https://...","url_list":[...]} 或纯字符串。"""
    if isinstance(image_field, str):
        return image_field
    if isinstance(image_field, dict):
        url = image_field.get("url") or ""
        if not url:
            urls = image_field.get("url_list") or []
            if urls and isinstance(urls[0], dict):
                url = urls[0].get("url", "")
        return url
    return ""


async def fetch_toutiao_hotboard() -> list[dict]:
    """头条官方 hot-board 接口。返回 [{cluster_id, title, hot_value, image}]。"""
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(TOUTIAO_HOTBOARD_URL, headers={"User-Agent": _DESKTOP_UA})
        data = resp.json()
    items = data.get("data") or []
    topics = []
    for it in items:
        topics.append({
            "cluster_id": str(it.get("ClusterId") or it.get("cluster_id") or it.get("id") or ""),
            "title": (it.get("Title") or it.get("title") or "").strip(),
            "hot_value": int(it.get("HotValue") or it.get("hot_value") or 0),
            "image": _extract_image_url(it.get("Image") or it.get("image")),
        })
    return [t for t in topics if t["cluster_id"] and t["title"]]


async def fetch_tianapi_hotboard() -> list[dict]:
    """天行数据备源（免费 100 次/天）。无 Key 时返回空。"""
    if not settings.tianapi_key:
        return []
    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(TIANAPI_URL, params={"key": settings.tianapi_key})
        data = resp.json()
    if data.get("code") != 200:
        logger.warning("tianapi error: %s", data.get("msg"))
        return []
    topics = []
    for it in data.get("result", {}).get("list", []):
        topics.append({
            "cluster_id": str(it.get("id") or it.get("title", ""))[:64],
            "title": (it.get("title") or "").strip(),
            "hot_value": int(it.get("hotnum") or 0),
            "image": it.get("picurl") or "",
        })
    return [t for t in topics if t["cluster_id"] and t["title"]]


async def tag_topics_with_llm(db: Session, titles: list[str]) -> list[str]:
    """批量 LLM 打标：一次调用给 50 条词条分类，返回与输入等长的标签列表。

    打标失败/无可用模型时全部标「热点」（不阻塞入库）。
    """
    if not settings.hotboard_tagging_enabled or not titles:
        return ["热点"] * len(titles)

    chain = pick_model_chain(db, "standard")
    if not chain:
        return ["热点"] * len(titles)

    tags_str = "、".join(VALID_TAGS)
    numbered = "\n".join(f"{i + 1}. {t}" for i, t in enumerate(titles))
    prompt = f"""请为下面的头条热榜词条判断所属领域，从 [{tags_str}] 中选一个最合适的标签。

{numbered}

输出格式：每行一条，格式为「序号.标签」，例如「1.财经」。只输出标签行，不要其他内容。"""

    resp = None
    for choice in chain:
        resp = await chat_completion(choice, "你是内容分类助手，只输出分类结果。", prompt, max_tokens=600)
        if resp.ok:
            break
        # 审核拒答/失败沿降级链尝试下一个模型（热榜词条可能触发厂商敏感词过滤）
        logger.info("tagging with %s failed: %s, try next", choice.model_id, resp.error)
    if resp is None or not resp.ok:
        logger.warning("llm tagging failed on all models, fallback to 热点")
        return ["热点"] * len(titles)

    tags = ["热点"] * len(titles)
    for line in resp.text.strip().split("\n"):
        line = line.strip()
        if "." not in line and "、" not in line and "：" not in line:
            continue
        sep = "." if "." in line else ("、" if "、" in line else "：")
        parts = line.split(sep, 1)
        if len(parts) != 2:
            continue
        try:
            idx = int(parts[0].strip()) - 1
        except ValueError:
            continue
        tag = parts[1].strip()
        if 0 <= idx < len(titles) and tag in VALID_TAGS:
            tags[idx] = tag
    return tags


async def refresh_hotboard(db: Session) -> dict:
    """拉取 + 打标 + 入库。返回本次拉取统计。"""
    source = "toutiao"
    try:
        topics = await fetch_toutiao_hotboard()
    except Exception as e:
        logger.warning("toutiao hotboard failed: %s, try tianapi", e)
        topics = []
    if not topics:
        source = "tianapi"
        try:
            topics = await fetch_tianapi_hotboard()
        except Exception as e:
            logger.error("tianapi hotboard also failed: %s", e)
            topics = []
    if not topics:
        return {"ok": False, "source": source, "count": 0, "error": "双源均不可用"}

    # 批量打标
    tags = await tag_topics_with_llm(db, [t["title"] for t in topics])

    today = datetime.now().strftime("%Y-%m-%d")
    inserted = updated = 0
    for t, tag in zip(topics, tags):
        existing = (
            db.query(HotTopic)
            .filter(HotTopic.cluster_id == t["cluster_id"], HotTopic.fetched_date == today)
            .first()
        )
        if existing:
            existing.hot_value = t["hot_value"]
            existing.tag = tag
            existing.image_url = t["image"]
            existing.source = source
            updated += 1
        else:
            db.add(HotTopic(
                cluster_id=t["cluster_id"],
                title=t["title"],
                hot_value=t["hot_value"],
                tag=tag,
                image_url=t["image"],
                source=source,
                fetched_date=today,
            ))
            inserted += 1
    db.commit()
    logger.info("hotboard refreshed: source=%s inserted=%d updated=%d", source, inserted, updated)
    return {"ok": True, "source": source, "inserted": inserted, "updated": updated}
