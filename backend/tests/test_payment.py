"""支付与订单测试：下单 / mock 对账入账 / 幂等 / 权限隔离。"""
import pytest


@pytest.mark.asyncio
async def test_products_list(client, auth_headers):
    resp = await client.get("/api/v1/products", headers=auth_headers)
    assert resp.status_code == 200
    products = resp.json()["list"]
    assert len(products) == 3
    skus = {p["sku"] for p in products}
    assert skus == {"pack_30", "pack_150", "pack_500"}
    # iOS 加价约 10%
    for p in products:
        assert p["ios_price_cents"] > p["price_cents"]


@pytest.mark.asyncio
async def test_order_create_and_settle(client, auth_headers):
    """下单 → mock 对账 → 入账 30 次，余额增加。"""
    before = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]

    r = await client.post(
        "/api/v1/orders",
        json={"product_sku": "pack_30", "platform": "android"},
        headers=auth_headers,
    )
    assert r.status_code == 200
    otn = r.json()["out_trade_no"]
    assert r.json()["vp_params"]["mode"] == "mock"

    # mock 对账直接入账
    q = await client.post(f"/api/v1/orders/{otn}/query", headers=auth_headers)
    assert q.json()["status"] == "paid"

    after = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]
    assert after == before + 30


@pytest.mark.asyncio
async def test_order_settle_idempotent(client, auth_headers):
    """重复对账不重复入账（幂等）。"""
    r = await client.post(
        "/api/v1/orders",
        json={"product_sku": "pack_150", "platform": "android"},
        headers=auth_headers,
    )
    otn = r.json()["out_trade_no"]

    await client.post(f"/api/v1/orders/{otn}/query", headers=auth_headers)
    mid = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]

    # 再次对账：余额不变
    await client.post(f"/api/v1/orders/{otn}/query", headers=auth_headers)
    after = (await client.get("/api/v1/credits/summary", headers=auth_headers)).json()["balance"]
    assert after == mid


@pytest.mark.asyncio
async def test_order_invalid_sku(client, auth_headers):
    resp = await client.post(
        "/api/v1/orders",
        json={"product_sku": "pack_99999", "platform": "android"},
        headers=auth_headers,
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_order_isolation(client, auth_headers, second_user_headers):
    """订单仅本人可查：用户 B 不能对用户 A 的订单对账。"""
    r = await client.post(
        "/api/v1/orders",
        json={"product_sku": "pack_30", "platform": "android"},
        headers=auth_headers,
    )
    otn = r.json()["out_trade_no"]

    resp = await client.post(f"/api/v1/orders/{otn}/query", headers=second_user_headers)
    assert resp.status_code == 404
