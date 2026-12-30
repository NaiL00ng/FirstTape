import json
from datetime import datetime
from urllib.parse import parse_qs, urlsplit

import pytest
import requests


CFG = {key: "https://macro.example/" + key for key in
       ("fdr_url", "fdr_history_url", "ccpr_url", "ccpr_history_url", "cgb_url", "omo_url")}


def notice(day, tenor="7天", rate="1.40", gross="200", maturity=None):
    date_text = f"2026年6月{int(day[-2:])}日"
    details = "" if maturity is None else f"<p>当日有{maturity}亿元7天期逆回购到期。</p>"
    return (f"<div id='zoom'><p>{date_text}中国人民银行开展了{gross}亿元{tenor}逆回购操作。</p>"
            "<table><tr><td>期限</td><td>操作<span>利率</span></td><td>投标量</td>"
            "<td>中标量</td></tr>"
            f"<tr><td>{tenor}</td><td>{rate}%</td><td>9999亿元</td><td>{gross}亿元</td></tr>"
            f"</table>{details}</div>")


def listing(*dates):
    return "<table>" + "".join(
        f"<tr><td><font class='newslist_style'><a href='/notice/{d}'>"
        f"公开市场业务交易公告 [2026]第{i}号</a></font><span>{d}</span></td></tr>"
        for i, d in enumerate(dates, 1)) + "</table>"


def sources(fdr="1.70", fx="6.7400", cgb="1.6000"):
    a, b, c = "2026-06-12", "2026-06-11", "2026-06-10"
    return {
        "fdr_url": {"records": [{"produceDate": a, "productCode": "FR007", "value": "9"},
                                {"produceDate": a, "productCode": "FDR007", "value": fdr}]},
        "fdr_history_url": {"records": [
            {"lfiProducDate": d, "frValueMap": {"FDR007": v, "FR007": "9"}}
            for d, v in ((c, "1.45"), (a, fdr), (b, "1.50"))]},
        "ccpr_url": {"data": {"lastDate": a + " 9:15"}, "records": [
            {"vrtEName": "EUR/CNY", "price": "9"}, {"vrtEName": "USD/CNY", "price": fx}]},
        "ccpr_history_url": {"data": {"searchlist": ["USD/CNY"]}, "records": [
            {"date": a, "values": [fx]}, {"date": b, "values": ["6.7100"]}]},
        "cgb_url": [
            {"data": {"firstBondType": "CYCC000", "pageTotal": 2}, "records": [
                {"newDateValueCN": a, "yearTermStr": "1.0", "maturityYieldStr": "9.2"},
                {"newDateValueCN": a, "yearTermStr": "10.0", "maturityYieldStr": cgb,
                 "currentYieldStr": "9.2"}]},
            {"data": {"firstBondType": "CYCC000", "pageTotal": 2}, "records": [
                {"newDateValueCN": b, "yearTermStr": "10.0", "maturityYieldStr": "1.55"}]}],
        "omo_url": listing(a, b),
        "notice/" + a: notice(a, maturity="300"),
        "notice/" + b: notice(b, rate="1.42", maturity="150"),
    }


def report(monkeypatch, payloads, now=(2026, 6, 12)):
    from src.fetchers import cn_macro

    class BriefMorning(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(*now, 9, 23, tzinfo=tz)

    monkeypatch.setattr(cn_macro, "datetime", BriefMorning)

    def send(request, *, timeout, **kwargs):
        parts = urlsplit(request.url)
        assert parts.netloc == "macro.example" and timeout == 7
        key = parts.path.lstrip("/")
        value = payloads[key]
        params = parse_qs(parts.query)
        if key == "ccpr_history_url":
            assert params["currency"] == ["USD/CNY"]
        if key == "cgb_url" and isinstance(value, list):
            assert params["bondType"] == ["CYCC000"] and params["reference"] == ["1"]
            value = value[int(params["pageNum"][0]) - 1]
        if isinstance(value, Exception):
            raise value
        response = requests.Response()
        response.status_code = 200
        response._content = (value if isinstance(value, str) else json.dumps(value)).encode()
        response.url = request.url
        return response

    session = requests.Session()
    monkeypatch.setattr(session, "send", send)
    return cn_macro.fetch(session, CFG, 7)


def row(table, name):
    return next(line for line in table.splitlines() if line.startswith("|") and name in line)


def test_observations_precision_net_and_inclusive_red_lines(monkeypatch):
    table, warnings = report(monkeypatch, sources())
    assert any("整体" in w for w in warnings)
    for name, current, previous, diff in (
        ("FDR007", "1.70", "1.50", "+20"),
        ("USD/CNY", "6.7400", "6.7100", "+0.0300"),
        ("CGB 10Y", "1.60", "1.55", "+5"),
        ("FDR007 − OMO 7D", "30", "8", "+22"),
        ("7天逆回购净投放", "-100", "50", "-150"),
    ):
        line = row(table, name)
        assert all(value in line for value in (current, previous, diff, "2026-06-12", "2026-06-11"))
    alert = table.split("⚠️ 流动性警戒：")[1]
    for threshold in ("20 bp", "0.0300", "5 bp", "30 bp"):
        assert threshold in alert


@pytest.mark.parametrize("fdr,fx,cgb", [("1.6999", "6.73999", "1.5999"),
                                       ("1.10", "6.6000", "1.45")])
def test_red_lines_use_signed_unrounded_values(monkeypatch, fdr, fx, cgb):
    table, _ = report(monkeypatch, sources(fdr, fx, cgb))
    assert "⚠️ 流动性警戒：" not in table


def test_common_date_spread_and_missing_maturity(monkeypatch):
    data = sources()
    data["notice/2026-06-12"] = notice("2026-06-12", tenor="隔夜", rate="1.25")
    data["notice/2026-06-11"] = notice("2026-06-11", rate="1.42")
    table, warnings = report(monkeypatch, data)
    spread = row(table, "FDR007 − OMO 7D")
    assert "2026-06-11" in spread and "2026-06-12" not in spread and "8" in spread
    assert "净投放" not in table
    assert any("到期" in w or "净投放" in w for w in warnings)
    assert "1.25" not in row(table, "OMO 7D")


def test_stale_history_cannot_create_a_multiday_change(monkeypatch):
    data = sources()
    data["fdr_history_url"]["records"] = data["fdr_history_url"]["records"][:1]
    data["ccpr_history_url"] = requests.Timeout()
    data["ccpr_url"]["records"][1].update(bp="301", bpDouble=-301)
    data["cgb_url"] = "<html>unknown curve response</html>"
    data["omo_url"] = requests.Timeout()
    table, warnings = report(monkeypatch, data)
    assert "1.70（2026-06-12）" in row(table, "FDR007")
    assert "2026-06-10" not in row(table, "FDR007")
    assert "-0.0301" in row(table, "USD/CNY")
    assert "⚠️ 流动性警戒：" not in table and "CGB 10Y" not in table
    assert any("CGB" in w for w in warnings) and any("OMO" in w for w in warnings)


def test_same_date_conflicting_snapshot_or_malformed_history_isolated(monkeypatch):
    data = sources()
    data["fdr_history_url"]["records"][1]["frValueMap"]["FDR007"] = "1.7001"
    data["ccpr_url"] = requests.Timeout()
    data["cgb_url"][0]["data"]["firstBondType"] = "CYCC021"
    data["omo_url"] = "<html>no listing</html>"
    table, warnings = report(monkeypatch, data)
    assert "1.70（2026-06-12）" in row(table, "FDR007") and "+20" not in row(table, "FDR007")
    assert "6.7400（2026-06-12）" in row(table, "USD/CNY") and "CGB 10Y" not in table
    assert any("FDR007" in w for w in warnings)


def test_all_sources_unavailable_returns_core_rows_and_warnings(monkeypatch):
    table, warnings = report(monkeypatch, {key: requests.Timeout() for key in CFG})
    assert "—" in row(table, "FDR007") and "—" in row(table, "USD/CNY")
    assert "⚠️" not in table and warnings


@pytest.mark.parametrize(("text", "net"), [
    ("当日公开市场净回笼25亿元。", "-25"),
    ("当日公开市场合计投放200亿元，到期120亿元。", "80"),
])
def test_total_omo_net_independent_of_seven_day_operation(monkeypatch, text, net):
    data = sources()
    day = "2026-06-12"
    data["omo_url"] = listing(day)
    data["notice/" + day] = notice(day, tenor="隔夜").replace("</div>", f"<p>{text}</p></div>")
    table, warnings = report(monkeypatch, data)
    assert net + "（2026-06-12）" in row(table, "公开市场当日净投放")
    assert "FDR007 − OMO 7D" not in table and any("7天" in w for w in warnings)


def test_prior_tenor_net_is_not_presented_as_todays_total(monkeypatch):
    data = sources()
    data["notice/2026-06-12"] = notice("2026-06-12", tenor="隔夜")
    table, warnings = report(monkeypatch, data)
    assert "净投放" not in table and any("整体" in w for w in warnings)


def test_broken_article_link_cannot_discard_the_other_sources(monkeypatch):
    data = sources()
    data["omo_url"] = data["omo_url"].replace("/notice/2026-06-12", "https://[bad")
    table, warnings = report(monkeypatch, data)
    assert "6.7400" in row(table, "USD/CNY") and "1.60" in row(table, "CGB 10Y")
    assert any("OMO" in w for w in warnings)


def test_future_or_mismatched_article_date_cannot_create_common_observation(monkeypatch):
    data = sources()
    data["omo_url"] = listing("2026-06-13", "2026-06-12")
    data["notice/2026-06-12"] = notice("2026-06-11", maturity="300")
    table, warnings = report(monkeypatch, data)
    assert "FDR007 − OMO 7D" not in table and "净投放" not in table
    assert any("OMO" in w for w in warnings)


def test_total_retains_fractional_yi_and_http_failure_details(monkeypatch):
    data = sources()
    data["notice/2026-06-12"] = notice("2026-06-12").replace(
        "</div>", "<p>当日公开市场净回笼25.5亿元。</p></div>")
    error = requests.Response()
    error.status_code = 403
    data["fdr_url"] = requests.HTTPError(response=error)
    table, warnings = report(monkeypatch, data)
    assert "-25.5（2026-06-12）" in row(table, "公开市场当日净投放")
    assert any("FDR007" in w and "403" in w for w in warnings)


def overnight_sources():
    a, b, c = "2026-12-28", "2026-12-25", "2026-12-24"
    data = sources()
    data["fdr_url"]["records"][1].update(produceDate=b, value="1.28")
    data["fdr_history_url"]["records"] = [
        {"lfiProducDate": d, "frValueMap": {"FDR007": r}} for d, r in ((b, "1.28"), (c, "1.29"))]
    data["omo_url"] = listing(a, b, c)
    for day, amount in ((a, 560), (b, 180), (c, 585)):
        data["notice/" + day] = notice(day, "隔夜", "1. 25 ", str(amount)).replace("年6月", "年12月")
    return data


def test_overnight_omo_uses_award_not_bids_and_prior_trading_day_across_weekend(monkeypatch):
    table, issues = report(monkeypatch, overnight_sources(), (2026, 12, 28))
    assert not issues and len([s for s in table.splitlines() if s.startswith("| [")]) == 6
    assert "1.25（2026-12-28）" in row(table, "OMO 隔夜")
    assert "3.00（2026-12-25）" in row(table, "FDR007 − OMO 隔夜")
    assert "380（2026-12-28） | -405（2026-12-25）" in row(table, "隔夜逆回购净投放")
    assert "7D" not in table and "公开市场当日净投放" not in table


def test_overnight_missing_previous_operation_cannot_bridge_gap_or_use_seven_day(monkeypatch):
    data = overnight_sources()
    data["notice/2026-12-25"] = data["notice/2026-12-25"].replace("隔夜", "7天期")
    table, issues = report(monkeypatch, data, (2026, 12, 28))
    assert "1.25（2026-12-28）" in table and "7D" not in table
    assert "净投放" not in table and any("隔夜" in issue for issue in issues)
