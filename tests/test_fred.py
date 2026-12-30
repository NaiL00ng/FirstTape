import json
from urllib.parse import parse_qs, urlsplit

import requests
import pytest

from src.config import load_settings


def series(series_id, unit="%", frequency="日度"):
    return {"id": series_id, "name": series_id, "unit": unit, "frequency": frequency}


def fred_session(monkeypatch, pages):
    session = requests.Session()
    calls = []

    def send(request, *, timeout, **kwargs):
        query = parse_qs(urlsplit(request.url).query)
        calls.append((urlsplit(request.url).hostname, query, timeout))
        result = pages[query["series_id"][0]]
        if isinstance(result, Exception):
            raise result
        offset = int(query.get("offset", ["0"])[0])
        limit = int(query["limit"][0])
        observations = [{"date": day, "value": value} for day, value in result[offset:offset + limit]]
        response = requests.Response()
        response.status_code = 200
        response._content = json.dumps({"count": len(result), "observations": observations}).encode()
        return response

    monkeypatch.setattr(session, "send", send)
    return session, calls


def test_latest_valid_values_and_common_date_spread(monkeypatch):
    from src.fetchers import fred

    session, calls = fred_session(monkeypatch, {
        "SOFR": [("2025-01-09", "."), ("2025-01-08", "3.99"), ("2025-01-07", "NaN"),
                 ("2025-01-06", "4.00"), ("2025-01-03", "4.13")],
        "IORB": [("2025-01-10", "4.15"), ("2025-01-09", "4.15"), ("2025-01-08", "Infinity"),
                 ("2025-01-06", "4.15"), ("2025-01-05", "4.15"), ("2025-01-03", "4.16")],
        "WTREGEN": [("2025-01-08", "860300"), ("2025-01-01", "861400")],
    })
    cfg = {"url": "https://api.stlouisfed.org/observations", "series": [
        series("SOFR"), series("IORB"), series("WTREGEN", "百万美元", "周度")]}
    table, warnings = fred.fetch(session, cfg, "secret", 7)
    assert not warnings
    assert len(calls) == 3
    assert all(host == "api.stlouisfed.org" and query["api_key"] == ["secret"]
               and query["sort_order"] == ["desc"] and timeout == 7 for host, query, timeout in calls)
    sofr, iorb, tga, spread = table.splitlines()[-4:]
    assert all(value in sofr for value in ("3.99", "4.00", "2025-01-08", "2025-01-06", "%"))
    assert all(value in iorb for value in ("2025-01-10", "2025-01-09", "4.15"))
    assert all(value in tga for value in ("860,300", "861,400", "百万美元", "周度", "-1,100"))
    assert all(value in spread for value in ("2025-01-06", "-15", "2025-01-03", "-3", "-12", "bp"))
    assert "2025-01-08" not in spread


def test_missing_key_preserves_rows_without_any_network(monkeypatch):
    from src.fetchers import fred

    session, calls = fred_session(monkeypatch, {})
    table, warnings = fred.fetch(session, {"series": [series("SOFR"), series("IORB")]}, "", 7)
    assert "SOFR" in table and "IORB" in table and "—" in table
    assert any("FRED_API_KEY" in warning for warning in warnings)
    assert not calls


def test_error_isolated_key_redacted_and_single_observation_kept(monkeypatch):
    from src.fetchers import fred

    session, _ = fred_session(monkeypatch, {
        "SOFR": requests.ConnectionError("connection failed for /observations?api_key=dummy"),
        "IORB": [("2025-01-10", "4.15"), ("2025-01-09", ".")],
    })
    table, warnings = fred.fetch(session, {"series": [series("SOFR"), series("IORB")]}, "dummy", 7)
    assert "4.15" in table and "2025-01-10" in table
    assert any("SOFR" in warning for warning in warnings)
    assert "dummy" not in table + str(warnings)
    spread = table.splitlines()[-1]
    assert "bp" in spread and "—" in spread and "4.15" not in spread


def test_walks_past_missing_pages_and_an_unmatched_rate_calendar(monkeypatch):
    from src.fetchers import fred

    monkeypatch.setattr(fred, "PAGE_SIZE", 2)
    session, _ = fred_session(monkeypatch, {
        "SOFR": [("2025-01-08", "."), ("2025-01-07", "."), ("2025-01-06", "4.15"), ("2025-01-03", "4.00")],
        "IORB": [("2025-01-08", "4.20"), ("2025-01-07", "4.20"), ("2025-01-06", "4.10"), ("2025-01-03", "4.10")],
    })
    table, warnings = fred.fetch(session, {"series": [series("SOFR"), series("IORB")]}, "secret", 7)
    assert not warnings
    spread = next(line for line in table.splitlines() if line.startswith("| SOFR − IORB"))
    assert all(value in spread for value in ("2025-01-06", "2025-01-03", "-10", "+15"))
    assert "⚠️ 流动性警戒：" in table


@pytest.mark.parametrize(("sofr", "reserves", "repo", "triggers"), [
    ("3.949", "2900000", "5", ()),
    ("3.95", "2900000", "5", ("SOFR − IORB",)),
    ("3.90", "2899999", "5", ("银行准备金",)),
    ("3.90", "2900000", "5.001", ("SRF",)),
    ("3.96", "2899999", "5.001", ("SOFR − IORB", "银行准备金", "SRF")),
    (".", ".", ".", ()),
])
def test_liquidity_alerts_use_unrounded_native_values(monkeypatch, sofr, reserves, repo, triggers):
    from src.fetchers import fred

    cfg = load_settings().data["fred"]
    values = {"SOFR": sofr, "IORB": "3.90", "WRESBAL": reserves, "RPONTSYD": repo,
              "WTREGEN": "962700", "RRPONTSYD": "15"}
    session, _ = fred_session(monkeypatch, {key: [("2026-12-07", v), ("2026-12-04", v)]
                                            for key, v in values.items()})
    table, _ = fred.fetch(session, cfg, "key", 5)
    lines = [s for s in table.splitlines() if s.startswith("⚠️ 流动性警戒：")]
    assert len(lines) == int(bool(triggers))
    if triggers:
        assert table.endswith("\n\n" + lines[0])
        assert tuple(t for t in ("SOFR − IORB", "银行准备金", "SRF") if t in lines[0]) == triggers


def test_display_units_precision_and_changes(monkeypatch):
    from src.fetchers import fred

    values = {"WTREGEN": ("962700", "902038"), "WRESBAL": ("2905422", "2963667"),
              "RRPONTSYD": ("0.686", "0.504"), "RPONTSYD": ("0.104", "0.097"),
              "SOFR": ("3.90", "3.91"), "IORB": ("3.9", "3.9")}
    session, _ = fred_session(monkeypatch, {s: [("2026-12-07", a), ("2026-12-04", b)]
                                            for s, (a, b) in values.items()})
    table, issues = fred.fetch(session, load_settings().data["fred"], "key", 5)
    assert not issues
    for key, unit, current, prior, change in (
        ("WTREGEN", "十亿美元", "962.7", "902.0", "+60.7 十亿美元"),
        ("WRESBAL", "十亿美元", "2,905.4", "2,963.7", "-58.2 十亿美元"),
        ("RRPONTSYD", "十亿美元", "0.69", "0.50", "+0.18 十亿美元"),
        ("RPONTSYD", "十亿美元", "0.10", "0.10", "+0.01 十亿美元"),
        ("SOFR", "%", "3.90", "3.91", "-0.01 个百分点"),
        ("IORB", "%", "3.90", "3.90", "+0.00 个百分点"),
        ("SOFR − IORB", "bp", "0", "1", "-1 bp"),
    ):
        marker = "| SOFR − IORB |" if key == "SOFR − IORB" else f"/series/{key})"
        row = next(line for line in table.splitlines() if marker in line)
        assert f"| {unit} | {current}（2026-12-07） | {prior}（2026-12-04） | {change} |" in row


def test_edition_cutoff_ignores_holiday_prefills_and_normalizes_rounded_negative_zero(monkeypatch):
    from datetime import date
    from src.fetchers import fred

    session, calls = fred_session(monkeypatch, {
        "IORB": [("2026-12-28", "4.15"), ("2026-12-27", "4.15"), ("2026-12-24", "4.15"),
                 ("2026-12-23", "4.10")],
        "SOFR": [("2026-12-28", "5.5"), ("2026-12-24", "4.16"), ("2026-12-23", "4.11")],
        "RPONTSYD": [("2026-12-25", "40"), ("2026-12-24", "0"), ("2026-12-23", "0.001")],
    })
    cfg = {"series": [series("SOFR"), series("IORB"), series("RPONTSYD", "十亿美元") | {"decimals": 2}]}
    table, warnings = fred.fetch(session, cfg, "key", 7, date(2026, 12, 24))
    assert not warnings and "⚠️" not in table and "2026-12-28" not in table
    assert table.count("2026-12-24") == table.count("2026-12-23") == 4
    assert "+0.00 十亿美元" in table and "-0.00" not in table
    assert all(q["observation_end"] == ["2026-12-24"] for _, q, _ in calls)
