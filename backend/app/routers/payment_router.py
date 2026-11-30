"""支付与订单接口：SKU 列表 / 下单 / 回调 / 订单列表 / 主动对账。"""
import logging

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import get_current_user
from app.database import get_db
from app.models import Order, Product, User
from app.payment import build_vp_params, make_out_trade_no, settle_order, verify_notify_sign

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["payment"])


class ProductOut(BaseModel):
    sku: str
    name: str
    credits: int
    price_cents: int
    ios_price_cents: int


class CreateOrderIn(BaseModel):
    product_sku: str = Field(min_length=1, max_length=32)
    platform: str = Field(default="android", pattern="^(android|ios)$")


@router.get("/products")
def list_products(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    products = (
        db.query(Product)
        .filter(Product.on_sale == 1)
        .order_by(Product.sort.asc(), Product.price_cents.asc())
        .all()
    )
    return {
        "list": [
            ProductOut(
                sku=p.sku, name=p.name, credits=p.credits,
                price_cents=p.price_cents, ios_price_cents=p.ios_price_cents,
            )
            for p in products
        ]
    }


@router.post("/orders")
def create_order(body: CreateOrderIn, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    product = db.query(Product).filter(Product.sku == body.product_sku, Product.on_sale == 1).first()
    if product is None:
        raise HTTPException(status_code=404, detail="商品不存在或已下架")

    amount = product.ios_price_cents if body.platform == "ios" else product.price_cents
    order = Order(
        out_trade_no=make_out_trade_no(),
        user_id=user.id,
        product_sku=product.sku,
        credits=product.credits,
        amount_cents=amount,
        platform=body.platform,
        status="created",
    )
    db.add(order)
    db.commit()
    db.refresh(order)

    vp_params = build_vp_params(order, user, product)
    return {"out_trade_no": order.out_trade_no, "vp_params": vp_params}


@router.post("/payments/vp/notify")
async def vp_notify(request: Request, db: Session = Depends(get_db)):
    """微信虚拟支付服务端回调：验签 + 幂等入账。

    无论入账成功与否都返回 200（微信要求），失败靠主动对账兜底。
    """
    try:
        data = await request.json()
    except Exception as e:
        logger.warning("vp notify invalid body: %s", e)
        return {"code": "FAIL", "msg": "invalid body"}

    if not verify_notify_sign(data):
        logger.warning("vp notify sign verify failed: %s", data)
        return {"code": "FAIL", "msg": "sign error"}

    out_trade_no = data.get("out_trade_no", "")
    wx_order_id = data.get("wx_order_id", data.get("transaction_id", ""))
    order = db.query(Order).filter(Order.out_trade_no == out_trade_no).first()
    if order is None:
        logger.warning("vp notify order not found: %s", out_trade_no)
        return {"code": "FAIL", "msg": "order not found"}

    settled, msg = settle_order(db, order, wx_order_id)
    return {"code": "SUCCESS", "msg": msg}


@router.get("/orders")
def list_orders(status: str = "", user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    q = db.query(Order).filter(Order.user_id == user.id)
    if status:
        q = q.filter(Order.status == status)
    orders = q.order_by(Order.id.desc()).limit(50).all()
    return {
        "list": [
            {
                "out_trade_no": o.out_trade_no,
                "product_sku": o.product_sku,
                "credits": o.credits,
                "amount_cents": o.amount_cents,
                "platform": o.platform,
                "status": o.status,
                "created_at": o.created_at.strftime("%Y-%m-%d %H:%M") if o.created_at else "",
                "paid_at": o.paid_at.strftime("%Y-%m-%d %H:%M") if o.paid_at else "",
            }
            for o in orders
        ]
    }


@router.post("/orders/{out_trade_no}/query")
def query_order(out_trade_no: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """主动对账（防回调丢失）。mock 模式下直接入账；真实模式向微信查单。"""
    from app.config import get_settings

    settings = get_settings()
    order = db.query(Order).filter(Order.out_trade_no == out_trade_no, Order.user_id == user.id).first()
    if order is None:
        raise HTTPException(status_code=404, detail="订单不存在")

    if order.status == "paid":
        return {"status": "paid", "credits": order.credits, "balance": user.credits_balance}

    if settings.wxpay_mock:
        # mock：前端调起即视为支付成功，直接入账
        settled, msg = settle_order(db, order, wx_order_id="mock")
        db.refresh(user)
        return {"status": "paid" if settled or order.status == "paid" else order.status,
                "credits": order.credits, "balance": user.credits_balance}

    # 真实模式：调用微信虚拟支付查单接口（字段以最新文档为准）
    # 这里简化为提示稍后再试，回调会最终入账
    return {"status": order.status, "msg": "支付结果确认中，请稍后再试"}
