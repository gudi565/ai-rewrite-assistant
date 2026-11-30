"""极简管理后台（独立 token 鉴权，不走用户 JWT）。

蓝图决策 #12：抓取成功率 / 模型成本与开关 / 降级链配置。
- GET  /admin/metrics          抓取成功率（按平台）+ 各模型成功率/成本 + 热榜上游健康度
- GET  /admin/models           模型配置列表
- PUT  /admin/models/{id}      启停/改优先级/改预算（模型上下线不改代码）
- POST /admin/hotboard/refresh 手动刷新热榜
"""
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel
from sqlalchemy import func
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.hotboard_service import refresh_hotboard
from app.models import FetchLog, HotTopic, Material, ModelConfig, RewriteJob

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/admin", tags=["admin"])
settings = get_settings()


def verify_admin(authorization: str = Header(default="")) -> None:
    token = authorization.removeprefix("Bearer ").strip()
    if not settings.admin_token or token != settings.admin_token:
        raise HTTPException(status_code=403, detail="无权限")


@router.get("/metrics", dependencies=[Depends(verify_admin)])
def metrics(db: Session = Depends(get_db)):
    since_24h = datetime.now() - timedelta(hours=24)

    # 抓取成功率（按平台，24h）：fetch_logs 全量记录（成功+失败），真实成功率
    fetch_rows = (
        db.query(FetchLog.platform, FetchLog.engine, FetchLog.ok, func.count(FetchLog.id))
        .filter(FetchLog.created_at >= since_24h)
        .group_by(FetchLog.platform, FetchLog.engine, FetchLog.ok)
        .all()
    )
    # 聚合成 {platform: {engine: {ok, fail, total, success_rate}}}
    fetch_stats: dict[str, dict] = {}
    for platform, engine, ok, cnt in fetch_rows:
        p = fetch_stats.setdefault(platform, {"total": 0, "ok": 0, "fail": 0, "engines": {}})
        e = p["engines"].setdefault(engine, {"ok": 0, "fail": 0})
        if ok:
            p["ok"] += cnt
            e["ok"] += cnt
        else:
            p["fail"] += cnt
            e["fail"] += cnt
        p["total"] += cnt
    for p in fetch_stats.values():
        p["success_rate"] = round(p["ok"] / p["total"], 4) if p["total"] else 0.0
        # 失败率 >10% 红线告警（蓝图 §7.3）
        p["alert"] = (1 - p["success_rate"]) > 0.10 and p["total"] >= 10

    # 改写：24h 各模型成功率/耗时/token 成本
    jobs_24h = db.query(RewriteJob).filter(RewriteJob.created_at >= since_24h).all()
    model_stats: dict[str, dict] = {}
    for j in jobs_24h:
        m = model_stats.setdefault(j.model_used or "unknown", {
            "total": 0, "done": 0, "failed": 0,
            "input_tokens": 0, "output_tokens": 0, "cost_fen": 0,
        })
        m["total"] += 1
        m["done" if j.status == "done" else "failed"] += 1
        m["input_tokens"] += j.input_tokens
        m["output_tokens"] += j.output_tokens
        m["cost_fen"] += j.cost_fen

    # 热榜上游健康度：最近一次入库时间与来源
    last_topic = db.query(HotTopic).order_by(HotTopic.fetched_at.desc()).first()
    hot_health = {
        "last_fetched_at": last_topic.fetched_at.strftime("%Y-%m-%d %H:%M:%S") if last_topic else None,
        "last_source": last_topic.source if last_topic else None,
        "today_count": db.query(HotTopic).filter(HotTopic.fetched_date == datetime.now().strftime("%Y-%m-%d")).count(),
    }

    return {
        "fetch_stats_24h": fetch_stats,
        "model_stats_24h": model_stats,
        "rewrite_total_24h": len(jobs_24h),
        "rewrite_done_24h": sum(1 for j in jobs_24h if j.status == "done"),
        "hotboard": hot_health,
    }


@router.get("/models", dependencies=[Depends(verify_admin)])
def list_models(db: Session = Depends(get_db)):
    models = db.query(ModelConfig).order_by(ModelConfig.tier, ModelConfig.priority).all()
    return {
        "list": [
            {
                "id": m.id, "provider": m.provider, "model_id": m.model_id,
                "display_name": m.display_name, "tier": m.tier,
                "price_in_per_m": m.price_in_per_m, "price_out_per_m": m.price_out_per_m,
                "max_output_tokens": m.max_output_tokens,
                "enabled": bool(m.enabled), "priority": m.priority,
                "daily_budget_fen": m.daily_budget_fen, "remark": m.remark,
            }
            for m in models
        ]
    }


class ModelUpdateIn(BaseModel):
    enabled: bool | None = None
    priority: int | None = None
    daily_budget_fen: int | None = None
    max_output_tokens: int | None = None
    remark: str | None = None


@router.put("/models/{model_id}", dependencies=[Depends(verify_admin)])
def update_model(model_id: int, body: ModelUpdateIn, db: Session = Depends(get_db)):
    m = db.get(ModelConfig, model_id)
    if m is None:
        raise HTTPException(status_code=404, detail="模型配置不存在")
    if body.enabled is not None:
        m.enabled = 1 if body.enabled else 0
    if body.priority is not None:
        m.priority = body.priority
    if body.daily_budget_fen is not None:
        m.daily_budget_fen = body.daily_budget_fen
    if body.max_output_tokens is not None:
        m.max_output_tokens = body.max_output_tokens
    if body.remark is not None:
        m.remark = body.remark
    db.commit()
    return {"ok": True, "id": m.id, "enabled": bool(m.enabled), "priority": m.priority}


@router.post("/hotboard/refresh", dependencies=[Depends(verify_admin)])
async def manual_refresh_hotboard(db: Session = Depends(get_db)):
    return await refresh_hotboard(db)
