"""内容安全：msgSecCheck 输入输出双检 + 审核日志（留存 ≥180 天）。

- 输入侧：素材标题/手动粘贴正文 → msgSecCheck（openid 维度，version 2）
- 输出侧：改写结果全文 → msgSecCheck，不通过则换降级模型重写一次
- 所有审核动作写 moderation_logs
- 开发期 msgseccheck_mock=True 时直接 pass（无 AppID 联调用）
"""
import logging
import time

import httpx
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ModerationLog

logger = logging.getLogger(__name__)
settings = get_settings()

MSGSECHECK_URL = "https://api.weixin.qq.com/wxa/msg_sec_check"
# access_token 缓存（有效期 7200 秒，提前 5 分钟刷新）
_token_cache: dict = {"token": "", "expires_at": 0.0}


async def _get_access_token() -> str:
    if _token_cache["token"] and time.time() < _token_cache["expires_at"]:
        return _token_cache["token"]
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(
            "https://api.weixin.qq.com/cgi-bin/token",
            params={
                "grant_type": "client_credential",
                "appid": settings.wx_appid,
                "secret": settings.wx_secret,
            },
        )
        data = resp.json()
    if "access_token" not in data:
        raise RuntimeError(f"获取 access_token 失败: {data}")
    _token_cache["token"] = data["access_token"]
    _token_cache["expires_at"] = time.time() + data.get("expires_in", 7200) - 300
    return _token_cache["token"]


def log_moderation(
    db: Session,
    user_id: int,
    check_type: str,
    result: str,
    job_id: int | None = None,
    trace_id: str = "",
    detail: str = "",
) -> None:
    """写审核日志（随调用方事务提交）。"""
    db.add(
        ModerationLog(
            user_id=user_id,
            job_id=job_id,
            check_type=check_type,
            trace_id=trace_id,
            result=result,
            detail=detail[:500],
        )
    )


async def check_text(text: str, openid: str, scene: int = 2) -> tuple[bool, str]:
    """调用 msgSecCheck v2 检测文本。返回 (是否通过, trace_id/错误信息)。

    scene: 1=资料 2=评论 3=论坛 4=社交日志（素材/改写文本用 2）
    mock 模式直接 pass。
    """
    if settings.msgseccheck_mock:
        return True, "mock"
    if not text.strip():
        return True, "empty"
    try:
        token = await _get_access_token()
        async with httpx.AsyncClient(timeout=10) as client:
            resp = await client.post(
                MSGSECHECK_URL,
                params={"access_token": token},
                json={"content": text[:2500], "version": 2, "scene": scene, "openid": openid},
            )
            data = resp.json()
        errcode = data.get("errcode", -1)
        trace_id = data.get("trace_id", "")
        if errcode == 0:
            return True, trace_id
        if errcode == 87014:  # 内容含违规
            return False, trace_id
        # 其他错误码（限流/系统忙）：记录并放行策略由调用方定，这里按不通过处理更安全
        logger.warning("msgSecCheck errcode=%s trace=%s", errcode, trace_id)
        return False, f"errcode:{errcode}"
    except Exception as e:
        logger.error("msgSecCheck exception: %s", e)
        return False, f"exception:{type(e).__name__}"
