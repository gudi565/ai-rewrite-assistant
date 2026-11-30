"""改写接口：发起改写 / 轮询结果 / 换一批标题 / 历史记录。"""
import json
import logging
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import get_settings
from app.credits import DuplicateLedgerEntry, InsufficientCredits, apply_ledger
from app.database import get_db
from app.models import Material, RewriteJob, User
from app.rewrite_service import (
    COST_PER_TIER,
    find_cached_job,
    make_cache_key,
    make_job_no,
    parse_output,
)
from app.llm import chat_completion, pick_model_chain
from app.prompts import SYSTEM_PROMPT
from app.security import check_text, log_moderation

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1/rewrite", tags=["rewrite"])

# 用户级限流：单用户 ≤10 次/小时（防刷，蓝图 §5.3）
_user_hourly: dict[int, list[float]] = {}
RATE_LIMIT_PER_HOUR = 10


class RewriteIn(BaseModel):
    material_id: int
    style: str = Field(pattern="^(toutiao|gzh|xhs)$")
    depth: str = Field(default="deep", pattern="^(light|deep)$")
    tier: str = Field(default="standard", pattern="^(standard|pro)$")
    title_count: int = Field(default=5, ge=1, le=5)


class RewriteAck(BaseModel):
    job_id: str
    cost_credits: int
    balance: int
    cached: bool = False  # 命中缓存：未扣费，直接可查结果


class JobOut(BaseModel):
    status: str  # pending|done|failed
    titles: list[str] = []
    content: str = ""
    similarity: float | None = None
    tier_used: str = ""
    balance: int = 0
    moderation: str = "pending"
    error_msg: str = ""
    cost_credits: int = 0


def _rate_limit_check(user_id: int) -> None:
    import time

    now = time.time()
    window = [t for t in _user_hourly.get(user_id, []) if now - t < 3600]
    if len(window) >= RATE_LIMIT_PER_HOUR:
        raise HTTPException(status_code=429, detail="操作过于频繁，请稍后再试")
    window.append(now)
    _user_hourly[user_id] = window


def _job_out(job: RewriteJob, balance: int) -> JobOut:
    titles = json.loads(job.titles) if job.titles else []
    return JobOut(
        status=job.status,
        titles=titles,
        content=job.content,
        similarity=job.similarity,
        tier_used=job.tier,
        balance=balance,
        moderation=job.moderation_status,
        error_msg=job.error_msg,
        cost_credits=COST_PER_TIER.get(job.tier, 1),
    )


@router.post("", response_model=RewriteAck)
async def create_rewrite(body: RewriteIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    _rate_limit_check(user.id)

    material = db.get(Material, body.material_id)
    if material is None or material.user_id != user.id or material.status != "ok":
        raise HTTPException(status_code=404, detail="素材不存在或已过期")

    # 缓存命中：同素材+同风格+同档位 24h 内不扣费直接返回旧 job（蓝图 §3.4）
    cache_key = make_cache_key(user.id, body.material_id, body.style, body.depth, body.tier)
    cached = find_cached_job(db, user.id, cache_key)
    if cached:
        return RewriteAck(job_id=cached.job_no, cost_credits=0, balance=user.credits_balance, cached=True)

    cost = COST_PER_TIER[body.tier]
    # 本地自用模式：自己的 Key 自己用，不扣次数（余额仅作展示）
    local_unlimited = get_settings().local_unlimited

    job = RewriteJob(
        job_no=make_job_no(db),
        user_id=user.id,
        material_id=body.material_id,
        style=body.style,
        depth=body.depth,
        tier=body.tier,
        title_count=body.title_count,
        status="pending",
        cache_key=cache_key,
    )
    db.add(job)
    try:
        db.flush()
    except Exception:
        db.rollback()
        raise HTTPException(status_code=500, detail="创建任务失败")

    if not local_unlimited:
        # 事务内预扣次数（幂等：ref_id=job_no）
        try:
            apply_ledger(db, user, -cost, biz_type="consume", ref_id=job.job_no,
                         remark=f"改写消耗 {body.style}/{body.tier}")
        except InsufficientCredits:
            db.rollback()
            raise HTTPException(status_code=400, detail="次数不足，请先购买次数包")
        except DuplicateLedgerEntry:
            db.rollback()
            raise HTTPException(status_code=409, detail="重复请求")

    db.commit()
    db.refresh(job)

    # 提交即返回：改写在后台异步执行（GLM 免费模型可能 >60s），前端轮询获取结果
    import asyncio

    from app.rewrite_service import run_job_background

    asyncio.create_task(run_job_background(job.id))

    return RewriteAck(job_id=job.job_no, cost_credits=0 if local_unlimited else cost,
                      balance=user.credits_balance)


@router.get("/history")
def history(page: int = 1, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """用户历史（V1 上限 7 天，素材与结果留存 7 天后清理）。"""
    since = datetime.now() - timedelta(days=7)
    page = max(page, 1)
    page_size = 20
    q = (
        db.query(RewriteJob)
        .filter(RewriteJob.user_id == user.id, RewriteJob.created_at >= since)
        .order_by(RewriteJob.id.desc())
    )
    total = q.count()
    jobs = q.offset((page - 1) * page_size).limit(page_size).all()
    return {
        "total": total,
        "page": page,
        "items": [
            {
                "job_id": j.job_no,
                "style": j.style,
                "tier": j.tier,
                "status": j.status,
                "titles": json.loads(j.titles) if j.titles else [],
                "similarity": j.similarity,
                "created_at": j.created_at.strftime("%Y-%m-%d %H:%M") if j.created_at else "",
            }
            for j in jobs
        ],
    }


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    job = db.query(RewriteJob).filter(RewriteJob.job_no == job_id).first()
    if job is None or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    return _job_out(job, user.credits_balance)


@router.post("/{job_id}/regenerate-titles")
async def regenerate_titles(job_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """换一批标题（每 job 免费一次，蓝图 §3.4）。"""
    job = db.query(RewriteJob).filter(RewriteJob.job_no == job_id).first()
    if job is None or job.user_id != user.id:
        raise HTTPException(status_code=404, detail="任务不存在")
    if job.status != "done":
        raise HTTPException(status_code=400, detail="任务尚未完成")
    if job.titles_regen_used >= 1:
        raise HTTPException(status_code=400, detail="每个任务仅可免费换一批标题一次")

    material = db.get(Material, job.material_id)
    if material is None:
        raise HTTPException(status_code=400, detail="素材已过期，无法换标题")

    chain = pick_model_chain(db, job.tier)
    if not chain:
        raise HTTPException(status_code=503, detail="暂无可用模型，请稍后再试")

    # 只重新生成标题：复用系统提示词 + 标题专用指令（前缀缓存仍命中）
    from app.prompts import build_user_prompt

    prompt = build_user_prompt(material.title, material.content, job.style, job.depth, job.title_count)
    prompt += "\n\n注意：本次只需输出标题候选，正文部分输出「===正文===」后留空即可。"
    resp = await chat_completion(chain[0], SYSTEM_PROMPT, prompt, max_tokens=800)
    if not resp.ok:
        raise HTTPException(status_code=502, detail="标题生成失败，请稍后再试")

    titles, _ = parse_output(resp.text, job.title_count)
    if not titles:
        raise HTTPException(status_code=502, detail="标题解析失败，请稍后再试")

    # 输出侧安全检测
    passed, trace = await check_text("\n".join(titles), user.openid, scene=2)
    log_moderation(db, user.id, check_type="output", result="pass" if passed else "reject",
                   job_id=job.id, trace_id=trace, detail="regenerate_titles")
    if not passed:
        raise HTTPException(status_code=400, detail="标题未通过安全检测，请重试")

    job.titles = json.dumps(titles, ensure_ascii=False)
    job.titles_regen_used = 1
    db.commit()
    return {"titles": titles, "balance": user.credits_balance}
