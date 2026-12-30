"""Impact tiers are independent of the collection channel and the transport."""
from collections import Counter
from dataclasses import replace
import json
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from src.email_render import render_email
from src.impact import Story, render_stories, select_stories
from src.summarizer import SummaryError, summarize
from src.telegram_render import telegram_chunks
from tests.test_p2_editor import TEXT, edit, row, story
from tests.test_summarizer import openai_response, selection, story as core_item


def item(i, tier, *, wide=False, badge="官方"):
    return Story(tier, f"新事件{i}", TEXT if tier == "L3" else "政府公告已生效。",
                 "" if tier == "L3" else "可能影响成本。", f"https://report.test/{i}",
                 category="宏观与产业", source=f"来源{i}", publisher=f"机构{i}", entity=f"主体{i}",
                 event=f"落地事件{i}", badge=badge, wide=wide)


def test_global_priority_limits_and_separate_wide_systemic_cap():
    rows = [item(i, "L3") for i in range(12)]
    rows += [item(i, "L2", wide=i % 2 == 0) for i in range(12, 20)]
    rows += [item(i, "L1", wide=i < 26) for i in range(20, 30)]
    chosen = select_stories(rows)
    assert [r.tier for r in chosen] == ["L1"] * 4 + ["L2"] * 6 + ["L3"] * 5
    assert sum(x.wide for x in chosen[:4]) == 2
    assert len(select_stories(rows[:12])) == 8
    assert len(select_stories(rows[20:26])) == 2
    assert len(select_stories(rows[12:20])) == 6
    assert render_stories(chosen)[1] == [x.url for x in chosen]


def test_cross_channel_event_authority_uses_a_whole_story_not_transplanted_url():
    original = item(1, "L2", badge="独立研究")
    official = replace(item(2, "L2", wide=True), event=original.event, facts="正式文件已公布。")
    echo = replace(item(3, "L2", wide=True, badge="综合财经"), same_event_urls=(official.url,))
    selected = select_stories([original, echo, official])
    assert selected == [official]
    text, urls = render_stories(selected)
    assert urls == [official.url] and official.facts in text and original.facts not in text
    for updated in (
        replace(official, event="别名", same_event_urls=(original.url,)),
        replace(official, event="别名", title=original.title),
        replace(official, event="别名", url=original.url + "?utm_source=test"),
    ):
        assert select_stories([original, updated]) == [updated]


def test_channel_agnostic_markdown_email_and_telegram():
    core_signal = item(1, "L3")
    broad = replace(item(2, "L1", wide=True, badge="综合财经"), source="BBC World",
                    facts="据 BBC 报道，关键海峡已封锁。")
    core = item(3, "L2")
    rows = select_stories([core_signal, core, broad])
    body, urls = render_stories(rows)
    assert urls == [broad.url, core.url, core_signal.url]
    assert "今日无重大" not in body
    assert body.index("【L1 系统冲击与风控】") < body.index("【L2 基本面与产业修正】") < body.index("【L3 前瞻信号与观察】")
    assert "宏观与产业 · [综合财经] BBC World\n标题：" in body
    assert body.count("潜在传导：") == 2 and body.count("↗ ") == 1
    full = "# 每日一手投研早报 · 2026-12-28\n\n" + body
    subject, html = render_email(full)
    soup = BeautifulSoup(html, "html.parser")
    assert subject == "[每日一手投研早报] 2026-12-28（L1: 1 / L2: 1 / L3: 1）"
    assert [a["href"] for a in soup.select("a")] == urls
    assert all(s in soup.text for s in ("BBC World", "据 BBC 报道", "宏观与产业", TEXT))
    tg = "".join(telegram_chunks(full))
    assert tg.count("<b>【L") == 3 and "据 BBC 报道" in tg and all(u in tg for u in urls)
    assert render_stories([core_signal])[0].startswith("今日无重大系统或产业变动。\n\n【L3")
    assert render_stories([]) == ("今日无重大系统或产业变动。", [])


def test_core_can_emit_l3_without_impact_and_with_fixed_source():
    candidate = selection(tier="L3") | {"facts": TEXT, "impact": ""}
    options = dict(provider="openai", api_key="unit", base_url="", model="")
    with patch("requests.post", return_value=openai_response([candidate])):
        stories = summarize([core_item()], **options)
    assert stories[0].tier == "L3" and stories[0].badge == "官方"
    text, _ = render_stories(stories)
    assert "[官方] SEC" in text and "潜在传导" not in text
    for changes in ({"facts": "只有一句。"}, {"impact": "不应出现。"}, {"facts": TEXT + "多写一句。"}):
        with patch("requests.post", return_value=openai_response([candidate | changes])):
            with pytest.raises(SummaryError):
                summarize([core_item()], **options)


def detailed(n=0, tier="L1"):
    return row(n) | {"tier": tier, "category": "经贸与地缘", "title": f"港口{n}因军事打击关闭",
                     "facts": "军方证实对港口实施打击，航运部门已暂停通行。",
                     "impact": "航线绕行可能抬升运费。", "evidence": ["军方证实对港口实施打击"]}


def strike(n=0, source="bbc_world"):
    return replace(story(n, source), title=f"Military strike closes port {n}",
                   summary=f"军方证实对港口实施打击，航运部门已暂停通行。原定从港口出发的货轮已陆续停航，沿岸其他航线暂时保持正常。编号{n}")


@pytest.mark.parametrize("source,prefix", [
    ("bbc", "据 BBC 报道，"), ("bbc_world", "据 BBC 报道，"), ("scmp_business", "据 SCMP 报道，"),
    ("scmp_tech", "据 SCMP 报道，"), ("paper", "据澎湃新闻报道，"), ("zaobao", "据联合早报报道，"),
    ("ars_space", "据 Ars Technica 报道，"), ("hn", "据 Hacker News 所链原文，"),
])
def test_non_official_attribution_for_all_formats(source, prefix):
    (text, urls), _ = edit([strike(0, source)], [detailed(tier="L2")])
    assert urls and f"事实与数据：{prefix}" in text
    (text, urls), _ = edit([replace(story(0, source), summary="项目0。" + TEXT)], [row()])
    assert urls and prefix + TEXT in text


def test_official_needs_no_media_prefix_and_bbcs_share_publisher_quota():
    sources = [strike(1), strike(2, "bbc"), strike(3), strike(4, "mofcom")]
    (text, urls), post = edit(sources, [detailed(2, "L2"), detailed(1), detailed(3, "L2"), detailed(4)])
    assert urls == [sources[i].url for i in (0, 3, 1)]
    assert text.count("据 BBC 报道，") == 2 and "[官方] 商务部" in text
    assert "据商务部报道" not in text and text.count("潜在传导：") == 3
    data = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])
    assert Counter(r["publisher"] for r in data["candidates"])["BBC"] == 3


def test_no_systemic_promotion_on_anonymous_weak_or_untrusted_material():
    for source in [strike(0, "hn"), replace(strike(), summary="Sources said " + strike().summary),
                   replace(strike(), title="Local retailer 0", summary="军方证实对港口实施打击的说法不属实。"),
                   replace(story(), summary="卫星网络项目0完成测试。" + TEXT)]:
        candidate = detailed() if "打击" in source.summary else row() | {"tier": "L1", "impact": "融资成本或上升。"}
        assert not edit([source], [candidate])[0][1]


@pytest.mark.parametrize("bad", [
    {"facts": "事实。" * 3}, {"facts": "事实" * 48 + "。"}, {"impact": "可能影响。" * 2},
    {"impact": "可能影响" * 13 + "。"}, {"impact": "额外数字490亿元。"}, {"tier": "P2"},
    {"tier": []}, {"event": {}}, {"impact": "标题：伪造字段。"}, {"evidence": []},
])
def test_bad_wide_detailed_item_is_safely_rejected(bad):
    assert edit([strike()], [detailed() | bad])[0] == ("", [])


def test_core_covered_event_is_skipped_unless_better_source_is_valid():
    core = [{"title": "旧标题", "subject": "旧消息", "facts": "旧消息。", "event": "事件甲",
             "badge": "独立研究", "url": "https://core.test/1"}]
    dup = detailed() | {"event": "事件甲", "same_event_urls": [core[0]["url"]]}
    assert not edit([strike()], [dup], core)[0][1]
    assert edit([strike(0, "bis")], [dup], core)[0][1] == [strike().url]


def test_blocked_official_replacement_never_erases_valid_core():
    core = item(0, "L2", badge="独立研究")
    wide = [replace(item(i, "L1", wide=True), publisher="同一机构") for i in range(1, 3)]
    blocked = replace(item(3, "L2", wide=True), event=core.event, publisher="同一机构")
    assert select_stories([core, *wide, blocked]) == [*wide, core]


@pytest.mark.parametrize("headline,summary,quote", [
    ("Witnesses in Havana report explosions", "The US carried out a 'precision strike' on the country.", "precision strike"),
    ("Why has the US struck a naval facility?", "The operation followed days of speculation that military action would be launched.", "days of speculation"),
    ("Cuba strike: what happened?", "In the hours before the attack, officials made a statement.", "before the attack"),
    ("Law puts tight limits on AI chip exports", "The law takes effect this week.", "takes effect this week"),
    ("Federal Reserve raises interest rates", "The central bank hiked its policy rate.", "policy rate"),
])
def test_source_verification_for_cross_market_shocks(headline, summary, quote):
    source = replace(story(0, "bbc_world"), title=headline, summary=summary)
    report = detailed() | {"title": "重大进展已获确认", "facts": "报道确认了这项进展。", "evidence": [quote]}
    assert edit([source], [report])[0][1] == [source.url]


@pytest.mark.parametrize("headline", [
    "Workers strike over wages at a warehouse", "Single store owner disputes tariff paperwork",
    "Football striker receives sanctions after red card", "金融机构征求意见稿", "地方媒体报道二手传闻",
])
def test_ordinary_headline_cannot_gain_l1_from_model_wording(headline):
    source = replace(story(0, "bbc_world"), title=headline, summary="A local update on this issue.")
    report = detailed() | {"title": "军方行动", "facts": "当地发布公告。", "evidence": ["A local update"]}
    assert edit([source], [report])[0] == ("", [])


def test_false_media_credit_and_overlong_attribution_are_not_published():
    source = strike(1, "bbc_world")
    for text in ("据 SCMP 报道，", "据美联社报道，"):
        assert edit([source], [detailed(1) | {"facts": text + detailed(1)["facts"]}])[0] == ("", [])
    already = "据 BBC 报道，" + detailed(1)["facts"]
    assert edit([source], [detailed(1) | {"facts": already}])[0][0].count("据 BBC 报道，") == 1
    assert not edit([source], [detailed(1) | {"facts": "消息" * 48 + "。"}])[0][1]


def test_broad_prompt_and_output_allow_multiple_tiers():
    (text, urls), post = edit([strike(1), story(2, "bis")], [detailed(1), row(2)])
    assert len(urls) == 2 and "【L1" in text and "【L3" in text
    prompt = post.call_args.kwargs["json"]["messages"][0]["content"]
    assert all(term in prompt for term in ("系统冲击", "军事打击", "出口管制", "医学AI", "same_event_urls", "HN"))


@pytest.mark.parametrize("tier", ["L1", "L2"])
def test_core_and_broad_share_clickable_headlines_and_fixed_sources(tier):
    from tests.test_cn_official import official_item
    nbs = official_item()
    wire = selection(tier=tier) | {"title": "国家统计局核实GDP", "url": nbs.url}
    with patch("requests.post", return_value=openai_response([wire])):
        core, = summarize([nbs], provider="openai", model="", base_url="", api_key="unit", market="cn")
    wide = replace(item(2, tier, wide=True, badge="综合财经"), source="BBC World",
                   title="产业 A & B", url="https://example.org/" + "route/" * 30 + "?id=4&ref=O'Neil")
    body, urls = render_stories([core, wide])
    assert all("原文：" + url in body for url in urls)
    report = "# 每日一手投研早报 · 2026-12-28\n\n" + body
    _, html = render_email(report)
    soup = BeautifulSoup(html, "html.parser")
    labels = soup.select("p > span")
    assert [s.text for s in labels] == ["核心追踪 · [官方] 国家统计局", "宏观与产业 · [综合财经] BBC World"]
    assert all("font-size:13px;color:#526677" in s["style"] for s in labels)
    assert [(a.text, a["href"]) for a in soup.select("p > strong > a")] == [
        (i.title + " ↗", i.url) for i in (core, wide)]
    assert all(soup.text.count(label) == 2 for label in ("事实与数据：", "潜在传导："))
    assert "https://" not in soup.text and "原文：" not in soup.text and "标题：" not in soup.text
    tg = BeautifulSoup("".join(telegram_chunks(report)), "html.parser")
    assert [a["href"] for a in tg.select("a")] == urls and "https://" not in tg.text
