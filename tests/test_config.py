import pytest

from src.config import ROOT, load_settings


@pytest.mark.parametrize("cik_yaml", ["1045810", "0000123", "'12x'", "'１２３'", "null"])
def test_rejects_invalid_cik_at_load_time(tmp_path, cik_yaml):
    original = (ROOT / "config.yaml").read_text(encoding="utf-8")
    path = tmp_path / "config.yaml"
    path.write_text(original.replace("'0001045810'", cik_yaml), encoding="utf-8")
    with pytest.raises(ValueError, match="cik"):
        load_settings(path)


def test_default_sources_and_filters():
    cfg = load_settings().data
    companies = cfg["sec"]["companies"]
    assert [(c["ticker"], c["cik"]) for c in companies] == [
        ("NVDA", "0001045810"), ("AVGO", "0001730168"), ("MSFT", "0000789019"),
        ("AMZN", "0001018724"), ("GOOGL", "0001652044"), ("META", "0001326801"),
        ("CEG", "0001868275"), ("JPM", "0000019617"),
    ]
    assert set(cfg["sec"]["forms"]) == {"8-K", "10-K", "10-Q"}
    assert cfg["hn"]["min_points"] == 200
    feeds = {row["name"]: row for row in cfg["rss"]["feeds"]}
    assert feeds["CISA alerts and advisories"]["priority"] == 30
    assert feeds["Anthropic News"]["priority"] == feeds["OpenAI News"]["priority"] == 60
    assert feeds["Federal Reserve press releases"]["url"].endswith("/press_all.xml")
    assert {"Show HN", "Ask HN", "hiring", "podcast"} <= set(cfg["keywords"]["exclude"])
    assert not {"software", "technology", "security", "vulnerability", "model"}.intersection(cfg["keywords"]["allow"])


@pytest.mark.parametrize(("field", "value"), [("scale", ".nan"), ("scale", "0"), ("decimals", "-1")])
def test_invalid_display_settings_fail_at_load_time(tmp_path, field, value):
    original = (ROOT / "config.yaml").read_text(encoding="utf-8")
    old = "scale: 0.001" if field == "scale" else "decimals: 2"
    path = tmp_path / "config.yaml"
    path.write_text(original.replace(old, f"{field}: {value}", 1), encoding="utf-8")
    with pytest.raises(ValueError, match=field):
        load_settings(path)


@pytest.mark.parametrize("value, expected", [(None, "medium"), ("", "medium"), ("low", "low"),
                                             (" medium ", "medium"), ("high", "high")])
def test_daily_effort_config(monkeypatch, value, expected):
    monkeypatch.setattr("src.config.load_dotenv", lambda *a, **k: None)
    monkeypatch.setenv("WEEKLY_REASONING_EFFORT", "low")
    if value is None:
        monkeypatch.delenv("DAILY_REASONING_EFFORT", raising=False)
    else:
        monkeypatch.setenv("DAILY_REASONING_EFFORT", value)
    for name in ("config.yaml", "config.cn.yaml"):
        assert load_settings(ROOT / name).env["DAILY_REASONING_EFFORT"] == expected


def test_daily_effort_rejects_bad_value(monkeypatch):
    monkeypatch.setenv("DAILY_REASONING_EFFORT", "turbo")
    with pytest.raises(ValueError, match="DAILY_REASONING_EFFORT"):
        load_settings()
