"""Read untransformed FRED observations and render the daily macro table."""

from collections.abc import Iterator, Sequence
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from itertools import chain, islice
import re
from zoneinfo import ZoneInfo

import requests

from .. import daily_en
from ..endpoints import require_official


URL = "https://api.stlouisfed.org/fred/series/observations"
PAGE_SIZE = 32
Point = tuple[date, Decimal]


def _observations(
    session: requests.Session, url: str, series_id: str, key: str, timeout: float,
    warnings: list[str], edition_date: date,
) -> Iterator[Point]:
    offset = 0
    previous_day = date.max
    while True:
        try:
            require_official("fred", url)
            response = session.get(url, params={
                "series_id": series_id, "file_type": "json", "api_key": key,
                "sort_order": "desc", "observation_end": edition_date.isoformat(),
                "limit": PAGE_SIZE, "offset": offset, "units": "lin",
            }, timeout=timeout, allow_redirects=False)
            response.raise_for_status()
            if not 200 <= response.status_code < 300:
                raise ValueError("Unexpected financial data redirect")
            payload = response.json()
            rows = payload["observations"]
            if not isinstance(rows, list):
                raise ValueError("observations")
            count = int(payload["count"]) if "count" in payload else None
        except (requests.RequestException, ValueError, KeyError, TypeError):
            # Request exceptions can include the full query string with the API key.
            warnings.append(f"FRED {series_id}：未能读取观测数据。")
            return
        for row in rows:
            try:
                day = date.fromisoformat(row["date"])
                value = Decimal(str(row["value"]))
            except (ValueError, InvalidOperation, KeyError, TypeError):
                continue
            if day <= edition_date and day < previous_day and value.is_finite():
                yield day, value
                previous_day = day
        offset += len(rows)
        if len(rows) < PAGE_SIZE or (count is not None and offset >= count):
            return


def _spread(sofr: Iterator[Point], iorb: Iterator[Point]) -> Iterator[Point]:
    """Merge the two descending date streams without filling calendar gaps."""
    left, right = next(sofr, None), next(iorb, None)
    while left is not None and right is not None:
        if left[0] > right[0]:
            left = next(sofr, None)
        elif right[0] > left[0]:
            right = next(iorb, None)
        else:
            yield left[0], ((left[1] - right[1]) * 100).normalize()
            left, right = next(sofr, None), next(iorb, None)


def _row(name: str, frequency: str, unit: str, points: Sequence[Point], *,
         scale: Decimal = Decimal(1), decimals: int | None = None, english: bool = False) -> str:
    fmt = ",f" if decimals is None else f",.{decimals}f"
    values = [f"{value * scale:{fmt}} ({day})" if english else f"{value * scale:{fmt}}（{day}）"
              for day, value in points]
    values.extend(["—"] * (2 - len(values)))
    change = "—"
    if len(points) == 2:
        difference = (points[0][1] - points[1][1]) * scale
        suffix = ("pp" if english else "个百分点") if unit == "%" else unit
        if abs(difference) < Decimal("1e-9"):
            difference = Decimal(0)
        # z clears the sign only when the chosen display precision rounds to zero.
        change = f"{difference:+z{fmt}} {suffix}"
    cells = (name, frequency, unit, *values, change)
    return "| " + " | ".join(cell.replace("|", "\\|").replace("\n", " ") for cell in cells) + " |"


def fetch(
    session: requests.Session, cfg: dict, key: str, timeout: float, edition_date: date | None = None,
    *, language: str = "Mandarin",
) -> tuple[str, list[str]]:
    english = language == "English"
    edition_date = edition_date or datetime.now(ZoneInfo("America/New_York")).date()
    rows = [
        daily_en.TABLE if english else "| 指标（来源） | 频率 | 单位 | 最新值（观测日） | 前值（观测日） | 较前值变化 |",
        "|---|---|---|---:|---:|---:|",
    ]
    warnings: list[str] = []
    alerts: list[str] = []
    rates: dict[str, Iterator[Point]] = {}
    if not key or not key.strip():
        warnings.append("FRED：未设置 FRED_API_KEY，宏观指标暂缺。")
    for series in cfg.get("series", []):
        series_id = series.get("id") if isinstance(series, dict) else None
        if not isinstance(series_id, str) or not re.fullmatch(r"[A-Za-z0-9_]+", series_id):
            warnings.append("FRED：已跳过缺少有效序列编号的配置。")
            continue
        points: list[Point] = []
        stream: Iterator[Point] = iter(())
        if key and key.strip():
            before = len(warnings)
            stream = _observations(session, cfg.get("url", URL), series_id, key, timeout, warnings, edition_date)
            points = list(islice(stream, 2))
            if len(points) < 2 and len(warnings) == before:
                warnings.append(f"FRED {series_id}：有效观测不足两期。")
        if series_id in ("SOFR", "IORB"):
            rates[series_id] = chain(points, stream)
        name = str(series.get("name") or series_id)
        if english:
            name = daily_en.FRED_NAMES.get(series_id, series_id)
        label = f"[{name}](https://fred.stlouisfed.org/series/{series_id})"
        unit = series.get("display_unit") or series.get("unit") or "—"
        frequency = str(series.get("frequency") or "—")
        if english:
            frequency = daily_en.FREQUENCIES.get(frequency, "—")
            unit = daily_en.UNITS.get(unit, unit if unit.isascii() else "—")
        rows.append(_row(label, frequency, unit, points, english=english,
                         scale=Decimal(str(series.get("scale", 1))), decimals=series.get("decimals")))
        # Thresholds use the FRED series' native units, independently of display rounding.
        if points and series_id == "WRESBAL" and points[0][1] < 2_900_000:
            alerts.append("Bank reserves below 2,900 USD bn" if english else "银行准备金低于 2,900 十亿美元")
        if points and series_id == "RPONTSYD" and points[0][1] > 5:
            alerts.append("Treasury repo (SRF proxy) above 5 USD bn" if english else "SRF 监测口径下的国债隔夜回购超过 5 十亿美元")
    if rates.keys() == {"SOFR", "IORB"}:
        common = list(islice(_spread(rates["SOFR"], rates["IORB"]), 2))
        if key and key.strip() and len(common) < 2:
            warnings.append("FRED SOFR − IORB：共同观测日不足两期。")
        rows.append(_row("SOFR − IORB", "Matched dates" if english else "共同观测日", "bp", common,
                         decimals=0, english=english))
        if common and common[0][1] >= 5:
            alerts.insert(0, "SOFR − IORB ≥ 5 bp — overnight funding spread widening"
                          if english else "SOFR − IORB ≥ 5 bp，隔夜融资利差走阔")
    if alerts:
        rows.extend(["", "⚠️ Liquidity Alert: " + "; ".join(alerts) if english else "⚠️ 流动性警戒：" + "；".join(alerts)])
    return "\n".join(rows), [daily_en.warning(w) for w in warnings] if english else warnings
