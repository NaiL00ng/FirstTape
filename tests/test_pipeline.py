import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest
import yaml

from src import main
from src.config import ENV_KEYS, ROOT, load_settings
from src.impact import Story
from src.models import Item


@pytest.fixture
def pipeline(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("src.config.load_dotenv", lambda *args, **kwargs: None)
    for name in ENV_KEYS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("LLM_PROVIDER", "openai")
    monkeypatch.setenv("LLM_API_KEY", "test-only")
    monkeypatch.setenv("RESEND_API_KEY", "unit-test")
    monkeypatch.setenv("EMAIL_TO", "reader@example.org")
    frozen = datetime(2026, 12, 7, 12, tzinfo=UTC)
    monkeypatch.setattr(main, "datetime", Mock(now=Mock(return_value=frozen)))
    entries = [Item("Fed", "Policy change", "https://example.org/policy", frozen),
               Item("Fed", "Other", "https://example.org/other", frozen)]
    monkeypatch.setattr(main.fred, "fetch", lambda *args: ("| 流动性 | 数值 |", []))
    monkeypatch.setattr(main.sec, "fetch", lambda *args: ([], ["SEC HTTP 403"]))
    monkeypatch.setattr(main.rss, "fetch", lambda *args: (entries, []))
    monkeypatch.setattr(main.hn, "fetch", lambda *args: ([], []))
    summary = Mock(return_value=[Story("L2", "利率公告", "会议已结束。", "影响融资。", entries[0].url)])
    send = Mock()
    from src.fetchers import broad
    monkeypatch.setattr(broad, "fetch", lambda *a, **kw: broad.Pool())
    monkeypatch.setattr(main, "summarize", summary)
    monkeypatch.setattr(main, "deliver", send)
    return summary, send


@pytest.mark.parametrize(("stamp", "timezone", "cli", "hours", "reason"), [
    ("2026-12-08T02:00Z", "America/New_York", [], 74, "周一自动扩展"),  # UTC Tuesday
    ("2026-12-08T02:00Z", "UTC", [], 26, "常规窗口"),
    ("2026-12-09T12:00Z", "America/New_York", [], 26, "常规窗口"),
    ("2026-12-10T12:00Z", "America/New_York", [], 26, "常规窗口"),
    ("2026-12-11T12:00Z", "America/New_York", [], 26, "常规窗口"),
    ("2026-12-08T12:00Z", "America/New_York", [], 26, "常规窗口"),
    ("2026-12-07T04:30Z", "America/New_York", [], 26, "常规窗口"),  # EST Sunday
    ("2026-07-06T04:30Z", "America/New_York", [], 74, "周一自动扩展"),  # EDT Monday
    ("2026-12-07T12:00Z", "America/New_York", ["--lookback-hours", "9"], 9, "命令行覆盖"),
])
def test_window_applies_to_fetch_filter_header_and_log(pipeline, monkeypatch, caplog,
                                                        stamp, timezone, cli, hours, reason):
    now = datetime.fromisoformat(stamp)
    main.datetime.now.return_value = now
    settings = load_settings()
    settings.data["schedule_timezone"] = timezone
    monkeypatch.setattr(main, "load_settings", lambda: settings)
    hn_fetch = Mock(return_value=([], []))
    monkeypatch.setattr(main.hn, "fetch", hn_fetch)
    old = Item("Weekend", "Release", "https://example.org/prior", now - timedelta(hours=60))
    monkeypatch.setattr(main.rss, "fetch", lambda *args: ([old], []))
    caplog.set_level("INFO", logger="daily_brief")

    assert main.main(["--dry-run", "--no-llm", *cli]) == 0
    report = Path("output/latest_brief.md").read_text(encoding="utf-8")
    note = f"回看窗口：{hours}h（{reason}）"
    assert note in report.split("## 宏观流动性")[0] and note in caplog.text
    assert hn_fetch.call_args.args[2] == now - timedelta(hours=hours)
    assert f"Weekend：1 → {int(hours >= 60)}" in report
    assert not Path("state/seen_urls.json").exists()


def test_old_config_keeps_its_window_on_monday(tmp_path, pipeline, monkeypatch):
    data = yaml.safe_load((ROOT / "config.yaml").read_text(encoding="utf-8"))
    data["lookback_hours"] = 32
    for key in ("monday_lookback_hours", "schedule_timezone"):
        data.pop(key, None)
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(data), encoding="utf-8")
    monkeypatch.setattr(main, "load_settings", lambda: load_settings(path))
    assert main.main(["--dry-run", "--no-llm"]) == 0
    assert "回看窗口：32h" in Path("output/latest_brief.md").read_text(encoding="utf-8")


def test_diagnostic_shows_source_failure_and_never_sends(pipeline):
    summary, send = pipeline
    assert main.main(["--dry-run", "--no-llm", "--lookback-hours", "48"]) == 0
    report = Path("output/latest_brief.md").read_text(encoding="utf-8")
    assert report.index("| 流动性") < report.index("候选") < report.index("SEC HTTP 403")
    summary.assert_not_called()
    send.assert_not_called()
    assert not Path("state").exists()


def test_preview_never_checkpoints_without_delivery(pipeline):
    _, send = pipeline
    assert main.main(["--dry-run"]) == 0
    assert not Path("state").exists()
    assert main.main(["--dry-run", "--update-state"]) == 0
    assert not Path("state").exists()
    send.assert_not_called()


def test_required_delivery_must_finish_before_checkpoint(pipeline):
    _, send = pipeline
    send.side_effect = RuntimeError("HTTP 503")
    assert main.main([]) != 0
    assert not Path("state").exists()
    send.side_effect = None
    assert main.main([]) == 0
    assert set(json.loads(Path("state/seen_urls.json").read_text())) == {"https://example.org/policy"}


def test_no_route_fails_before_fetching_but_allows_preview(pipeline, monkeypatch):
    summary, send = pipeline
    monkeypatch.delenv("RESEND_API_KEY")
    assert main.main([]) == 1
    summary.assert_not_called()
    send.assert_not_called()
    assert not Path("output").exists()
    assert main.main(["--dry-run"]) == 0
    assert not Path("state").exists()


def test_email_success_telegram_failure_preserves_prior_checkpoint(pipeline, monkeypatch):
    from src.notifier import deliver

    monkeypatch.setattr(main, "deliver", deliver)
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "test-token")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "test-chat")
    checkpoint = Path("state/seen_urls.json")
    checkpoint.parent.mkdir()
    original = b'{"https://example.org/previous":"2026-12-06T00:00:00+00:00"}'
    checkpoint.write_bytes(original)
    contacted = []

    def post(url, **kwargs):
        contacted.append(url)
        reply = MagicMock()
        reply.__enter__.return_value = reply
        reply.status_code = 200 if "api.resend.com" in url else 403
        reply.iter_content.return_value = [b'{"id":"accepted-by-email-provider"}']
        return reply

    monkeypatch.setattr("requests.post", post)
    assert main.main([]) == 1
    assert [url.split("/")[2] for url in contacted] == ["api.resend.com", "api.telegram.org"]
    assert checkpoint.read_bytes() == original


def test_model_failure_is_distinct_from_a_quiet_day(pipeline):
    from src.summarizer import SummaryError

    summary, _ = pipeline
    summary.side_effect = SummaryError("openai 模型请求失败（HTTP 429）")
    assert main.main(["--dry-run"]) == 0
    report = Path("output/latest_brief.md").read_text(encoding="utf-8")
    assert "| 流动性" in report and "HTTP 429" in report
    assert "今日无重大系统或产业变动。" not in report
    assert not Path("state").exists()

@pytest.mark.parametrize("requested,finish,expected", [
    ("2026-12-07", "2026-12-07T12:15:00-05:00", 0),
    ("2026-12-06", "2026-12-07T12:15:00-05:00", 1),
    ("2026-12-07", "2026-12-08T00:00:01-05:00", 1),
])
def test_cloud_delivery_uses_reserved_edition_through_send(pipeline, monkeypatch, requested, finish, expected):
    _, send = pipeline
    monkeypatch.setenv("BRIEF_EDITION_DATE", requested)
    main.datetime.now.side_effect = [datetime(2026, 12, 7, 17, tzinfo=UTC), datetime.fromisoformat(finish)]
    assert main.main([]) == expected
    assert send.call_count == (1 if expected == 0 else 0)
    assert Path("state/seen_urls.json").exists() == (expected == 0)


@pytest.mark.parametrize("start,finish,day,automatic,expected", [
    ("2026-12-11T12:17Z", "2026-12-11T14:16:59Z", "2026-12-11", True, "delivered"),
    ("2026-07-06T12:17Z", "2026-07-06T14:17Z", "2026-07-06", True, "expired"),
    ("2026-12-11T14:17Z", None, "2026-12-11", True, "expired"),
    ("2026-12-12T05:53Z", None, "2026-12-11", True, "expired"),
    ("2026-12-12T12:17Z", None, "2026-12-12", True, "reject"),
    ("2026-12-11T12:16:59Z", None, "2026-12-11", True, "reject"),
    ("2026-12-12T05:53Z", "2026-12-12T05:54Z", "2026-12-12", False, "delivered"),
])
def test_delivery_window_gates_fetch_and_transport(pipeline, monkeypatch, tmp_path, start, finish, day,
                                                  automatic, expected):
    summary, send = pipeline
    monkeypatch.setenv("BRIEF_AUTOMATIC", str(automatic).lower())
    monkeypatch.setenv("BRIEF_EDITION_DATE", day)
    output = tmp_path / "step.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    main.datetime.now.side_effect = [datetime.fromisoformat(s) for s in (start, finish) if s]
    read = Mock(return_value={})
    monkeypatch.setattr(main, "load_seen", read)
    assert main.main([]) == (1 if expected == "reject" else 0)
    assert read.called == summary.called == bool(finish)
    assert send.called == Path("state/seen_urls.json").exists() == (expected == "delivered")
    if expected == "reject":
        assert not output.exists()
    else:
        assert output.read_text().strip() == expected + "=true"


def test_cloud_preview_does_not_send_a_late_notice(pipeline, monkeypatch, tmp_path):
    monkeypatch.setenv("BRIEF_AUTOMATIC", "true")
    monkeypatch.setenv("BRIEF_EDITION_DATE", "2026-12-04")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "step"))
    assert main.main(["--dry-run"]) == 0
    assert not (tmp_path / "step").exists() and not Path("state").exists()
    pipeline[1].assert_not_called()


@pytest.mark.parametrize("finish,expected", [("03:22:59", "delivered"), ("03:23:00", "expired")])
def test_china_edition_deadline_at_transport(pipeline, monkeypatch, tmp_path, finish, expected):
    for source in (main.cn_macro, main.cn_disclosures, main.cn_official):
        monkeypatch.setattr(source, "fetch", Mock(return_value=("", []) if source is main.cn_macro else ([], [])))
    monkeypatch.setenv("BRIEF_AUTOMATIC", "true")
    monkeypatch.setenv("BRIEF_EDITION_DATE", "2026-12-11")
    output = tmp_path / "result"
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    main.datetime.now.side_effect = [datetime.fromisoformat("2026-12-11T" + t + "Z") for t in ("01:23:00", finish)]
    assert main.main(["--config", str(ROOT / "config.cn.yaml")]) == 0
    assert output.read_text().strip() == expected + "=true"
    assert pipeline[1].called == Path("state/seen_urls_cn.json").exists() == (expected == "delivered")
    assert not Path("state/seen_urls.json").exists()


def test_real_editors_run_in_order_and_checkpoint_one_combined_report(pipeline, monkeypatch):
    from src import summarizer
    from src.fetchers import broad
    from src.email_render import render_email
    from tests.test_p2_editor import row, story
    from tests.test_summarizer import openai_response, selection

    _, send = pipeline
    monkeypatch.setenv("DAILY_REASONING_EFFORT", "high")
    monkeypatch.setattr(main, "summarize", summarizer.summarize)
    winner = selection() | {"url": "https://example.org/policy"}
    stages = []

    def fetch(feeds, seen, now, hours):
        stages.append(("fetch", hours))
        return broad.Pool([story(), story(2)], 7, 8, ["USTR"])

    def post(url, **kwargs):
        body = kwargs["json"]
        content = json.loads(body["messages"][1]["content"])
        assert body["reasoning_effort"] == "high"
        if isinstance(content, list):
            stages.append(("core", len(content)))
            return openai_response([winner])
        stages.append(("wide", len(content["candidates"])))
        assert content["covered"] == [{"title": winner["title"], "subject": "Policy change",
                                       "facts": winner["facts"], "url": winner["url"],
                                       "event": winner["event"], "entity": winner["entity"], "badge": "官方"}]
        return openai_response([row(), row(2) | {"url": "https://bad.test/forged"}])

    monkeypatch.setattr(broad, "fetch", fetch)
    monkeypatch.setattr("requests.post", post)
    assert main.main([]) == 0
    assert stages == [("core", 2), ("fetch", 72), ("wide", 2)]
    assert send.call_count == 1
    report = send.call_args.args[0]
    assert report.index("| 流动性") < report.index("【L1") < report.index("【L3") < report.index("数据覆盖提示")
    assert "7/8" in report and "USTR" in report and "forged" not in report
    subject, html = render_email(report, brief_title=send.call_args.kwargs["brief_title"])
    assert "L1: 1 / L2: 0 / L3: 1" in subject and "↗" in html
    assert story().url in report  # Unmodified evidence URL, including the publisher's query.
    assert set(json.loads(Path("state/seen_urls.json").read_text())) == {winner["url"], "https://wire.example/0"}


def test_core_error_never_requests_wide_or_masks_core_failure(pipeline, monkeypatch):
    from src.fetchers import broad
    summary, send = pipeline
    summary.side_effect = RuntimeError("private")
    calls = []
    monkeypatch.setattr(broad, "fetch", lambda *a, **kw: calls.append("fetched"))
    assert main.main(["--dry-run"]) == 0
    text = Path("output/latest_brief.md").read_text(encoding="utf-8")
    assert "文本分级暂不可用" in text and "【L3" not in text and "private" not in text
    assert not calls and not send.called and not Path("state").exists()


@pytest.mark.parametrize("failure", ["model", "collector", "bad-json"])
def test_wide_failures_preserve_core_and_one_delivery(pipeline, monkeypatch, failure, caplog):
    from src.fetchers import broad
    from tests.test_p2_editor import story
    from tests.test_summarizer import response

    _, send = pipeline
    def fetch(*args):
        if failure == "collector":
            raise RuntimeError("private")
        return broad.Pool([story()], 1, 1)

    def post(*args, **kwargs):
        if failure == "bad-json":
            return response({"choices": [{"finish_reason": "stop", "message": {"content": '{"bad":true}'}}]})
        raise TimeoutError("private")

    monkeypatch.setattr(broad, "fetch", fetch)
    monkeypatch.setattr("requests.post", post)
    assert main.main([]) == 0
    assert send.call_count == 1
    text = send.call_args.args[0]
    assert "【L2" in text and "【L3" not in text and "广域降级" in text and "private" not in text
    reason = "collector_failure" if failure == "collector" else "model_failure"
    assert f"reason={reason}" in caplog.text and "wide=0" in caplog.text and "private" not in caplog.text
    assert set(json.loads(Path("state/seen_urls.json").read_text())) == {"https://example.org/policy"}


def test_quiet_core_allows_wide_but_preview_and_delivery_failure_never_write(pipeline, monkeypatch):
    from src.fetchers import broad
    from tests.test_p2_editor import row, story
    from tests.test_summarizer import openai_response
    summary, send = pipeline
    summary.return_value = []
    monkeypatch.setattr(broad, "fetch", lambda *a: broad.Pool([story()], 1, 1))
    monkeypatch.setattr("requests.post", lambda *a, **kw: openai_response([row()]))
    assert main.main(["--dry-run"]) == 0
    report = Path("output/latest_brief.md").read_text(encoding="utf-8")
    assert "今日无重大系统或产业变动。\n\n【L3 前瞻信号与观察】" in report
    assert not send.called and not Path("state").exists()
    send.side_effect = RuntimeError("delivery failed")
    assert main.main([]) == 1
    assert "【L3 前瞻信号与观察】" in send.call_args.args[0] and not Path("state").exists()


def test_little_time_left_after_call_one_preserves_delivery(pipeline, monkeypatch, caplog):
    from src.fetchers import broad

    _, send = pipeline
    monkeypatch.setenv("BRIEF_EDITION_DATE", "2026-12-11")
    monkeypatch.setenv("BRIEF_AUTOMATIC", "true")
    main.datetime.now.return_value = datetime.fromisoformat("2026-12-11T14:15:00Z")
    calls = []
    monkeypatch.setattr(broad, "fetch", lambda *args: calls.append(True))
    assert main.main([]) == 0
    assert not calls and send.call_count == 1
    assert "投递窗口" in send.call_args.args[0] and "【L2" in send.call_args.args[0]
    assert "reason=budget_skip stage=fetch" in caplog.text


def test_check_budget_again_before_second_call(monkeypatch, caplog):
    from tests.test_p2_editor import story

    monkeypatch.setattr(main, "monotonic", Mock(side_effect=[10.0, 108.0]))
    fetch = Mock(return_value=main.broad.Pool([story()], 1, 1))
    editor = Mock()
    monkeypatch.setattr(main.broad, "fetch", fetch)
    monkeypatch.setattr(main, "summarize_wide", editor)
    text, urls, _ = main._wide({"bbc": "https://site.test/"}, {}, datetime.now(UTC), 26,
                               331.0, [], {}, False)
    fetch.assert_called_once()
    editor.assert_not_called()
    assert (text, urls) == ("", []) and "reason=budget_skip stage=edit" in caplog.text


@pytest.mark.parametrize("case", [
    "all_sources_failed", "unsafe_inputs", "invalid_port", "timeout", "truncated", "bad_json", "bad_row",
    "valid_empty", "outside_window",
])
def test_reachable_core_with_parseable_items_allows_wide_news(pipeline, monkeypatch, case):
    from src import summarizer
    from tests.test_summarizer import openai_response, response, selection

    _, send = pipeline
    monkeypatch.setattr(main, "summarize", summarizer.summarize)
    wide = Mock(return_value=main.broad.Pool([], 8, 8))
    monkeypatch.setattr(main.broad, "fetch", wide)
    if case == "all_sources_failed":
        for mod in (main.rss, main.sec, main.hn):
            monkeypatch.setattr(mod, "fetch", Mock(side_effect=TimeoutError("private")))
    elif case in {"outside_window", "unsafe_inputs", "invalid_port"}:
        url = {"unsafe_inputs": "https://example.org/invalid link",
               "invalid_port": "https://example.org:broken/item"}.get(case, "https://example.org/old")
        stamp = main.datetime.now() - timedelta(days=8 if case == "outside_window" else 0)
        monkeypatch.setattr(main.rss, "fetch", Mock(return_value=([Item("Fed", "News", url, stamp)], [])))

    reply = {
        "valid_empty": openai_response([]),
        "timeout": main.requests.Timeout("private"),
        "truncated": response({"choices": [{"finish_reason": "length", "message": {"content": '{"items":[]}'}}]}),
        "bad_json": response({"choices": [{"finish_reason": "stop", "message": {"content": "{"}}]}),
        "bad_row": openai_response([selection()]),  # foreign URL
    }
    post = Mock(side_effect=[reply[case]] if case in reply else [])
    monkeypatch.setattr("requests.post", post)
    assert main.main(["--dry-run"]) == 0
    report = Path("output/latest_brief.md").read_text(encoding="utf-8")
    quiet = case in {"valid_empty", "outside_window", "bad_row"}
    assert wide.called == quiet and ("今日无重大系统或产业变动。" in report) == quiet
    assert post.call_count == int(case in reply) and "private" not in report
    assert not send.called and not Path("state").exists()


@pytest.mark.parametrize("market", ["us", "cn"])
@pytest.mark.parametrize("language", ["Mandarin", "English"])
@pytest.mark.parametrize("case", ["partial", "all_invalid", "timeout", "invalid_envelope", "bad_json", "http_error"])
def test_core_row_isolation_and_envelope_errors(pipeline, monkeypatch, caplog, market, language, case):
    from src import summarizer
    from tests.test_daily_english import BASE, FLASH, MATERIAL
    from tests.test_p2_editor import row, story
    from tests.test_summarizer import openai_response, response, selection

    args = ["--dry-run"]
    if market == "cn":
        args.extend(["--config", str(ROOT / "config.cn.yaml")])
        monkeypatch.setattr(main.cn_macro, "fetch", lambda *a, **kw: ("FDR007", []))
        monkeypatch.setattr(main.cn_disclosures, "fetch", lambda *a: ([], []))
        monkeypatch.setattr(main.cn_official, "fetch", lambda *a: ([], []))
        monkeypatch.setattr(main.cn_official, "enrich", lambda items, *a: items)
    monkeypatch.setenv(f"{market.upper()}_BRIEF_LANGUAGE", language)
    monkeypatch.setattr(main, "summarize", summarizer.summarize)
    monkeypatch.setattr(main.fred, "fetch", lambda *a, **kw: ("SOFR", []))
    _, send = pipeline
    en = language == "English"
    good = (BASE | {"facts": "The Fed announced a policy change."} if en else selection()) | {
        "url": "https://example.org/policy"}
    bad = good | {"url": "https://example.org/other", "title": "private\ntext"}
    offer = Item("miit", "Sensor trial", FLASH["url"], main.datetime.now(), MATERIAL) if en else story(0, "miit")
    wide = Mock(return_value=main.broad.Pool([offer], 8, 8))
    monkeypatch.setattr(main.broad, "fetch", wide)
    proceed = case in {"partial", "all_invalid"}
    if proceed:
        replies = [openai_response([bad, good] if case == "partial" else [bad]),
                   openai_response([bad]), openai_response([FLASH if en else row()])]
    else:
        replies = [{"timeout": main.requests.Timeout("private"),
                    "invalid_envelope": response({"choices": [{"finish_reason": "stop",
                                                               "message": {"content": '{"items":{}}'}}]}),
                    "bad_json": response({"choices": [{"finish_reason": "stop", "message": {"content": "{"}}]}),
                    "http_error": response({"message": "private"}, 503)}[case]]
    post = Mock(side_effect=replies)
    monkeypatch.setattr("requests.post", post)
    assert main.main(args) == 0
    filename = "latest_brief_cn.md" if market == "cn" else "latest_brief.md"
    report = (Path("output") / filename).read_text("utf-8")
    if proceed:
        supplement = main.daily_en.CN_SYSTEM if en else summarizer._CN_SYSTEM
        for request in post.call_args_list[:2]:
            system = request.kwargs["json"]["messages"][0]["content"]
            assert (supplement in system) == (market == "cn")
    assert wide.called == proceed and post.call_count == (3 if proceed else 1)
    assert (offer.url in report) == proceed
    assert (good["url"] in report) == (case == "partial")
    assert ("reason=core_failure" in caplog.text) == (not proceed)
    assert "private" not in report + caplog.text
    assert not send.called and not Path("state").exists()


@pytest.mark.parametrize("language", ["Mandarin", "English"])
@pytest.mark.parametrize("exact_link", [True, False])
def test_repair_binds_exact_link_but_checkpoints_only_public_identifiers(
        pipeline, monkeypatch, caplog, language, exact_link):
    from src import summarizer
    from tests.test_daily_english import BASE, CORE
    from tests.test_summarizer import openai_response

    _, send = pipeline  # Temporary directory and a fake delivery transport.
    monkeypatch.setenv("US_BRIEF_LANGUAGE", language)
    monkeypatch.setattr(main, "summarize", summarizer.summarize)
    monkeypatch.setattr(main.fred, "fetch", lambda *a, **kw: ("SOFR", []))
    canonical = "https://example.org/release?id=42"
    original = canonical + "&utm_source=fixture-only&ref=sample"
    item = Item(CORE.source, CORE.title, original, main.datetime.now(), CORE.summary)
    monkeypatch.setattr(main.rss, "fetch", lambda *a: ([item], []))
    repaired = BASE | {"url": original}
    if language == "Mandarin":
        repaired.update(title="国家统计局修订国内生产总值", facts=CORE.summary,
                        entity="国家统计局", event="国内生产总值修订", category="宏观与产业",
                        impact="修订可能改变杠杆率的计算基数。")
    invalid = repaired | {"impact": "draft-only\nline"}
    reply = repaired if exact_link else repaired | {"url": canonical}
    post = Mock(side_effect=[openai_response([invalid]), openai_response([reply])])
    monkeypatch.setattr("requests.post", post)
    caplog.set_level("INFO", logger="src.summarizer")

    assert main.main([]) == 0
    assert post.call_count == 2 and send.call_count == 1
    report = send.call_args.args[0]
    assert (original in report) == exact_link
    assert (repaired["title"] in report) == exact_link
    seen = Path("state/seen_urls.json").read_text(encoding="utf-8")
    assert set(json.loads(seen)) == ({canonical} if exact_link else set())
    assert "fixture-only" not in seen + caplog.text
    assert "draft-only" not in report + caplog.text
    assert ("reason=bad_url" in caplog.text) == (not exact_link)


@pytest.fixture
def manual_dispatch(pipeline, monkeypatch, tmp_path):
    for key, value in {
        "GITHUB_ACTIONS": "true", "GITHUB_EVENT_NAME": "workflow_dispatch",
        "GITHUB_REF": "refs/heads/main", "GITHUB_OUTPUT": str(tmp_path / "outputs"),
        "BRIEF_AUTOMATIC": "false", "BRIEF_EDITION_DATE": "", "DRY_RUN": "false",
        "BRIEF_TEST_DELIVERY": "true", "TELEGRAM_BOT_TOKEN": "mock", "TELEGRAM_CHAT_ID": "1",
        "DISCORD_WEBHOOK_URL": "https://example.org/mock",
    }.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(main.cn_macro, "fetch", lambda *a: ("中国宏观样本", []))
    monkeypatch.setattr(main.cn_official, "fetch", lambda *a: ([], []))
    monkeypatch.setattr(main.cn_disclosures, "fetch", lambda *a: ([], []))
    return pipeline


@pytest.fixture
def manual_test_mail(manual_dispatch, monkeypatch, tmp_path):
    # Exercise both mail encoders. No SMTP connection or HTTP request leaves the test.
    summary, live_delivery = manual_dispatch
    smtp, post = Mock(), Mock(return_value={"id": "test"})
    monkeypatch.setattr("src.notifier._send_smtp", smtp)
    monkeypatch.setattr("src.notifier._post_json", post)
    monkeypatch.setattr("src.notifier._send_telegram", lambda *a: pytest.fail("Telegram"))
    monkeypatch.setattr("src.notifier.send_discord", lambda *a: pytest.fail("Discord"))
    monkeypatch.setattr(main, "load_seen", lambda *a: pytest.fail("read production state"))
    monkeypatch.setattr(main, "write_seen", lambda *a: pytest.fail("wrote production state"))
    yield summary, smtp, post
    live_delivery.assert_not_called()
    assert not (tmp_path / "outputs").exists()  # neither delivered nor expired
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize("cn", [False, True])
@pytest.mark.parametrize("provider", ["smtp", "resend"])
def test_manual_test_delivery_is_one_labelled_email_only(manual_test_mail, monkeypatch, cn, provider):
    summary, smtp, post = manual_test_mail
    if provider == "smtp":  # Resend and both chat channels also configured
        monkeypatch.setenv("SMTP_USER", "sender@example.org")
        monkeypatch.setenv("SMTP_PASSWORD", "mock")
    args = ["--config", str(ROOT / "config.cn.yaml")] if cn else []
    assert main.main(args) == 0
    summary.assert_called_once()
    if provider == "smtp":
        smtp.assert_called_once()
        post.assert_not_called()
        message = smtp.call_args.args[0]
        assert message["To"] == "reader@example.org"
        subject = message["Subject"]
        bodies = [message.get_body((kind,)).get_content() for kind in ("plain", "html")]
    else:
        smtp.assert_not_called()
        post.assert_called_once()
        service, _, payload, _ = post.call_args.args
        assert service == "Resend" and payload["to"] == ["reader@example.org"]
        subject, bodies = payload["subject"], [payload["text"], payload["html"]]
    title = "每日一手投研早报（A股）" if cn else "每日一手投研早报"
    assert subject == f"【测试】[{title}] 2026-12-07（L1: 0 / L2: 1 / L3: 0）"
    for body in bodies:
        assert "【测试】" in body and "利率公告" in body
        assert ("中国宏观样本" if cn else "流动性") in body


@pytest.mark.parametrize("override,args", [
    ({"GITHUB_EVENT_NAME": "schedule"}, []), ({"GITHUB_ACTIONS": "false"}, []),
    ({"GITHUB_REF": "refs/heads/dev"}, []), ({"BRIEF_AUTOMATIC": "true"}, []),
    ({"BRIEF_EDITION_DATE": "2026-12-07"}, []), ({"DRY_RUN": "true"}, []),
    ({"BRIEF_TEST_DELIVERY": "typo"}, []), ({"RESEND_API_KEY": ""}, []),
    ({}, ["--dry-run"]), ({}, ["--no-llm"]), ({}, ["--update-state"]),
])
def test_delivery_rejects_unsafe_test_mode_before_fetch(manual_test_mail, monkeypatch, override, args):
    summary, smtp, post = manual_test_mail
    for key, value in override.items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(main.fred, "fetch", lambda *a: pytest.fail("unexpected fetch"))
    assert main.main(args) == 1
    for call in (summary, smtp, post):
        call.assert_not_called()


def test_delivery_failure_in_test_mode_cannot_fall_back_to_live(manual_test_mail, caplog):
    _, smtp, post = manual_test_mail
    post.side_effect = OSError("private-recipient-and-key")
    assert main.main([]) == 1
    post.assert_called_once()
    smtp.assert_not_called()
    assert "private-recipient-and-key" not in caplog.text


@pytest.mark.parametrize("cn", [False, True])
@pytest.mark.parametrize("event", ["schedule", "workflow_dispatch"])
def test_same_day_test_before_and_after_live_run_never_consumes_edition(
        manual_dispatch, monkeypatch, tmp_path, cn, event):
    summary, live = manual_dispatch
    test_mail = Mock()
    monkeypatch.setattr(main, "send_test_email", test_mail)
    args = ["--config", str(ROOT / "config.cn.yaml")] if cn else []
    state = tmp_path / ("state/seen_urls_cn.json" if cn else "state/seen_urls.json")
    outputs = tmp_path / "outputs"
    main.datetime.now.return_value = datetime.fromisoformat(
        "2026-12-08T01:53Z" if cn else "2026-12-08T12:47Z")
    assert main.main(args) == 0
    assert not state.exists() and not outputs.exists()
    live.assert_not_called()

    # A scheduled or Worker-triggered live run for the same market day still sends.
    with monkeypatch.context() as scheduled:
        scheduled.setenv("GITHUB_EVENT_NAME", event)
        scheduled.setenv("BRIEF_TEST_DELIVERY", "false")
        scheduled.setenv("BRIEF_AUTOMATIC", "true")
        scheduled.setenv("BRIEF_EDITION_DATE", "2026-12-08")
        assert main.main(args) == 0
    live.assert_called_once()
    assert "【测试】" not in live.call_args.args[0]
    assert outputs.read_text().strip() == "delivered=true"
    assert set(json.loads(state.read_text())) == {"https://example.org/policy"}
    history = state.read_bytes(), outputs.read_bytes()

    assert main.main(args) == 0
    assert test_mail.call_count == 2 and live.call_count == 1
    assert (state.read_bytes(), outputs.read_bytes()) == history
    assert all(any(item.url.endswith("/policy") for item in call.args[0]) for call in summary.call_args_list)


def test_official_replaces_whole_lower_authority_story_before_delivery_and_state(pipeline, monkeypatch):
    from tests.test_impact import detailed, strike
    from tests.test_summarizer import openai_response

    summary, send = pipeline
    old = Story("L2", "媒体转载", "旧来源数据。", "原有影响。", "https://example.org/policy",
                event="港口中断", badge="独立研究")
    summary.return_value = [old]
    news = strike(1, "bis")
    monkeypatch.setattr(main.broad, "fetch", lambda *a: main.broad.Pool([news], 1, 1))
    official = detailed(1) | {"event": old.event, "same_event_urls": [old.url]}
    monkeypatch.setattr("requests.post", Mock(return_value=openai_response([official])))
    assert main.main([]) == 0
    send.assert_called_once()
    report = send.call_args.args[0]
    assert "【L1 系统冲击与风控】" in report and official["facts"] in report and news.url in report
    assert all(fragment not in report for fragment in (old.url, old.facts, old.impact, "【L2"))
    assert set(json.loads(Path("state/seen_urls.json").read_text())) == {"https://wire.example/1"}


def test_china_only_enriches_fresh_unseen_candidates_before_call_one(pipeline, monkeypatch, caplog):
    from dataclasses import replace
    from hashlib import sha256
    from src.email_render import render_email
    from tests.test_cn_official import official_item
    from tests.test_feeds import response

    now = datetime(2026, 12, 29, 1, 23, tzinfo=UTC)
    main.datetime.now.return_value = now
    nbs = official_item()
    previous = official_item(key="told.html")
    old = replace(previous, published=nbs.published.replace(day=20), url=nbs.url + "?old")
    monkeypatch.setattr(main, "load_seen", lambda *a: {previous.url: now})
    monkeypatch.setattr(main.cn_macro, "fetch", lambda *a: ("宏观样本", []))
    monkeypatch.setattr(main.cn_disclosures, "fetch", lambda *a: ([], []))
    monkeypatch.setattr(main.rss, "fetch", lambda *a: ([], []))
    monkeypatch.setattr(main.cn_official, "fetch", lambda *a: ([nbs, previous, old], []))
    get = Mock(return_value=response('<div class="txt-content"><p>现价总量为1400573亿元，实际增长5.0%。</p></div>'))
    monkeypatch.setattr("requests.Session.get", get)
    caplog.set_level("INFO")
    assert main.main(["--config", str(ROOT / "config.cn.yaml"), "--dry-run"]) == 0
    assert get.call_count == 1 and get.call_args.args[0] == nbs.url
    submitted, = pipeline[0].call_args.args[0]
    assert submitted.summary == "现价总量为1400573亿元，实际增长5.0%。"
    report = Path("output/latest_brief_cn.md").read_text("utf-8")
    _, html = render_email(report, brief_title="每日一手投研早报（A股）")
    assert "html_sha256=" + sha256(html.encode()).hexdigest() in caplog.text
    assert not pipeline[1].called and not Path("state").exists()


def test_unavailable_detail_worker_cannot_prevent_title_only_core_or_preview(pipeline, monkeypatch):
    from tests.test_cn_official import official_item

    entry = official_item()
    main.datetime.now.return_value = datetime(2026, 12, 29, 1, 23, tzinfo=UTC)
    monkeypatch.setattr(main.cn_macro, "fetch", lambda *a: ("宏观样本", []))
    monkeypatch.setattr(main.cn_disclosures, "fetch", lambda *a: ([], []))
    monkeypatch.setattr(main.rss, "fetch", lambda *a: ([], []))
    monkeypatch.setattr(main.cn_official, "fetch", lambda *a: ([entry], []))
    monkeypatch.setattr(main.cn_official, "enrich", Mock(side_effect=RuntimeError("worker failed")))
    assert main.main(["--config", str(ROOT / "config.cn.yaml"), "--dry-run"]) == 0
    assert pipeline[0].call_args.args[0] == [entry] and not pipeline[1].called
    assert not Path("state").exists()
