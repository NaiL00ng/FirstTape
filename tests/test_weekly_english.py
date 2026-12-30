"""The English weekly uses the same observations, facts, slots and delivery gates."""
from datetime import UTC, date, datetime, timedelta
import json

import pytest

from src.language import CJK
from src.summarizer import SummaryError
from src.weekly.metrics import MARKETS, PIPES, TENORS, dashboard
from src.weekly.news import BUCKETS

pytest.importorskip("jsonschema")
from src.weekly import config, editorial, english, main, render
from src.weekly.rules import assess

FRI = date(2026, 12, 25)
KEY = "WEEKLY_DIGEST_LANGUAGE"


def prices():
    old, close = FRI - timedelta(days=7), FRI - timedelta(days=1)
    readings = {
        "spx": (100, 102), "ndx": (100, 101), "rut": (100, 99), "vix": (19, 16),
        "csi300": (100, 98), "hstech": (99, 100), "dxy": (101, 100), "usdcny": (7, 6.9),
        "wti": (90, 91), "gold": (2000, 1900), "sofr": (4.03, 4.07), "iorb": (4, 4),
        "srf": (1, 0), "rrp": (12, 11), **{k: (4 + i/10, 4.1 + i/8) for i, k in enumerate(TENORS)},
    }
    p = {k: {old: a, close: b, date(2025, 12, 31): a, date(2026, 11, 25): a,
             date(2026, 11, 27): a} for k, (a, b) in readings.items()}
    p["csi300"][FRI] = 98
    p["spx"][date(2026, 12, 21)] = 101
    p["sofr"][date(2026, 12, 10)] = 4.13
    p["iorb"][date(2026, 12, 10)] = 4
    p["srf"][date(2026, 12, 10)] = 42
    for key, start, step in (("reserves", 3050, -60), ("tga", 840, 50), ("assets", 24200, 0)):
        p[key] = {FRI - timedelta(days=2 + 7*i): start + step * (1-i) for i in range(5)}
    return p


def batch():
    news = [dict(name=k, items=[]) for k in BUCKETS]
    news[1]["items"].append(dict(id="n1", source="OpenAI", date="12-23", url="https://openai.com/a",
                                 title="OpenAI test", summary="OpenAI tested power systems at 20 sites."))
    news[-1]["items"].append(dict(id="n2", source="SEC", date="12-24", url="https://sec.gov/b",
                                  title="SEC changes audit rules", summary="SEC set deadlines for audits."))
    depth = [dict(name="SemiAnalysis", items=[dict(id="n3", source="SemiAnalysis", date="12-23",
                  url="https://example.com/blog", title="机房用电", summary="电网并网成本上升。")], status="ok"),
             dict(name="Fedguy", items=[], status="ok")]
    return dict(news=news, depth=depth, coverage={"国家统计局": 2, "证监会": None, "SemiAnalysis": 1},
                warnings=["证监会: ReadTimeout"])


def packet():
    data = dashboard(prices(), FRI, language="English") | batch()
    data.update(edition="2026-12-27", preview=True, sources={"spx": "Yahoo Finance", "sofr": "FRED"},
                start="12-20 16:00", cutoff="2026-12-27 16:00 EST", generated="2026-12-27 16:02 EST",
                editor_model="gpt-6.2-sol", mode="gpt-6.2-sol")
    english.localize(data)
    return data


def draft(data):
    facts = editorial.facts(data)

    def line(prefix, text):
        return dict(quotes=[next(q for q in facts if q.startswith(prefix))] if prefix else [], comment=text)

    return dict(themes=[line("S&P", "Large caps led the rally."), line("Gold", "Gold fell."),
                        line("WTI", "Crude prices rose.")],
                liquidity=line("SOFR", "The funding spread widened but stayed below its four-week peak."),
                cross=line("US 10Y", "The Treasury curve steepened as long yields rose."),
                next=line("", "Watch whether higher repo costs persist."),
                news=[dict(id="n1", title="OpenAI tests power systems", fact="The trial covered 20 sites."),
                      dict(id="n2", title="SEC updates audit rules", fact="The SEC set deadlines for audits.")],
                depth=[dict(id="n3", title="Power for new data centers",
                            note=["Grid connection costs rose.", "Higher costs put pressure on margins."])])


def test_weekly_config_default_override_and_early_rejection(monkeypatch):
    assert config.WEEKLY_DIGEST_LANGUAGE == config.language({}) == "Mandarin"
    assert config.language({KEY: " ENGLISH "}) == "English"
    assert config.language({KEY: "mAndArIn", "CN_BRIEF_LANGUAGE": "English"}) == "Mandarin"
    assert config.language({KEY: "", "GITHUB_ACTIONS": "true"}) == "Mandarin"
    monkeypatch.setattr(main, "clock", lambda: pytest.fail("must fail before fetching"))
    for bad in ("Chinese", "zh", "en", "zh-CN", " ", "", "French", None):
        with pytest.raises(ValueError, match=KEY):
            main.run(True, {KEY: bad})


def test_weekly_numeric_and_source_invariants():
    d, original = packet(), dashboard(prices(), FRI)
    assert "Dec 21–25" in d["market_caption"] and "carry forward" in d["market_caption"]
    assert len(d["news"]) == 4 and sorted(x["id"] for x in editorial.items(d, "news")) == ["n1", "n2"]
    assert d["coverage"]["NBS"] == 2 and "CSRC" in render._coverage(d)["gaps"]
    for group in ("markets", "pipes"):
        for r, base in zip(d[group], original[group], strict=True):
            assert not CJK.search(str(r))
            for col in ("key", "value", "display", "as_of", "tone", "changes", "reference_dates", "trend"):
                assert r.get(col) == base.get(col)
    assert all(len(r["trend"]) == 6 for r in d["markets"])
    assert d["charts"] == original["charts"]
    for peer in (dict(spx=3, ndx=2, rut=1, y2=1, y10=-2), dict(spx=-3, ndx=-2, rut=-1, y2=-4, y10=1),
                 dict(spx=1, ndx=3, rut=4, y2=-1, y10=-3), dict(spx=-1, ndx=3, rut=4, y2=3, y10=1), {}):
        for k in MARKETS | PIPES:
            for val in (None, -10, 0, 1, 5, 10, 13, 21, 26, 90, 210):
                for delta in (None, -50, -2, -.8, -.15, -.01, 0, .02, .25, .6, 2.5, 50):
                    sig = assess(k, val, delta, peer)
                    translated = english.signal(k, sig)
                    assert translated.tone == sig.tone and not CJK.search(str(translated))


@pytest.mark.parametrize("claim", [
    "The S&P 500 fell.", "Nasdaq 100 declined.", "Small caps gained.", "VIX rose.",
    "The CSI 300 gained.", "Hang Seng Tech lost ground.", "Gold rose.", "Oil prices fell.",
    "DXY advanced.", "USD/CNY jumped.", "The yuan weakened.", "Two-year yields fell.",
    "The US 10Y Treasury yield declined.", "The Treasury curve flattened.", "The 10Y-2Y spread narrowed.",
    "The TGA fell.", "Bank reserves increased.", "The reserve ratio rose.", "ON RRP climbed.",
    "The SOFR-IORB spread narrowed.", "The funding spread contracted.", "SRF usage rose.",
    "The SOFR − IORB spread exceeded its four-week high.", "The TGA injected liquidity.",
    "Falling long-term yields supported equities.", "Rising gold prices boosted producers.",
])
def test_conflicting_english_direction_rejected(claim):
    with pytest.raises(SummaryError):
        editorial._check_directions(packet(), claim)


@pytest.mark.parametrize("comment", [
    "The Treasury curve steepened and the yuan strengthened.", "Gold fell while oil rose.",
    "The funding spread widened but remained below its four-week high.", "SRF usage fell from its peak.",
    "The spread between purchases and sales narrowed.", "USD/CNY slipped.",
    "Reserve balances fell while Treasury yields rose.", "The TGA rose and drained cash.",
    "Long yields rose despite a fall in gold.", "The funding spread eased from its four-week peak.",
])
def test_english_directions_distinguish_horizons(comment):
    editorial._check_directions(packet(), comment)


def test_english_generation_and_scoped_repair(monkeypatch):
    data, calls = packet(), []
    first = draft(data)
    first["themes"][1]["comment"] = "Gold rallied."
    first["news"][0]["fact"] = "The tests covered 200 sites."

    def post(endpoint, key, body):
        calls.append(body)
        assert not CJK.search(body["messages"][0]["content"])
        assert body["reasoning_effort"] == "medium" and body["response_format"]["json_schema"]["strict"]
        if len(calls) == 1:
            assert "https://" not in body["messages"][1]["content"]
            return first
        fields = body["response_format"]["json_schema"]["schema"]["properties"]
        assert len(fields) == 2
        return {k: ({"comment": "Gold fell."} if k.startswith("themes") else
                    {"fact": "OpenAI tested the systems at 20 sites."}) for k in fields}

    monkeypatch.setattr(editorial, "_post", post)
    result = editorial.generate(data, {"LLM_API_KEY": "fake"})
    assert len(calls) == 2 and "200 sites" not in str(result) and not CJK.search(str(result))
    assert result["depth"][0]["note"] == " ".join(first["depth"][0]["note"])
    assert result["themes"][0].endswith("Large caps led the rally.")
    editorial.validate(data, result)


@pytest.mark.parametrize("bad", ["The trial covered 21 sites.", "The trial covered 20%.",
                                "The trial covered 20 sites。", "Anthropic ran the test.",
                                "The team published data at https://example.org/."])
def test_english_publication_rejects_inventions_and_chinese(bad):
    d = packet()
    copy = editorial._assemble(editorial._request_schema(d, editorial.facts(d)), draft(d), english=True)
    copy["news"][0]["fact"] = bad
    with pytest.raises(SummaryError):
        editorial.validate(d, copy)


def test_english_charts_have_safe_margins_and_no_cjk(tmp_path):
    pytest.importorskip("matplotlib")
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.text import Text
    from src.weekly import charts, chart_style as style

    data = packet()
    with style.academic(english=True):
        figures = charts.figures(data)
        for fig in figures.values():
            canvas = FigureCanvasAgg(fig)
            canvas.draw()
            for t in fig.findobj(Text):
                if not t.get_visible() or not t.get_text():
                    continue
                assert not CJK.search(t.get_text())
                box = t.get_window_extent(canvas.get_renderer())
                assert min(box.x0, box.y0, fig.bbox.width-box.x1, fig.bbox.height-box.y1) > 2, t
    charts.draw(data, tmp_path)
    assert len(list(tmp_path.glob("*.svg"))) == 2
    for path in tmp_path.glob("*.svg"):
        assert not CJK.search(path.read_text("utf8"))


def test_english_preview_pdf_and_mail_parts_are_monolingual(monkeypatch, tmp_path):
    pytest.importorskip("matplotlib")
    fitz = pytest.importorskip("pymupdf")
    monkeypatch.setattr(main, "OUT", tmp_path)
    monkeypatch.setattr(main, "STATE", tmp_path / "seen.json")
    monkeypatch.setattr(main, "clock", lambda: datetime(2026, 12, 27, 21, 2, tzinfo=UTC))
    monkeypatch.setattr(main, "load_prices", lambda *_: (prices(), {"spx": "Yahoo Finance"}, []))
    monkeypatch.setattr(main, "load_news", lambda *_: batch())
    monkeypatch.setattr(main, "_deliver", lambda *_: pytest.fail("preview sent mail"))
    main.run(True, {KEY: "english"})
    assert not (tmp_path / "seen.json").exists()
    pdf = tmp_path / "weekly-digest-2026-12-27.pdf"
    data = json.loads((tmp_path / "weekly_data.json").read_text("utf8"))
    copy = json.loads((tmp_path / "weekly_editorial.json").read_text("utf8"))
    assert not CJK.search(str(copy))
    with fitz.open(pdf) as doc:
        assert len(doc) == 4
        text = " ".join(" ".join(p.get_text() for p in doc).split())
        assert not CJK.search(text)
        for token in ("Capital Markets & USD Liquidity Weekly", "PREVIEW", "Executive Highlights",
                      "No new posts this week", "Global", "investment advice", "Offline preview"):
            assert token in text
        assert sum(1 for p in doc for link in p.get_links() if link.get("uri")) >= 3
    msg = main._message({"EMAIL_TO": "a@example.org", "SMTP_USER": "b@example.org"}, data, copy, pdf)
    assert not CJK.search(msg["Subject"]) and "Weekly" in msg["Subject"]
    for part in ("html", "plain"):
        body = msg.get_body((part,)).get_content()
        assert not CJK.search(body) and "PDF" in body
    assert 'lang="en"' in msg.get_body(("html",)).get_content()
    assert next(msg.iter_attachments()).get_payload(decode=True) == pdf.read_bytes()


@pytest.mark.parametrize("source,title,fact", [
    ("Michael S. Selig outlined plans.", "CFTC work plan", "Chairman Michael S. Selig outlined plans."),
    ("12月中旬50种产品价格中，32种下降，15种上涨，3种持平。", "NBS releases price data",
     "In mid-December, 32 of 50 prices fell, 15 rose and three were flat."),
    ("六个月期人民币央行票据 400亿人民币 1.35厘", "Bill auction",
     "The six-month bill raised CNY 40 billion at 1.35%."),
    ("Total Tendered: $36,391,000,000 Total Accepted: $13,003,000,000",
     "Treasury auction results", "Investors tendered about $36.39 billion and Treasury accepted about $13 billion."),
])
def test_financial_english_periods_tenors_and_names(source, title, fact):
    from src.weekly import en_editor
    article = dict(id="n4", source="NBS", date="2026-12-23", title="Release", summary=source)
    wire = dict(id="n4", title=title, fact=fact)
    en_editor.check_item([article], en_editor.assemble("news", wire))


@pytest.mark.parametrize("source,fact", [
    ("Total Tendered: $36,391,000,000 Total Accepted: $13,003,000,000",
     "The Treasury accepted about $36.39 billion."),
    ("Total Accepted: $13,003,000,000", "The Treasury accepted $13 billion."),
    ("400亿人民币", "The issuer sold CNY 400 billion."),
    ("同比增长5.0%", "Prices rose 5.0% month on month."),
    ("货物贸易逆差", "The total trade deficit increased."),
    ("未季调数据", "These data are seasonally adjusted."),
    ("The issuer disclosed a loss of -2%.", "The change was +2%."),
])
def test_english_scope_and_sign_guards(source, fact):
    from src.weekly import en_editor
    article = dict(id="n4", source="NBS", date="2026-12-23", title="Release", summary=source)
    with pytest.raises(SummaryError):
        en_editor.check_item([article], dict(id="n4", title="Results", fact=fact))


def test_policy_direction_and_numeric_quote_guards():
    d = packet()
    for bad in ("The Fed cut rates.", "Gains reached 45%.", "The ECB raised its deposit rate."):
        with pytest.raises(SummaryError):
            editorial._check_recap(d, [bad], [])
    d["news"][0]["items"].append(dict(source="Fed", title="Fed cut rates", summary="The Fed cut its target range."))
    editorial._check_recap(d, ["The Fed cut rates."], ["Watch whether gold rises."])
    with pytest.raises(SummaryError):
        editorial._check_recap(d, ["The Fed raised rates."], [])


def test_english_offline_replay_retains_signals_and_source_dates(monkeypatch, tmp_path):
    from scripts import weekly_sample
    d = packet()
    copy = editorial._assemble(editorial._request_schema(d, editorial.facts(d)), draft(d), english=True)
    render.save(tmp_path / "data.json", d)
    render.save(tmp_path / "copy.json", copy)
    monkeypatch.setattr(render, "publish", lambda folder, data, result: data)
    replay = weekly_sample.replay(tmp_path / "data.json", tmp_path / "copy.json", tmp_path / "review")
    assert replay["preview"] and replay["language"] == "English" and replay["mode"] == "Offline replay"
    assert replay["cutoff"] == d["cutoff"]
    assert (replay["markets"], replay["pipes"]) == (d["markets"], d["pipes"])
    assert replay["liquidity_context"] == d["liquidity_context"]


def test_english_sources_proxies_missing_prices_and_late_notice(monkeypatch):
    from src import late_notice
    d = dashboard({}, FRI, language="English") | batch()
    d["sources"] = {"rrp": "FRED RRPONTSYD（国债，十亿美元）", "tga": "Fed DDP H41（周三，百万美元÷1000）",
                    "csi300": "腾讯行情 sh000300（点）"}
    d["warnings"].extend(["tga 暂缺", "国家统计局 n1 仅有标题"])
    english.localize(d)
    info = render._coverage(d)
    assert "Treasury" in info["gaps"] and "Tencent" in info["markets"] and "Fed DDP" not in info["liquidity"]
    assert "proxy" in d["pipes"][-1]["name"]
    assert not CJK.search(str((info, d["sources"], d["warnings"], editorial.excerpts(d))))
    sent = []
    monkeypatch.setattr(late_notice, "send_email", lambda *args, **kwargs: sent.append(args))
    late_notice.notify("weekly", "2026-12-27", {KEY: "English", "SMTP_USER": "a@example.org",
                                            "SMTP_PASSWORD": "fake", "EMAIL_TO": "b@example.org"})
    assert len(sent) == 1 and "Weekly" in sent[0][0] and not CJK.search(str(sent[0][:3]))


@pytest.mark.parametrize("bad", [
    "The yield curve was flatter.", "A flatter Treasury curve weighed on bank margins.",
    "A narrowing of the funding spread reduced repo costs.", "The curve saw a bull flattening.",
    "The dollar index was stronger.", "The yuan was weaker.", "Bank reserves posted a gain.",
    "The TGA dropped this week.", "SOFR minus IORB fell.", "The SOFR-IORB gap narrowed.",
    "SRF usage was higher than its four-week peak.", "The S&P 500 sold off.",
    "Treasury yields fell.", "A rally in gold supported mining shares.",
])
def test_direction_grammar_variants(bad):
    with pytest.raises(SummaryError):
        editorial._check_directions(packet(), bad)


def test_no_direction_inference_from_hypothetical_or_partial_moves():
    editorial._check_directions(packet(), "If gold rises, a weaker yuan could add to costs.")
    editorial._check_directions(packet(), "Falling gold prices and a steeper curve left mixed signals.")
    editorial._check_directions(packet(), "The funding spread fell from its four-week peak.")
    editorial._check_directions(packet(), "Lower SRF usage coincided with higher bank funding costs.")
    editorial._check_directions(packet(), "The narrower gap between oil and other commodities drew little notice.")


def test_english_depth_schema_reserves_room_for_normalized_periods():
    d = packet()
    spec = editorial._request_schema(d, editorial.facts(d))
    n = spec["properties"]["depth"]["items"]["properties"]["note"]["items"]["maxLength"]
    copy = draft(d)
    copy["depth"][0]["note"] = ["The authors describe " + "a" * (n-21)] * 3
    edited = editorial._assemble(spec, copy, english=True)
    limit = editorial.schema(d)["properties"]["depth"]["items"]["properties"]["note"]["maxLength"]
    assert len(edited["depth"][0]["note"]) <= limit


def test_invoke_english_chart_fallbacks_without_cjk(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")
    from src.weekly import charts, chart_style
    d = dashboard({}, FRI, language="English") | batch()
    d["sources"] = {}
    english.localize(d)
    monkeypatch.setattr(chart_style, "CJK", ())
    charts.draw(d, tmp_path)
    for f in tmp_path.glob("*.svg"):
        assert not CJK.search(f.read_text("utf8"))


def test_english_news_header_is_included_when_fitting_a_full_page(tmp_path):
    """The cloud edition had 17 one-line headlines and mostly two-line facts."""
    pytest.importorskip("matplotlib")
    fitz = pytest.importorskip("pymupdf")
    d = packet()
    copy = editorial.excerpts(d)
    copy["news"] = []
    for group, count in zip(d["news"], [1, 6, 6, 4], strict=True):
        group["items"] = []
        for _ in range(count):
            n = len(copy["news"]) + 1
            group["items"].append(dict(id=f"n{n}", source="Release", title="Release", date="2026-12-23",
                                       url=f"https://example.org/releases/{n}"))
            copy["news"].append(dict(id=f"n{n}", title=f"Regional lending survey covers the latest quarter {n}",
                                     fact="The survey reports changes in loan demand and lending terms for "
                                          "the full sample of participating banks in the region."))
    with fitz.open(render.publish(tmp_path, d, copy)) as doc:
        assert len(doc) == 4
        assert {link["uri"] for link in doc[2].get_links() if link.get("uri")} == {
            i["url"] for i in editorial.items(d, "news")}
        assert "Research and commentary" in doc[3].get_text()


@pytest.mark.parametrize("ending", ["", ".", ". ", " "])
def test_liquidity_quote_and_comment_have_one_sentence_boundary(ending):
    from src.weekly import en_editor
    quotes = ["SOFR − IORB widened 4 bp", "SOFR − IORB reached a four-week high of +13 bp on 11/30"]
    row = {"quotes": [q + ending for q in quotes], "comment": "  Repo ended below the earlier peak."}
    assert en_editor.assemble("liquidity", row) == ". ".join(quotes) + ". Repo ended below the earlier peak."


def test_english_liquidity_boundary_survives_pdf_typesetting(tmp_path):
    pytest.importorskip("matplotlib")
    fitz = pytest.importorskip("pymupdf")
    data = packet()
    facts = editorial.facts(data)
    wire = draft(data)
    peak = next(q for q in facts if q.startswith("SOFR") and "four-week high" in q)
    wire["liquidity"] = {"quotes": [peak], "comment": "Repo ended below the earlier peak."}
    copy = editorial._assemble(editorial._request_schema(data, facts), wire, english=True)
    editorial.validate(data, copy)
    with fitz.open(render.publish(tmp_path, data, copy)) as doc:
        assert len(doc) == 4
        assert peak + ". Repo ended below the earlier peak." in " ".join(doc[1].get_text().split())
