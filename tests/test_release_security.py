"""Release invariants. No job in this suite needs credentials."""
from datetime import UTC, datetime, timedelta
import json
import re
import tomllib
from unittest.mock import Mock

import pytest
import requests
import yaml

from src.config import ROOT, _validate_us
from src.dedup import load_seen, normalize_url, write_seen
from src.endpoints import require_official
from src.fetchers import fred, sec
from src.weekly.config import report_location


@pytest.mark.parametrize("service,host", [("fred", "api.stlouisfed.org"), ("sec", "www.sec.gov")])
def test_credential_origin_is_exact(service, host):
    require_official(service, f"https://{host.upper()}:443/x")
    data = yaml.safe_load((ROOT / "config.yaml").read_text("utf-8"))
    for url in (f"http://{host}/", f"https://{host}.example.org/", f"https://{host}:9443/",
                f"https://user@{host}/", f"https://{host}@example.org/", f"https://{host}/?auth=x",
                f"https://{host}./", f"https://{host}\\@example.org/", "https://example.org/"):
        data[service]["url"] = url
        with pytest.raises(ValueError):
            _validate_us(data)


@pytest.mark.parametrize("service", ["fred", "sec"])
@pytest.mark.parametrize("redirect", [True, False])
def test_raw_fetcher_rejects_foreign_hosts_and_redirects(service, redirect):
    session = Mock()
    response = requests.Response()
    response.status_code = 307
    response.headers["Location"] = "https://example.org/refused"
    session.get.return_value = response
    url = (fred.URL if service == "fred" else sec.URL) if redirect else "https://example.org/refused"
    if service == "fred":
        _, warnings = fred.fetch(session, {"url": url, "series": [{"id": "DGS2"}]}, "test-only", 2)
    else:
        _, warnings = sec.fetch(session, {"url": url, "companies": [{"ticker": "DEMO", "cik": "123"}]},
                                "FirstTape bot@example.org", 2)
    assert warnings and not any("test-only" in w or "example.org" in w for w in warnings)
    assert session.get.call_count == int(redirect)
    if redirect:
        assert session.get.call_args.kwargs["allow_redirects"] is False


def test_weekly_sec_rejects_untrusted_endpoint_before_read(monkeypatch):
    from src.weekly import news
    monkeypatch.setattr(news, "DAILY", {})
    monkeypatch.setattr(news, "DEPTH", ())
    monkeypatch.setattr(news, "BUCKETS", {"Regulation": ("SEC",)})
    monkeypatch.setattr(news, "EXTRA", {"SEC": "https://example.org/feed"})
    monkeypatch.setenv("SEC_USER_AGENT", "FirstTape bot@example.org")
    fetch = Mock(return_value=([], []))
    monkeypatch.setattr(news, "_fetch", fetch)
    news.load_news(datetime(2030, 5, 12, 21, tzinfo=UTC), set())
    fetch.assert_not_called()
    monkeypatch.setattr(news, "EXTRA", {"SEC": "https://www.sec.gov/press"})
    news.load_news(datetime(2030, 5, 12, 21, tzinfo=UTC), set())
    fetch.assert_called_once()
    session, _ = fetch.call_args.args
    assert session.max_redirects == 0 and session.headers["User-Agent"] == "FirstTape bot@example.org"


def test_cache_retains_only_identity_and_latest_timestamp(tmp_path):
    base = "https://example.org/news?id=13"
    secret = base + "&TOKEN=dummy&kEy=unused&api%5Fkey=no&sig=test&auth=1&utm_name=x&unknown=1#hash"
    now = datetime(2030, 5, 12, tzinfo=UTC)
    old = now - timedelta(hours=6)
    path = tmp_path / "seen.json"
    path.write_text(json.dumps({secret: now.isoformat(), base: old.isoformat()}))
    assert load_seen(path, now, 14) == {base: now}
    write_seen(path, {secret: now, base: old, "https://userinfo@example.org/": now})
    assert json.loads(path.read_text()) == {base: now.isoformat()}
    assert normalize_url("https://example.org/watch?v=A-b_3&feature=t") == "https://example.org/watch?v=A-b_3"
    assert normalize_url("https://example.org/watch?id=x%26token%3Dy") == "https://example.org/watch"
    assert normalize_url("https://example.org/watch?v=q") != normalize_url("https://example.org/watch?v=r")


def test_location_default_and_limits():
    assert report_location({}) == report_location({"REPORT_LOCATION": " "}) == "Global"
    assert report_location({"REPORT_LOCATION": "  Markets  "}) == "Markets"
    for unsafe in ("X\nY", "X" * 33):
        with pytest.raises(ValueError):
            report_location({"REPORT_LOCATION": unsafe})


def test_supply_chain_locks_and_secret_free_ci():
    actions = list((ROOT / ".github").rglob("*.yml"))
    assert actions
    for file in actions:
        text = file.read_text("utf-8")
        for line in text.splitlines():
            if "uses:" in line and "uses: ./" not in line:
                assert re.search(r"uses: [\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$", line), (file, line)
    ci = (ROOT / ".github/workflows/ci.yml").read_text("utf-8")
    assert "secrets." not in ci and "pull_request_target" not in ci
    assert "persist-credentials: true" not in ci
    assert "scripts/generate_demo.py" in ci and "scripts/install_typst.sh" in ci
    install = (ROOT / "scripts/install_typst.sh").read_text("utf-8")
    assert re.search(r"digest=[0-9a-f]{64}\n", install)
    assert "set -euo pipefail" in install
    assert install.index("sha256sum --check --strict -") < install.index("tar -x")
    assert "sha256sum --check --strict -" in ci
    worker = tomllib.loads((ROOT / "watchdog/wrangler.toml.example").read_text("utf-8"))
    assert worker["vars"] == {"GITHUB_REPOSITORY": "OWNER/REPO", "ENABLE_SCHEDULED_DELIVERY": "false"}


@pytest.mark.parametrize("name", ["daily_brief", "daily_brief_cn", "weekly_digest"])
def test_preview_has_no_delivery_bindings_and_schedules_are_opt_in(name):
    file = ROOT / ".github/workflows" / f"{name}.yml"
    flow = yaml.load(file.read_text("utf-8"), Loader=yaml.BaseLoader)
    assert flow["on"]["workflow_dispatch"]["inputs"]["dry_run"]["default"] == "true"
    assert set(flow["on"]) == {"schedule", "workflow_dispatch"}
    job = flow["jobs"]["brief"]
    assert "vars.ENABLE_SCHEDULED_DELIVERY == 'true'" in job["if"]
    assert "github.event_name == 'workflow_dispatch'" in job["if"]
    assert "github.ref == 'refs/heads/main'" in job["if"]
    assert job["env"] == {"FIRSTTAPE_REPOSITORY": "${{ github.repository }}"}
    assert "env" not in flow
    steps = job["steps"]
    ids = {s.get("id"): s for s in steps}
    preview = ids["generate" if name == "weekly_digest" else "preview"]
    assert "inputs.dry_run" in preview["if"] and "--dry-run" in preview["run"]
    keys = ("SMTP_", "RESEND_", "EMAIL_", "TELEGRAM_", "DISCORD_")
    for step in steps:
        if any(k.startswith(keys) for k in step.get("env", {})):
            assert step is not preview and "!inputs.dry_run" in step["if"]
        if step.get("uses", "").startswith("actions/upload-artifact@"):
            if not step["with"]["name"].startswith("delivery-"):
                assert "vars.PUBLISH_REPORTS == 'true'" in step["if"]
        if step.get("uses", "").startswith("actions/checkout@"):
            assert step["with"] == {"persist-credentials": "false"}
    start = 0 if name == "weekly_digest" else 1
    assert [s["name"] for s in steps[start:start+4]] == [
        "Checkout source", "Set up Python", "安装依赖并验证", "恢复已推送链接"]
    assert "--require-hashes" in steps[start+2]["run"]
