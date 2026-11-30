"""素材（手动粘贴兜底 + 权限隔离 + 抓取日志）测试。"""
import pytest

CONTENT = "这是一段用于测试的正文内容，长度超过五十字以满足手动粘贴接口的最低字数要求。" * 2


@pytest.mark.asyncio
async def test_manual_material_ok(client, auth_headers):
    resp = await client.post(
        "/api/v1/materials/manual",
        json={"title": "测试标题", "content": CONTENT},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fetch_mode"] == "manual"
    assert data["word_count"] == len(CONTENT)
    assert data["material_id"] > 0


@pytest.mark.asyncio
async def test_manual_material_too_short(client, auth_headers):
    resp = await client.post(
        "/api/v1/materials/manual",
        json={"title": "短", "content": "太短"},
        headers=auth_headers,
    )
    assert resp.status_code == 422  # pydantic 校验 min_length=50


@pytest.mark.asyncio
async def test_material_isolation(client, auth_headers, second_user_headers):
    """素材仅本人可见：用户 B 不能读用户 A 的素材。"""
    r = await client.post(
        "/api/v1/materials/manual",
        json={"title": "A的素材", "content": CONTENT},
        headers=auth_headers,
    )
    mid = r.json()["material_id"]

    resp = await client.get(f"/api/v1/materials/{mid}", headers=second_user_headers)
    assert resp.status_code == 404  # 不暴露存在性


@pytest.mark.asyncio
async def test_extract_invalid_url_logs_failure(client, auth_headers):
    """抓取失败：返回 manual_needed 且记 fetch_logs（成功率指标数据源）。"""
    resp = await client.post(
        "/api/v1/extract",
        json={"url": "https://mp.weixin.qq.com/s/definitely_not_exist_12345"},
        headers=auth_headers,
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["fetch_mode"] == "manual_needed"
    assert data["material_id"] == 0
    assert data["reason"]

    # 管理后台能看到这条失败记录
    admin = await client.get("/api/v1/admin/metrics", headers={"Authorization": "Bearer test-admin-token"})
    stats = admin.json()["fetch_stats_24h"]
    assert "wechat" in stats
    assert stats["wechat"]["fail"] >= 1
