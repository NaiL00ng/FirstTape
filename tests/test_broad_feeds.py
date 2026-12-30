"""Offline boundaries for the daily wide collector. All sites use local fixture bytes."""
import json
from datetime import UTC, datetime, timedelta

import pytest

from src.config import ROOT, load_settings
from src.dedup import select_items
from src.models import Item

NOW = datetime(2026, 12, 25, 1, 53, tzinfo=UTC)


def test_both_markets_have_their_own_wide_feeds():
    us = load_settings(ROOT / "config.yaml").data
    cn = load_settings(ROOT / "config.cn.yaml").data
    assert set(us.get("broad", {})) == {"bis", "wh_facts", "wh_actions", "ustr", "bbc", "bbc_world", "ars_space", "ars_ai", "hn"}
    assert set(cn.get("broad", {})) == {"mofcom", "ndrc", "miit", "hkma", "scmp_economy", "scmp_china",
                                    "scmp_business", "scmp_tech", "zaobao", "paper"}
    assert len(cn["broad"]["paper"]) == 2
    assert us["hn"]["min_points"] == 200 and not cn["hn"]["enabled"]


def test_date_only_feeds_overlap_local_day_without_inventing_time():
    from src.fetchers.broad_parsers import listing
    fr = json.dumps({"results": [{"publication_date": "2026-12-23", "title": "Regulation",
                                   "html_url": "https://unit.test/rule", "abstract": "Fed release"}]})
    ustr = '<li>2026-12-23 <br><a href="/press-releases/2026/doc">New deal</a></li>'
    hk = ('<rss version="2.0"><channel><item><title>Results</title><link>https://unit.test/bills</link>'
          '<pubDate>Thu, 24 Dec 2026 00:00:00 +0800</pubDate></item></channel></rss>')
    items = [listing(key, "https://unit.test/", body.encode())[0]
             for key, body in (("bis", fr), ("ustr", ustr), ("hkma", hk))]
    assert all(i.date_only for i in items)
    assert [i.published.isoformat() for i in items] == [
        "2026-12-23T00:00:00-05:00", "2026-12-23T00:00:00-05:00", "2026-12-24T00:00:00+08:00"]
    assert len(select_items(items, {}, NOW, 24, [], [])) == 3
    assert not select_items(items, {}, NOW, 8, [], [])


@pytest.mark.parametrize("key,path", [
    ("miit", "/xwfb/gxdt/sjdt/art/2026/doc.html"), ("mofcom", "/xwfb/rcxwfb/art/2026/doc.html"),
    ("mofcom", "/xwfb/xwfyrth/art/2026/doc.html"), ("mofcom", "/xwfb/sjfzrfb/art/2026/doc.html"),
])
def test_visible_publication_precedes_republished_metadata(key, path):
    from src.fetchers.broad_parsers import listing, detail
    markup = f'<li><a href="{path}" title="发射公告">发射</a><span>[2026-12-21]</span></li>'
    data = ('<meta name="PubDate" content="2026-12-22 09:32"><div>发布时间：2026-12-21 18:48</div>'
            '<div id="con_con" class="art-con"><p>卫星载荷已进入预定轨道。</p></div>')
    item = listing(key, "https://unit.test/", markup.encode())[0]
    actual = detail(item, data.encode())
    assert actual.published.isoformat() == "2026-12-21T18:48:00+08:00"
    assert not actual.date_only and actual.title == "发射公告" and "预定轨道" in actual.summary


def test_ndrc_detail_uses_published_meta_with_no_visible_clock():
    from src.fetchers.broad_parsers import listing, detail
    page = '<li><a href="./doc.html">油价调整</a><span>2026/12/24</span></li>'
    item = listing("ndrc", "https://unit.test/", page.encode())[0]
    body = '<meta name="PubDate" content="2026-12-24 14:52:19"><div class="TRS_Editor">标准品价格调整。</div>'
    updated = detail(item, body.encode())
    assert updated.published.isoformat() == "2026-12-24T14:52:19+08:00" and "标准品" in updated.summary


def test_ap_uses_posted_timestamp_and_own_detail_only():
    from src.fetchers.broad_parsers import listing, detail
    page = b'<div class="PagePromo" data-posted-date-timestamp="1798146720000"><div class="PagePromo-title"><a href="/article/reg">Trade controls</a></div></div>'
    item = listing("ap", "https://apnews.com/business", page)[0]
    result = detail(item, b'<meta property="article:published_time" content="2026-12-24T21:12:00"><meta name="description" content="Chips subject to new rules.">')
    assert result.summary == "Chips subject to new rules."
    assert result.url == "https://apnews.com/article/reg" and result.published.isoformat() == "2026-12-24T21:12:00+00:00"


@pytest.mark.parametrize("nested", [True, False])
def test_thepaper_excludes_price_roundups_before_fetch(nested):
    from src.fetchers.broad_parsers import listing
    titles = ["牛市早报｜政策", "A股成交额创新低", "早盘开盘", "港股收盘", "大盘集体翻红", "个股飘绿", "芯片厂区停产"]
    data = {"list": [{"pubTimeLong": 1798161656800, "contId": i + 100, "name": t} for i, t in enumerate(titles)]}
    js = {"props": {"pageProps": {"data": {"data": data} if nested else data}}}
    page = f'<script id="__NEXT_DATA__">{json.dumps(js)}</script>'
    items = listing("paper", "https://www.thepaper.cn/list_25434", page.encode())
    assert [(i.title, i.url) for i in items] == [("芯片厂区停产", "https://www.thepaper.cn/newsDetail_forward_106")]


def test_zaobao_decodes_public_inline_data_without_executing_site_code():
    from src.fetchers.broad_parsers import listing
    data = [{"_1": 2, "_3": 4, "_5": 6, "_7": 8, "_9": 10}, "id", 123, "title", "跨境贸易",
            "timestamp", 1798161656, "href", "/finance/china/story20261225-123", "summary", "最新贸易安排"]
    page = f'<script>window.stream.enqueue({json.dumps(json.dumps(data))});</script>'
    row = listing("zaobao", "https://www.zaobao.com.sg/finance/china", page.encode())[0]
    assert row.title == "跨境贸易" and row.summary == "最新贸易安排" and row.published.timestamp() == 1798161656


def test_candidate_balance_same_day_wh_and_canonical_urls():
    from src.fetchers.broad import shortlist
    facts = Item("wh_facts", "Fact Sheet: President Donald J. Trump Protects American Workers from Offshoring",
                 "https://wh.test/fact", NOW)
    action = Item("wh_actions", "Protecting American Workers from Offshoring", "https://wh.test/order", NOW)
    another = Item("wh_actions", "Adjusting coal import duties", "https://wh.test/coal", NOW)
    older = Item("wh_actions", action.title, "https://wh.test/prior", NOW - timedelta(days=1))
    titles = [Item(key, "Trade", f"https://scmp.test/e?utm_source={key}", NOW)
              for key in ["scmp_china", "scmp_business"]]
    rows = shortlist([action, older, another, facts, *titles], 40)
    assert {x.url for x in rows if x.source.startswith("wh")} == {facts.url, another.url, older.url}
    assert len(rows) == 4
    # A single source cannot fill the whole candidate budget, Monday need not stop at 40.
    many = [Item(key, f"Story {i}", f"https://unit.test/{key}/{i}", NOW - timedelta(minutes=i))
            for key in ("bbc", "ap", "bis", "ustr", "ars_ai", "ars_space", "scmp_tech", "mofcom", "ndrc", "miit")
            for i in range(10)]
    for limit in (40, 52):
        items = shortlist(many, limit)
        assert len(items) == limit and len([i for i in items if i.source == "bbc"]) <= 6
        assert all(any(i.source == src for i in items) for src in ("bbc", "ap", "miit"))


def test_fetch_limits_distinct_unseen_details_and_isolates_http_error(monkeypatch, caplog):
    from src.fetchers import broad
    from tests.test_feeds import response

    base = "https://unit.test"
    docs = [{"pubTimeLong": int((NOW - timedelta(minutes=i)).timestamp()) * 1000,
             "contId": i, "name": f"产业文件{i}"} for i in range(1, 20)]
    docs.append(dict(docs[0], name="收盘综述", contId=54))
    payload = json.dumps({"props": {"pageProps": {"data": {"list": docs}}}})
    requested = []

    def get(session, url, **kwargs):
        requested.append(url)
        if url == base + "/blocked":
            return response("not allowed", 403)
        if "list" in url:
            return response(f'<script id="__NEXT_DATA__">{payload}</script>')
        return response('<meta name="description" content="本次政策涉及跨境贸易。">')

    monkeypatch.setattr("requests.Session.get", get)
    monkeypatch.setattr(broad, "sleep", lambda _: None)
    caplog.set_level("INFO")
    feeds = {"paper": [base + "/list1", base + "/list2"], "bbc": base + "/blocked"}
    urls = [base + "/newsDetail_forward_" + str(i) for i in range(1, 20)]
    pool = broad.fetch(feeds, {urls[0]: NOW}, NOW, 26)
    assert (pool.ok, pool.total) == (1, 2)
    assert [u for u in requested if "forward" in u] == urls[1:11]
    assert [x.url for x in pool.items] == urls[1:7]
    assert "HTTP 403" in caplog.text and "not allowed" not in caplog.text


def test_time_budget_and_same_site_detail_guard(monkeypatch, caplog):
    from src.fetchers import broad
    from tests.test_feeds import response

    links = ["https://unrelated.test/press-releases/foreign", "/press-releases/a", "/press-releases/b"]
    html = "".join(f'<li>2026-12-24<a href="{link}">公告</a></li>' for link in links)
    requests = []
    clock = [1.0]

    def get(session, url, **kwargs):
        requests.append(url)
        if url.endswith("/list"):
            return response(html)
        clock[0] += 100
        return response('<meta name="description" content="新规生效">')

    monkeypatch.setattr("requests.Session.get", get)
    monkeypatch.setattr(broad, "monotonic", lambda: clock[0])
    monkeypatch.setattr(broad, "sleep", lambda _: None)
    caplog.set_level("INFO")
    broad.fetch({"ustr": "https://site.test/list"}, {}, NOW, 26)
    assert requests == ["https://site.test/list", "https://site.test/press-releases/a"]
    assert "budget" in caplog.text.lower()


def test_hn_rejects_unsafe_detail_targets_without_connecting(monkeypatch):
    from src.fetchers import broad
    monkeypatch.setattr(broad.socket, "getaddrinfo", lambda *a, **kw: [(2, 1, 6, "", ("127.0.0.1", 443))])
    for url in ("http://public.test/news", "https://user@host.test/", "https://host.test:8443/s",
                "https://localhost/", "https://127.0.0.1/", "https://untrusted.test/news"):
        with pytest.raises(ValueError):
            broad.hn_original(url, broad.monotonic() + 4)


def test_white_house_different_targets_are_not_collapsed():
    from src.fetchers.broad import shortlist
    rows = [Item("wh_actions", "Adjusting Imports of Steel into the United States from " + country,
                 "https://wh.test/" + country, NOW) for country in ("Japan", "China")]
    assert len(shortlist(rows, 40)) == 2


def test_rejects_bad_wide_urls_without_contacting_sources(tmp_path):
    cfg = (ROOT / "config.yaml").read_text(encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text(cfg.replace("https://feeds.bbci.co.uk/", "http://feeds.bbci.co.uk/"), encoding="utf-8")
    with pytest.raises(ValueError, match="broad"):
        load_settings(path)


def test_http_200_without_list_records_is_not_a_healthy_feed(monkeypatch, caplog):
    from src.fetchers import broad
    from tests.test_feeds import response
    monkeypatch.setattr("requests.Session.get", lambda *args, **kwargs: response("<html>Challenge</html>"))
    pool = broad.fetch({"ap": "https://ap.test/business"}, {}, NOW, 26)
    assert pool.ok == 0 and pool.degraded == ["AP Business"] and not pool.items
    assert "HTTP 200" in caplog.text and "no dated records" in caplog.text and "Challenge" not in caplog.text


def test_ustr_labor_cases_filtered_before_details_and_against_body(monkeypatch, caplog):
    from src.fetchers import broad
    from tests.test_feeds import response

    titles = [
        "Mexico’s Review of Alleged Denial of Workers’ Rights at Jugomex",
        "Review of Alleged Denial of Workers' Rights at Javid de Mexico",
        "USTR Invokes Rapid Response Labor Mechanism at Auto Plant",
        "Mexico: Rapid-Response Labor Mechanism Case",
        "Section 301 Investigation of Trade Practices",
        "Tariff action on steel imports",
        "US-Mexico Trade Framework",
        "Industry-wide dispute over dairy market access",
        "Mexico’s Review Requested at a Single Factory",
    ]
    page = "".join(f'<li>2026-12-24<a href="/press-releases/{i}">{t}</a></li>'
                   for i, t in enumerate(titles))
    fetched = []

    def get(session, url, **kwargs):
        if url.endswith("/list"):
            return response(page)
        number = int(url.rsplit("/", 1)[1])
        fetched.append(number)
        body = {6: "The framework also mentions the Rapid Response Labor Mechanism.",
                8: "USTR invoked the Rapid Response Labor Mechanism at the Mexican facility."}
        return response(f'<div class="field--name-body">{body.get(number, "New trade policy.")}</div>')

    caplog.set_level("INFO")
    monkeypatch.setattr("requests.Session.get", get)
    monkeypatch.setattr(broad, "sleep", lambda _: None)
    pool = broad.fetch({"ustr": "https://trade.test/list"}, {}, NOW, 26)
    assert fetched == [4, 5, 6, 7, 8]
    assert [item.title for item in pool.items] == titles[4:8]
    assert pool.ok == 1 and not pool.degraded
    assert "labor_filtered=5" in caplog.text


def test_ustr_only_routine_cases_is_a_successful_empty_list(monkeypatch, caplog):
    from src.fetchers import broad
    from tests.test_feeds import response

    page = """<li>2026-12-24<a href="/press-releases/example">Review of alleged denial of workers&#8217; rights at Factory</a></li>"""
    caplog.set_level("INFO")
    monkeypatch.setattr("requests.Session.get", lambda *a, **kw: response(page))
    pool = broad.fetch({"ustr": "https://trade.test/list"}, {}, NOW, 26)
    assert pool.ok == 1 and not pool.items and not pool.degraded
    assert "details=0/0" in caplog.text and "labor_filtered=1" in caplog.text


@pytest.mark.parametrize("bound", ["_SOURCE_SECONDS", "POOL_SECONDS"])
def test_stalled_io_cannot_hold_core_beyond_either_budget(monkeypatch, bound):
    from threading import Event
    from src.fetchers import broad

    assert (broad._SOURCE_SECONDS, broad.POOL_SECONDS) == (24, 95)
    entered, release, finished = Event(), Event(), Event()

    def blocked(key, *args):
        if key == "bbc":
            entered.set()
            release.wait(timeout=2)
            finished.set()
        return [Item(key, "Story", f"https://{key}.test/item", NOW, "Excerpt")], True, False

    monkeypatch.setattr(broad, bound, 0.3)
    monkeypatch.setattr(broad, "_source", blocked)
    try:
        result = broad.fetch({"bbc": "https://bbc.test/", "bis": "https://bis.test/"}, {}, NOW, 26)
        assert entered.is_set() and not finished.is_set()
        assert result.ok == 1 and result.degraded == ["BBC Business"]
        assert [item.source for item in result.items] == ["bis"]
    finally:
        release.set()
        assert finished.wait(timeout=2)
    assert [item.source for item in result.items] == ["bis"]


def test_hn_does_not_connect_when_dns_uses_up_deadline(monkeypatch):
    from unittest.mock import Mock
    from src.fetchers import broad

    clock = [10.0]

    def slow_lookup(*args, **kwargs):
        clock[0] += 25
        return [(2, 1, 6, "", ("1.1.1.1", 443))]

    connection = Mock(side_effect=AssertionError("unexpected connection"))
    monkeypatch.setattr(broad, "monotonic", lambda: clock[0])
    monkeypatch.setattr(broad.socket, "getaddrinfo", slow_lookup)
    monkeypatch.setattr(broad.urllib3, "HTTPSConnectionPool", connection)
    with pytest.raises(broad.rss.SourceError, match="budget"):
        broad.hn_original("https://original.test/article", 34.0)
    connection.assert_not_called()


def test_world_rss_geo_priority_and_shared_bbc_link_without_losing_original(monkeypatch):
    from src.fetchers import broad
    events = [("Attack on a major shipping route shuts port", "critical?at_medium=RSS&amp;at_campaign=rss")]
    events += [(f"Local news {i}", str(i)) for i in range(8)]
    def fixture(session, url, deadline):
        rows = events if "world" in url else [("Port closed", "critical?at_campaign=business")]
        items = "".join(
            f"<item><title>{title}</title><link>https://www.bbc.co.uk/news/articles/{path}</link>"
            f"<description>Agency issues a statement.</description>"
            f"<pubDate>Thu, 24 Dec 2026 {hour + 10}:00:00 GMT</pubDate></item>"
            for hour, (title, path) in enumerate(rows)
        )
        return f"<rss version='2.0'><channel>{items}</channel></rss>".encode()
    monkeypatch.setattr(broad, "_get", fixture)
    feeds = load_settings(ROOT / "config.yaml").data["broad"]
    assert feeds["bbc_world"] == "https://feeds.bbci.co.uk/news/world/rss.xml"
    urls = {k: feeds[k] for k in ("bbc_world", "bbc")}
    result = broad.fetch(urls, {}, NOW, 26)
    assert (result.ok, result.total) == (2, 2)
    assert result.items[0].source == "bbc_world"
    assert result.items[0].url.endswith("critical?at_medium=RSS&at_campaign=rss")
    assert sum("critical" in i.url for i in result.items) == 1
    assert len(result.items) == 6
    past = {"https://www.bbc.co.uk/news/articles/critical": NOW}
    assert not any("critical" in i.url for i in broad.fetch(urls, past, NOW, 26).items)


@pytest.mark.parametrize("headline", [
    "US launches military strikes on weapons sites", "Cuba strike 'hasn't come out of nowhere'",
    "Oil supply cut off after blockade of major strait", "Government announces export controls on GPUs",
    "重大制裁导致石油断供", "两国武装冲突升级", "央行意外加息并收紧流动性",
])
def test_systemic_news_survives_feed_truncation(headline):
    from src.fetchers.broad import shortlist
    summary = "In the hours before the attack, Cuba had accused the US" if "Cuba strike" in headline else ""
    old = Item("bbc_world", headline, "https://world.test/alert", NOW - timedelta(hours=7), summary)
    fresh = [Item("bbc_world", f"Unrelated news {n}", f"https://world.test/{n}", NOW) for n in range(10)]
    assert shortlist([*fresh, old], 1) == [old]


def test_exclude_local_trivia_but_keep_material_exceptions_and_medical_research():
    from src.fetchers.broad import shortlist
    keep = ["AI detects early signs of bowel cancer", "火箭可复用发动机完成首次飞行",
            "New battery chemistry improves energy storage", "商务部公布新材料出口管制",
            "Retailer closes 350 stores after filing for bankruptcy"]
    discard = ["Paris BHV department store closes after 170 years", "How I built my Hackintosh",
               "Benchmarking my laptop", "圣诞节各地风俗盘点", "巴黎BHV百货关门", "黑苹果装机教程", "单机跑分对比"]
    rows = [Item("bbc", t, f"https://test.example/{i}", NOW) for i, t in enumerate(discard + keep)]
    assert {s.title for s in shortlist(rows, 40)} == set(keep)


def test_legacy_wide_feed_key_is_readable_but_ambiguous_dual_config_fails(tmp_path):
    cfg = (ROOT / "config.yaml").read_text(encoding="utf-8")
    path = tmp_path / "old.yaml"
    path.write_text(cfg.replace("\nbroad:", "\np2:"), encoding="utf-8")
    assert "bbc_world" in load_settings(path).data["broad"]
    path.write_text(cfg + "\np2: {}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="broad"):
        load_settings(path)


def test_frontier_research_remains_eligible_beyond_newest_six():
    from src.fetchers.broad import shortlist
    research = Item("bbc_world", "AI detects early signs of bowel cancer", "https://lab.test/", NOW)
    newer = [Item("bbc_world", f"Local news {i}", f"https://example.org/{i}", NOW + timedelta(minutes=i))
             for i in range(8)]
    assert research in shortlist([*newer, research], 6)


@pytest.mark.parametrize(("kind", "path"), [
    ("mofcom", "/xwfb/rcxwfb/art/2026/doc.html"), ("miit", "/xwfb/gxdt/sjdt/art/2026/doc.html"),
    ("ndrc", "/xwdt/2026/doc.html"),
])
def test_ministry_listing_allows_slow_headers_without_extending_detail_budget(monkeypatch, caplog, kind, path):
    from src.fetchers import broad
    from tests.test_feeds import response

    calls = []
    now = [100.]

    def get(session, url, **kwargs):
        calls.append(kwargs["timeout"])
        assert not kwargs["allow_redirects"]
        if url.endswith("/list"):
            now[0] += 10
            return response(f'<li><a href="{path}">新规</a><span>[2026-12-24]</span></li>')
        now[0] += 1
        return response('<meta name="description" content="新规公布。">')

    caplog.set_level("INFO")
    monkeypatch.setattr("requests.Session.get", get)
    monkeypatch.setattr(broad, "monotonic", lambda: now[0])
    pool = broad.fetch({kind: "https://site.test/list"}, {}, NOW, 26)
    assert pool.ok == 1 and len(calls) == 2
    assert 10 <= calls[0][1] <= 12 and sum(calls[0]) <= 24
    assert calls[1][1] <= 8 and sum(calls[1]) <= 14
    assert "list_elapsed=10.00s" in caplog.text and "elapsed=11.00s" in caplog.text


@pytest.mark.parametrize(("per_source", "global_seconds"), [(24, 95), (24, 7)])
def test_ministry_list_cannot_outlive_the_source_or_pool_deadline(monkeypatch, per_source, global_seconds):
    from src.fetchers import broad
    from tests.test_feeds import response

    clock, calls = [0.0], []

    def slow(session, url, **kwargs):
        calls.append(kwargs["timeout"])
        clock[0] += min(per_source, global_seconds) + .1
        return response('<li><a href="/xwfb/rcxwfb/art/doc.html">新规</a><span>2026-12-24</span></li>')

    monkeypatch.setattr("requests.Session.get", slow)
    monkeypatch.setattr(broad, "POOL_SECONDS", global_seconds)
    monkeypatch.setattr(broad, "monotonic", lambda: clock[0])
    pool = broad.fetch({"mofcom": "https://site.test/list"}, {}, NOW, 26)
    assert len(calls) == 1 and sum(calls[0]) <= min(per_source, global_seconds)
    assert not pool.items and pool.ok == 0 and pool.degraded == ["商务部"]
