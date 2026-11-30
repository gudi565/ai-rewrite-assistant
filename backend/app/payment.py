"""支付服务：微信虚拟支付 2.0 道具直购。

- 下单：生成 out_trade_no + 前端 wx.requestVirtualPayment 调起参数
- 回调：验签 + 幂等入账（以 out_trade_no 去重）
- 主动对账：防回调丢失
- 开发期 wxpay_mock=True：下单即入账（不真实调微信）

注：虚拟支付 2.0 的具体字段以微信最新文档为准；这里把签名/验签收敛在
_sign/_verify_sign 两处，字段名适配只需改这两个函数。
"""
import hashlib
import hmac
import logging
import time
import uuid
from datetime import datetime

from sqlalchemy.orm import Session

from app.config import get_settings
from app.credits import DuplicateLedgerEntry, apply_ledger
from app.models import Order, Product, User

logger = logging.getLogger(__name__)
settings = get_settings()


def make_out_trade_no() -> str:
    return f"vp{time.strftime('%Y%m%d%H%M%S')}{uuid.uuid4().hex[:8]}"


def _sign(params: dict, key: str) -> str:
    """虚拟支付签名：参数按 key 排序拼接 + key，HMAC-SHA256。

    具体待签名字段以微信虚拟支付 2.0 文档为准；集中在此函数便于适配。
    """
    items = sorted((k, v) for k, v in params.items() if v != "" and k != "sign")
    raw = "&".join(f"{k}={v}" for k, v in items) + f"&key={key}"
    return hmac.new(key.encode(), raw.encode(), hashlib.sha256).hexdigest().upper()


def verify_notify_sign(params: dict) -> bool:
    """回调验签。mock 模式直接通过。"""
    if settings.wxpay_mock:
        return True
    if not settings.wxpay_api_key:
        return False
    sign = params.get("sign", "")
    expected = _sign(params, settings.wxpay_api_key)
    return hmac.compare_digest(sign, expected)


def build_vp_params(order: Order, user: User, product: Product) -> dict:
    """构造前端 wx.requestVirtualPayment 调起参数。"""
    if settings.wxpay_mock:
        return {
            "mode": "mock",
            "out_trade_no": order.out_trade_no,
            "note": "mock 模式：前端直接调 /orders/{out_trade_no}/query 即可入账",
        }
    # 虚拟支付 2.0 下单参数（字段名以微信最新文档为准）
    params = {
        "mch_id": settings.wxpay_mchid,
        "out_trade_no": order.out_trade_no,
        "body": product.name,
        "total_fee": str(order.amount_cents),
        "notify_url": settings.wxpay_notify_url,
        "openid": user.openid,
        "env": "1" if not settings.is_dev else "0",  # 1=正式 0=沙箱
        "timestamp": str(int(time.time())),
        "nonce_str": uuid.uuid4().hex,
    }
    params["sign"] = _sign(params, settings.wxpay_api_key)
    return params


def settle_order(db: Session, order: Order, wx_order_id: str = "") -> tuple[bool, str]:
    """订单入账：标记 paid + 积分入账（幂等）。

    返回 (是否本次新入账, 消息)。已 paid 的订单重复调用安全返回。
    """
    if order.status == "paid":
        return False, "订单已入账"
    if order.status == "refunded":
        return False, "订单已退款"

    user = db.get(User, order.user_id)
    if user is None:
        return False, "用户不存在"

    order.status = "paid"
    order.wx_order_id = wx_order_id
    order.paid_at = datetime.now()

    try:
        with db.begin_nested():
            apply_ledger(
                db, user, order.credits,
                biz_type="purchase", ref_id=order.out_trade_no,
                remark=f"购买 {order.product_sku} 入账 {order.credits} 次",
            )
    except DuplicateLedgerEntry:
        # 流水已存在（并发/重复回调）：订单状态已改，提交即可
        pass
    db.commit()
    logger.info("order settled: %s user=%s credits=%d", order.out_trade_no, order.user_id, order.credits)
    return True, "入账成功"
