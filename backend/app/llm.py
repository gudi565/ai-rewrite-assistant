"""模型网关：model_configs 表驱动的多厂商调用 + 降级链 + 成本控制。

- 模型 ID/价格/降级顺序全配置化（model_configs 表），上下线不改代码
- 降级链（蓝图 §5.2）：pro 档 豆包→GLM→DeepSeek→返还次数；审核拒答直接切 DeepSeek
- 开发期 model_dev_free_mode=True 全走 GLM-4.7-Flash 零成本
- 成本控制：max_tokens ≤2000、日预算超限自动降档、失败 3 次自动摘除
"""
import logging
import time
from dataclasses import dataclass, field

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ModelConfig

logger = logging.getLogger(__name__)
settings = get_settings()

# 厂商默认 API base（OpenAI 兼容端点）
_DEFAULT_API_BASE = {
    "volc": "https://ark.cn-beijing.volces.com/api/v3",
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
    "deepseek": "https://api.deepseek.com/v1",
}

_API_KEYS = {
    "volc": lambda: settings.volc_api_key,
    "zhipu": lambda: settings.zhipu_api_key,
    "deepseek": lambda: settings.deepseek_api_key,
}

# 连续失败计数（内存态，进程重启清零；≥3 自动摘除由 admin 指标暴露）
_fail_counter: dict[int, int] = {}
# 日成本累计（分），按 model_config.id 记
_daily_cost: dict[int, dict] = {}  # {model_id: {"date": "YYYY-MM-DD", "cost_fen": int}}


@dataclass
class LLMResponse:
    ok: bool
    text: str = ""
    model_used: str = ""
    input_tokens: int = 0
    output_tokens: int = 0
    cost_fen: float = 0.0
    error: str = ""
    # 内容审核拒答（厂商侧 safety 拦截）：走特殊降级路径
    content_filtered: bool = False


@dataclass
class ModelChoice:
    """一次可用的模型选择（含调用所需的全部信息）。"""
    config_id: int
    provider: str
    model_id: str
    api_base: str
    api_key: str
    price_in_per_m: float
    price_out_per_m: float
    max_output_tokens: int
    daily_budget_fen: int


def _today() -> str:
    return time.strftime("%Y-%m-%d")


def _budget_exceeded(mc: ModelConfig) -> bool:
    if mc.daily_budget_fen <= 0:
        return False
    rec = _daily_cost.get(mc.id)
    return bool(rec and rec["date"] == _today() and rec["cost_fen"] >= mc.daily_budget_fen)


def _record_cost(mc: ModelConfig, cost_fen: float) -> None:
    _record_cost_by_id(mc.id, cost_fen)


def _record_cost_by_id(config_id: int, cost_fen: float) -> None:
    rec = _daily_cost.setdefault(config_id, {"date": _today(), "cost_fen": 0.0})
    if rec["date"] != _today():
        rec["date"] = _today()
        rec["cost_fen"] = 0.0
    rec["cost_fen"] += cost_fen


def rebuild_daily_cost_from_db(db) -> None:
    """启动时从 rewrite_jobs 重建当日各模型成本（内存态重启清零，日预算控制需恢复）。

    按 model_used + finished_at 聚合当日 cost_fen，映射回 model_configs.id。
    """
    from datetime import datetime

    from app.models import RewriteJob

    today_start = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    rows = (
        db.query(RewriteJob.model_used, RewriteJob.cost_fen)
        .filter(RewriteJob.finished_at >= today_start, RewriteJob.cost_fen > 0)
        .all()
    )
    if not rows:
        return
    # model_used 是模型 ID 字符串，映射回 config id（同 ID 多档位配置时合并到首个）
    id_by_model: dict[str, int] = {}
    for mc in db.query(ModelConfig).all():
        id_by_model.setdefault(mc.model_id, mc.id)
    for model_used, cost in rows:
        cid = id_by_model.get(model_used)
        if cid is None:
            continue
        rec = _daily_cost.setdefault(cid, {"date": _today(), "cost_fen": 0.0})
        if rec["date"] != _today():
            rec["date"] = _today()
            rec["cost_fen"] = 0.0
        rec["cost_fen"] += cost
    logger.info("daily cost rebuilt from db: %s",
                {k: round(v["cost_fen"], 2) for k, v in _daily_cost.items()})


def _to_choice(mc: ModelConfig) -> ModelChoice | None:
    key_fn = _API_KEYS.get(mc.provider)
    api_key = key_fn() if key_fn else ""
    if not api_key:
        logger.debug("model %s/%s skipped: no api key", mc.provider, mc.model_id)
        return None
    return ModelChoice(
        config_id=mc.id,
        provider=mc.provider,
        model_id=mc.model_id,
        api_base=mc.api_base or _DEFAULT_API_BASE.get(mc.provider, ""),
        api_key=api_key,
        price_in_per_m=mc.price_in_per_m,
        price_out_per_m=mc.price_out_per_m,
        max_output_tokens=mc.max_output_tokens,
        daily_budget_fen=mc.daily_budget_fen,
    )


def pick_model_chain(db: Session, tier: str) -> list[ModelChoice]:
    """按档位取降级链：enabled + 预算未超限 + 有 Key，按 priority 升序。

    开发期 free_mode：只留 zhipu 的 flash 模型（零成本）。
    """
    q = (
        db.query(ModelConfig)
        .filter(ModelConfig.enabled == 1, ModelConfig.tier == tier)
        .order_by(ModelConfig.priority.asc())
    )
    chain: list[ModelChoice] = []
    for mc in q.all():
        if _fail_counter.get(mc.id, 0) >= 3:
            logger.warning("model %s/%s auto-removed (3 consecutive failures)", mc.provider, mc.model_id)
            continue
        if _budget_exceeded(mc):
            logger.warning("model %s/%s daily budget exceeded, skipped", mc.provider, mc.model_id)
            continue
        choice = _to_choice(mc)
        if choice:
            chain.append(choice)

    if settings.model_dev_free_mode and tier == "standard":
        # 开发期零成本联调：standard 档优先走 zhipu flash 免费模型；
        # 把链上其他有 Key 的模型排在 flash 之后作为 429/超时降级备份，
        # 避免 GLM 免费模型限流时无处可降（配了 DeepSeek Key 即自动容错）
        free = [c for c in chain if c.provider == "zhipu" and "flash" in c.model_id.lower()]
        if free:
            backup = [c for c in chain if c not in free]
            return free + backup
        logger.warning("model_dev_free_mode on but no zhipu flash configured, fallback to chain head")
    return chain


async def chat_completion(
    choice: ModelChoice,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int | None = None,
    max_retries: int = 3,
) -> LLMResponse:
    """OpenAI 兼容端点调用（豆包/GLM/DeepSeek 均兼容）。

    429 限流/超时自动指数退避重试（默认 3 次）——免费模型高峰期抖动大，
    重试能扛过大部分限流；重试耗尽仍失败才返回错误，由编排层沿降级链切下一个模型。
    """
    import asyncio

    url = f"{choice.api_base.rstrip('/')}/chat/completions"
    payload = {
        "model": choice.model_id,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": min(max_tokens or choice.max_output_tokens, 2000),  # 蓝图：≤2000 防长输出跳价
        "temperature": 0.8,
    }
    headers = {"Authorization": f"Bearer {choice.api_key}", "Content-Type": "application/json"}

    last_error = ""
    for attempt in range(max_retries + 1):
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(url, json=payload, headers=headers)
                data = resp.json()
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
            # 网络/超时异常：可重试
            if attempt < max_retries:
                wait = 2 ** attempt
                logger.info("model %s attempt %d timeout/err, retry in %ds", choice.model_id, attempt + 1, wait)
                await asyncio.sleep(wait)
                continue
            return LLMResponse(ok=False, error=last_error)

        if resp.status_code == 200:
            break  # 成功，跳出重试循环去解析

        err_msg = str(data.get("error", {}).get("message") or data)[:300]
        # 限流(429)/服务不可用(503)：可重试；其他错误（鉴权/参数）不重试直接返回
        retriable = resp.status_code in (429, 503, 502, 500)
        if retriable and attempt < max_retries:
            wait = 2 ** attempt
            logger.info("model %s http %d (attempt %d), retry in %ds", choice.model_id, resp.status_code, attempt + 1, wait)
            await asyncio.sleep(wait)
            continue
        filtered = any(k in err_msg.lower() for k in ("content_filter", "safety", "risk", "审核", "敏感"))
        return LLMResponse(ok=False, error=f"http {resp.status_code}: {err_msg}", content_filtered=filtered)

    try:
        text = data["choices"][0]["message"]["content"] or ""
        finish = data["choices"][0].get("finish_reason", "")
        if finish == "content_filter" or not text.strip():
            return LLMResponse(ok=False, error="content filtered or empty", content_filtered=True)
        usage = data.get("usage", {})
        in_tok = usage.get("prompt_tokens", 0)
        out_tok = usage.get("completion_tokens", 0)
        cost = (in_tok * choice.price_in_per_m + out_tok * choice.price_out_per_m) / 1_000_000 * 100  # 分
        return LLMResponse(
            ok=True,
            text=text,
            model_used=choice.model_id,
            input_tokens=in_tok,
            output_tokens=out_tok,
            cost_fen=round(cost, 4),
        )
    except (KeyError, IndexError, TypeError) as e:
        return LLMResponse(ok=False, error=f"response parse failed: {e}")


def mark_failure(config_id: int) -> None:
    _fail_counter[config_id] = _fail_counter.get(config_id, 0) + 1


def mark_success(config_id: int) -> None:
    _fail_counter.pop(config_id, None)
