"""模型 Key 设置接口（本地自用版）。

- GET /api/v1/settings/api-keys → 哪些厂商已配 Key（脱敏展示）
- PUT /api/v1/settings/api-keys → 网页上直接填 Key：写回 .env 持久化 + 热更新内存
- POST /api/v1/settings/api-keys/test → 用填的 Key 真实调一次最小对话，验证连通

仅限本地自用（app_env=dev）开放；商业化部署返回 404。
Key 持久化到 .env（gitignore 已排除），重启不丢。
"""
import re
from pathlib import Path

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
settings = get_settings()

_PROVIDERS = ["deepseek", "zhipu", "volc"]
# 厂商展示信息：名称 / Key 获取地址 / 最小测试模型
_PROVIDER_META = {
    "deepseek": {"name": "DeepSeek", "url": "https://platform.deepseek.com", "model": "deepseek-chat"},
    "zhipu": {"name": "智谱 GLM", "url": "https://open.bigmodel.cn", "model": "glm-4.7-flash"},
    "volc": {"name": "火山方舟（豆包）", "url": "https://console.volcengine.com/ark", "model": ""},
}
_ENV_KEYS = {"deepseek": "DEEPSEEK_API_KEY", "zhipu": "ZHIPU_API_KEY", "volc": "VOLC_API_KEY"}
_DEFAULT_API_BASE = {
    "zhipu": "https://open.bigmodel.cn/api/paas/v4",
    "deepseek": "https://api.deepseek.com/v1",
    "volc": "https://ark.cn-beijing.volces.com/api/v3",
}


def _env_path() -> Path:
    return Path(__file__).resolve().parent.parent / ".env"


def _mask(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 10:
        return key[:2] + "****"
    return key[:6] + "****" + key[-4:]


class ApiKeyStatus(BaseModel):
    provider: str
    name: str
    signup_url: str
    configured: bool
    masked_key: str = ""


class ApiKeysOut(BaseModel):
    providers: list[ApiKeyStatus]
    any_configured: bool


@router.get("/api-keys", response_model=ApiKeysOut)
def get_api_keys():
    """哪些厂商已配 Key（脱敏）。无需登录（本地工具，状态不涉密）。"""
    _require_local()
    out = []
    for p in _PROVIDERS:
        key = _current_key(p)
        out.append(ApiKeyStatus(
            provider=p,
            name=_PROVIDER_META[p]["name"],
            signup_url=_PROVIDER_META[p]["url"],
            configured=bool(key),
            masked_key=_mask(key),
        ))
    return ApiKeysOut(providers=out, any_configured=any(o.configured for o in out))


class ApiKeyIn(BaseModel):
    provider: str = Field(pattern="^(deepseek|zhipu|volc)$")
    # 空串 = 删除该 Key（min_length=0 放行空值）
    api_key: str = Field(default="", max_length=128)


@router.put("/api-keys")
def set_api_key(body: ApiKeyIn):
    """保存 Key：写 .env 持久化 + 热更新内存（不重启即生效）。空值=删除该 Key。"""
    _require_local()
    env_file = _env_path()
    env_key = _ENV_KEYS[body.provider]

    # 读改写 .env：有该行则替换，没有则追加
    lines = []
    seen = False
    if env_file.exists():
        lines = env_file.read_text(encoding="utf-8").splitlines()
    new_lines = []
    for ln in lines:
        if re.match(rf"^\s*{env_key}\s*=", ln):
            seen = True
            new_lines.append(f"{env_key}=" if not body.api_key.strip() else f"{env_key}={body.api_key.strip()}")
        else:
            new_lines.append(ln)
    if not seen and body.api_key.strip():
        new_lines.append(f"{env_key}={body.api_key.strip()}")

    env_file.write_text("\n".join(new_lines) + "\n", encoding="utf-8")

    # 热更新内存配置（get_settings 是 lru_cache，重建后 llm._API_KEYS 读到新值）
    _reload_runtime(body.provider, body.api_key.strip())
    return {"ok": True, "provider": body.provider, "masked_key": _mask(body.api_key.strip())}


class TestKeyIn(BaseModel):
    provider: str = Field(pattern="^(deepseek|zhipu|volc)$")
    api_key: str = Field(default="", max_length=128)  # 空=用已保存的 Key 测


@router.post("/api-keys/test")
async def test_api_key(body: TestKeyIn):
    """连通性测试：用给定（或已保存）的 Key 发一次最小对话。"""
    _require_local()
    key = body.api_key.strip() or _current_key(body.provider)
    if not key:
        raise HTTPException(status_code=400, detail="请先填写 API Key")

    meta = _PROVIDER_META[body.provider]
    model = meta["model"]
    if not model:
        raise HTTPException(status_code=400, detail="火山方舟需在 .env 手动配置，暂不支持在线测试")

    base = _DEFAULT_API_BASE[body.provider]
    try:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.post(
                f"{base}/chat/completions",
                headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                json={
                    "model": model,
                    "messages": [{"role": "user", "content": "回复「ok」两个字母即可"}],
                    "max_tokens": 8,
                },
            )
            data = resp.json()
    except Exception as e:
        return {"ok": False, "error": f"网络异常: {type(e).__name__}"}

    if resp.status_code == 200 and data.get("choices"):
        return {"ok": True, "model": model, "reply": (data["choices"][0]["message"].get("content") or "")[:20]}
    err = str(data.get("error", {}).get("message") or data)[:200]
    return {"ok": False, "error": f"HTTP {resp.status_code}: {err}"}


def _require_local() -> None:
    if not settings.is_dev:
        raise HTTPException(status_code=404, detail="Not Found")


def _current_key(provider: str) -> str:
    s = get_settings()
    return {"deepseek": s.deepseek_api_key, "zhipu": s.zhipu_api_key, "volc": s.volc_api_key}.get(provider, "")


def _reload_runtime(provider: str, new_key: str) -> None:
    """热更新：重置 settings 缓存 + 同步 llm 模块引用。"""
    from app import llm as llm_mod

    get_settings.cache_clear()
    # llm.settings / settings_router.settings 是 import 时绑定的旧对象，指向新实例
    new_settings = get_settings()
    llm_mod.settings = new_settings
    # 本模块自身的 settings 引用同样刷新
    global settings
    settings = new_settings
