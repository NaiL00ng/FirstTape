"""Weekly news tests use only local XML, HTML and JSON responses."""

from datetime import UTC, datetime, timedelta
import json

import pytest
import requests

from src.fetchers import cn_official, rss
from src.weekly import news

NOW = datetime(2026, 12, 20, 21, tzinfo=UTC)


def feed(*items: tuple[str, str, str]) -> bytes:
    parts = [f"<item><title>Story {i}</title><link>{link}</link>"
             f"<pubDate>{stamp} GMT</pubDate><description><![CDATA[{summary}]]></description></item>"
             for i, (link, stamp, summary) in enumerate(items)]
    return ('<rss version="2.0"><channel>' + "".join(parts) + "</channel></rss>").encode()


@pytest.fixture
def responses(monkeypatch):
    pages = {}

    def read(session, url, timeout, **kwargs):
        if url not in pages:
            raise requests.Timeout("not for logs")
        return pages[url]

    def offline(*args, **kwargs):
        pytest.fail("Weekly news tests must never contact a live source")

    monkeypatch.setattr(requests.Session, "request", offline)
    monkeypatch.setattr(rss, "read_bytes", read)
    monkeypatch.setattr(cn_official, "read_bytes", read)
    return pages


def test_rolling_week_cross_bucket_dedup_and_depth_states(responses):
    original = "https://example.org/new?utm_source=rss#section"
    stamp = "Sat, 19 Dec 2026 00:00:00"
    responses["https://www.federalreserve.gov/feeds/press_all.xml"] = feed(
        (original, stamp, "<b>Actual result</b><script>bad()</script>"),
        ("https://example.org/old", "Sun, 13 Dec 2026 20:59:59", "outside"),
        ("https://example.org/later", "Sun, 20 Dec 2026 21:00:01", "future"),
        ("https://example.org/seen?utm_campaign=test", stamp, "last issue"),
        ("https://example.org/edge", "Sun, 13 Dec 2026 21:00:00", "cutoff"),
    )
    responses["https://openai.com/news/rss.xml"] = feed(
        ("https://EXAMPLE.org/new", stamp, "duplicate"))
    responses["https://newsletter.semianalysis.com/feed"] = feed(
        ("https://example.org/seen#2", stamp, "already published"))
    responses["https://www.pekingnology.com/feed"] = feed(
        ("https://example.org/outdated", "Sat, 12 Dec 2026 00:00:00", "old"))
    seen = {"https://example.org/seen"}
    result = news.load_news(NOW, seen)
    assert seen == {"https://example.org/seen"}
    assert [group["name"] for group in result["news"]] == [
        "宏观与央行", "美股与科技算力", "中国与港股政策与产业", "债市、汇率与大宗商品", "地缘、监管与市场异动快讯"]
    items = [item for group in result["news"] for item in group["items"]]
    assert [i["url"] for i in items] == [original, "https://example.org/edge"]
    assert items[0]["summary"] == "Actual result"
    assert [d["status"] for d in result["depth"]] == ["seen", "failed", "ok", "failed", "failed"]
    assert result["coverage"]["Pekingnology"] == 0
    assert result["coverage"]["SpotGamma"] is None
    assert "not for logs" not in str(result)


def test_source_diversity_bounded_news_and_three_per_column(responses):
    stamp = "Thu, 17 Dec 2026 00:00:00"
    batch = [(f"https://example.org/story/{n}", stamp, "A " * 1500) for n in range(12)]
    responses["https://openai.com/news/rss.xml"] = feed(*batch)
    responses["https://blogs.nvidia.com/feed/"] = feed(("https://example.org/gpu", stamp, "HBM"))
    responses["https://newsletter.semianalysis.com/feed"] = feed(
        *((f"https://example.org/depth/{n}", stamp, "Mechanism") for n in range(9)))
    result = news.load_news(NOW, set())
    items = result["news"][1]["items"]
    assert len(items) == 6 and items[1]["url"] == "https://example.org/gpu"
    assert max(len(i["summary"]) for i in items) <= 600
    depth = result["depth"][0]["items"]
    assert len(depth) == 3 and len({i["id"] for i in items + depth}) == 9
    assert result["coverage"]["SemiAnalysis"] == 9


@pytest.mark.parametrize("title", [
    "Treasury Sanctions Corruption-Fueled Bahamian Drug Trafficking Network",
    "OFAC designates cartel leaders for fentanyl trafficking",
    "Federal Reserve Board issues enforcement action with former employee of Heritage State Bank",
    "Fed bars former community bank executive from banking",
    "Mark your calendar: The 13th China and Globalization Forum",
    "Register now for a webinar on interest rates",
    "2026年第3季在香港發行的支付卡的統計資料",
    "储值支付工具持牌人所发行的储值支付工具计划的统计资料",
    "Monthly statistics on credit card spending and payments",
    "社区银行前高管被终身禁止从业",
])
def test_noise_never_reaches_summaries_or_model(responses, monkeypatch, title):
    row = news.Item("Pekingnology", title, "https://example.org/item", NOW, "AI investment, treasury yields")
    monkeypatch.setattr(news, "_fetch", lambda session, feed:
                        ([row] if feed["name"] == "Pekingnology" else [], []))
    monkeypatch.setattr(news, "_summary", lambda *_: pytest.fail("filtered content reached enrichment"))
    result = news.load_news(NOW, set())
    assert result["coverage"]["Pekingnology"] == 1
    assert result["depth"][2] == {"name": "Pekingnology", "status": "filtered", "items": []}


def test_priority_then_dedup_then_source_cap(responses, monkeypatch):
    headlines = [
        "New office", "Mark your calendar: Semiconductor forum", "Industry notes",
        "AI semiconductor capex", "Bank reserve liquidity", "US Treasury yield curve",
        "Cross-border capital requirements",
    ]
    sample = [news.Item("Pekingnology", t, f"https://example.org/{n}", NOW) for n, t in enumerate(headlines)]
    monkeypatch.setattr(news, "_fetch", lambda _, f:
                        ([*sample, sample[-1]] if f["name"] == "Pekingnology" else [], []))
    picked = news.load_news(NOW, {"https://example.org/4"})["depth"][2]["items"]
    assert {i["title"] for i in picked} == {headlines[n] for n in (3, 5, 6)}


def test_market_wide_regulation_survives_noise_filter(responses, monkeypatch):
    rows = [news.Item("美国财政部", title, f"https://example.org/{i}", NOW) for i, title in enumerate([
        "Treasury sanctions major oil shipping fleet and refinery exports",
        "OFAC sanctions drug traffickers",
        "New capital rule for credit card issuers",
        "跨境支付新规调整银行资本要求",
    ])]
    monkeypatch.setattr(news, "_fetch", lambda _, f: (rows if f["name"] == "美国财政部" else [], []))
    result = news.load_news(NOW, set())
    assert {i["title"] for i in result["news"][-1]["items"]} == {rows[i].title for i in (0, 2, 3)}


def test_hkma_and_treasury_original_documents(responses):
    link = "https://www.hkma.gov.hk/gb_chi/news-and-media/press-releases/2026/12/20261218-6/"
    responses["https://api.hkma.gov.hk/public/press-releases?lang=sc"] = json.dumps({
        "result": {"records": [{"title": "支付统计", "date": "2026-12-18", "link": link},
                               {"title": "拒绝", "date": "2026-12-19", "link": "https://other.dev/"}]}
    }).encode()
    responses[link] = '<div class="template-content-area"><p>本季交易量增加。</p></div>'.encode()
    base = "https://www.treasurydirect.gov"
    detail = f"{base}/instit/annceresult/press/preanre/2026/R_20261217_"
    responses[f"{base}/TA_WS/securities/auctioned/rss"] = feed(*[
        (f"{base}/auctions/auction-results/", "Thu, 17 Dec 2026 16:33:37",
         f'Term: {n} weeks<br/>High Rate: 4.2%<a href="{detail}{n}.pdf">PDF</a>') for n in (1, 2)])
    result = news.load_news(NOW, set())
    hk = result["news"][2]["items"]
    assert len(hk) == 1 and hk[0]["summary"] == "本季交易量增加。"
    assert hk[0]["date"] == "2026-12-18"
    bonds = result["news"][3]["items"]
    assert {i["url"] for i in bonds} == {f"{detail}1.pdf", f"{detail}2.pdf"}
    assert all("4.2%" in i["summary"] and "<" not in i["summary"] for i in bonds)


def test_partial_sources_do_not_invent_content(responses):
    responses["https://www.pekingnology.com/feed"] = feed(
        ("https://www.pekingnology.com/p/old", "Thu, 01 Jan 2026 00:00:00", "Too old"))
    responses["https://www.cftc.gov/RSS/RSSGP/rssgp.xml"] = feed(
        ("https://www.cftc.gov/PressRoom/PressReleases/a", "Fri, 18 Dec 2026 12:00:00", ""))
    responses["https://api.hkma.gov.hk/public/press-releases?lang=sc"] = b"<html>Blocked</html>"
    result = news.load_news(NOW, set())
    assert result["coverage"]["香港金管局"] is None
    assert result["depth"][2]["items"] == []
    assert result["depth"][2]["status"] == "ok"
    assert result["coverage"]["Pekingnology"] == 0
    assert any("Pekingnology" in w and "2026-01-01" in w for w in result["warnings"])
    assert result["news"][3]["items"][0]["summary"] == ""
    assert any("CFTC" in w and "仅有标题" in w for w in result["warnings"])


def test_youtube_non_shorts_and_promotion_cleanup(responses):
    stamp = "Thu, 17 Dec 2026 00:00:00"
    url = "https://www.youtube.com/feeds/videos.xml?channel_id=UCRa4yF0KVctjFkaKWAKvopg"
    responses[url] = feed(
        ("https://www.youtube.com/shorts/x", stamp, "Short"),
        ("https://www.youtube.com/watch?v=main", stamp,
         "Options liquidity. Start SpotGamma Alpha at 50% off. https://example.com/offer"))
    group = news.load_news(NOW, set())["depth"][-1]
    assert group["status"] == "ok" and len(group["items"]) == 1
    assert group["items"][0]["summary"] == "Options liquidity."


def test_utc_cutoff_rejects_naive_time(responses):
    with pytest.raises(ValueError, match="timezone-aware"):
        news.load_news(NOW.replace(tzinfo=None), set())


def test_broad_policy_is_not_dropped_just_for_the_word_fentanyl():
    headline = "Cross-border tariffs change after fentanyl negotiations"
    policy = news.Item("美国财政部", headline, "https://example.org/policy", NOW)
    assert news.market_candidates([policy]) == [policy]


def test_clean_markdown_currency_in_both_sections_before_json(responses, monkeypatch):
    raw = r"NVDA \$180 / \\$182.50 / $187.50 # * @ % sample\reports"
    clean = r"NVDA $180 / $182.50 / $187.50 # * @ % sample\reports"

    def fetch(_, feed):
        name = feed["name"]
        if name in ("SpotGamma", "Fed"):
            return [news.Item(name, raw + "?", f"https://example.org/{name}?usd=$180", NOW)], []
        return [], []

    monkeypatch.setattr(news, "_fetch", fetch)
    result = news.load_news(NOW, set())
    for item in (result["news"][0]["items"][0], result["depth"][-1]["items"][0]):
        assert item["title"] == clean + "?"  # The original headline is evidence, not editorial copy.
        assert item["url"].endswith("?usd=$180")
        assert news.clean_title(item["title"]) == clean


def test_relevant_headlines_outrank_unrelated_publisher_updates(responses, monkeypatch):
    sample = [news.Item("Fed", f"Banking sector capital rule {i}", f"https://example.org/{i}", NOW)
              for i in range(6)]
    filler = news.Item("BIS", "New library opens", "https://example.org/filler", NOW)
    monkeypatch.setattr(news, "_fetch", lambda _, f: ({"Fed": sample, "BIS": [filler]}.get(f["name"], []), []))
    result = news.load_news(NOW, set())
    assert len(result["news"][0]["items"]) == 6
    assert {item["source"] for item in result["news"][0]["items"]} == {"Fed"}


@pytest.mark.parametrize(("source", "expected"), [
    ("Total Accepted: $102,806,074,300", "Total Accepted: 约1,028.1 亿美元"),
    ("$105,000,000", "约1.1 亿美元"),  # round half up, not binary float / ties to even
    ("USD 100000000", "1.0 亿美元"),
    ("US$2.45 billion", "24.5 亿美元"),
    ("$345 million", "约3.5 亿美元"),
    ("1.2 trillion U.S. dollars", "12,000.0 亿美元"),
    ("123456789美元", "约1.2 亿美元"),
    ("12.5十亿美元", "125.0 亿美元"),
    ("约$102,806,074,300", "约1,028.1 亿美元"),
    ("金额为1.5亿美元", "金额为1.5 亿美元"),
    ("$99,999,999.99 / NVDA $180", "$99,999,999.99 / NVDA $180"),
    ("HK$200,000,000，A$300 million", "HK$200,000,000，A$300 million"),
    ("RMB 6.5 billion，200,000,000元", "RMB 6.5 billion，200,000,000元"),
    ("USD/CNY 6.72", "USD/CNY 6.72"),
])
def test_large_usd_normalization_has_explicit_currency_and_scale(source, expected):
    assert news.normalize_usd(source) == expected
    assert news.normalize_usd(expected) == expected


def test_large_auction_fields_keep_distinct_context_and_original_source():
    sample = "Price: $99.339667 Total Tendered: $274,637,681,800 Total Accepted: $102,806,074,300"
    assert news.normalize_usd(sample) == (
        "Price: $99.339667 Total Tendered: 约2,746.4 亿美元 Total Accepted: 约1,028.1 亿美元")


@pytest.mark.parametrize("raw", [
    "HK $500 million", "CAD $250 million", "AUD $450,000,000",
    "SGD $1 billion", "C$300 million", "A$500 million", "NZ$200 million",
])
def test_non_us_dollar_prefix_with_or_without_space_is_not_usd(raw):
    assert news.normalize_usd(raw) == raw


@pytest.mark.parametrize("raw,expected", [
    ("an increase of $105,000,000", "an increase of 约1.1 亿美元"),
    ("a $500 million budget", "a 5.0 亿美元 budget"),
    ("-$105,000,000", "约-1.1 亿美元"),
    ("$-105,000,000", "约-1.1 亿美元"),
    ("100000 thousand USD", "1.0 亿美元"),
])
def test_usd_sign_scale_and_rounding(raw, expected):
    assert news.normalize_usd(raw) == expected


def test_historical_cutoff_applies_to_printed_dates_and_exact_instants_before_enrichment(responses, monkeypatch):
    end = datetime(2026, 12, 27, 21, tzinfo=UTC)
    # 28 Dec at midnight Shanghai time precedes the 27 Dec 16:00 EST cutoff in UTC.
    responses["https://www.stats.gov.cn/sj/zxfb/"] = "".join(
        f'<li><a href="./202612/t{d}.html" title="统计公告{d}"></a><span>2026-12-{d}</span></li>'
        for d in (27, 28)).encode()
    responses[news.EXTRA["香港金管局"]] = json.dumps({"result": {"records": [
        {"title": "银行统计", "date": "2026-12-28", "link": "https://www.hkma.gov.hk/late"}
    ]}}).encode()
    responses["https://www.pekingnology.com/feed"] = feed(
        ("https://example.org/exact", "Sun, 27 Dec 2026 21:00:00", "on time"),
        ("https://example.org/late", "Sun, 27 Dec 2026 21:00:01", "after cutoff"))
    enriched = []
    monkeypatch.setattr(news, "_summary", lambda row, _: enriched.append(row.url) or "summary")
    result = news.load_news(end.astimezone(cn_official.SHANGHAI), set())
    assert result["coverage"]["国家统计局"] == result["coverage"]["Pekingnology"] == 1
    assert result["coverage"]["香港金管局"] == 0
    assert result["news"][2]["items"][0]["date"] == "2026-12-27"
    assert set(enriched) == {"https://www.stats.gov.cn/sj/zxfb/202612/t27.html", "https://example.org/exact"}
    # Moving date-only Monday notices out of Sunday's issue must not drop them from both weeks.
    following = news.load_news(end + timedelta(days=7), set())
    assert following["coverage"]["国家统计局"] == following["coverage"]["香港金管局"] == 1
    assert [i["date"] for i in following["news"][2]["items"]] == ["2026-12-28"] * 2


@pytest.mark.parametrize("title", [
    "Season’s Greetings from CCG", "Season's Greetings!", "Happy Holidays from SpotGamma",
    "Merry Christmas and Happy New Year!", "New Year Message from the President of CCG",
    "Our 2026 Year in Review", "CCG's 2026 Annual Highlights", "2026年新春贺词", "机构年度宣传片",
    "2026: A Year in Review at CCG", "SpotGamma 2026 Wrapped", "CCG年度工作回顾",
    "A Year-End Message from CCG", "Year end greetings to our readers", "CCG 2026 年末致辞",
    "Our Annual Letter to Readers", "岁末寄语：感谢各位读者",
])
def test_depth_excludes_greetings_and_institutional_promotion(title):
    item = news.Item("Pekingnology", title, "https://example.org/card", NOW)
    assert news.market_candidates([item]) == []


def test_depth_keeps_substantive_year_end_research():
    titles = ["2026 Year in Review: Treasury yields and credit spreads",
              "Christmas retail sales and the New Year outlook", "春节前后银行间流动性回顾",
              "SemiAnalysis: AI chips in 2026, a year in review",
              "Year-end liquidity and Treasury bill supply", "年末资金面与央行流动性操作"]
    rows = [news.Item("Pekingnology", t, f"https://example.org/{n}", NOW) for n, t in enumerate(titles)]
    assert {r.title for r in news.market_candidates(rows)} == set(titles)


@pytest.mark.parametrize(("seen", "expected"), [
    (set(), {"bond", "note"}), ({"https://example.org/bond"}, {"note", "bill6"}),
])
def test_auction_quota_after_dedup_prefers_coupon_issues_and_leaves_room_for_other_sources(
        responses, monkeypatch, seen, expected):
    auctions = [
        ("bill6", "6-Week Bill"), ("bill13", "13-Week Bill"), ("bill26", "26-Week Bill"),
        ("bond", "19-Year 11-Month Bond"), ("bond", "19-Year 11-Month Bond"),
        ("note", "7-Year Note"),
    ]
    rows = {"TreasuryDirect": [
        news.Item("TreasuryDirect", term + " Treasury Auction Results", f"https://example.org/{key}",
                  NOW-timedelta(hours=n)) for n, (key, term) in enumerate(auctions)],
        "EIA": [news.Item("EIA", "Weekly recap", f"https://example.org/eia{n}", NOW) for n in range(5)]}
    monkeypatch.setattr(news, "_fetch", lambda _, f: (rows.get(f["name"], []), []))
    result = news.load_news(NOW, seen)
    items = result["news"][3]["items"]
    assert len(items) == 6
    assert {i["url"].rsplit("/", 1)[1] for i in items if i["source"] == "TreasuryDirect"} == expected
    assert sum(i["source"] == "EIA" for i in items) == 4
    assert [i["id"] for i in items] == [f"n{n}" for n in range(1, 7)]
