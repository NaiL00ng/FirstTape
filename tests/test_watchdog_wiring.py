import tomllib
from datetime import time, timedelta, datetime

import pytest
import yaml

from src.config import ROOT


def test_deployed_worker_can_reject_redirects():
    # Keep the daily suite offline. tests/workerd/run.py also exercises real fetch().
    worker = tomllib.loads((ROOT / "watchdog/wrangler.toml.example").read_text(encoding="utf-8"))
    flags = worker.get("compatibility_flags", [])
    assert "no_fetch_redirect_error" not in flags
    if worker["compatibility_date"] < "2026-12-22":
        assert "fetch_redirect_error" in flags


@pytest.mark.parametrize("market,file", [
    ("us", "daily_brief.yml"), ("cn", "daily_brief_cn.yml"), ("weekly", "weekly_digest.yml"),
])
def test_watchdog_runs_after_primary_and_live_steps_share_one_gate(market, file):
    config = tomllib.loads((ROOT / "watchdog/wrangler.toml.example").read_text(encoding="utf-8"))
    workflow = yaml.load((ROOT / ".github/workflows" / file).read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    minute, hour, *days = workflow["on"]["schedule"][0]["cron"].split()
    weekly = market == "weekly"
    assert days == ["*", "*", "0" if weekly else "1-5"]
    edition = datetime(2026, 12, 13 if weekly else 9).date()
    check = datetime.combine(edition, time(int(hour), int(minute))) + timedelta(minutes=30)
    # Cloudflare numbers Sunday as 1, while GitHub numbers Monday as 1.
    crons = config["triggers"]["crons"]
    assert len(crons) == 3
    assert f"{check.minute} {check.hour} * * {'SUN' if weekly else 'MON-FRI'}" in crons
    steps = workflow["jobs"]["brief"]["steps"]
    if weekly:
        from src.late_notice import delivery_window
        start, end = delivery_window(market, edition.isoformat())
        assert (start.hour, start.minute) == (int(hour), int(minute))
        assert end - start == timedelta(hours=2)
        return  # Weekly has a separate build, reservation and SMTP step, exercised below.
    by_name = {s.get("name"): s for s in steps}
    reserve = by_name["核对并预留本期投递"]
    send = by_name["生成早报"]
    receipt = by_name["记录已确认投递"]
    cache = by_name["保存本次已推送链接"]
    assert steps.index(reserve) < steps.index(send) < steps.index(receipt) < steps.index(cache)
    assert reserve["with"]["market"] == market
    assert "!(github.event_name == 'workflow_dispatch' && inputs.dry_run)" in reserve["if"]
    expected_date = "steps.edition.outputs.day" + (" || inputs.edition_date" if weekly else "")
    assert send["env"]["BRIEF_EDITION_DATE"] == "${{ " + expected_date + " }}"
    assert "steps.edition.outputs.send == 'true'" in send["if"]
    late = by_name["发送超时简讯"]
    assert late["uses"] == "./.github/actions/late-notice"
    assert late["with"]["market"] == market
    assert late["with"]["day"] == "${{ steps.edition.outputs.day }}"
    assert "steps.edition.outputs.late == 'true'" in late["if"]
    assert "steps.generate.outputs.expired == 'true'" in late["if"]
    assert "LLM_API_KEY" not in late["env"] and late["env"]["EMAIL_TO"] == send["env"]["EMAIL_TO"]
    assert "github.event_name == 'schedule'" in send["env"]["BRIEF_AUTOMATIC"]
    assert "inputs.edition_date" in send["env"]["BRIEF_AUTOMATIC"]
    for step in (receipt, cache):
        assert "steps.generate.outputs.delivered == 'true'" in step["if"]
    assert "steps.edition.outputs.send == 'true'" in cache["if"]
    assert send["id"] == "generate" and "steps.generate.outcome == 'success'" in cache["if"]
    assert "github.ref" in workflow["concurrency"]["group"] and workflow["concurrency"]["cancel-in-progress"] == "false"
    action = yaml.load((ROOT / ".github/actions/edition-guard/action.yml").read_text(encoding="utf-8"), Loader=yaml.BaseLoader)
    guard, attempt = action["runs"]["steps"]
    assert "guard.mjs" in guard["run"] and attempt["with"]["name"].endswith("-attempt")
    assert receipt["with"]["name"] == f"delivery-{market}-" + "${{ steps.edition.outputs.day }}-sent"
    assert attempt["with"]["if-no-files-found"] == receipt["with"]["if-no-files-found"] == "error"
    assert "late" in action["outputs"]
    notice = yaml.load((ROOT / ".github/actions/late-notice/action.yml").read_text(encoding="utf-8"),
                       Loader=yaml.BaseLoader)
    reserve_late, notify, confirm_late = notice["runs"]["steps"]
    assert reserve_late["with"]["name"].endswith("-late-attempt")
    assert notify["run"] == "python -m src.late_notice"
    assert confirm_late["with"]["name"].endswith("-late-sent")
    from src.late_notice import delivery_window
    start, end = delivery_window(market, edition.isoformat())
    assert (start.hour, start.minute) == (int(hour), int(minute))
    assert end - start == timedelta(hours=2)


def test_weekly_uses_private_cache_and_independent_archive():
    workflow = yaml.load((ROOT / ".github/workflows/weekly_digest.yml").read_text(encoding="utf-8"),
                         Loader=yaml.BaseLoader)
    assert workflow["on"]["schedule"] == [{"cron": "17 21 * * 0"}]
    inputs = workflow["on"]["workflow_dispatch"]["inputs"]
    assert inputs["dry_run"]["default"] == "true" and inputs["edition_date"]["required"] == "false"
    assert workflow["run-name"].startswith("brief-weekly-")
    group = workflow["concurrency"]["group"]
    assert group.startswith("firsttape-weekly-") and "github.run_id" in group
    steps = workflow["jobs"]["brief"]["steps"]
    names = [s.get("name") for s in steps]
    assert inputs["recover_run_id"]["type"] == "string" and inputs["recover_run_id"]["required"] == "false"
    first = names.index("安装依赖并验证")
    assert names[first:first + 10] == ["安装依赖并验证", "恢复已推送链接", "核对周报期次", "生成周报并编译 PDF",
                                       "复核周报投递", "上传周报投递预留", "发送周报邮件", "发送超时简讯",
                                       "记录已确认投递", "保存本次已推送链接"]
    restore, gate, build, recheck, reserve, deliver, late, sent, save = steps[first + 1:first + 10]
    assert "requirements-weekly.txt" in steps[first]["run"] and "fonts-noto-cjk" in steps[first]["run"]
    assert group.endswith("github.run_id || github.ref }}") and workflow["concurrency"]["cancel-in-progress"] == "false"
    for step in (gate, recheck):
        assert step["run"] == "node watchdog/guard.mjs"
        assert step["env"]["MARKET"] == "weekly"
        assert step["env"]["REQUESTED_DATE"] == "${{ inputs.edition_date }}"
        assert step["env"]["RECOVER_RUN_ID"] == "${{ inputs.recover_run_id }}"
        assert "inputs.dry_run" in step["env"]["DRY_RUN"] and "github.event_name" in step["env"]["DRY_RUN"]
    assert "inputs.recover_run_id" in gate["if"] and "inputs.dry_run" in gate["if"]
    assert "python -m src.weekly --dry-run" in build["run"] and "python -m src.weekly --prepare" in build["run"]
    assert {"LLM_API_KEY", "SEC_USER_AGENT", "WEEKLY_REASONING_EFFORT"} <= build["env"].keys()
    assert "steps.edition.outputs.send == 'true'" in build["if"] and "inputs.dry_run" in build["if"]
    assert build["env"]["BRIEF_EDITION_DATE"] == "${{ steps.edition.outputs.day || inputs.edition_date }}"
    for step in (build, deliver):
        assert "github.event_name == 'schedule'" in step["env"]["BRIEF_AUTOMATIC"]
        assert "inputs.edition_date" in step["env"]["BRIEF_AUTOMATIC"]
    for step in (gate, build, recheck, reserve):
        assert not any(k.startswith(("SMTP_", "EMAIL_")) for k in step.get("env", {}))
    for step in (deliver, late):
        assert {"SMTP_USER", "SMTP_PASSWORD", "EMAIL_TO"} <= step["env"].keys()
        assert not any(k.startswith(("LLM_", "SEC_")) for k in step["env"])
    assert "steps.generate.outputs.prepared != ''" in recheck["if"] and "steps.edition.outputs.send" in recheck["if"]
    assert reserve["uses"].startswith("actions/upload-artifact@")
    assert reserve["with"]["name"] == "delivery-weekly-${{ steps.edition.outputs.day }}-attempt"
    assert "steps.recheck.outputs.send == 'true'" in reserve["if"]
    assert "steps.recheck.outputs.day == steps.edition.outputs.day" in reserve["if"]
    assert "steps.attempt.outcome == 'success'" in deliver["if"]
    assert deliver["run"] == "python -m src.weekly --deliver-prepared"
    assert deliver["env"]["BRIEF_PACKAGE_SHA256"] == "${{ steps.generate.outputs.prepared }}"
    assert deliver["env"]["BRIEF_RESERVATION_ID"] == "${{ steps.attempt.outputs.artifact-id }}"
    assert deliver["env"]["BRIEF_EDITION_DATE"] == "${{ steps.edition.outputs.day }}"
    assert late["uses"] == "./.github/actions/late-notice" and late["with"]["market"] == "weekly"
    assert late["with"]["day"] == "${{ steps.edition.outputs.day }}"
    for key in ("edition.outputs.late", "generate.outputs.expired", "recheck.outputs.late", "deliver.outputs.expired"):
        assert f"steps.{key} == 'true'" in late["if"]
    assert late["env"]["EMAIL_TO"] == deliver["env"]["EMAIL_TO"]
    assert sent["with"]["name"] == "delivery-weekly-${{ steps.edition.outputs.day }}-sent"
    assert reserve["with"]["if-no-files-found"] == sent["with"]["if-no-files-found"] == "error"
    for step in (sent, save):
        assert "steps.deliver.outputs.delivered == 'true'" in step["if"]
        assert "steps.deliver.outcome == 'success'" in step["if"]
    assert restore["with"]["path"] == save["with"]["path"] == "state/seen_urls_weekly.json"
    assert restore["with"]["key"] == save["with"]["key"] == "weekly-seen-urls-v1-${{ github.run_id }}"
    assert restore["with"]["restore-keys"].strip() == "weekly-seen-urls-v1-"
    assert "steps.seen.outputs.cache-hit != 'true'" in save["if"]
    assert "steps.receipt.outcome == 'success'" in save["if"] and "steps.deliver.outputs.expired != 'true'" in sent["if"]
    archive, = (s for s in steps if s.get("uses", "").startswith("actions/upload-artifact") and s not in (sent, reserve))
    assert steps.index(archive) > steps.index(save)
    assert archive["with"]["retention-days"] == "14" and not archive["with"]["name"].startswith("delivery-")
    assert set(archive["with"]["path"].split()) == {"output/weekly/*.pdf", "output/weekly/*.json"}
    assert "inputs.dry_run" in archive["if"] and "steps.deliver.outputs.delivered == 'true'" in archive["if"]


def test_weekly_deadline_and_notice_on_dst_sundays(monkeypatch):
    from src import late_notice
    with pytest.raises(ValueError):
        late_notice.delivery_window("weekly", "2027-03-15")
    messages = []
    monkeypatch.setattr(late_notice, "send_email", lambda subject, text, *_: messages.append((subject, text)))
    for day, opening, closing in [("2027-03-14", "17:17", "19:17"), ("2027-11-07", "16:17", "18:17")]:
        start, end = late_notice.delivery_window("weekly", day)
        assert start == datetime.fromisoformat(day + "T21:17Z") and end == start + timedelta(hours=2)
        late_notice.notify("weekly", day, {"SMTP_USER": "bot@example.org", "SMTP_PASSWORD": "fake",
                                          "EMAIL_TO": "reader@example.org"})
        subject, text = messages[-1]
        assert "周报" in subject and day in subject and opening in text and closing in text
