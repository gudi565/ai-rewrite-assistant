"""定时任务：热榜定时拉取 + 素材 7 天定时清理（APScheduler）。

- 热榜：每 hotboard_interval_minutes 分钟拉取入库（默认 12 分钟，蓝图 10-15）
- 素材清理：每小时把 expires_at 过期的素材置为 expired（合规：不留原文库）
- LLM 打标安排在 DeepSeek 闲时半价时段（工作日 9-12/14-18 点外）由打标逻辑自身用免费/标准模型控制
"""
import logging
from datetime import datetime

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger

from app.config import get_settings
from app.database import SessionLocal
from app.hotboard_service import refresh_hotboard
from app.models import Material

logger = logging.getLogger(__name__)
settings = get_settings()

scheduler = AsyncIOScheduler()


async def job_refresh_hotboard() -> None:
    db = SessionLocal()
    try:
        result = await refresh_hotboard(db)
        if not result.get("ok"):
            logger.warning("hotboard refresh failed: %s", result.get("error"))
    except Exception as e:
        logger.error("hotboard refresh exception: %s", e)
    finally:
        db.close()


def job_cleanup_materials() -> None:
    """素材 7 天定时清理：过期素材置为 expired（不删行，保留 hash 供缓存键统计；内容清空）。"""
    db = SessionLocal()
    try:
        now = datetime.now()
        expired = (
            db.query(Material)
            .filter(Material.status == "ok", Material.expires_at.isnot(None), Material.expires_at < now)
            .all()
        )
        for m in expired:
            m.status = "expired"
            m.content = ""  # 合规：不留原文
            m.title = ""
        if expired:
            db.commit()
            logger.info("materials cleaned: %d expired", len(expired))
    except Exception as e:
        logger.error("materials cleanup exception: %s", e)
        db.rollback()
    finally:
        db.close()


def start_scheduler() -> None:
    if scheduler.running:
        return
    scheduler.add_job(
        job_refresh_hotboard,
        IntervalTrigger(minutes=settings.hotboard_interval_minutes),
        id="hotboard_refresh",
        replace_existing=True,
    )
    scheduler.add_job(
        job_cleanup_materials,
        IntervalTrigger(hours=1),
        id="materials_cleanup",
        replace_existing=True,
    )
    scheduler.start()
    logger.info("scheduler started: hotboard every %d min, materials cleanup hourly",
                settings.hotboard_interval_minutes)


def shutdown_scheduler() -> None:
    if scheduler.running:
        scheduler.shutdown(wait=False)
