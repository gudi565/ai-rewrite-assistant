"""ORM 模型：与蓝图数据库设计对应（M1 子集 + M2-M6 全量表）。

- credit_ledger 只追加不更新，余额以流水为准，users.credits_balance 为冗余可对账字段
- materials 7 天定时清理（合规：不留原文库），expires_at 驱动
- model_configs 模型 ID/价格/降级顺序全配置化，上下线不改代码
- moderation_logs 审核日志留存 ≥180 天
"""
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base

# SQLite 只把精确的 INTEGER PRIMARY KEY 当 rowid 别名（可自增）；BIGINT 主键会插入失败，
# 故 SQLite 用 INTEGER，MySQL 保持 BIGINT
LedgerPK = Integer().with_variant(BigInteger(), "mysql")
# 长文本：SQLite 无 MEDIUMTEXT，统一用 Text（MySQL 侧建表时可手动 ALTER 为 MEDIUMTEXT）
LongText = Text


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    openid: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    unionid: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    nickname: Mapped[str] = mapped_column(String(64), default="")
    avatar: Mapped[str] = mapped_column(String(512), default="")
    # 冗余余额；真实余额 = credit_ledger 按 user_id 求 delta 之和，二者须一致
    credits_balance: Mapped[int] = mapped_column(Integer, default=0)
    free_left: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    last_login_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class CreditLedger(Base):
    __tablename__ = "credit_ledger"

    id: Mapped[int] = mapped_column(LedgerPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    delta: Mapped[int] = mapped_column(Integer)  # 正=入账 负=扣减
    balance_after: Mapped[int] = mapped_column(Integer)
    # free_gift=注册赠送 consume=改写消耗 refund=失败返还 purchase=购买入账 admin=后台调整
    biz_type: Mapped[str] = mapped_column(String(32))
    ref_id: Mapped[str] = mapped_column(String(64), default="", index=True)
    remark: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)

    __table_args__ = (
        UniqueConstraint("user_id", "biz_type", "ref_id", name="uq_ledger_dedup"),
    )


class AppConfig(Base):
    """热配置 KV：免费额度、限流、降级链开关等，运行时可改。"""

    __tablename__ = "app_config"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class Material(Base):
    """抓取的素材（原文）。7 天定时清理，expires_at 驱动；不留原文库（合规）。"""

    __tablename__ = "materials"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    source_url: Mapped[str] = mapped_column(String(1024), default="")
    # source_url 的 sha256，用于同 URL 缓存键（索引长度受限，不直接索引长 URL）
    source_url_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    source_platform: Mapped[str] = mapped_column(String(16), default="other")  # toutiao|wechat|other
    title: Mapped[str] = mapped_column(String(512), default="")
    content: Mapped[str] = mapped_column(LongText, default="")
    author: Mapped[str] = mapped_column(String(128), default="")
    publish_time: Mapped[str] = mapped_column(String(32), default="")
    word_count: Mapped[int] = mapped_column(Integer, default=0)
    fetch_engine: Mapped[str] = mapped_column(String(32), default="")  # toutiao_render|wechat_ssr|trafilatura|gne|manual
    status: Mapped[str] = mapped_column(String(16), default="ok")  # ok|expired
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, index=True)


class RewriteJob(Base):
    """改写任务：核心 business 表。"""

    __tablename__ = "rewrite_jobs"

    id: Mapped[int] = mapped_column(LedgerPK, primary_key=True, autoincrement=True)
    job_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)  # rw_20260101_0001
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    material_id: Mapped[int] = mapped_column(ForeignKey("materials.id"), index=True)
    style: Mapped[str] = mapped_column(String(16))  # toutiao|gzh|xhs
    depth: Mapped[str] = mapped_column(String(16), default="deep")  # light|deep
    tier: Mapped[str] = mapped_column(String(16), default="standard")  # standard|pro
    title_count: Mapped[int] = mapped_column(Integer, default=5)
    model_requested: Mapped[str] = mapped_column(String(64), default="")
    model_used: Mapped[str] = mapped_column(String(64), default="")  # 实际降级到哪个模型
    status: Mapped[str] = mapped_column(String(16), default="pending", index=True)  # pending|done|failed
    titles: Mapped[str] = mapped_column(Text, default="[]")  # JSON array string
    content: Mapped[str] = mapped_column(LongText, default="")
    similarity: Mapped[float | None] = mapped_column(nullable=True)  # 与原文相似度 0-1
    input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    cost_fen: Mapped[int] = mapped_column(Integer, default=0)  # 本次模型成本（分）
    moderation_status: Mapped[str] = mapped_column(String(16), default="pending")  # pending|pass|reject
    error_msg: Mapped[str] = mapped_column(String(512), default="")
    # 结果缓存键：sha256(material_id+style+depth+tier)，24h 内同键命中不扣费
    cache_key: Mapped[str] = mapped_column(String(64), default="", index=True)
    titles_regen_used: Mapped[int] = mapped_column(Integer, default=0)  # 换一批标题已用次数（每 job 免费 1 次）
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)


class HotTopic(Base):
    """热榜词条：后端定时拉取入库，与上游解耦；tag 为 LLM 打标结果。"""

    __tablename__ = "hot_topics"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    cluster_id: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(String(512))
    hot_value: Mapped[int] = mapped_column(BigInteger, default=0)
    tag: Mapped[str] = mapped_column(String(32), default="全部", index=True)  # LLM 打标领域
    image_url: Mapped[str] = mapped_column(String(1024), default="")
    source: Mapped[str] = mapped_column(String(16), default="toutiao")  # toutiao|tianapi
    fetched_date: Mapped[str] = mapped_column(String(10), index=True)  # YYYY-MM-DD，配合 cluster_id 去重
    first_seen_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    fetched_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        UniqueConstraint("cluster_id", "fetched_date", name="uq_topic_cluster_date"),
    )


class ModelConfig(Base):
    """模型配置：ID/价格/降级顺序全配置化，上下线不改代码（国产模型 3-6 个月迭代退役）。"""

    __tablename__ = "model_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    provider: Mapped[str] = mapped_column(String(32))  # volc|zhipu|deepseek
    model_id: Mapped[str] = mapped_column(String(64))  # 厂商真实模型 ID
    display_name: Mapped[str] = mapped_column(String(64), default="")
    tier: Mapped[str] = mapped_column(String(16), default="standard")  # standard|pro（服务哪个档位）
    api_base: Mapped[str] = mapped_column(String(256), default="")  # 为空用 provider 默认
    price_in_per_m: Mapped[float] = mapped_column(default=0.0)  # 输入 元/百万 token
    price_out_per_m: Mapped[float] = mapped_column(default=0.0)  # 输出 元/百万 token
    max_output_tokens: Mapped[int] = mapped_column(Integer, default=2000)
    enabled: Mapped[int] = mapped_column(Integer, default=1)  # 1 启用 0 摘除
    priority: Mapped[int] = mapped_column(Integer, default=100)  # 越小越优先（降级顺序）
    daily_budget_fen: Mapped[int] = mapped_column(Integer, default=0)  # 当日成本预算（分），0=不限
    remark: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())


class FetchLog(Base):
    """抓取日志：每次 /extract 都记录（成功+失败），抓取成功率红线指标数据源。"""

    __tablename__ = "fetch_logs"

    id: Mapped[int] = mapped_column(LedgerPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    url_hash: Mapped[str] = mapped_column(String(64), default="", index=True)
    platform: Mapped[str] = mapped_column(String(16), default="other", index=True)  # toutiao|wechat|other
    engine: Mapped[str] = mapped_column(String(32), default="")  # toutiao_render|wechat_ssr|trafilatura|gne
    ok: Mapped[int] = mapped_column(Integer, default=0)  # 1 成功 0 失败
    reason: Mapped[str] = mapped_column(String(255), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class ModerationLog(Base):
    """内容安全审核日志：留存 ≥180 天（《网络安全法》第 21 条）。"""

    __tablename__ = "moderation_logs"

    id: Mapped[int] = mapped_column(LedgerPK, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    job_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    check_type: Mapped[str] = mapped_column(String(16))  # input|output
    trace_id: Mapped[str] = mapped_column(String(64), default="")
    result: Mapped[str] = mapped_column(String(16))  # pass|reject|error
    detail: Mapped[str] = mapped_column(String(512), default="")
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), index=True)


class Product(Base):
    """次数包 SKU（道具直购）。"""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    sku: Mapped[str] = mapped_column(String(32), unique=True)  # pack_30 / pack_150 / pack_500
    name: Mapped[str] = mapped_column(String(64))
    credits: Mapped[int] = mapped_column(Integer)
    price_cents: Mapped[int] = mapped_column(Integer)  # Android 价（分）
    ios_price_cents: Mapped[int] = mapped_column(Integer)  # iOS 价（分，加价约 10% 吸收佣金）
    on_sale: Mapped[int] = mapped_column(Integer, default=1)
    sort: Mapped[int] = mapped_column(Integer, default=0)


class Order(Base):
    """订单：回调验签 + 幂等（以 out_trade_no 去重）。"""

    __tablename__ = "orders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    out_trade_no: Mapped[str] = mapped_column(String(40), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), index=True)
    product_sku: Mapped[str] = mapped_column(String(32))
    credits: Mapped[int] = mapped_column(Integer)  # 下单时快照，防 SKU 改价后纠纷
    amount_cents: Mapped[int] = mapped_column(Integer)
    platform: Mapped[str] = mapped_column(String(16), default="android")  # android|ios
    status: Mapped[str] = mapped_column(String(16), default="created", index=True)  # created|paid|refunded
    wx_order_id: Mapped[str] = mapped_column(String(64), default="")
    paid_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
