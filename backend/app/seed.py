"""种子数据：默认模型配置 + 次数包 SKU（首次启动空表时写入）。

模型价格按蓝图 §7.1（2026-10/11 核验价）录入，实际上线前以各厂控制台实时价核对。
"""
import logging

from sqlalchemy.orm import Session

from app.models import ModelConfig, Product

logger = logging.getLogger(__name__)

# (provider, model_id, display_name, tier, price_in, price_out, priority, remark)
_DEFAULT_MODELS = [
    # 精品档 pro：豆包 Seed-2.1-pro → GLM-4.7 → DeepSeek-flash
    ("volc", "doubao-seed-2-1-pro-250615", "豆包 Seed-2.1-pro", "pro", 6.0, 30.0, 10,
     "精品档首选；2026 评测中文写作国产第一"),
    ("zhipu", "glm-4.7", "GLM-4.7", "pro", 2.0, 8.0, 20, "精品档降级 1"),
    ("deepseek", "deepseek-chat", "DeepSeek-flash", "pro", 2.0, 8.0, 30,
     "精品档降级 2（成本兜底）；审核拒答切此"),
    # 标准档 standard：DeepSeek-flash → GLM-4.7-flash → 豆包 lite
    ("deepseek", "deepseek-chat", "DeepSeek-flash", "standard", 2.0, 8.0, 10,
     "标准档首选（闲时半价）"),
    ("zhipu", "glm-4.7-flash", "GLM-4.7-Flash", "standard", 0.0, 0.0, 20,
     "开发期免费；标准档降级 1"),
    ("volc", "doubao-seed-2-1-lite-250615", "豆包 Seed-2.1-lite", "standard", 0.8, 2.7, 30,
     "标准档降级 2"),
]

# (sku, name, credits, price_cents, ios_price_cents, sort)
_DEFAULT_PRODUCTS = [
    ("pack_30", "体验包", 30, 990, 1090, 1),
    ("pack_150", "标准包", 150, 2990, 3290, 2),
    ("pack_500", "畅写包", 500, 6990, 7690, 3),
]


def seed_if_empty(db: Session) -> None:
    if db.query(ModelConfig).count() == 0:
        for provider, model_id, name, tier, p_in, p_out, priority, remark in _DEFAULT_MODELS:
            db.add(ModelConfig(
                provider=provider, model_id=model_id, display_name=name, tier=tier,
                price_in_per_m=p_in, price_out_per_m=p_out, max_output_tokens=2000,
                enabled=1, priority=priority, daily_budget_fen=0, remark=remark,
            ))
        logger.info("seeded %d model_configs", len(_DEFAULT_MODELS))

    if db.query(Product).count() == 0:
        for sku, name, credits, price, ios_price, sort in _DEFAULT_PRODUCTS:
            db.add(Product(sku=sku, name=name, credits=credits,
                           price_cents=price, ios_price_cents=ios_price, on_sale=1, sort=sort))
        logger.info("seeded %d products", len(_DEFAULT_PRODUCTS))

    db.commit()
