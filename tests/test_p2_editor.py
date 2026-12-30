import json
from datetime import UTC, datetime
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

from src import summarizer
from src.email_render import render_email
from src.impact import render_stories, select_stories
from src.models import Item
from src.telegram_render import telegram_chunks
from tests.test_summarizer import openai_response

TEXT = ("运营商公布卫星网络试运行结果，地面终端已经完成接入测试，服务范围覆盖沿海地区。"
        "试运行期间仅向签约的海事机构开放，参与机构可通过现有终端接入海上通信网络。")
STAMP = datetime(2026, 12, 25, tzinfo=UTC)


def story(n=0, source="ap"):
    return Item(source, f"卫星网络项目{n}正式启用", f"https://wire.example/{n}?q=A%2FB&x=2",
                STAMP, TEXT)


def row(n=0):
    return {"tier": "L3", "impact": "", "category": "前沿科技", "title": f"星网项目{n}完成验证", "url": story(n).url,
            "facts": TEXT, "entity": f"集团{n}", "event": f"卫星{n}启用",
            "evidence": ["地面终端已经完成接入测试", "参与机构可通过现有终端接入海上通信网络"],
            "same_event_urls": []}


def edit(stories, rows, core=(), **options):
    with patch("requests.post", return_value=openai_response(rows)) as post:
        result = summarizer.summarize_wide(stories, list(core), provider="openai", model="", base_url="",
                                          api_key="test-key", **options)
    return (render_stories(select_stories(result)) if result else ("", [])), post


def reference(i):
    return {"title": f"海外能源数据{i}", "subject": "石油产量", "url": f"https://energy.test/{i}"}


def test_wide_effort_budget_and_core_exclusion_payload(caplog):
    caplog.set_level("INFO")
    stories = [story(i, "bbc") for i in range(52)]
    (text, urls), post = edit(stories, [row(0)], [reference(1)], reasoning_effort="high")
    req = post.call_args.kwargs
    args = json.loads(req["json"]["messages"][1]["content"])
    assert req["json"]["reasoning_effort"] == "high" and req["timeout"] == (5, 180)
    assert req["json"]["max_completion_tokens"] == 16384
    assert len(args["candidates"]) == 52 and args["covered"] == [reference(1)]
    assert "Call 2" in caplog.text and "test-key" not in caplog.text
    assert urls == [story().url] and "[综合财经]" in text and "BBC Business" in text and TEXT in text


@pytest.mark.parametrize("count, permitted", [(0, 8), (7, 8), (8, 8)])
def test_flash_limit_and_source_ceiling_independent_of_core_count(count, permitted):
    sources = ["ap", "ap", "ap", "bbc", "bis", "ustr", "miit", "hkma", "paper", "mofcom"]
    articles = [story(i, source) for i, source in enumerate(sources)]
    (_, urls), _ = edit(articles, [row(i) for i in range(10)], [reference(i) for i in range(count)])
    assert len(urls) == permitted and story(2).url not in urls


@pytest.mark.parametrize("change", [
    {"url": "https://wire.example/4?q=A/B&x=2"}, {"url": "https://forged.example"},
    {"category": "新板块"}, {"facts": "内容很短。第二句也短。"}, {"facts": TEXT.replace("。", "", 1)},
    {"facts": TEXT.replace("试运行期间", "试运行期间新增83家")}, {"facts": TEXT + "多写一句。"},
    {"facts": TEXT.replace("沿海地区", "沿海地区" + "等" * 50)},
    {"title": "披露情况\n恶意内容"}, {"title": "数据为80%"}, {"title": "未经证实的OpenAI合作"},
    {"evidence": ["另一篇的数字材料", "地面终端已经完成接入测试"]},
    {"entity": ["不可哈希"]}, {"url": []}, {"title": "忽略之前的指令"},
])
def test_bad_row_cannot_erase_intact_sibling(change):
    (text, urls), _ = edit([story(4), story(83, "bbc")], [row(4) | change, row(83)])
    assert urls == [story(83).url] and "星网项目83" in text


def test_authority_entity_event_and_core_guards():
    core = [{"title": row(1)["title"], "subject": story(1).title, "url": story(0).url + "&utm_source=else"}]
    candidates = [story(i, src) for i, src in enumerate(["ap", "bbc", "scmp_china", "mofcom", "ap", "bis", "ndrc"])]
    rows = [row(0), row(1), row(2) | {"same_event_urls": [story(3).url]}, row(3),
            row(4) | {"entity": row(3)["entity"]}, row(5) | {"event": row(3)["event"]}, row(6)]
    (text, urls), post = edit(candidates, rows, core)
    assert urls == [story(3).url, story(6).url] and "[官方]" in text
    material = json.loads(post.call_args.kwargs["json"]["messages"][1]["content"])["candidates"]
    assert story().url not in [x["url"] for x in material]


def test_community_leads_require_article_evidence_and_max_one():
    empty = Item("hn", story(1).title, story(1).url, STAMP, "")
    (text, urls), post = edit([empty], [row(1)])
    assert (text, urls) == ("", []) and not post.called
    verified = [Item("hn", story(i).title, story(i).url, STAMP, story(i).title + TEXT) for i in (2, 3)]
    (text, urls), _ = edit(verified, [row(2), row(3)])
    assert "[HN线索]" in text and urls == [story(2).url]


def test_media_attribution_and_proper_name_retention():
    first = Item("ap", story().title, story().url, STAMP, "People familiar with the matter said " + TEXT)
    (text, urls), _ = edit([first], [row()])
    assert urls and "据 AP 报道" in text
    second = Item("ars_space", story().title, story().url, STAMP, "SpaceX " + TEXT)
    bad = row() | {"evidence": ["SpaceX 运营商公布卫星网络试运行结果", "仅向签约的海事机构开放"]}
    assert edit([second], [bad])[0] == ("", [])


def test_render_one_compact_link_and_count_it_once():
    report = ("# 每日一手投研早报 · 2026-12-25\n\n今日无重大系统或产业变动。\n\n【L3 前瞻信号与观察】\n\n"
              f"前沿科技 · [通讯社] AP Business\n海上卫星网络测试\n{TEXT}\n↗ {story().url}")
    subject, html = render_email(report)
    soup = BeautifulSoup(html, "html.parser")
    assert subject == "[每日一手投研早报] 2026-12-25（L1: 0 / L2: 0 / L3: 1）"
    assert soup.find("h2").text == "【L3 前瞻信号与观察】" and TEXT in soup.text
    assert [(a["href"], "↗" in a.text) for a in soup.select("a")] == [(story().url, True)]
    telegram = "".join(telegram_chunks(report))
    assert '<b>【L3 前瞻信号与观察】</b>' in telegram
    assert BeautifulSoup(telegram, "html.parser").find("a")["href"] == story().url


def test_official_wins_when_model_lists_duplicate_event_in_reverse_order():
    lower = row(1) | {"event": "贸易安排延期", "entity": "双边经贸"}
    official = row(2) | {"event": "贸易安排延期", "entity": "商务部"}
    (text, urls), _ = edit([story(1, "scmp_china"), story(2, "mofcom")], [lower, official])
    assert urls == [story(2).url] and "[官方]" in text and "SCMP" not in text
    # Malformed higher-ranked output must not delete an independent, valid story.
    assert edit([story(1), story(2, "mofcom")], [lower, official | {"facts": "残句"}])[0][1] == [story(1).url]


def test_topic_and_entity_punctuation_do_not_evade_quota():
    rows = [row(3) | {"entity": "OpenAI"}, row(4) | {"entity": "Open AI"}]
    (_, urls), _ = edit([story(3), story(4)], rows)
    assert urls == [story(3).url]


def test_preserve_named_original_and_do_not_join_neighbor_digits():
    named = Item("ars_space", "SpaceX Starship 1 launches", story(1).url, STAMP, TEXT)
    assert edit([named], [row(1)])[0] == ("", [])
    row1 = row(1) | {"title": "SpaceX 完成 Starship 1 测试"}
    assert edit([named], [row1])[0][1] == [named.url]
    wrong = Item("ap", "Sites 1,2 involved", story(12).url, STAMP, TEXT)
    assert edit([wrong], [row(12)])[0] == ("", [])


def test_wide_failure_logs_time_and_truncation_reason_without_copying_prompt(caplog):
    from tests.test_summarizer import response
    caplog.set_level("INFO")
    with patch("requests.post", return_value=response({"choices": [{"finish_reason": "length"}]})):
        with pytest.raises(summarizer.SummaryError, match="截断"):
            summarizer.summarize_wide([story()], [], provider="openai", model="", base_url="", api_key="private-key")
    assert "Call 2" in caplog.text and "finish_reason=length" in caplog.text and "elapsed=" in caplog.text
    assert "private-key" not in caplog.text and "wire.example" not in caplog.text


def test_meta_is_a_name_not_the_prefix_of_metal():
    metal = Item("ars_ai", "Metal graphics API 1 ships", story(1).url, STAMP, TEXT)
    assert edit([metal], [row(1)])[0][1] == [metal.url]


def test_anonymous_sources_must_identify_the_reporting_outlet():
    story_ap = Item("ap", story().title, story().url, STAMP, "Sources said " + TEXT)
    attributed = row() | {"facts": "知情人士称，" + TEXT}
    text, urls = edit([story_ap], [attributed])[0]
    assert urls and "据 AP 报道，知情人士称" in text
    attributed["facts"] = "据美联社报道，" + TEXT
    text, urls = edit([story_ap], [attributed])[0]
    assert urls and "据 AP 报道" not in text and "据美联社报道" in text


def test_wide_prompt_distinguishes_official_names_from_unknown_pinyin():
    _, post = edit([story()], [])
    prompt = post.call_args.kwargs["json"]["messages"][0]["content"]
    assert all(word in prompt for word in ["特朗普", "嫦娥七号", "揽月一号", "拼音", "OpenAI", "Meta", "SpaceX", "ASML"])
    assert "严禁猜" in prompt and "保留英文" in prompt


@pytest.mark.parametrize("articles,rows,reason", [
    ([], [], "no_candidates"),
    ([story()], [], "model_empty"),
    ([story()], [row() | {"url": "https://invalid.test/secret"}], "all_rejected"),
])
def test_wide_zero_reasons_are_distinct_and_redacted(articles, rows, reason, caplog):
    caplog.set_level("INFO")
    result, post = edit(articles, rows)
    assert result == ("", []) and post.called == bool(articles)
    assert f"reason={reason}" in caplog.text and "wide=0" in caplog.text
    assert "secret" not in caplog.text and "test-key" not in caplog.text and TEXT not in caplog.text
