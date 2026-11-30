"""改写链路测试：扣费-失败返还-缓存命中-权限隔离。

无真实模型 Key 时改写会 failed（「暂无可用模型」），正好覆盖失败返还路径；
缓存命中与权限隔离用直接构造 done job 的方式验证。
"""
import pytest
from datetime import datetime, timedelta

from app.models import Material, RewriteJob
from app.rewrite_service import make_cache_key

CONTENT = "冬日早晨，一碗热粥最能暖胃驱寒。小米红枣枸杞同煮，大火烧开转小火慢熬四十分钟，浓稠香甜。" * 3


async def _make_material(client, headers) -> int:
    r = await client.post(
        "/api/v1/materials/manual",
        json={"title": "冬日暖粥", "content": CONTENT},
        headers=headers,
    )
    return r.json()["material_id"]


@pytest.mark.asyncio
async def test_rewrite_fail_and_refund(client, auth_headers, db_session):
    """无可用模型时：扣 1 次 → 后台执行 → failed → 自动返还（余额不变）。"""
    import asyncio

    mid = await _make_material(client, auth_headers)
    before = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]

    r = await client.post(
        "/api/v1/rewrite",
        json={"material_id": mid, "style": "toutiao", "depth": "deep", "tier": "standard", "title_count": 3},
        headers=auth_headers,
    )
    assert r.status_code == 200
    job_id = r.json()["job_id"]

    # 异步执行：轮询直至 done/failed
    job = None
    for _ in range(40):
        await asyncio.sleep(0.5)
        job = (await client.get(f"/api/v1/rewrite/{job_id}", headers=auth_headers)).json()
        if job["status"] in ("done", "failed"):
            break
    assert job is not None and job["status"] in ("done", "failed")
    after = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]

    if job["status"] == "failed":
        assert after == before, "失败必须返还次数"
        assert job["error_msg"]
    else:
        # 有真实 Key 时也可能成功
        assert after == before - 1
        assert job["titles"] and job["content"]
        assert job["similarity"] is not None


@pytest.mark.asyncio
async def test_rewrite_insufficient_credits(client, db_session):
    """余额不足：新用户 5 次用完后再改写应 400。"""
    # 注册一个只有 5 次的用户并买光（这里直接把余额改 0 模拟）
    r = await client.post("/api/v1/auth/login", json={"code": "poor_user"})
    token = r.json()["token"]
    headers = {"Authorization": f"Bearer {token}"}
    user_id = r.json()["user"]["id"]

    from app.models import User
    u = db_session.get(User, user_id)
    u.credits_balance = 0
    db_session.commit()

    mid = await _make_material(client, headers)
    resp = await client.post(
        "/api/v1/rewrite",
        json={"material_id": mid, "style": "gzh", "tier": "standard"},
        headers=headers,
    )
    assert resp.status_code == 400
    assert "次数不足" in resp.json()["detail"]


@pytest.mark.asyncio
async def test_rewrite_cache_hit_no_charge(client, auth_headers, db_session):
    """缓存命中：同素材+同风格+同档位 24h 内不扣费直接返回旧 job。"""
    mid = await _make_material(client, auth_headers)
    user_id = int(auth_headers and 1)  # 占位，下面从 token 解析

    # 直接构造一个 done job（绕过真实模型调用）
    from app.models import User
    import jwt as pyjwt
    from app.config import get_settings
    token = auth_headers["Authorization"].split()[1]
    uid = int(pyjwt.decode(token, get_settings().jwt_secret, algorithms=["HS256"])["sub"])

    cache_key = make_cache_key(uid, mid, "xhs", "deep", "standard")
    job = RewriteJob(
        job_no="rw_test_cache_001",
        user_id=uid,
        material_id=mid,
        style="xhs",
        depth="deep",
        tier="standard",
        status="done",
        titles='["缓存标题1","缓存标题2"]',
        content="这是缓存的改写正文",
        similarity=0.1,
        cache_key=cache_key,
        finished_at=datetime.now(),
    )
    db_session.add(job)
    db_session.commit()

    before = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]
    r = await client.post(
        "/api/v1/rewrite",
        json={"material_id": mid, "style": "xhs", "depth": "deep", "tier": "standard"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    data = r.json()
    assert data["cached"] is True
    assert data["cost_credits"] == 0
    after = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]
    assert after == before, "缓存命中不得扣费"


@pytest.mark.asyncio
async def test_rewrite_job_isolation(client, auth_headers, second_user_headers, db_session):
    """改写任务仅本人可见：用户 B 不能查用户 A 的 job。"""
    mid = await _make_material(client, auth_headers)
    r = await client.post(
        "/api/v1/rewrite",
        json={"material_id": mid, "style": "toutiao", "tier": "standard"},
        headers=auth_headers,
    )
    job_id = r.json()["job_id"]

    resp = await client.get(f"/api/v1/rewrite/{job_id}", headers=second_user_headers)
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_rewrite_invalid_style(client, auth_headers):
    mid = await _make_material(client, auth_headers)
    resp = await client.post(
        "/api/v1/rewrite",
        json={"material_id": mid, "style": "invalid_style", "tier": "standard"},
        headers=auth_headers,
    )
    assert resp.status_code == 422
