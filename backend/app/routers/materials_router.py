"""素材接口：链接抓取 + 手动粘贴兜底 + 素材详情。

- POST /extract：识别平台走对应 Adapter；同 URL 24h 命中缓存直接返回；失败返回 fetch_mode=manual_needed
  每次抓取（成功+失败）记 fetch_logs（抓取成功率红线指标）；抓到的原文入库前过 msgSecCheck
- POST /materials/manual：手动粘贴兜底（永远可用）；标题与正文先过 msgSecCheck
- GET /materials/{id}：素材详情（仅本人）
"""
import hashlib
import logging
import time
from datetime import datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.config import get_settings
from app.database import get_db
from app.models import FetchLog, Material, User
from app.scraper import detect_platform, fetch_article
from app.security import check_text, log_moderation

logger = logging.getLogger(__name__)
settings = get_settings()
router = APIRouter(prefix="/api/v1", tags=["materials"])


class ExtractIn(BaseModel):
    url: HttpUrl


class ManualIn(BaseModel):
    title: str = Field(min_length=1, max_length=500)
    content: str = Field(min_length=50, max_length=50000)
    source_url: str = Field(default="", max_length=1024)


class MaterialOut(BaseModel):
    material_id: int
    title: str
    content: str
    source_platform: str
    author: str
    publish_time: str
    word_count: int
    fetch_mode: str  # auto|manual|manual_needed
    reason: str = ""


def _url_hash(url: str) -> str:
    return hashlib.sha256(url.encode("utf-8")).hexdigest()


def _to_out(m: Material, fetch_mode: str = "auto", reason: str = "") -> MaterialOut:
    return MaterialOut(
        material_id=m.id,
        title=m.title,
        content=m.content,
        source_platform=m.source_platform,
        author=m.author,
        publish_time=m.publish_time,
        word_count=m.word_count,
        fetch_mode=fetch_mode,
        reason=reason,
    )


def _log_fetch(db: Session, user_id: int, url_hash: str, platform: str, engine: str,
               ok: bool, reason: str = "", duration_ms: int = 0) -> None:
    db.add(FetchLog(
        user_id=user_id, url_hash=url_hash, platform=platform, engine=engine,
        ok=1 if ok else 0, reason=reason[:250], duration_ms=duration_ms,
    ))


@router.post("/extract", response_model=MaterialOut)
async def extract(body: ExtractIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    url = str(body.url)
    url_hash = _url_hash(url)
    platform = detect_platform(url)

    # 同 URL 24h 内命中缓存直接返回（蓝图 §3.2）
    cache_since = datetime.now() - timedelta(hours=settings.fetch_cache_hours)
    cached = (
        db.query(Material)
        .filter(
            Material.user_id == user.id,
            Material.source_url_hash == url_hash,
            Material.status == "ok",
            Material.created_at >= cache_since,
        )
        .order_by(Material.id.desc())
        .first()
    )
    if cached:
        return _to_out(cached, fetch_mode="auto")

    started = time.monotonic()
    result = await fetch_article(url)
    duration_ms = int((time.monotonic() - started) * 1000)

    if not result.ok:
        _log_fetch(db, user.id, url_hash, platform, result.fetch_engine, ok=False,
                   reason=result.reason, duration_ms=duration_ms)
        db.commit()
        # 失败不建素材，前端切手动粘贴编辑框（兜底承诺：此路永远可用）
        return MaterialOut(
            material_id=0, title="", content="", source_platform=platform,
            author="", publish_time="", word_count=0,
            fetch_mode="manual_needed", reason=result.reason,
        )

    # 输入侧内容安全：抓到的原文入库前过 msgSecCheck（与手动粘贴通道一致）
    passed, trace = await check_text(result.title + "\n" + result.content, user.openid, scene=2)
    log_moderation(db, user.id, check_type="input", result="pass" if passed else "reject", trace_id=trace)
    if not passed:
        _log_fetch(db, user.id, url_hash, platform, result.fetch_engine, ok=False,
                   reason="原文未通过安全检测", duration_ms=duration_ms)
        db.commit()
        return MaterialOut(
            material_id=0, title="", content="", source_platform=platform,
            author="", publish_time="", word_count=0,
            fetch_mode="manual_needed", reason="原文未通过安全检测，请改用其他素材",
        )

    material = Material(
        user_id=user.id,
        source_url=url,
        source_url_hash=url_hash,
        source_platform=result.source_platform,
        title=result.title,
        content=result.content,
        author=result.author,
        publish_time=result.publish_time,
        word_count=result.word_count,
        fetch_engine=result.fetch_engine,
        status="ok",
        expires_at=datetime.now() + timedelta(days=settings.material_retention_days),
    )
    db.add(material)
    _log_fetch(db, user.id, url_hash, platform, result.fetch_engine, ok=True, duration_ms=duration_ms)
    db.commit()
    db.refresh(material)
    logger.info("extract ok: user=%s platform=%s engine=%s words=%s duration=%dms",
                user.id, result.source_platform, result.fetch_engine, result.word_count, duration_ms)
    return _to_out(material, fetch_mode="auto")


@router.post("/materials/manual", response_model=MaterialOut)
async def create_manual(body: ManualIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    # 输入侧内容安全：标题+正文过 msgSecCheck（蓝图 §3.6）
    passed, trace = await check_text(body.title + "\n" + body.content, user.openid, scene=2)
    log_moderation(db, user.id, check_type="input", result="pass" if passed else "reject", trace_id=trace)
    if not passed:
        db.commit()
        raise HTTPException(status_code=400, detail="内容未通过安全检测，请修改后再试")

    material = Material(
        user_id=user.id,
        source_url=body.source_url,
        source_url_hash=_url_hash(body.source_url) if body.source_url else "",
        source_platform=detect_platform(body.source_url) if body.source_url else "other",
        title=body.title.strip(),
        content=body.content.strip(),
        author="",
        publish_time="",
        word_count=len(body.content.strip()),
        fetch_engine="manual",
        status="ok",
        expires_at=datetime.now() + timedelta(days=settings.material_retention_days),
    )
    db.add(material)
    db.commit()
    db.refresh(material)
    return _to_out(material, fetch_mode="manual")


@router.get("/materials/{material_id}", response_model=MaterialOut)
def get_material(material_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    m = db.get(Material, material_id)
    if m is None or m.user_id != user.id or m.status != "ok":
        raise HTTPException(status_code=404, detail="素材不存在或已过期")
    mode = "manual" if m.fetch_engine == "manual" else "auto"
    return _to_out(m, fetch_mode=mode)
