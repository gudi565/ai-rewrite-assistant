"""pytest 配置：独立测试库 + httpx AsyncClient + 依赖覆盖。

- 用独立 SQLite 文件（test.db），不碰开发库 data/app.db
- 测试前重建表 + 种子数据；每个测试用例共享一个已登录用户 token
- mock 全开：wx_login / wxpay / msgseccheck / dev_free_mode
"""
import os
import sys
from pathlib import Path

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient

# 测试环境变量必须在导入 app 前设置（config 在 import 时读 .env）
os.environ["DATABASE_URL"] = "sqlite:///./data/test.db"
os.environ["WX_MOCK"] = "1"
os.environ["WXPAY_MOCK"] = "1"
os.environ["MSGSECCHECK_MOCK"] = "1"
os.environ["MODEL_DEV_FREE_MODE"] = "1"
os.environ["ADMIN_TOKEN"] = "test-admin-token"
# 强制无模型 Key：让改写在「暂无可用模型」的确定性环境下走失败返还路径，
# 不依赖真实模型（真实模型联调走手动验证，不进单测）
os.environ["VOLC_API_KEY"] = ""
os.environ["ZHIPU_API_KEY"] = ""
os.environ["DEEPSEEK_API_KEY"] = ""

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import get_settings  # noqa: E402
from app.database import Base, SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models import User  # noqa: E402
from app.seed import seed_if_empty  # noqa: E402

get_settings.cache_clear()


@pytest.fixture(scope="session", autouse=True)
def setup_db():
    """会话级：重建测试库 + 种子数据。"""
    test_db = Path("data/test.db")
    for suffix in ("", "-shm", "-wal"):
        p = Path(f"data/test.db{suffix}")
        if p.exists():
            p.unlink()
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        seed_if_empty(db)
    finally:
        db.close()
    yield
    for suffix in ("", "-shm", "-wal"):
        p = Path(f"data/test.db{suffix}")
        if p.exists():
            p.unlink()


@pytest_asyncio.fixture
async def client():
    """每个测试一个 AsyncClient（ASGI 直连，不起真实服务）。"""
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest_asyncio.fixture
async def auth_headers(client):
    """注册并登录一个测试用户，返回带 token 的请求头。"""
    resp = await client.post("/api/v1/auth/login", json={"code": "pytest_user"})
    assert resp.status_code == 200, resp.text
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest_asyncio.fixture
async def second_user_headers(client):
    """第二个用户（权限隔离测试用）。"""
    resp = await client.post("/api/v1/auth/login", json={"code": "pytest_user_b"})
    token = resp.json()["token"]
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture
def db_session():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
