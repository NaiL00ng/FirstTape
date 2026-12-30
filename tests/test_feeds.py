import io
import json
from datetime import datetime, timezone

import pytest
import requests


def response(body, status=200):
    result = requests.Response()
    result.status_code = status
    result.raw = io.BytesIO(body.encode())
    return result


class Session:
    def __init__(self, replies):
        self.replies = iter(replies)
        self.calls = []

    def get(self, url, **kwargs):
        self.calls.append((url, kwargs))
        return next(self.replies)


def youtube_entry(key, link, description):
    return f"""<entry><id>yt:video:{key}</id><title>{key}</title>
        <link rel="alternate" href="{link}"/><published>2026-12-05T21:19:07Z</published>
        {description}</entry>"""


def youtube_fetch(entries, **settings):
    from src.fetchers import rss

    xml = ('<feed xmlns="http://www.w3.org/2005/Atom" xmlns:media="http://search.yahoo.com/mrss/">'
           + "".join(entries) + "</feed>")
    source = {"name": "Channel", "url": "https://www.youtube.com/feeds/videos.xml?channel_id=test"}
    return rss.fetch(Session([response(xml)]), {"feeds": [source], **settings}, 3)


def test_youtube_summary_precedence_fallback_and_truncation():
    media = "<media:group><media:description>" + "x" * 1900 + "</media:description></media:group>"
    descriptions = [media, "<summary> </summary>" + media, media + "<summary>Primary summary</summary>",
                    "<summary>Primary summary</summary>" + media,
                    "<description>Channel description</description>"]
    entries = [youtube_entry(str(i), f"https://www.youtube.com/watch?v={i}", desc)
               for i, desc in enumerate(descriptions)]
    items, warnings = youtube_fetch(entries)
    assert not warnings
    assert [item.summary for item in items] == ["x" * 1800, "x" * 1800, "Primary summary",
                                                 "Primary summary", "Channel description"]


def test_youtube_shorts_filter_can_be_disabled_and_accepts_a_quiet_feed():
    short = youtube_entry("clip", "https://www.youtube.com/shorts/clip", "")
    regular = youtube_entry("full", "https://www.youtube.com/watch?v=full", "")
    assert youtube_fetch([short]) == ([], [])
    items, warnings = youtube_fetch([short, regular])
    assert not warnings and [item.title for item in items] == ["full"]
    items, warnings = youtube_fetch([short, regular], exclude_youtube_shorts=False)
    assert not warnings and [item.title for item in items] == ["clip", "full"]


def test_rss_keeps_real_dates_and_survives_a_failed_source():
    from src.fetchers import rss

    xml = """<rss version="2.0"><channel><title>Official news</title>
      <item><title>Release</title><link>https://unit.test/release</link>
      <description><![CDATA[<p>New &amp; verified</p>]]></description>
      <pubDate>Mon, 07 Dec 2026 09:00:00 -0500</pubDate></item>
      <item><title>Undated</title><link>https://unit.test/undated</link></item>
      </channel></rss>"""
    feeds = [{"name": "Bad", "url": "https://unit.test/bad"},
             {"name": "Good", "url": "https://unit.test/news", "priority": 80}]
    items, warnings = rss.fetch(Session([response("secret details", 503), response(xml)]),
                                {"feeds": feeds}, 3)
    assert [(i.source, i.title, i.summary, i.published, i.priority) for i in items] == [
        ("Good", "Release", "New & verified", datetime(2026, 12, 7, 14, tzinfo=timezone.utc), 80)
    ]
    assert len(warnings) == 1 and "Bad" in warnings[0] and "503" in warnings[0]
    assert "secret" not in warnings[0]


@pytest.mark.parametrize(("kind", "markup", "date"), [
    ("treasury", '<div data-news-list><div><time datetime="2026-12-07T15:30:00Z">December 7'
     '</time><h3><a href="/article">Test release</a></h3></div></div>',
     datetime(2026, 12, 7, 15, 30, tzinfo=timezone.utc)),
    ("anthropic", '<li data-listing-row="a"><a href="/article"><span><h3>Test release</h3>'
     '</span></a><time>Dec 5, 2026</time></li>',
     datetime(2026, 12, 5, tzinfo=timezone.utc)),
    ("cfr", '<article><h3><a href="/article">Test release</a></h3>'
     '<time dateTime="2026-11-30T15:24:51.000Z"></time>By Brad W. Setser</article>'
     '<article><h3><a href="/other">Unrelated</a></h3><time datetime="2026-12-07">'
     '</time>By Other Expert</article>', datetime(2026, 11, 30, 15, 24, 51, tzinfo=timezone.utc)),
])
def test_listings_pair_titles_with_their_own_dates(kind, markup, date):
    from src.fetchers import rss

    cfg = {"feeds": [{"name": "Source", "url": "https://unit.test/news", "kind": kind}]}
    items, warnings = rss.fetch(Session([response(markup)]), cfg, 3)
    assert not warnings
    assert [(i.title, i.url, i.published) for i in items] == [
        ("Test release", "https://unit.test/article", date)
    ]


def test_html_redesign_is_reported():
    from src.fetchers import rss

    cfg = {"feeds": [{"name": "Treasury", "kind": "treasury", "url": "https://unit.test"}]}
    items, warnings = rss.fetch(Session([response("<html>New layout</html>")]), cfg, 3)
    assert not items and len(warnings) == 1 and "Treasury" in warnings[0]


def test_truncated_xml_is_distinguishable_from_a_valid_empty_feed():
    from src.fetchers import rss

    cfg = {"feeds": [{"name": name, "url": "https://unit.test"} for name in ("Broken", "Empty")]}
    opening = '<rss version="2.0"><channel><title>News</title>'
    session = Session([response(opening), response(opening + "</channel></rss>")])
    items, warnings = rss.fetch(session, cfg, 3)
    assert not items and len(warnings) == 1 and "Broken" in warnings[0]


def test_partial_feed_returns_usable_items_and_reports_the_parse_problem():
    from src.fetchers import rss

    xml = """<rss version="2.0"><channel><title>News</title><item><title>First</title>
        <link>https://unit.test/first</link><pubDate>Mon, 07 Dec 2026 14:00:00 GMT</pubDate>
        </item><item><title>Half a record"""
    cfg = {"feeds": [{"name": "Partial", "url": "https://unit.test"}]}
    items, warnings = rss.fetch(Session([response(xml)]), cfg, 3)
    assert [i.title for i in items] == ["First"]
    assert len(warnings) == 1 and "Partial" in warnings[0]


def test_hn_pages_preserve_original_links_and_enforce_filters_locally():
    from src.fetchers import hn

    def hit(title, points, url, stamp=180):
        return dict(title=title, points=points, url=url, created_at_i=stamp, story_text=None)

    first = [
        hit("New GPU", 201, "https://origin.test/gpu"),
        hit("GPU on threshold", 200, "https://origin.test/threshold"),
        hit("Chair designs", 300, "https://origin.test/chair"),
        hit("AI old", 300, "https://origin.test/old", 50),
        hit("AI forum story", 300, None),
        hit("AI discussion", 300, "https://news.ycombinator.com/item?id=5"),
    ]
    second = [hit("AI data", 500, "https://research.test/paper", 170)]
    session = Session([response(json.dumps({"hits": hits, "page": i, "nbPages": 2}))
                       for i, hits in enumerate([first, second])])
    cfg = {"url": "https://unit.test/hn", "keywords": ["GPU", "AI"]}
    items, warnings = hn.fetch(session, cfg, datetime.fromtimestamp(100, timezone.utc), 3)
    assert not warnings
    assert [(i.title, i.url, i.priority) for i in items] == [
        ("New GPU", "https://origin.test/gpu", 10), ("AI data", "https://research.test/paper", 10)
    ]
    params = [kwargs["params"] for _, kwargs in session.calls]
    assert [p["page"] for p in params] == [0, 1]
    assert all("points>200" in p["numericFilters"] and "created_at_i>=100" in p["numericFilters"]
               and p["tags"] == "story" for p in params)


def test_later_hn_error_preserves_earlier_page():
    from src.fetchers import hn

    page = {"page": 0, "nbPages": 2, "hits": [
        {"title": "AI benchmark", "points": 201, "url": "https://unit.test/paper", "created_at_i": 180}
    ]}
    session = Session([response(json.dumps(page)), response("outage", 502)])
    items, warnings = hn.fetch(session, {"url": "https://unit.test/hn", "keywords": ["AI"]},
                               datetime.fromtimestamp(100, timezone.utc), 3)
    assert len(items) == len(warnings) == 1
    assert items[0].title == "AI benchmark" and "502" in warnings[0]


def test_hn_broad_mode_inclusive_score_no_keywords_no_discussion():
    from src.fetchers import hn

    hits = [{"title": "Unlisted topic", "points": p, "url": url, "created_at_i": 180}
            for p, url in [(249, "https://other.test/low"), (250, "https://other.test/link"),
                           (350, None), (350, "https://news.ycombinator.com/item?id=1")]]
    session = Session([response(json.dumps({"hits": hits, "page": 0, "nbPages": 1}))])
    items, warnings = hn.fetch(session, {"url": "https://unit.test/hn", "min_points": 250, "broad": True},
                               datetime.fromtimestamp(100, timezone.utc), 3)
    assert not warnings
    assert [(i.title, i.url, i.summary) for i in items] == [("Unlisted topic", "https://other.test/link", "")]
    assert session.calls[0][1]["params"]["numericFilters"].startswith("points>=250,")
    assert hn.fetch(Session([]), {"keywords": []}, datetime.now(timezone.utc), 3)[1]
