"""Keyless weekly observations. Keep whole series from one source per edition."""

import csv
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from itertools import pairwise
import logging
from math import isfinite
import re
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

Series = dict[date, float]
Prices = dict[str, Series]
BOARD = "https://www.federalreserve.gov"
NY = "https://markets.newyorkfed.org/api/"
YAHOO = {
    "spx": ("^GSPC", "点"), "ndx": ("^NDX", "点"), "rut": ("^RUT", "点"),
    "vix": ("^VIX", "点"), "dxy": ("DX-Y.NYB", "ICE 美元指数，点"),
    "gold": ("GC=F", "COMEX 黄金期货，美元/盎司"), "wti": ("CL=F", "NYMEX WTI 期货，美元/桶"),
}
TENCENT = {"csi300": "sh000300", "hstech": "hkHSTECH"}
TENORS = {"y3m": "3 Mo", "y2": "2 Yr", "y5": "5 Yr", "y10": "10 Yr", "y30": "30 Yr"}
# Catalog units at https://fred.stlouisfed.org/series/<ID>. Do not use weekly
# averages WTREGEN/WRESBAL for a Wednesday stock or rescale H.8 a second time.
FRED = {
    "tga": ("WDTGAL", "周三，百万美元÷1000", 1000),
    "reserves": ("WRBWFRBL", "周三，百万美元÷1000", 1000),
    "assets": ("TLAACBW027SBOG", "周三，季调，十亿美元", 1),
    "srf": ("RPONTSYD", "仅国债代理，十亿美元", 1),
    "rrp": ("RRPONTSYD", "国债，十亿美元", 1),
    "sofr": ("SOFR", "%", 1), "iorb": ("IORB", "%", 1),
    "spx": ("SP500", "点", 1), "ndx": ("NASDAQ100", "点", 1), "vix": ("VIXCLS", "点", 1),
    "y3m": ("DGS3MO", "%", 1), "y2": ("DGS2", "%", 1), "y5": ("DGS5", "%", 1),
    "y10": ("DGS10", "%", 1), "y30": ("DGS30", "%", 1),
}
# Fed Data Download Program, Table 1 and all commercial banks (SA).
# Unlike FRED, the Board's H.8 CSV has a USD multiplier of one million.
DDP = {
    "H41": ("f52e72511be65e16f71d4f5858951312", {"tga": "RESPPLLDT_N.WW", "reserves": "RESH4R_N.WW"}),
    "H8": ("17951c643555bee48d63bb6957a4a92e", {"assets": "B1151NCBA"}),
}


def _get(url: str, *, read_timeout: int = 12, **params) -> requests.Response:
    response = requests.get(url, params=params, headers={
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0 Safari/537.36",
    }, timeout=(5, read_timeout))
    response.raise_for_status()
    return response


def _series(rows: Iterable[tuple[str, object]], start: date, end: date, divisor: int = 1) -> Series:
    values = {}
    for day, raw in rows:
        try:
            d = date.fromisoformat(day)
            value = float(raw) / divisor
        except (TypeError, ValueError, OverflowError):
            continue
        if start <= d <= end and isfinite(value):
            values[d] = value
    return values


def _fred(keys: tuple[str, ...], start: date, end: date) -> Prices:
    response = _get("https://fred.stlouisfed.org/graph/fredgraph.csv", read_timeout=45,
                    id=",".join(FRED[k][0] for k in keys), cosd=start, coed=end)
    rows = list(csv.DictReader(StringIO(response.content.decode("utf-8-sig"))))
    return {k: _series(((r.get("observation_date") or r.get("DATE"), r.get(FRED[k][0])) for r in rows),
                       start, end, FRED[k][2]) for k in keys}


def _board(release: str, start: date, end: date) -> Prices:
    pack, codes = DDP[release]
    raw = _get(BOARD + "/datadownload/Output.aspx", rel=release, series=pack,
               lastobs=max(80, (date.today()-start).days//7+2), filetype="csv",
               label="include", layout="seriescolumn", type="package")
    columns = zip(*csv.reader(StringIO(raw.content.decode("utf-8-sig"))))
    dates = next(columns)[6:]
    by_code = {c[5]: c[6:] for c in columns if c[1:4] == ("Currency", "1000000", "USD")}
    return {k: _series(zip(dates, by_code.get(code, ())), start, end, 1000) for k, code in codes.items()}


def _repo(start: date, end: date) -> Prices:
    ops = _get(NY+"rp/results/search.json", startDate=start, endDate=end).json()["repo"]["operations"]
    # Daily accepted dollars, all collateral, both AM/PM operations, no small value exercises.
    totals: dict[str, dict[str, int]] = {"srf": {}, "rrp": {}}
    unique = {r["operationId"]: r for r in ops}
    for r in unique.values():
        key = {"Repo": "srf", "Reverse Repo": "rrp"}.get(r["operationType"])
        if (not key or r["term"] != "Overnight" or r["auctionStatus"] != "Results"
                or "small value" in (r.get("note") or "").lower()):
            continue
        day = r["operationDate"]
        totals[key][day] = totals[key].get(day, 0) + int(r["totalAmtAccepted"])
    return {k: _series(v.items(), start, end, 10**9) for k, v in totals.items()}


def _sofr(start: date, end: date) -> Prices:
    rates = _get(NY+"rates/secured/sofr/search.json", startDate=start, endDate=end).json()["refRates"]
    return {"sofr": _series(((r["effectiveDate"], r["percentRate"]) for r in rates
                             if r["type"] == "SOFR"), start, end)}


def _iorb(start: date, end: date) -> Prices:
    """Reconstruct effective intervals from Board implementation notes if FRED is down."""
    calendar = _get(BOARD + "/monetarypolicy/fomccalendars.htm").text
    links = re.findall(r"(/newsevents/pressreleases/monetary(\d{8})a1\.htm)", calendar)
    decisions = {date.fromisoformat(day): path for path, day in links}
    before = [d for d in decisions if d < start]
    lower = max(before, default=start)
    relevant = sorted(d for d in decisions if lower <= d <= end)
    points = {}
    for meeting in relevant:
        note = _get(BOARD + decisions[meeting])
        text = BeautifulSoup(note.text, "html.parser").get_text(" ", strip=True)
        match = re.search(r"interest rate paid on reserve balances (?:at|to) ([\d.]+) percent, "
                          r"effective ([A-Za-z]+ \d+, \d{4})", " ".join(text.split()), re.I)
        if not match:
            raise ValueError("unconfirmed IORB decision")
        points[datetime.strptime(match[2], "%B %d, %Y").date()] = float(match[1])
    rates = {}
    # Never extend a stale rate beyond a full normal meeting interval.
    for effective, following in pairwise([*sorted(points), end + timedelta(days=1)]):
        d = max(start, effective)
        while d < min(following, effective + timedelta(days=65)) and d <= end:
            rates[d] = points[effective]
            d += timedelta(days=1)
    return {"iorb": rates}


def _treasury(start: date, end: date) -> Prices:
    rows = []
    for year in range(start.year, end.year+1):
        url = ("https://home.treasury.gov/resource-center/data-chart-center/interest-rates/"
               f"daily-treasury-rates.csv/{year}/all")
        response = _get(url, type="daily_treasury_yield_curve", field_tdr_date_value=year, _format="csv")
        for row in csv.DictReader(StringIO(response.content.decode("utf-8-sig"))):
            rows.append((datetime.strptime(row["Date"], "%m/%d/%Y").date().isoformat(), row))
    return {k: _series(((d, r.get(c)) for d, r in rows), start, end) for k, c in TENORS.items()}


def _fx(start: date, end: date) -> Prices:
    data = _get(f"https://api.frankfurter.dev/v1/{start}..{end}", base="USD", symbols="CNY").json()
    if data["base"] != "USD":
        raise ValueError("unexpected currency")
    return {"usdcny": _series(((d, r.get("CNY")) for d, r in data["rates"].items()), start, end)}


def _yahoo(key: str, start: date, end: date) -> Prices:
    symbol = YAHOO[key][0]
    result = _get(
        "https://query1.finance.yahoo.com/v8/finance/chart/" + symbol, interval="1d",
        period1=int(datetime.combine(start, time.min, UTC).timestamp()),
        period2=int(datetime.combine(end + timedelta(days=1), time.min, UTC).timestamp()),
    ).json()["chart"]["result"][0]
    tz = ZoneInfo(result["meta"]["exchangeTimezoneName"])
    days = (datetime.fromtimestamp(t, tz).date() for t in result["timestamp"])
    # DXY also lists Sunday sessions. Only use completed weekdays.
    rows = zip(days, result["indicators"]["quote"][0]["close"], strict=True)
    return {key: _series(((d.isoformat(), p) for d, p in rows if d.weekday() < 5), start, end)}


def _tencent(key: str, start: date, end: date) -> Prices:
    symbol = TENCENT[key]
    data = _get("https://web.ifzq.gtimg.cn/appstock/app/fqkline/get",
                param=f"{symbol},day,{start},{end},640,qfq").json()["data"][symbol]
    return {key: _series(((r[0], r[2]) for r in data["day"]), start, end)}


def load_prices(end: date) -> tuple[Prices, dict[str, str], list[str]]:
    start = min(date(end.year-1, 12, 20), end - timedelta(days=215))
    sources = {
        **{k: f"Yahoo Finance {s}（{u}）" for k, (s, u) in YAHOO.items()},
        **{k: f"腾讯行情 {s}（点）" for k, s in TENCENT.items()},
        **{k: f"US Treasury {s}（%）" for k, s in TENORS.items()},
        "usdcny": "Frankfurter · ECB（人民币/美元）",
        "srf": "NY Fed Repo（隔夜全抵押品，美元÷10⁹）",
        "rrp": "NY Fed Reverse Repo（隔夜，美元÷10⁹）",
    }
    fred = {k: f"FRED {code}（{unit}）" for k, (code, unit, _) in FRED.items()}
    for k in ("tga", "reserves", "assets", "sofr", "iorb"):
        sources[k] = fred[k]
    prices: Prices = {k: {} for k in sources}
    with ThreadPoolExecutor(max_workers=6) as pool:
        def run(tasks: list[tuple], labels: dict[str, str]) -> None:
            pending = [(task, pool.submit(*task, start, end)) for task in tasks]
            for task, future in pending:
                try:
                    batch = future.result()
                except (OSError, ValueError, KeyError, TypeError, IndexError,
                        AttributeError, StopIteration, OverflowError, csv.Error) as exc:
                    logging.warning("%s %s: %s", task[0].__name__, task[1:], type(exc).__name__)
                    continue
                for key, values in batch.items():
                    if values and not prices[key]:
                        prices[key], sources[key] = values, labels[key]

        run([(_fred, ("tga", "reserves", "assets")), (_fred, ("sofr", "iorb")),
             (_repo,), (_treasury,), (_fx,), *((_tencent, k) for k in TENCENT),
             *((_yahoo, k) for k in YAHOO)], sources)
        backups = [(_board, release) for release, (_, codes) in DDP.items() if any(not prices[k] for k in codes)]
        if not prices["sofr"]:
            backups.append((_sofr,))
        if not prices["iorb"]:
            backups.append((_iorb,))
        labels = {k: f"Fed DDP {release} {code}（周三，{'季调，' if k == 'assets' else ''}百万美元÷1000）"
                  for release, (_, codes) in DDP.items() for k, code in codes.items()}
        run(backups, labels | {"sofr": "NY Fed SOFR（%）", "iorb": "Fed IORB 实施说明生效日（%）"})
        missing = tuple(k for k in FRED if not prices[k] and k not in labels and k not in ("sofr", "iorb"))
        if missing:
            run([(_fred, missing)], fred)
    return prices, sources, [f"{k} 暂缺" for k, data in prices.items() if not data]
