from datetime import date, timedelta

import pytest

from src.weekly.english import signal
from src.weekly.metrics import dashboard
from src.weekly.rules import assess


@pytest.mark.parametrize("key,values,expected", [
    ("funding", [-5.01, -5, 4.99, 5, 9.99, 10], "宽松 平稳 平稳 趋紧 趋紧 紧张"),
    ("ratio", [9.99, 10, 11.49, 11.5], "警戒 偏紧 偏紧 充裕"),
    ("rrp", [49.99, 50, 200, 200.01], "耗尽 低位 低位 充足"),
    ("srf", [0, .001, 9.999, 10], "常态 关注 关注 紧张"),
    ("vix", [17.99, 18, 24.99, 25], "低波 中性 中性 高波"),
])
def test_levels(key, values, expected):
    assert [assess(key, v, 0)[0] for v in values] == expected.split()


@pytest.mark.parametrize("key,cut,expected", [
    ("tga", 50, "投放 中性 抽水"), ("reserves", 50, "回落 平稳 回补"),
    ("y2", 15, "下行 震荡 上行"), ("y10", 15, "下行 震荡 上行"),
    ("dxy", 1, "走弱 盘整 走强"), ("usdcny", 1, "走弱 盘整 走强"),
    ("gold", 2, "回落 盘整 走高"), ("wti", 3, "回落 盘整 走高"),
    ("rut", 2, "大跌 震荡 大涨"),
])
def test_changes(key, cut, expected):
    assert [assess(key, 100, v)[0] for v in (-cut, 0, cut)] == expected.split()
    assert assess(key, 100, None)[0] == "数据暂缺"
    assert assess(key, None, 0)[0] == "数据暂缺"


def test_relative_signals():
    assert assess("vix", 15, 3)[0] == "跳升"
    assert "小盘" in assess("spx", 100, 1, {"rut": 3, "spx": 1})[1]
    assert "小盘" in assess("rut", 100, 1, {"rut": 1, "spx": 3})[1]
    for short, long, shape in [(-5, -2, "牛陡"), (-2, -5, "牛平"), (3, 5, "熊陡"),
                               (6, 4, "熊平"), (1, 1, "平移"), (-1, 2, "扭转")]:
        signal = assess("curve", -1, long-short, {"y2": short, "y10": long})
        assert signal.tag == "倒挂" and shape in signal.note
    assert assess("curve", 0, 0)[0] == "正常"


FRI = date(2026, 12, 18)


def test_aligned_points_periods_and_gaps():
    prev = FRI - timedelta(days=7)
    wed = FRI - timedelta(days=2)
    prices = {"spx": {FRI: 120, prev: 100, date(2026, 11, 18): 80, date(2025, 12, 31): 60},
              "sofr": {prev: 4, FRI: 4.15}, "iorb": {prev: 4, FRI: 4.05, FRI+timedelta(days=1): 5},
              "reserves": {wed: 2900, wed-timedelta(days=7): 2800},
              "assets": {wed-timedelta(days=7): 25000},
              "y10": {FRI: 4.2, prev: 4}, "y2": {FRI: 4, prev: 3.9},
              "rut": {FRI-timedelta(days=20): 77}, "tga": {wed: 1010, wed-timedelta(days=14): 920}}
    data = dashboard(prices, FRI)
    rows = {r["key"]: r for r in data["markets"] + data["pipes"]}
    assert len(data["markets"]) == 13 and len(data["pipes"]) == 6
    assert rows["spx"]["changes"] == [20, 50, 100]
    assert rows["ratio"]["value"] == 11.2 and rows["ratio"]["as_of"] == "2026-12-09"
    assert rows["funding"]["value"] == 10 and rows["funding"]["tag"] == "紧张"
    assert rows["y10"]["changes"][0] == 20 and rows["curve"]["value"] == 20
    assert rows["tga"]["changes"][0] is None
    assert rows["rut"]["value"] is None and rows["rut"]["tag"] == "数据暂缺"
    assert rows["rrp"]["display"][0] == "N/A"
    assert data["charts"]["curve"][0]["points"] == [None, 4, None, 4.2, None]


def test_curve_never_infers_shape_from_disjoint_dates():
    prices = {"y2": {FRI: 4, FRI-timedelta(days=7): 3.9},
              "y10": {FRI: 4.2, FRI-timedelta(days=8): 3.7}}
    curve = dashboard(prices, FRI)["markets"][8]
    assert curve["changes"][0] is None and curve["note"] == "周形态暂缺"


def test_tabular_precision_by_asset_class():
    points = {"spx": 100, "ndx": 200, "dxy": 102.5, "usdcny": 6.5789, "gold": 4000, "wti": 71,
              "srf": .002, "rrp": 1, "reserves": 3100, "tga": 500}
    wed = FRI - timedelta(days=2)
    d = dashboard({k: {wed if k in ("reserves", "tga") else FRI: v} for k, v in points.items()}, FRI)
    display = {r["key"]: r["display"][0] for r in d["markets"] + d["pipes"]}
    for keys, n in [(("spx", "ndx", "gold", "wti", "dxy"), 2), (("usdcny",), 4),
                    (("srf", "rrp"), 3), (("tga", "reserves"), 1)]:
        assert all(len(display[k].split(".")[-1]) == n for k in keys)
    assert display["dxy"] == "102.50" and display["usdcny"] == "6.5789"


@pytest.mark.parametrize("key,move,expected", [
    ("y2", 7, "短端小幅上移"), ("y10", -6, "长端小幅回落"), ("y10", 0, "长端利率持平"),
    ("dxy", .74, "美元温和走强"), ("dxy", -.08, "美元窄幅盘整"),
    ("usdcny", .35, "人民币小幅走弱"), ("usdcny", -.35, "人民币小幅走强"),
    ("gold", -1.76, "金价小幅回落"), ("wti", 0, "油价持平"),
    ("csi300", .02, "沪深大盘近乎持平"), ("hstech", -.21, "港股科技微跌"),
])
def test_desk_notes_for_modest_moves(key, move, expected):
    assert assess(key, 100, move).note == expected


def test_relative_equity_copy_respects_direction_missing_peers_and_ties():
    def notes(spx, ndx, rut):
        peers = dict(spx=spx, ndx=ndx, rut=rut)
        return [assess(k, 100, v, peers).note for k, v in peers.items()]

    assert notes(3.33, 5.75, 1.55) == ["大盘跑赢小盘", "科技大盘领涨", "小盘温和跟涨"]
    assert notes(1, .6, 3) == ["大盘落后小盘", "科技大盘跟涨", "小盘领涨"]
    assert notes(-3, -4, -1) == ["大盘跌幅更深", "科技大盘领跌", "小盘相对抗跌"]
    assert notes(-1, 0, 2) == ["大盘走低", "科技大盘持平", "小盘逆势上涨"]
    assert all("领" not in n for n in notes(2, 2, 2) + notes(2, None, None))
    assert assess("funding", 10, 0).note == "检测到流动性紧张迹象"


@pytest.mark.parametrize("spx,ndx,rut,zh,en", [
    (1.18, 2.06, -.43, "大盘跑赢小盘", "Large caps lead"),
    (.12, .08, -.04, "大盘跑赢小盘", "Large caps lead"),
    (1.18, 0, -.43, "大盘跑赢小盘", "Large caps lead"),
    (1.18, None, -.43, "大盘跑赢小盘", "Large caps lead"),
    (1.18, -2.06, -.43, "大盘逆势上涨", "Bucked the decline"),
    (1.18, -2.06, 0, "大盘走高", "Closed higher"),
    (1.18, -2.06, None, "大盘走高", "Closed higher"),
])
def test_spx_needs_two_declining_peers_to_buck_a_decline(spx, ndx, rut, zh, en):
    result = assess("spx", 100, spx, dict(spx=spx, ndx=ndx, rut=rut))
    assert result.note == zh
    assert signal("spx", result).note == en


def test_reserve_drawdown_threshold_does_not_follow_the_demo():
    for delta in (-47.5, -49.99):
        assert signal("reserves", assess("reserves", 2946.8, delta)).tag == "Stable"
    for delta in (-50, -52.5):
        result = assess("reserves", 2946.8, delta)
        assert result[:2] == ("回落", "银行结算缓冲收窄")
        assert signal("reserves", result)[:2] == ("Declining", "Smaller cash buffer")


def test_liquidity_windows_use_friday_and_same_day_rates_with_latest_tie():
    dates = {n: FRI-timedelta(days=n) for n in (-1, 0, 1, 3, 6, 7, 13, 14, 18, 27, 28)}
    prices = {"srf": {dates[n]: x for n, x in [
        (-1, 90), (0, 1.002), (3, 1.5), (6, 0), (7, .001), (13, 2),
        (14, 3), (18, 41.668), (27, 41.668), (28, 99)]},
        "sofr": {dates[0]: 6, dates[1]: 4.02, dates[3]: 4.05, dates[7]: 3.98, dates[18]: 4.13},
        "iorb": {dates[i]: 4 for i in (1, 3, 7, 18)}}
    data = dashboard(prices, FRI)
    srf = data["liquidity_context"]["srf"]
    assert srf["unit"] == "十亿美元"
    assert srf["peak_4w"] == {"date": "2026-11-30", "value": 41.668}
    assert srf["peak_1w"] == {"date": "2026-12-15", "value": 1.5}
    assert srf["peak_prev"] == {"date": "2026-12-05", "value": 2}
    assert srf["latest"] == {"date": "2026-12-18", "value": 1.002}
    assert srf["previous"] == {"date": "2026-12-11", "value": .001}
    assert srf["change_1w"] == 1.001
    spread = data["liquidity_context"]["funding"]
    assert spread["unit"] == "bp"
    assert spread["peak_4w"] == {"date": "2026-11-30", "value": 13}
    assert spread["peak_1w"]["value"] == 5
    assert spread["peak_prev"]["value"] == -2
    assert spread["latest"] == {"date": "2026-12-17", "value": 2}
    assert spread["change_1w"] == 4


def test_liquidity_windows_leave_missing_week_empty_and_keep_zero():
    data = dashboard({"srf": {FRI: 0, FRI-timedelta(days=7): float("nan"),
                              FRI-timedelta(days=27): 42}}, FRI)
    ctx = data["liquidity_context"]
    assert ctx["srf"]["peak_4w"]["value"] == 42
    assert ctx["srf"]["latest"]["value"] == 0
    assert ctx["srf"]["peak_prev"] is ctx["srf"]["previous"] is ctx["srf"]["change_1w"] is None
    assert ctx["funding"]["peak_4w"] is ctx["funding"]["latest"] is None


def test_christmas_h41_and_h8_lag_keep_latest_common_wednesday():
    d = date.fromisoformat
    week = dashboard({
        "tga": {d("2026-12-16"): 924.399, d("2026-12-09"): 823.025, d("2026-11-18"): 892.31},
        "reserves": {d("2026-12-16"): 2919.473, d("2026-12-09"): 3000,
                     d("2026-12-02"): 2900, d("2026-11-11"): 2800, d("2026-12-29"): 9999},
        "assets": {d("2026-12-09"): 25000, d("2026-12-02"): 25000, d("2026-11-11"): 25000},
    }, d("2026-12-25"))
    rows = {r["key"]: r for r in week["pipes"]}
    assert rows["tga"]["as_of"] == rows["reserves"]["as_of"] == "2026-12-16"
    assert rows["tga"]["changes"] == [101.374, 32.089]
    assert rows["reserves"]["changes"] == [-80.527, None]
    assert rows["ratio"]["as_of"] == "2026-12-09"
    assert rows["ratio"]["reference_dates"] == ["2026-12-02", "2026-11-11"]
    assert rows["ratio"]["display"] == ["12.00%", "+0.40 pp", "+0.80 pp"]


def test_weekly_staleness_is_bounded_and_does_not_relax_daily_quotes():
    dec2 = date(2026, 12, 2)
    prices = {k: {dec2: 42} for k in ("tga", "reserves", "assets", "spx", "srf")}
    for age, valid in ((23, True), (30, False)):
        rows = dashboard(prices, dec2 + timedelta(days=age))
        actual = {r["key"] for r in rows["markets"] + rows["pipes"] if r["value"] is not None}
        assert actual == ({"tga", "reserves", "ratio"} if valid else set())


def test_week_trend_includes_prior_close_and_caption_uses_only_current_trading_days():
    d = date.fromisoformat
    result = dashboard({
        "spx": {d("2026-12-16"): 95, d("2026-12-17"): 100, d("2026-12-21"): 104,
                d("2026-12-22"): 102, d("2026-12-23"): 101, d("2026-12-24"): 97,
                d("2026-12-28"): 120},
        "csi300": {d("2026-12-25"): 3500},
        "vix": {d("2026-12-18"): 10},
    }, d("2026-12-25"))
    rows = {r["key"]: r for r in result["markets"]}
    assert rows["spx"]["reference_dates"][0] == "2026-12-17"
    assert rows["spx"]["trend"] == [100, 104, 102, 101, 97, 97]
    assert rows["spx"]["changes"][0] == -3
    assert rows["csi300"]["trend"] == []  # No prior close to anchor a weekly return.
    assert rows["vix"]["trend"] == [10] * 6
    assert result["market_caption"] == "日期范围为 12.21–12.25（交易日，休市日沿用前一交易日收盘价）。"
    assert "11.30–12.03" in dashboard({"spx": {d("2026-11-30"): 2, d("2026-12-03"): 3}},
                                       d("2026-12-04"))["market_caption"]
    assert "暂缺" in dashboard({}, FRI)["market_caption"]


def test_grid_carries_prior_close_through_monday_and_midweek_gaps_without_lookahead():
    prev = FRI - timedelta(days=7)
    tue, thu = FRI - timedelta(days=3), FRI - timedelta(days=1)
    prices = {
        "csi300": {prev: 3900, tue: 3939, thu: 3978, FRI: float("nan"), FRI+timedelta(days=3): 4100},
        "y2": {prev: 4.0, tue: 4.1, thu: 4.2},
        "y10": {prev: 4.2, thu: 4.45, FRI: 4.5},
    }
    rows = {r["key"]: r for r in dashboard(prices, FRI)["markets"]}
    assert rows["csi300"]["trend"] == [3900, 3900, 3939, 3939, 3978, 3978]
    assert rows["csi300"]["changes"][0] == 2
    assert rows["csi300"]["as_of"] == str(thu)
    # Fill the matched curve, never subtract separately carried component rates.
    assert rows["curve"]["trend"] == [20, 20, 20, 20, 25, 25]
    assert rows["curve"]["changes"][0] == 5
    assert set(prices["y2"]) == {prev, tue, thu}


def test_closed_week_keeps_real_base_date_and_reopening_uses_same_close():
    holiday = date(2026, 10, 9)
    last = date(2026, 9, 30)
    prices = {"csi300": {last: 3900, date(2026, 10, 12): 3939}, "srf": {last: 2}}

    def snapshot(end):
        data = dashboard(prices, end)
        return {r["key"]: r for r in data["markets"] + data["pipes"]}

    closed = snapshot(holiday)
    row = closed["csi300"]
    assert row["trend"] == [3900] * 6
    assert row["as_of"] == row["reference_dates"][0] == str(last)
    assert row["changes"][0] == 0 and row["display"][1] == "+0.00%"
    assert closed["srf"]["value"] is None  # Table 2 is never market-forward-filled.
    reopened = snapshot(holiday+timedelta(days=7))["csi300"]
    assert reopened["trend"] == [3900, 3939, 3939, 3939, 3939, 3939]
    assert reopened["changes"][0] == 1
    stale = snapshot(holiday+timedelta(days=21))["csi300"]
    assert stale["value"] is None and stale["trend"] == []


def test_market_grid_anchors_the_reopening_week_to_christmas_eve():
    # Both the previous and current Fridays are closed. Ignore a weekend feed stamp.
    d = date.fromisoformat
    prices = {"spx": {d("2026-12-24"): 100, d("2026-12-27"): 999, d("2026-12-28"): 101,
                      d("2026-12-30"): 102, d("2026-12-31"): 103, d("2027-01-04"): 104},
              "csi300": {d("2026-12-25"): 100, d("2026-12-29"): 98}}
    result = dashboard(prices, d("2027-01-01"))
    rows = {r["key"]: r for r in result["markets"]}
    assert rows["spx"]["reference_dates"][0] == "2026-12-24"
    assert rows["spx"]["trend"] == [100, 101, 101, 102, 103, 103]
    assert rows["csi300"]["trend"] == [100, 100, 98, 98, 98, 98]
    assert result["market_caption"] == "日期范围为 12.28–12.31（交易日，休市日沿用前一交易日收盘价）。"
