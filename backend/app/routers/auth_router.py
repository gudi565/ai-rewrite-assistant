"""认证与账户接口。"""
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.auth import code2session, create_token, get_current_user
from app.config import get_settings
from app.credits import safe_gift
from app.database import get_db
from app.models import User

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])
settings = get_settings()


class LoginIn(BaseModel):
    code: str = Field(min_length=1, max_length=58)


class UserOut(BaseModel):
    id: int
    nickname: str
    avatar: str
    credits_balance: int
    free_left: int

    model_config = {"from_attributes": True}


class LoginOut(BaseModel):
    token: str
    expires_in: int
    user: UserOut


def _get_or_create_user(db: Session, openid: str, unionid: str | None) -> tuple[User, bool]:
    user = db.query(User).filter(User.openid == openid).first()
    if user:
        return user, False
    user = User(openid=openid, unionid=unionid)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # 并发登录同一新 openid：唯一约束兜底，回滚后重查既有用户
        db.rollback()
        user = db.query(User).filter(User.openid == openid).first()
        if user is None:
            raise
        return user, False
    return user, True


@router.post("/login", response_model=LoginOut)
async def login(body: LoginIn, db: Session = Depends(get_db)):
    wx = await code2session(body.code)
    openid = wx["openid"]
    if len(openid) > 64:
        raise HTTPException(status_code=400, detail="无效的登录凭证")

    user, is_new = _get_or_create_user(db, openid, wx.get("unionid"))
    if not is_new:
        user.last_login_at = datetime.now(timezone.utc)

    if is_new and settings.free_gift_credits > 0:
        safe_gift(db, user, settings.free_gift_credits)

    db.commit()
    db.refresh(user)
    return LoginOut(
        token=create_token(user.id),
        expires_in=settings.jwt_expire_minutes * 60,
        user=UserOut.model_validate(user),
    )


class WebLoginIn(BaseModel):
    device_id: str = Field(min_length=8, max_length=58)


@router.post("/web-login", response_model=LoginOut)
def web_login(body: WebLoginIn, db: Session = Depends(get_db)):
    """网页版登录：设备 ID 即身份（H5 无微信登录态）。

    仅开发环境开放；生产环境（app_env=prod）自动关闭——
    届时网页版应接入微信扫码/公众号网页授权，此处返回 404。
    """
    if not settings.is_dev:
        raise HTTPException(status_code=404, detail="Not Found")
    openid = f"web_{body.device_id}"
    user, is_new = _get_or_create_user(db, openid, None)
    if not is_new:
        user.last_login_at = datetime.now(timezone.utc)
    if is_new and settings.free_gift_credits > 0:
        safe_gift(db, user, settings.free_gift_credits)
    db.commit()
    db.refresh(user)
    return LoginOut(
        token=create_token(user.id),
        expires_in=settings.jwt_expire_minutes * 60,
        user=UserOut.model_validate(user),
    )


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user
