from datetime import datetime, timezone
from unittest.mock import Mock
from urllib.parse import parse_qs, urlsplit

import pytest
import requests


UA = "Research Brief/1.0 (research@example.org)"
COMPANIES = [{"ticker": "NVDA", "cik": "0001045810"}, {"ticker": "MSFT", "cik": "0000789019"}]


def entry(form, index, updated="2025-01-08T16:03:00-05:00", url=None):
    url = url or f"https://www.sec.gov/Archives/edgar/data/789019/{index}-index.htm"
    return f"""<entry><category term="{form}" label="form type" scheme="https://www.sec.gov/" />
      <content type="text/xml"><accession-number>0000000000-25-00000{index}</accession-number>
        <filing-type>{form}</filing-type></content><title>{form} - Filing title</title>
      <link rel="alternate" href="{url}"/><updated>{updated}</updated></entry>"""


def feed(*entries):
    return ('<feed xmlns="http://www.w3.org/2005/Atom">' + "".join(entries) + '</feed>').encode()


@pytest.mark.parametrize("ua", ["", "Research Brief", "research@example.org", "Tracker contact@bad",
                                "Tracker\r\nInjected: value contact@example.org"])
def test_invalid_ua_skips_requests_and_keeps_user_details_private(ua):
    from src.fetchers import sec

    items, warnings = sec.fetch(None, {"companies": COMPANIES}, ua, 5)
    assert not items
    assert any("SEC_USER_AGENT" in warning for warning in warnings)
    assert not ua or ua not in str(warnings)


@pytest.mark.parametrize("failed", [requests.Timeout("private detail"), b"<broken", b"<html/>"])
def test_company_failure_isolated_and_only_allowed_forms_returned(monkeypatch, failed):
    from src.fetchers import sec

    session = requests.Session()
    sleep = Mock()
    monkeypatch.setattr(sec.time, "sleep", sleep)
    requested = []

    def send(request, *, timeout, **kwargs):
        query = parse_qs(urlsplit(request.url).query)
        assert urlsplit(request.url).hostname == "www.sec.gov"
        assert query["action"] == ["getcompany"] and query["owner"] == ["exclude"]
        assert query["output"] == ["atom"] and request.headers["User-Agent"] == UA
        assert timeout == 5
        requested.append(query["CIK"][0])
        if requested[-1] == COMPANIES[0]["cik"] and isinstance(failed, Exception):
            raise failed
        response = requests.Response()
        response.status_code = 200
        response._content = failed if requested[-1] == COMPANIES[0]["cik"] else feed(
            *(entry(form, i) for i, form in enumerate(("8-K", "10-K", "10-Q", "4", "S-8", "40-F"))),
            entry("4", 6, "unknown"), entry("4", 7, url="https://bad.example/file"))
        return response

    monkeypatch.setattr(session, "send", send)
    items, warnings = sec.fetch(session, {"url": "https://www.sec.gov/feed", "companies": COMPANIES}, UA, 5)
    attempts = 1 if failed == b"<html/>" else 3
    assert requested == ["0001045810"] * attempts + ["0000789019"]
    assert sleep.call_count == attempts and sleep.call_args.args[0] >= 0.25
    assert len(items) == 3
    assert {i.url.rsplit("/", 1)[1] for i in items} == {"0-index.htm", "1-index.htm", "2-index.htm"}
    assert all(i.source == "SEC EDGAR" and "MSFT" in i.title and i.priority == 90 for i in items)
    assert all(i.published == datetime(2025, 1, 8, 21, 3, tzinfo=timezone.utc) for i in items)
    assert any("NVDA" in warning for warning in warnings)
    assert UA not in str(warnings) and "private detail" not in str(warnings)


def test_single_cik_recovers_after_timeout_and_transient_http_error(monkeypatch):
    from src.fetchers import sec
    pause = Mock()
    monkeypatch.setattr(sec.time, "sleep", pause)
    bad, good = requests.Response(), requests.Response()
    bad.status_code = 503
    good.status_code, good._content = 200, feed(entry("8-K", 1))
    client = Mock()
    client.get.side_effect = [requests.Timeout("private"), bad, good, good]
    items, warnings = sec.fetch(client, {"companies": COMPANIES}, UA, 10)
    assert len(items) == 2 and not warnings
    assert [c.kwargs["params"]["CIK"] for c in client.get.call_args_list] == [
        "0001045810", "0001045810", "0001045810", "0000789019"]
    assert [call.args[0] for call in pause.call_args_list] == [0.5, 1.0, 0.25]


@pytest.mark.parametrize("status", [403, 404, 429])
def test_permanent_denial_or_long_retry_after_stops_that_cik(monkeypatch, status):
    from src.fetchers import sec
    monkeypatch.setattr(sec.time, "sleep", lambda *_: pytest.fail("unexpected retry"))
    response = requests.Response()
    response.status_code = status
    response.headers["Retry-After"] = "60"
    client = Mock()
    client.get.return_value = response
    items, warnings = sec.fetch(client, {"companies": COMPANIES[:1]}, UA, 5)
    assert not items and str(status) in warnings[0] and UA not in warnings[0]
    client.get.assert_called_once()
