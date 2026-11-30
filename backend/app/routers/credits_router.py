"""积分查询接口。"""
from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.auth import get_current_user
from app.config import get_settings
from app.models import User

router = APIRouter(prefix="/api/v1/credits", tags=["credits"])


class CreditSummary(BaseModel):
    balance: int
    free_left: int
    expiry: str = "永久有效"
    # 本地自用模式：前端据此显示「本地模式 / ∞」并隐藏购买入口
    local_unlimited: bool = False


@router.get("/summary", response_model=CreditSummary)
def summary(user: User = Depends(get_current_user)):
    settings = get_settings()
    return CreditSummary(
        balance=user.credits_balance,
        free_left=user.free_left,
        local_unlimited=settings.local_unlimited,
    )
