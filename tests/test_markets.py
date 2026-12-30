import json
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import MagicMock, Mock
from zoneinfo import ZoneInfo

import pytest
import yaml

from src import main, summarizer
from src.config import ROOT, load_settings
from src.dedup import select_items
from src.email_render import render_email
from src.impact import Story
from src.models import Item

CN = ROOT / "config.cn.yaml"


@pytest.fixture
def offline_wide(monkeypatch):
    from src.fetchers import broad
    monkeypatch.setattr(broad, "fetch", lambda *a: broad.Pool())


def test_market_defaults_and_cn_profile():
    us = load_settings().data
    assert (us["market"], us["brief_title"], us["state_file"]) == (
        "us", "每日一手投研早报", "state/seen_urls.json")
    cn = load_settings(CN).data
    assert (cn["market"], cn["brief_title"], cn["state_file"]) == (
        "cn", "每日一手投研早报（A股）", "state/seen_urls_cn.json")
    assert cn["schedule_timezone"] == "Asia/Shanghai"
    assert (cn["lookback_hours"], cn["monday_lookback_hours"], cn["timeout_seconds"]) == (26, 74, 20)
    assert cn["hn"]["enabled"] is False
    assert len(cn["disclosures"]["cninfo"]["companies"]) == 8
    assert len(cn["disclosures"]["hkex"]["companies"]) == 5


@pytest.mark.parametrize(("venue", "code"), [
    ("cninfo", 688981), ("cninfo", "１２３４５６"), ("hkex", 700), ("hkex", "700"), ("hkex", "A0700"),
])
def test_stock_code_validation(tmp_path, venue, code):
    cfg = yaml.safe_load(CN.read_text(encoding="utf-8"))
    cfg["disclosures"][venue]["companies"][0]["code"] = code
    path = tmp_path / "cn.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    with pytest.raises(ValueError, match="code"):
        load_settings(path)


def test_cn_preview_and_delivery_isolate_state_and_sources(tmp_path, monkeypatch, offline_wide):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("RESEND_API_KEY", "unit-test")
    monkeypatch.setenv("EMAIL_TO", "test@example.org")
    now = datetime(2026, 12, 6, 23, 30, tzinfo=UTC)  # Monday in Shanghai, Sunday in NY.
    monkeypatch.setattr(main, "datetime", Mock(now=Mock(return_value=now)))
    item = Item("交易所", "业绩快报", "https://example.org/result.pdf", now)
    for source in (main.fred, main.sec, main.hn):
        monkeypatch.setattr(source, "fetch", Mock(side_effect=AssertionError("跨市场抓取")))
    monkeypatch.setattr(main.cn_macro, "fetch", Mock(return_value=("宏观样本", [])))
    monkeypatch.setattr(main.cn_disclosures, "fetch", Mock(return_value=([item], [])))
    monkeypatch.setattr(main.cn_official, "fetch", Mock(return_value=([], [])))
    monkeypatch.setattr(main.rss, "fetch", Mock(return_value=([], [])))
    edit = Mock(return_value=[Story("L2", "业绩快报", "已核验条目。", "影响融资。", item.url)])
    send = Mock()
    monkeypatch.setattr(main, "summarize", edit)
    monkeypatch.setattr(main, "deliver", send)
    us = Path("state/seen_urls.json")
    us.parent.mkdir()
    us.write_text(json.dumps({item.url: now.isoformat()}))
    original = us.read_bytes()
    cn_state = Path("state/seen_urls_cn.json")
    assert main.main(["--config", str(CN), "--dry-run"]) == 0
    report = Path("output/latest_brief_cn.md").read_text(encoding="utf-8")
    assert report.startswith("# 每日一手投研早报（A股） · 2026-12-07")
    assert "74h（周一自动扩展）" in report and "宏观样本" in report
    assert edit.call_args.args[0] == [item] and edit.call_args.kwargs["market"] == "cn"
    assert not cn_state.exists() and not Path("output/latest_brief.md").exists()
    send.assert_not_called()
    send.side_effect = RuntimeError("delivery failed")
    assert main.main(["--config", str(CN)]) == 1
    assert not cn_state.exists()
    send.side_effect = None
    assert main.main(["--config", str(CN)]) == 0
    assert send.call_args.kwargs["brief_title"] == "每日一手投研早报（A股）"
    assert set(json.loads(cn_state.read_text())) == {item.url}
    assert us.read_bytes() == original
    for source in (main.fred, main.sec, main.hn):
        source.fetch.assert_not_called()


@pytest.mark.parametrize("market", ["us", "cn"])
def test_market_prompt_at_editor_boundary(monkeypatch, market):
    reply = MagicMock()
    reply.__enter__.return_value = reply
    reply.status_code = 200
    reply.iter_content.return_value = [b'{"choices":[{"finish_reason":"stop","message":{"content":"{\\"items\\":[]}"}}]}']
    post = Mock(return_value=reply)
    monkeypatch.setattr("requests.post", post)
    item = Item("官方", "公告", "https://example.org/item", datetime(2026, 1, 1, tzinfo=UTC))
    assert summarizer.summarize([item], provider="openai", model="", base_url="", api_key="unit",
                                market=market) == []
    body = post.call_args.kwargs["json"]
    prompt = body["messages"][0]["content"]
    if market == "cn":
        assert prompt.startswith(summarizer._SYSTEM) and "股东通函" in prompt and "社融" in prompt
    else:
        assert prompt == summarizer._SYSTEM
    assert body["max_completion_tokens"] == 16384 and body["reasoning_effort"] == "medium"


def test_market_subject_uses_configured_title_and_shanghai_report_date():
    title = "每日一手投研早报（A股）"
    subject, _ = render_email(f"# {title} · 2026-12-07\n\n今日无重大系统或产业变动。", brief_title=title)
    assert subject == f"[{title}] 2026-12-07（L1: 0 / L2: 0 / L3: 0）"


def test_date_only_window_includes_yesterday_without_inventing_release_time():
    tz = ZoneInfo("Asia/Shanghai")
    now = datetime(2026, 12, 8, 9, 23, tzinfo=tz)
    def item(day: int, date_only: bool) -> Item:
        return Item("统计局", "统计数据", f"https://example.org/{day}/{date_only}",
                    datetime(2026, 12, day, tzinfo=tz), date_only=date_only)
    day_only = item(7, True)
    candidates = [item(6, True), day_only, item(9, True), item(7, False)]
    assert select_items(candidates, {}, now, 26, [], []) == [day_only]
    assert summarizer._candidates([day_only])[0]["published"] == "2026-12-07"

def test_default_entry_point_only_fetches_us_sources(tmp_path, monkeypatch, offline_wide):
    monkeypatch.chdir(tmp_path)
    cn_sources = (main.cn_disclosures, main.cn_official, main.cn_macro)
    for source in cn_sources:
        monkeypatch.setattr(source, "fetch", Mock(side_effect=AssertionError("跨市场抓取")))
    for source in (main.sec, main.hn, main.rss):
        monkeypatch.setattr(source, "fetch", Mock(return_value=([], [])))
    monkeypatch.setattr(main.fred, "fetch", Mock(return_value=("FRED 样本", [])))
    assert main.main(["--dry-run", "--no-llm"]) == 0
    assert "FRED 样本" in Path("output/latest_brief.md").read_text(encoding="utf-8")
    assert not Path("state").exists()
    for source in cn_sources:
        source.fetch.assert_not_called()


def test_workflows_use_separate_cache_paths_and_skip_cn_preview_save():
    def workflow(name):
        # BaseLoader keeps the Actions "on" key as a string.
        return yaml.load((ROOT / ".github/workflows" / name).read_text(encoding="utf-8"),
                         Loader=yaml.BaseLoader)
    us, cn = (workflow(name) for name in ("daily_brief.yml", "daily_brief_cn.yml"))
    assert cn["on"]["schedule"] == [{"cron": "23 1 * * 1-5"}]
    assert cn["on"]["workflow_dispatch"]["inputs"]["dry_run"]["default"] == "true"
    for cfg, market in ((us, ""), (cn, "cn-")):
        assert cfg["on"]["workflow_dispatch"]["inputs"]["dry_run"]["type"] == "boolean"
        assert cfg["concurrency"]["cancel-in-progress"] == "false"
        assert cfg["concurrency"]["group"] == (
            "firsttape-" + market
            + "${{ github.event_name == 'workflow_dispatch' && (inputs.dry_run || inputs.test_delivery) "
            "&& github.run_id || github.ref }}"
        )
    for job, prefix, path in [(us, "seen-urls-", "state/seen_urls.json"),
                              (cn, "seen-urls-cn-", "state/seen_urls_cn.json")]:
        restore, save = [step for step in job["jobs"]["brief"]["steps"]
                         if step.get("uses", "").startswith("actions/cache/")]
        assert restore["with"]["restore-keys"].strip() == prefix
        assert restore["with"]["key"] == save["with"]["key"] == prefix + "${{ github.run_id }}"
        assert restore["with"]["path"] == save["with"]["path"] == path
        assert "!(github.event_name == 'workflow_dispatch' && inputs.dry_run)" in save["if"]


@pytest.mark.parametrize("market,file", [("us", "daily_brief.yml"), ("cn", "daily_brief_cn.yml")])
def test_manual_test_delivery_uses_preview_identity_and_bypasses_production(market, file):
    wf = yaml.load((ROOT / ".github/workflows" / file).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    inputs = wf["on"]["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] == "true"
    assert inputs["test_delivery"]["type"] == "boolean" and inputs["test_delivery"]["default"] == "false"
    # The deployed Worker ignores only these exact preview titles, even for queued runs.
    assert wf["run-name"] == (
        f"brief-{market}-" + "${{ github.event_name == 'schedule' && "
        "vars.ENABLE_SCHEDULED_DELIVERY != 'true' && 'disabled' || github.event_name == 'workflow_dispatch' && "
        "(inputs.dry_run || inputs.test_delivery) && 'preview' || inputs.edition_date && 'backup' || 'live' }}"
    )
    job = wf["jobs"]["brief"]
    assert "【测试】" in job["name"] and "inputs.test_delivery" in job["name"]
    steps = job["steps"]
    check = steps[0]
    assert all(condition in check["if"] for condition in (
        "inputs.test_delivery", "inputs.dry_run", "inputs.edition_date != ''", "github.ref != 'refs/heads/main'"))
    assert "exit 1" in check["run"]
    generate = next(s for s in steps if s.get("id") == "generate")
    assert "!inputs.dry_run &&" in generate["if"] and "inputs.test_delivery" in generate["if"]
    assert generate["env"]["BRIEF_TEST_DELIVERY"] == (
        "${{ github.event_name == 'workflow_dispatch' && inputs.test_delivery == true }}"
    )
    for token in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "DISCORD_WEBHOOK_URL"):
        assert "!inputs.test_delivery && secrets." + token in generate["env"][token]
    for name in ("恢复已推送链接", "核对并预留本期投递", "发送超时简讯", "记录已确认投递", "保存本次已推送链接"):
        step = next(s for s in steps if s.get("name") == name)
        assert "!inputs.test_delivery" in step["if"], name
