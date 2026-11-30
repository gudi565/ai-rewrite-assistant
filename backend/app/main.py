"""应用入口：注册路由、启动时建表 + 种子数据 + 定时任务 + 生产配置防呆。"""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.routers import (
    admin_router,
    auth_router,
    credits_router,
    hotboard_router,
    materials_router,
    payment_router,
    rewrite_router,
    settings_router,
)
from app.scheduler import shutdown_scheduler, start_scheduler
from app.seed import seed_if_empty

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    config_errors = settings.validate_for_production()
    if config_errors:
        raise RuntimeError("生产配置校验失败: " + "; ".join(config_errors))
    # M1 阶段直接 create_all（单进程启动）；M2 起引入 alembic 迁移
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_if_empty(db)
        # 从 DB 重建当日模型成本（内存账本重启清零，日预算控制需恢复）
        from app.llm import rebuild_daily_cost_from_db

        rebuild_daily_cost_from_db(db)
    finally:
        db.close()
    logging.info("database_url resolved: %s", settings.database_url)
    start_scheduler()
    yield
    shutdown_scheduler()


app = FastAPI(title="AI 改写助手", version="0.1.0", lifespan=lifespan)

# Web 版（H5）：同源部署时无需 CORS；独立域名部署网页版时收紧 allow_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"] if settings.is_dev else [],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router.router)
app.include_router(credits_router.router)
app.include_router(materials_router.router)
app.include_router(rewrite_router.router)
app.include_router(hotboard_router.router)
app.include_router(payment_router.router)
app.include_router(admin_router.router)
app.include_router(settings_router.router)

# 网页版托管：/web 静态目录（单文件 H5，浏览器直接访问 http://127.0.0.1:8300/web/）
_web_dir = Path(__file__).parent / "static" / "web"
if _web_dir.exists():
    app.mount("/web", StaticFiles(directory=_web_dir, html=True), name="web")


@app.get("/health")
def health():
    return {"status": "ok"}
