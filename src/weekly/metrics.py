"""Friday snapshots. Keep observation dates, raw inputs and display values separate."""
import calendar
from datetime import date, timedelta
from math import isfinite

from .rules import assess

Series = dict[date, float]
MARKETS = {
    "spx": "标普 500", "ndx": "纳斯达克 100", "rut": "罗素 2000", "vix": "VIX",
    "csi300": "沪深 300", "hstech": "恒生科技", "y2": "美国国债 2Y", "y10": "美国国债 10Y",
    "curve": "10Y − 2Y", "dxy": "美元指数", "usdcny": "USD/CNY", "gold": "黄金", "wti": "WTI 原油",
}
PIPES = {"funding": "SOFR − IORB", "tga": "TGA 财政账户", "reserves": "银行准备金",
         "ratio": "准备金 / 银行资产", "srf": "SRF 隔夜回购", "rrp": "ON RRP"}
TENORS = ("y3m", "y2", "y5", "y10", "y30")
WEEKLY = {"tga", "reserves", "ratio"}
WEEKLY_MAX_AGE = 28  # days from Friday, including delayed holiday releases
CLOSE_MAX_AGE = 13  # Allow one full closed week at either end of 1W, never unlimited carry.


def _asof(series: Series, end: date, days: int = 6) -> tuple[date | None, float | None]:
    d = max((d for d in series if 0 <= (end-d).days <= days), default=None)
    return (d, series[d]) if d else (None, None)


def _delta(key: str, now: float | None, old: float | None) -> float | None:
    if now is None or old is None:
        return None
    if key in ("y2", "y10"):
        change = (now-old)*100
    elif key in PIPES or key in ("curve", "vix"):
        change = now-old
    elif old:
        change = (now/old-1)*100
    else:
        return None
    return round(change, 9)


def _display(key: str, x: float | None, diff: bool) -> str:
    if x is None:
        return "N/A"
    suffix = ""
    places = 2
    if key in ("funding", "curve") or (diff and key in ("y2", "y10")):
        suffix, places = " bp", 0
    elif key == "ratio":
        suffix = " pp" if diff else "%"
    elif key in ("srf", "rrp"):
        places = 3
    elif key in ("tga", "reserves"):
        places = 1
    elif key == "vix":
        suffix = " pt" if diff else ""
    elif diff or key in ("y2", "y10"):
        suffix = "%"
    elif key == "usdcny":
        places = 4
    return f"{x:{'+' if diff or key in ('funding', 'curve') else ''},.{places}f}{suffix}"


def _curve(p: dict[str, Series], end: date) -> dict:
    live = [set(d for d in p[k] if 0 <= (end-d).days <= 6) for k in TENORS]
    # Prefer one same-session curve. If incomplete, show gaps, never mix dates.
    dates = set.union(*live)
    d = max(dates, key=lambda d: (sum(d in s for s in live), d), default=None)
    return {"date": d.isoformat() if d else "N/A", "points": [p[k].get(d) for k in TENORS]}


def present(row: dict, peers: dict[str, float | None]) -> None:
    """Format an observation and assess the raw, unrounded numbers."""
    key, value, changes = row["key"], row["value"], row["changes"]
    row["display"] = [_display(key, value, False), *(_display(key, x, True) for x in changes)]
    row.update(assess(key, value, changes[0], peers)._asdict())


def liquidity_context(charts: dict) -> dict:
    """Friday-ending calendar windows, also usable on pre-V1.1 snapshots."""
    end = date.fromisoformat(charts["end"])
    context = {}
    for key, unit in (("funding", "bp"), ("srf", "十亿美元")):
        # The chart already uses only same-day SOFR/IORB pairs. Never fill holidays.
        points = [(date.fromisoformat(day), value) for day, value in charts["history"].get(key, [])
                  if value is not None and isfinite(value)]

        def point(days: int, offset: int = 0, *, peak: bool = False) -> dict | None:
            window = [(d, x) for d, x in points if offset <= (end-d).days < offset+days]
            if not window:
                return None
            # A repeated high is dated at its most recent observation.
            d, x = max(window, key=lambda p: (p[1], p[0])) if peak else max(window)
            return {"date": d.isoformat(), "value": x}

        latest, previous = point(7), point(7, 7)
        context[key] = dict(unit=unit, latest=latest, previous=previous,
                            change_1w=_delta(key, latest["value"], previous["value"])
                            if latest and previous else None,
                            peak_1w=point(7, peak=True), peak_prev=point(7, 7, peak=True),
                            peak_4w=point(28, peak=True))
    return context


def dashboard(prices: dict[str, Series], end: date, *, language: str = "Mandarin") -> dict:
    p = {k: {d: x for d, x in series.items() if d <= end and isfinite(x)} for k, series in prices.items()}
    for k in (*MARKETS, *PIPES, *TENORS, "sofr", "iorb", "assets"):
        p.setdefault(k, {})
    for key in MARKETS:
        p[key] = {d: v for d, v in p[key].items() if d.weekday() < 5}
    for key, a, b in (("funding", "sofr", "iorb"), ("curve", "y10", "y2")):
        p[key] = {d: round((x-p[b][d])*100, 8) for d, x in p[a].items() if d in p[b]}
    for key in ("tga", "reserves", "assets"):
        p[key] = {d: v for d, v in p[key].items() if d.weekday() == 2}
    p["ratio"] = {d: 100*v/p["assets"][d] for d, v in p["reserves"].items() if p["assets"].get(d, 0) > 0}
    prev_month = end.replace(day=1)-timedelta(days=1)
    month = prev_month.replace(day=min(end.day, calendar.monthrange(prev_month.year, prev_month.month)[1]))
    year = date(end.year-1, 12, 31)
    rows = {}
    weekdays = [end - timedelta(days=n) for n in range(4, -1, -1)]
    trading_days: set[date] = set()
    for k, name in (MARKETS | PIPES).items():
        if k in MARKETS:
            d, value = _asof(p[k], end, CLOSE_MAX_AGE)
            bases = [_asof(p[k], end - timedelta(weeks=1), CLOSE_MAX_AGE),
                     _asof(p[k], month), _asof(p[k], year)]
        else:
            d, value = _asof(p[k], end, WEEKLY_MAX_AGE if k in WEEKLY else 6)
            # Keep exact one- and four-week comparisons even if the latest release is late.
            anchor = d if k in WEEKLY and d else end
            bases = [_asof(p[k], anchor - timedelta(weeks=n), 0 if k in WEEKLY else 6) for n in (1, 4)]
        changes = [_delta(k, value, v) for _, v in bases]
        rows[k] = dict(key=k, name=name, value=value, as_of=d.isoformat() if d else "N/A",
                       changes=changes, reference_dates=[str(b) if b else None for b, _ in bases])
        if k in MARKETS:
            trading_days.update(t for t in weekdays if t in p[k])
            # Carry only the plotted series. Never synthesize dates or mix unmatched 2Y/10Y quotes.
            trend = []
            if changes[0] is not None:
                trend.append(bases[0][1])
                for t in weekdays:
                    trend.append(p[k].get(t, trend[-1]))
            rows[k]["trend"] = trend
    peers = {k: r["changes"][0] for k, r in rows.items()}
    c = rows["curve"]
    if c["changes"][0] is not None:
        a, b = date.fromisoformat(c["as_of"]), date.fromisoformat(c["reference_dates"][0])
        peers.update({k: _delta(k, p[k][a], p[k][b]) for k in ("y2", "y10")})
    else:
        peers.update(y2=None, y10=None)
    for row in rows.values():
        present(row, peers)
    begin = end-timedelta(weeks=26)+timedelta(days=1)
    history = {k: [[str(d), _delta(k, x, p[k].get(d-timedelta(days=7))) if k == "tga" else x]
                   for d, x in sorted(p[k].items()) if d >= begin] for k in ("funding", "srf", "reserves", "tga")}
    curves = [_curve(p, end-timedelta(weeks=w)) for w in (0, 1, 4)]
    charts = {"history": history, "curve": curves, "end": str(end)}
    caption = "本周交易数据暂缺。"
    if language == "English":
        from .english import caption as english_caption
        caption = english_caption(trading_days)
    elif trading_days:
        first, last = min(trading_days), max(trading_days)
        span = f"{first:%m.%d}" if first == last else f"{first:%m.%d}–{last:%m.%d}"
        caption = f"日期范围为 {span}（交易日，休市日沿用前一交易日收盘价）。"
    return {"market_caption": caption,
            "markets": [rows[k] for k in MARKETS], "pipes": [rows[k] for k in PIPES],
            "charts": charts, "liquidity_context": liquidity_context(charts)}
