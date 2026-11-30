"""抓取 Adapter 解析逻辑 + 相似度 + 输出解析的纯单元测试（不发网络请求）。"""
import pytest

from app.scraper.base import detect_platform
from app.scraper.toutiao import _extract_json_from_render_data, _html_to_text as tt_html_to_text, normalize_toutiao_url
from app.scraper.wechat import _html_to_text as wx_html_to_text
from app.similarity import similarity
from app.rewrite_service import parse_output


def test_detect_platform():
    assert detect_platform("https://m.toutiao.com/article/123/") == "toutiao"
    assert detect_platform("https://www.toutiao.com/article/123/") == "toutiao"
    assert detect_platform("https://mp.weixin.qq.com/s/abc") == "wechat"
    assert detect_platform("https://example.com/post/1") == "other"


def test_normalize_toutiao_url():
    assert normalize_toutiao_url("https://www.toutiao.com/article/123/") == \
        "https://m.toutiao.com/article/123/"
    # m 域名保持不变
    assert normalize_toutiao_url("https://m.toutiao.com/article/123/") == \
        "https://m.toutiao.com/article/123/"


def test_render_data_parse():
    """RENDER_DATA 是 URL-encoded JSON。"""
    import urllib.parse
    payload = '{"articleInfo": {"title": "测试", "content": "<p>正文</p>"}}'
    encoded = urllib.parse.quote(payload)
    html = f'<html><script id="RENDER_DATA" type="application/json">{encoded}</script></html>'
    data = _extract_json_from_render_data(html)
    assert data is not None
    assert data["articleInfo"]["title"] == "测试"


def test_html_to_text():
    html = "<p>第一段。</p><p>第二段&nbsp;带空格。</p><script>var x=1;</script>"
    text = tt_html_to_text(html)
    assert "第一段。" in text
    assert "第二段" in text
    assert "<p>" not in text
    assert "var x" not in text


def test_similarity_identical_and_different():
    assert similarity("今天天气很好", "今天天气很好") == 1.0
    assert similarity("今天天气很好我们去公园", "量子力学的基本原理") < 0.1
    # 同义改写应低于原文
    s = similarity("冬天喝粥暖胃驱寒", "寒冬时节一碗热粥下肚浑身暖和")
    assert 0 <= s < 0.5


def test_parse_output_standard():
    text = "标题1: 标题甲\n标题2: 标题乙\n标题3: 标题丙\n===正文===\n这是正文内容。"
    titles, body = parse_output(text, 5)
    assert titles == ["标题甲", "标题乙", "标题丙"]
    assert body == "这是正文内容。"


def test_parse_output_limits_title_count():
    text = "标题1: 一\n标题2: 二\n标题3: 三\n标题4: 四\n===正文===\n正文"
    titles, _ = parse_output(text, 2)
    assert len(titles) == 2


def test_parse_output_no_separator_fallback():
    """模型没输出分隔符时，取标题后的剩余作为正文兜底。"""
    text = "标题1: 唯一标题\n这是正文第一行。\n这是正文第二行。"
    titles, body = parse_output(text, 3)
    assert titles == ["唯一标题"]
    assert "正文第一行" in body
