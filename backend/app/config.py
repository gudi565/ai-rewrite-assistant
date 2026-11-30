"""全局配置：从环境变量/.env 读取，集中管理。"""
from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "dev"

    # 本地自用模式：true 时不扣次数（自己的 API Key 自己用）、积分页显示「本地模式」。
    # 商业化部署（多用户按次扣费）必须设为 0
    local_unlimited: bool = False

    database_url: str = "sqlite:///./data/app.db"

    jwt_secret: str = "change-me-in-production"
    jwt_expire_minutes: int = 1440

    wx_appid: str = ""
    wx_secret: str = ""
    # mock 模式下不真实调用 code2Session，code 即 openid（本地无 AppID 时开发用）
    wx_mock: bool = False

    free_gift_credits: int = 5

    # ---- 模型网关 ----
    # 各厂商 API Key（model_configs 表存模型 ID/价格/降级顺序，Key 走环境变量不落库）
    volc_api_key: str = ""  # 火山方舟（豆包）
    zhipu_api_key: str = ""  # 智谱 GLM
    deepseek_api_key: str = ""  # DeepSeek
    # 开发期总开关：true 时全部流量走 GLM-4.7-Flash 免费模型（M3 联调用）
    model_dev_free_mode: bool = True

    # ---- 抓取 ----
    fetch_global_concurrency: int = 5  # 全局并发上限（合规降险）
    fetch_timeout_seconds: int = 20
    fetch_cache_hours: int = 24  # 同 URL 结果缓存
    material_retention_days: int = 7  # 素材留存天数（合规：不留原文库）

    # ---- 热榜 ----
    hotboard_interval_minutes: int = 12  # 定时拉取间隔（蓝图 10-15 分钟）
    tianapi_key: str = ""  # 天行数据备源 Key
    hotboard_tagging_enabled: bool = True  # LLM 打标开关（闲时/免费模型跑）

    # ---- 支付（微信虚拟支付 2.0）----
    wxpay_mchid: str = ""  # 商户号
    wxpay_api_key: str = ""  # 支付密钥（回调验签）
    wxpay_notify_url: str = ""  # 服务端回调地址
    # mock 模式：不真实下单/验签，下单即入账（开发联调用）
    wxpay_mock: bool = True

    # ---- 内容安全 ----
    msgseccheck_mock: bool = True  # 开发期不过真实 msgSecCheck（无 AppID 时）

    # ---- 管理后台 ----
    admin_token: str = ""  # 极简 admin 鉴权（独立 token，不走用户 JWT）

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    def validate_for_production(self) -> list[str]:
        """生产环境启动防呆校验，返回错误列表（非空即拒绝启动）。"""
        errors = []
        if self.is_dev:
            return errors
        if self.wx_mock:
            errors.append("wx_mock 禁止在生产环境开启")
        if self.jwt_secret in ("", "change-me-in-production") or len(self.jwt_secret) < 32:
            errors.append("JWT_SECRET 必须配置为 ≥32 字符的强随机串")
        if not self.wx_appid or not self.wx_secret:
            errors.append("WX_APPID / WX_SECRET 未配置")
        if self.wxpay_mock:
            errors.append("wxpay_mock 禁止在生产环境开启")
        if self.msgseccheck_mock:
            errors.append("msgseccheck_mock 禁止在生产环境开启")
        if not self.volc_api_key and not self.zhipu_api_key and not self.deepseek_api_key:
            errors.append("至少配置一个模型厂商 API Key")
        if not self.admin_token or len(self.admin_token) < 16:
            errors.append("ADMIN_TOKEN 必须配置为 ≥16 字符的强随机串")
        if self.local_unlimited:
            errors.append("local_unlimited 仅限本地自用，商业化部署必须关闭")
        return errors


@lru_cache
def get_settings() -> Settings:
    return Settings()
