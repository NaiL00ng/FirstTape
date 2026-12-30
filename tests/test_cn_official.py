import json
from datetime import UTC, datetime
from zoneinfo import ZoneInfo

import pytest
import requests

from src.fetchers import cn_official
from src.models import Item

from tests.test_feeds import Session, response


PBC = {"kind": "pbc", "name": "中国人民银行新闻", "priority": 80,
       "url": "https://www.pbc.gov.cn/goutongjiaoliu/113456/113469/index.html"}
CSRC = {"kind": "csrc", "name": "中国证监会要闻", "priority": 80,
        "url": "https://www.csrc.gov.cn/searchList/test?_isJson=true"}
NBS = {"kind": "nbs", "name": "国家统计局最新发布", "priority": 80,
       "url": "https://www.stats.gov.cn/sj/zxfb/"}
SHANGHAI = ZoneInfo("Asia/Shanghai")


def test_pbc_pairs_the_full_headline_with_its_own_publication_day():
    html = """<meta charset="utf-8"><table>
        <tr><td><font class="newslist_style"><a href="/news/no-date/">没有日期</a></font></td></tr>
        <tr><td><font class="newslist_style"><a href="/goutongjiaoliu/full/index.html"
        title="2026-11-01 以来的政策进展">2026-11-01 以来...</a></font>
        <span class="hui12">2026-12-08</span></td></tr></table>"""
    items, warnings = cn_official.fetch(Session([response(html)]), [PBC], 5)

    assert warnings == []
    assert [(i.source, i.title, i.url, i.published, i.date_only, i.priority) for i in items] == [
        ("中国人民银行新闻", "2026-11-01 以来的政策进展",
         "https://www.pbc.gov.cn/goutongjiaoliu/full/index.html",
         datetime(2026, 12, 8, tzinfo=SHANGHAI), True, 80)]
    assert items[0].published.tzinfo == SHANGHAI


def test_nbs_returns_one_official_article_for_desktop_and_mobile_links():
    html = """<meta charset="utf-8"><ul><li>
        <a class="pc_1600" href="./202612/t20261209_1966050.html" title="居民消费价格同比上涨">居民消费价格...</a>
        <a class="pchide" href="./202612/t20261209_1966050.html" title="居民消费价格同比上涨">居民消费价格...</a>
        <span>2026-12-09</span></li>
        <li><a href="https://other.test/t1.html" title="站外页面">更多内容</a>
        <span>2026-12-08</span></li></ul>"""
    items, warnings = cn_official.fetch(Session([response(html)]), [NBS], 5)

    assert warnings == []
    assert [(i.title, i.url, i.published, i.date_only) for i in items] == [
        ("居民消费价格同比上涨", "https://www.stats.gov.cn/sj/zxfb/202612/t20261209_1966050.html",
         datetime(2026, 12, 8, 16, tzinfo=UTC), True)]


def test_csrc_keeps_the_official_link_publication_clock_and_content():
    doc = {"data": {"results": [
        {"title": "<em>证监会</em>发布新规", "url": "//www.csrc.gov.cn/csrc/c100028/c123/content.shtml",
         "publishedTimeStr": "2026-12-06 17:30:47", "content": "新规于下月起实施。"},
        None, {"title": "未注明日期", "url": "/misc", "publishedTimeStr": "待定"},
    ]}}
    items, warnings = cn_official.fetch(Session([response(json.dumps(doc))]), [CSRC], 5)

    assert warnings == []
    assert [(i.url, i.published, i.date_only, i.summary) for i in items] == [
        ("https://www.csrc.gov.cn/csrc/c100028/c123/content.shtml",
         datetime(2026, 12, 6, 9, 30, 47, tzinfo=UTC), False, "新规于下月起实施。")]
    assert "证监会" in items[0].title and "<em>" not in items[0].title


@pytest.mark.parametrize(("failed", "body", "status"), [
    (PBC, "service unavailable", 503),
    (CSRC, '{"data":{"unexpected":[]}}', 200),
    (NBS, "<html>栏目正在调整</html>", 200),
])
def test_unavailable_or_redesigned_source_warns_and_continues(failed, body, status, caplog):
    good = {"data": {"results": [{"title": "后续来源", "url": "/release",
                                  "publishedTimeStr": "2026-12-08 09:20:00"}]}}
    session = Session([response(body, status), response(json.dumps(good))])
    items, warnings = cn_official.fetch(session, [failed, CSRC], 5)

    assert [i.title for i in items] == ["后续来源"]
    assert len(warnings) == 1 and failed["name"] in warnings[0]
    assert failed["name"] in caplog.text


def official_item(feed=NBS, key="t20261228_1966164.html", summary=""):
    return Item(feed["name"], "GDP最终核实", feed["url"].rsplit("/", 1)[0] + "/" + key,
                datetime(2026, 12, 28, tzinfo=SHANGHAI), summary, feed["priority"], True)


def test_only_empty_shortlisted_official_items_get_a_bounded_source_excerpt(monkeypatch):
    nbs, pbc = official_item(), official_item(PBC, "index.html")
    csrc = official_item(CSRC, "content.shtml", "已有正文。")
    html = {
        nbs.url: """<p>栏目导航</p><div class="txt-content"><p>经最终核实，2025年，
            GDP现价总量为<span>1400</span><span>573</span>亿元。</p>
            <p>按不变价格计算，比上年增长<span>5.0</span>%。</p><script>脚本噪音</script>
            <table><tr><td><p>明细表格</p></td></tr></table></div>""",
        pbc.url: '<div id="zoom"><p>货币政策委员会召开例会。</p><p>' + '政策' * 600 + '</p></div>',
    }
    calls = []

    def get(session, url, **kwargs):
        calls.append(url)
        assert session.max_redirects == 0 or kwargs.get("allow_redirects") is False
        assert session.headers["User-Agent"] == "test-agent"
        assert kwargs["stream"] and 0 < kwargs["timeout"] <= 5
        return response(html[url])

    monkeypatch.setattr(requests.Session, "get", get)
    edits = cn_official.enrich([nbs, pbc, csrc], [NBS, PBC, CSRC], "test-agent", 20)
    assert sorted(calls) == sorted(html)
    assert [i.url for i in edits] == [nbs.url, pbc.url, csrc.url]
    assert "1400573亿元" in edits[0].summary and "比上年增长5.0%" in edits[0].summary
    assert not any(w in edits[0].summary for w in ("栏目导航", "脚本噪音", "明细表格"))
    assert edits[1].summary.startswith("货币政策委员会") and len(edits[1].summary) <= 600
    assert edits[2] == csrc and nbs.summary == pbc.summary == ""


@pytest.mark.parametrize("failure", ["timeout", "empty", "oversize", "unavailable"])
def test_failed_official_detail_keeps_title_and_does_not_leak_or_abort(monkeypatch, failure, caplog):
    items = [official_item(), official_item(key="t2.html")]

    def get(_, url, **kwargs):
        if url == items[1].url:
            return response('<div class="txt-content"><p>第二份公告正文。</p></div>')
        if failure == "timeout":
            raise requests.ReadTimeout("secret-not-for-logs")
        if failure == "oversize":
            return response('<div class="txt-content"><p>超过限制。</p></div>' + "x" * (2 * 1024 * 1024 + 1))
        return response("<p>secret-not-for-logs</p>", 503 if failure == "unavailable" else 200)

    monkeypatch.setattr(requests.Session, "get", get)
    result = cn_official.enrich(items, [NBS], "agent", 20)
    assert result[0] == items[0] and result[1].summary == "第二份公告正文。"
    assert "secret-not-for-logs" not in caplog.text and "nbs" in caplog.text


def test_detail_requests_are_capped_and_cannot_follow_foreign_urls(monkeypatch):
    from dataclasses import replace
    sample = official_item()
    foreign = [replace(sample, url=url) for url in (
        "https://www.stats.gov.cn.example.org/t.html", "https://@www.stats.gov.cn/t.html",
        "http://www.stats.gov.cn/t.html", "https://www.pbc.gov.cn/t.html")]
    docs = [official_item(key=f"t{n}.html") for n in range(12)]
    calls = []

    def get(_, url, **kwargs):
        calls.append(url)
        return response('<div class="txt-content"><p>正文。</p></div>')

    monkeypatch.setattr(requests.Session, "get", get)
    result = cn_official.enrich(foreign + docs, [NBS], "agent", 20)
    assert calls == [i.url for i in docs[:6]]
    assert sum(bool(i.summary) for i in result) == 6


def test_slow_official_details_cannot_hold_call_one_or_mutate_a_returned_story(monkeypatch):
    from threading import Event
    entered, release, done = Event(), Event(), Event()

    def stuck(*args, **kwargs):
        entered.set()
        release.wait(2)
        done.set()
        return response('<div class="txt-content"><p>迟到的正文。</p></div>')

    monkeypatch.setattr(requests.Session, "get", stuck)
    items = [official_item()]
    try:
        result = cn_official.enrich(items, [NBS], "agent", .3)
        assert entered.is_set() and not done.is_set()
    finally:
        release.set()
    assert done.wait(2)
    assert result == items and not result[0].summary


def test_nbs_wrapper_paragraph_does_not_repeat_content_or_include_an_appendix():
    # The GDP release puts all paragraphs inside a stray outer <p>.
    body = """<div class="txt-content"><p><p>核实结果如下。</p><p>总量为1400573亿元。</p>
    <p>按不变价格计算增长5.0%。</p><p>附件：核算说明</p><p>附录其他年份。</p></p></div>"""
    assert cn_official._excerpt(body.encode(), ".txt-content") == (
        "核实结果如下。 总量为1400573亿元。 按不变价格计算增长5.0%。")
