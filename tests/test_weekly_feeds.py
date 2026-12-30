from datetime import date, timedelta
from unittest.mock import Mock

import pytest
import requests

from src.weekly import feeds

END = date(2026, 12, 18)
WED = date(2026, 12, 16)
START = date(2025, 12, 20)


@pytest.fixture(autouse=True)
def network(monkeypatch):
    get = Mock(side_effect=requests.Timeout("no real HTTP"))
    monkeypatch.setattr(feeds.requests, "get", get)
    return get


def response(text="", body=None):
    obj = Mock(content=text.encode(), text=text)
    obj.json.return_value = body
    return obj


def test_fred_native_units_missing_values_and_cutoff(network):
    network.side_effect = None
    network.return_value = response(
        "observation_date,WDTGAL,WRBWFRBL,TLAACBW027SBOG,SOFR,IORB,RPONTSYD,RRPONTSYD\n"
        "2025-01-01,1,2,3,4,5,6,7\n"
        "2026-12-16,924399,2919473,26406.2088,4.17,4.15,0.001,0.468\n"
        "2026-12-17,.,,NaN,.,4.15,0,inf\n"
        "2026-12-21,1,2,3,4,5,6,7\n")
    values = feeds._fred(("tga", "reserves", "assets", "sofr", "iorb", "srf", "rrp"), START, END)
    assert values == {
        "tga": {WED: 924.399}, "reserves": {WED: 2919.473}, "assets": {WED: 26406.2088},
        "sofr": {WED: 4.17}, "iorb": {WED: 4.15, WED + timedelta(days=1): 4.15},
        "srf": {WED: 0.001, WED + timedelta(days=1): 0}, "rrp": {WED: 0.468},
    }
    assert "api_key" not in network.call_args.kwargs["params"]


@pytest.mark.parametrize("release, codes, values, expected", [
    ("H41", "RESH4R_N.WW,RESPPLLDT_N.WW", "2919473,924399",
     {"reserves": {WED: 2919.473}, "tga": {WED: 924.399}}),
    ("H8", "B1151NCBA", "26406208.8", {"assets": {WED: 26406.2088}}),
])
def test_board_ddp_both_in_millions(release, codes, values, expected, network):
    count = len(codes.split(","))
    csv = ("Series Description" + ",test"*count + "\nUnit:" + ",Currency"*count +
           "\nMultiplier:" + ",1000000"*count + "\nCurrency:" + ",USD"*count +
           f"\nUnique Identifier:,{codes}\nTime Period,{codes}\n2026-12-16,{values}\n")
    network.side_effect = None
    network.return_value = response(csv)
    assert feeds._board(release, START, END) == expected
    network.return_value = response(csv.replace("1000000", "1000"))
    assert not any(feeds._board(release, START, END).values())


def test_repo_uses_both_daily_operations_excludes_term_and_exercises(network):
    def operation(id_, value, kind="Repo", **kwargs):
        return dict(operationId=id_, auctionStatus="Results", operationDate=str(END),
                    operationType=kind, totalAmtAccepted=value, term="Overnight") | kwargs
    network.side_effect = None
    network.return_value = response(body={"repo": {"operations": [
        operation("AM", 10**9), operation("PM", 2_000_000), operation("PM", 2_000_000),
        operation("ON", 468_000_000, "Reverse Repo"), operation("term", 10**9, term="Term"),
        operation("test", 10**9, note="Small Value Exercise (SVE)"),
    ]}})
    assert feeds._repo(START, END) == {"srf": {END: 1.002}, "rrp": {END: .468}}


def test_iorb_uses_effective_not_meeting_date(network):
    def get(url, **_):
        if "calendars" in url:
            return response("".join(f'<a href="/newsevents/pressreleases/monetary{d}a1.htm">Impl.</a>'
                                    for d in ("20261028", "20261209", "20270127")))
        rate = "to 4.15 percent, effective December 10" if "1209" in url else "at 3.90 percent, effective October 29"
        return response(f"<p>The interest rate paid on reserve balances {rate}, 2026.</p>")
    network.side_effect = get
    observed = feeds._iorb(date(2026, 12, 9), END)["iorb"]
    assert observed[date(2026, 12, 9)] == 3.9
    assert observed[date(2026, 12, 10)] == observed[END] == 4.15
    assert network.call_count == 3


def test_reject_unverified_rate_change_instead_of_extending_old_rate(network):
    network.side_effect = [
        response('<a href="/newsevents/pressreleases/monetary20261209a1.htm">Note</a>'),
        response("<html>temporary interruption</html>"),
    ]
    with pytest.raises(ValueError, match="IORB"):
        feeds._iorb(START, END)


def test_repo_fallback_distinguishes_treasury_only_from_all_collateral(network):
    def get(url, **kwargs):
        if "fredgraph" in url and "RPONTSYD" in kwargs["params"]["id"]:
            return response("DATE,RPONTSYD,RRPONTSYD\n2026-12-18,0.001,0.468")
        raise requests.Timeout("fixture")
    network.side_effect = get
    series, sources, errors = feeds.load_prices(END)
    assert series["srf"] == {END: 0.001}
    assert series["rrp"] == {END: 0.468}
    assert "仅国债代理" in sources["srf"] and "RPONTSYD" in sources["srf"]
    assert not any("srf" in e or "rrp" in e for e in errors)


def test_public_quotes_and_independent_fallbacks(network):
    def get(url, **kwargs):
        assert "timeout" in kwargs
        if "finance.yahoo" in url:
            if "^RUT" in url:
                raise requests.Timeout("fixture")
            return response(body={"chart": {"result": [{
                "meta": {"exchangeTimezoneName": "America/New_York"},
                "timestamp": [1797604200, 1797690600],
                "indicators": {"quote": [{"close": [2687.17, None]}]},
            }]}})
        if "gtimg.cn" in url:
            code = kwargs["params"]["param"].split(",")[0]
            return response(body={"data": {code: {"day": [[str(END), "3553", "3552.74"]]}}})
        if "frankfurter" in url:
            return response(body={"base": "USD", "rates": {str(END): {"CNY": 6.7038}}})
        if "treasury.gov" in url:
            return response('Date,"3 Mo","2 Yr","5 Yr","10 Yr","30 Yr"\n12/18/2026,4.4,4.8,4.9,5,5.1')
        if "sofr" in url:
            return response(body={"refRates": [{"type": "SOFR", "effectiveDate": str(WED), "percentRate": 4.17}]})
        raise requests.Timeout("fixture")

    network.side_effect = get
    series, sources, errors = feeds.load_prices(END)
    assert set(series) == set(sources) == set(
        "spx ndx rut vix csi300 hstech y2 y10 y3m y5 y30 dxy usdcny gold wti sofr iorb tga reserves assets srf rrp".split())
    assert not series["rut"] and any("rut" in s.lower() for s in errors)
    assert series["ndx"] == {END: 2687.17}
    assert series["hstech"] == {END: 3552.74}
    assert series["usdcny"] == {END: 6.7038}
    assert series["y3m"] == {END: 4.4}
    assert series["y10"] == {END: 5}
    assert series["sofr"] == {WED: 4.17}


def test_bad_responses_never_become_zero_or_block_other_sources(network):
    network.side_effect = None
    network.return_value = response("<html>no data</html>", body={})
    data, sources, warnings = feeds.load_prices(date(2026, 1, 2))
    assert len(data) == 22 and not any(data.values())
    assert warnings and sources
    calls = [c.kwargs["params"] for c in network.call_args_list if "fredgraph" in c.args[0]]
    assert calls and all(str(c["cosd"]) <= "2025-06-01" for c in calls)


def test_slow_weekly_fred_exports_have_bounded_extra_time_without_changing_other_sources(network):
    network.side_effect = None
    network.return_value = response("observation_date,SOFR\n2026-12-18,4.17\n")
    assert feeds._fred(("sofr",), START, END)["sofr"] == {END: 4.17}
    assert network.call_args.kwargs["timeout"] == (5, 45)
    feeds._get("https://example.org")
    assert network.call_args.kwargs["timeout"] == (5, 12)
