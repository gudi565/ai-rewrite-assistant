"""改写编排：扣费事务 → 降级链调用 → 输出解析 → 内容安全 → 相似度 → 落库。

蓝图要点：
- 事务内预扣次数；同素材+同风格+同档位 24h 内命中缓存则不扣费直接返回旧 job
- done 前置条件 = 模型输出 + msgSecCheck 通过；failed 自动返还次数
- 降级链：pro 档 豆包→GLM→DeepSeek→返还次数；审核拒答直接切链尾（DeepSeek 通过率高）
- 失败自动重试降级模型一次
"""
import json
import logging
import re
import time
from datetime import datetime, timedelta

from sqlalchemy.orm import Session

from app.config import get_settings
from app.credits import InsufficientCredits, apply_ledger
from app.llm import LLMResponse, ModelChoice, chat_completion, mark_failure, mark_success, pick_model_chain
from app.models import Material, RewriteJob, User
from app.prompts import SYSTEM_PROMPT, build_user_prompt
from app.security import check_text, log_moderation
from app.similarity import similarity as calc_similarity

logger = logging.getLogger(__name__)
settings = get_settings()

COST_PER_TIER = {"standard": 1, "pro": 2}

_TITLE_LINE_RE = re.compile(r"^标题\s*\d+\s*[:：]\s*(.+)$")
_BODY_SPLIT = "===正文==="


def parse_output(text: str, title_count: int) -> tuple[list[str], str]:
    """从模型输出解析 (标题列表, 正文)。"""
    titles: list[str] = []
    body = ""
    if _BODY_SPLIT in text:
        head, body = text.split(_BODY_SPLIT, 1)
    else:
        head = text
    for line in head.split("\n"):
        m = _TITLE_LINE_RE.match(line.strip())
        if m:
            t = m.group(1).strip().strip('"\'')
            if t:
                titles.append(t)
    body = body.strip()
    # 模型偶尔不按格式：没有分隔符时，取前 title_count 行后剩余作为正文兜底
    if not body and titles:
        lines = [ln for ln in text.split("\n") if not _TITLE_LINE_RE.match(ln.strip())]
        body = "\n".join(lines).strip()
    return titles[:title_count], body


def make_job_no(db: Session) -> str:
    """生成 job_no：rw_YYYYMMDD_XXXX（当日序号）。"""
    today = time.strftime("%Y%m%d")
    prefix = f"rw_{today}_"
    last = (
        db.query(RewriteJob)
        .filter(RewriteJob.job_no.like(f"{prefix}%"))
        .order_by(RewriteJob.job_no.desc())
        .first()
    )
    seq = int(last.job_no.split("_")[-1]) + 1 if last else 1
    return f"{prefix}{seq:04d}"


def make_cache_key(user_id: int, material_id: int, style: str, depth: str, tier: str) -> str:
    """结果缓存键：含 user_id，避免跨用户命中他人 job（越权读风险）。"""
    import hashlib

    raw = f"{user_id}:{material_id}:{style}:{depth}:{tier}"
    return hashlib.sha256(raw.encode()).hexdigest()


def find_cached_job(db: Session, user_id: int, cache_key: str) -> RewriteJob | None:
    """24h 内同缓存键的 done job（仅限本人）。"""
    since = datetime.now() - timedelta(hours=24)
    return (
        db.query(RewriteJob)
        .filter(
            RewriteJob.user_id == user_id,
            RewriteJob.cache_key == cache_key,
            RewriteJob.status == "done",
            RewriteJob.created_at >= since,
        )
        .order_by(RewriteJob.id.desc())
        .first()
    )


async def _call_chain(
    chain: list[ModelChoice],
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
) -> tuple[LLMResponse, ModelChoice | None]:
    """沿降级链调用，返回最后一个响应与成功的模型。

    - 超时/报错/限流 → 下一个
    - 内容审核拒答 → 跳到链尾（DeepSeek 对中性改写通过率更高）
    - 每模型失败计数 +1（≥3 自动摘除由 pick_model_chain 生效）
    """
    last_resp = LLMResponse(ok=False, error="no model available")
    last_choice: ModelChoice | None = None
    i = 0
    while i < len(chain):
        choice = chain[i]
        logger.info("rewrite call: %s/%s (attempt %d/%d)", choice.provider, choice.model_id, i + 1, len(chain))
        resp = await chat_completion(choice, system_prompt, user_prompt, max_tokens)
        if resp.ok:
            mark_success(choice.config_id)
            return resp, choice
        mark_failure(choice.config_id)
        last_resp, last_choice = resp, choice
        if resp.content_filtered and i < len(chain) - 1:
            # 审核拒答：直接跳链尾（DeepSeek 通常在最后一位）
            logger.info("content filtered by %s, jump to chain tail", choice.provider)
            i = len(chain) - 1
        else:
            i += 1
    return last_resp, last_choice


async def execute_rewrite(
    db: Session,
    job: RewriteJob,
    material: Material,
    openid: str,
) -> None:
    """执行改写：调用模型 + 输出安全 + 相似度，结果直接写到 job 对象上。

    纯执行函数：不含扣费/返还、不 commit（由调用方控制事务边界）。
    只做网络调用与对象字段修改，调用方在调用前 commit 预扣、调用后 commit 结果，
    避免在 DB 事务内做 10-30 秒的模型网络调用（长事务占连接）。
    失败时把 job.status 置 failed 并写好 error_msg，由调用方决定返还。
    """
    tier = job.tier
    chain = pick_model_chain(db, tier)
    if not chain:
        job.status = "failed"
        job.error_msg = "暂无可用模型，请稍后再试"
        job.finished_at = datetime.now()
        return

    user_prompt = build_user_prompt(material.title, material.content, job.style, job.depth, job.title_count)
    job.model_requested = chain[0].model_id

    resp, used_choice = await _call_chain(chain, SYSTEM_PROMPT, user_prompt, max_tokens=2000)

    if not resp.ok:
        job.status = "failed"
        job.error_msg = (resp.error or "模型调用失败")[:500]
        job.finished_at = datetime.now()
        logger.warning("job %s failed: %s", job.job_no, job.error_msg)
        return

    titles, body = parse_output(resp.text, job.title_count)
    if not body:
        job.status = "failed"
        job.error_msg = "模型输出为空，已返还次数"
        job.finished_at = datetime.now()
        return

    # 输出侧内容安全：改写结果全文过 msgSecCheck；不通过换降级模型重写一次（蓝图 §3.6）
    passed, trace = await check_text("\n".join(titles) + "\n" + body, openid, scene=2)
    log_moderation(db, job.user_id, check_type="output", result="pass" if passed else "reject",
                   job_id=job.id, trace_id=trace)
    if not passed:
        # 换链尾模型重写一次
        if len(chain) > 1 and used_choice and used_choice != chain[-1]:
            logger.info("job %s output rejected, retry with chain tail", job.job_no)
            resp2 = await chat_completion(chain[-1], SYSTEM_PROMPT, user_prompt, max_tokens=2000)
            if resp2.ok:
                titles2, body2 = parse_output(resp2.text, job.title_count)
                if body2:
                    passed2, trace2 = await check_text("\n".join(titles2) + "\n" + body2, openid, scene=2)
                    log_moderation(db, job.user_id, check_type="output", result="pass" if passed2 else "reject",
                                   job_id=job.id, trace_id=trace2, detail="retry_after_reject")
                    if passed2:
                        resp, titles, body = resp2, titles2, body2
                        used_choice = chain[-1]
                        passed = True
        if not passed:
            job.status = "failed"
            job.error_msg = "内容未通过安全检测，已返还次数"
            job.moderation_status = "reject"
            job.finished_at = datetime.now()
            return

    # 成功：落结果 + 相似度 + 成本
    job.status = "done"
    job.titles = json.dumps(titles, ensure_ascii=False)
    job.content = body
    job.similarity = calc_similarity(material.content, body)
    job.model_used = resp.model_used
    job.input_tokens = resp.input_tokens
    job.output_tokens = resp.output_tokens
    job.cost_fen = int(round(resp.cost_fen))
    job.moderation_status = "pass"
    job.finished_at = datetime.now()
    # 记日成本到账本（日预算超限自动降档的依据）；used_choice 是实际出稿的模型
    if used_choice is not None:
        from app.llm import _record_cost_by_id

        _record_cost_by_id(used_choice.config_id, resp.cost_fen)
    logger.info("job %s done: model=%s in=%d out=%d sim=%.2f",
                job.job_no, resp.model_used, resp.input_tokens, resp.output_tokens, job.similarity)


def refund_credits(db: Session, job: RewriteJob, user: User) -> bool:
    """失败返还次数（幂等：ref_id=job_no，撞唯一约束说明已返还过）。返回是否本次新返还。

    本地自用模式不扣费也就无需返还，直接跳过。
    """
    from app.config import get_settings
    from app.credits import DuplicateLedgerEntry

    if get_settings().local_unlimited:
        return False

    cost = COST_PER_TIER.get(job.tier, 1)
    try:
        with db.begin_nested():
            apply_ledger(db, user, cost, biz_type="refund", ref_id=job.job_no, remark="改写失败返还")
        return True
    except DuplicateLedgerEntry:
        logger.info("refund already done for %s, skip", job.job_no)
        return False
    except Exception as e:
        logger.error("refund failed for %s: %s", job.job_no, e)
        return False


async def run_job_background(job_id: int) -> None:
    """后台执行改写任务：独立 DB 会话（请求会话已随响应关闭）。

    提交接口预扣次数后立即返回 job_no，改写在后台跑（GLM 免费模型可能 >60s），
    前端轮询 GET /rewrite/{job_no} 获取状态。失败自动返还次数。
    """
    from app.database import SessionLocal

    db = SessionLocal()
    try:
        job = db.get(RewriteJob, job_id)
        if job is None or job.status != "pending":
            return
        material = db.get(Material, job.material_id)
        user = db.get(User, job.user_id)
        if material is None or material.status != "ok" or user is None:
            job.status = "failed"
            job.error_msg = "素材不存在或已过期"
            job.finished_at = datetime.now()
            if user:
                refund_credits(db, job, user)
            db.commit()
            return

        await execute_rewrite(db, job, material, user.openid)
        if job.status == "failed":
            refund_credits(db, job, user)
        db.commit()
    except Exception as e:
        logger.error("background rewrite job %s exception: %s", job_id, e)
        try:
            # 先回滚：session 里可能有 execute_rewrite 改了但未 commit 的字段（如 status=done），
            # 回滚后重查才能拿到 DB 真实状态，避免「内存 done 但 DB pending」的不一致
            db.rollback()
            job = db.get(RewriteJob, job_id)
            if job and job.status == "pending":
                job.status = "failed"
                job.error_msg = "系统繁忙，已返还次数"
                job.finished_at = datetime.now()
                user = db.get(User, job.user_id)
                if user:
                    refund_credits(db, job, user)
                db.commit()
        except Exception:
            db.rollback()
    finally:
        db.close()
