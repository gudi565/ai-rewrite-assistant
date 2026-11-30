"""认证与积分测试。"""
import pytest


@pytest.mark.asyncio
async def test_login_new_user_gift(client):
    """新用户登录：注册 + 赠 5 次免费。"""
    resp = await client.post("/api/v1/auth/login", json={"code": "newbie"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["token"]
    assert data["user"]["credits_balance"] == 5
    assert data["user"]["free_left"] == 5


@pytest.mark.asyncio
async def test_login_existing_user_no_double_gift(client):
    """老用户重复登录：不重复赠送。"""
    r1 = await client.post("/api/v1/auth/login", json={"code": "repeat"})
    bal1 = r1.json()["user"]["credits_balance"]
    r2 = await client.post("/api/v1/auth/login", json={"code": "repeat"})
    bal2 = r2.json()["user"]["credits_balance"]
    assert bal1 == bal2 == 5  # 不会变成 10


@pytest.mark.asyncio
async def test_me_requires_auth(client):
    resp = await client.get("/api/v1/auth/me")
    assert resp.status_code == 401


@pytest.mark.asyncio
async def test_credits_summary(client, auth_headers):
    resp = await client.get("/api/v1/credits/summary", headers=auth_headers)
    assert resp.status_code == 200
    assert resp.json()["balance"] == 5
    assert resp.json()["expiry"] == "永久有效"
