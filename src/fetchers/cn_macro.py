"""Read dated CFETS observations and PBoC open-market operation notices."""

import re
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import requests

from .. import daily_en


def _number(raw):
    try:
        value = Decimal(str(raw))
        return value if value.is_finite() else None
    except InvalidOperation:
        return None


def _day(raw):
    try:
        return date.fromisoformat(str(raw).split()[0])
    except (ValueError, IndexError):
        return None


def _get(session, url, timeout, warnings, label, *, html=False, params=None):
    try:
        response = session.get(url, timeout=timeout, params=params, headers={"Referer": url})
        response.raise_for_status()
        if html:
            return BeautifulSoup(response.content, "html.parser", from_encoding="utf-8")
        payload = response.json()
        if not isinstance(payload, dict) or not isinstance(payload.get("records"), list):
            raise ValueError("records")
        return payload
    except (requests.RequestException, ValueError, TypeError) as exc:
        response = getattr(exc, "response", None)
        cause = f"HTTP {response.status_code}" if response is not None else type(exc).__name__
        warnings.append(f"{label}：未能读取官方数据（{cause}）。")
        return None


def _recent(series):
    # Preserve a missing value on a known trading date. Skipping it inflates a daily change.
    return [(day, series[day]) for day in sorted(series, reverse=True)[:2]]


def _fixing(session, cfg, timeout, warnings, today, *, fx):
    label = "USD/CNY" if fx else "FDR007"
    key = "ccpr" if fx else "fdr"
    snapshot = _get(session, cfg[f"{key}_url"], timeout, warnings, label)
    params = {"startDate": (today - timedelta(days=21)).isoformat(), "endDate": today.isoformat()}
    params.update({"currency": "USD/CNY", "pageSize": 30, "pageNum": 1} if fx else {"lang": "CN"})
    history = _get(session, cfg[f"{key}_history_url"], timeout, warnings, f"{label} 历史", params=params)
    series = {}
    current = None
    reported_change = None
    try:
        if history:
            column = history["data"]["searchlist"].index(label) if fx else None
            for r in history["records"]:
                day = _day(r["date"] if fx else r["lfiProducDate"])
                if day and day <= today:
                    value = r["values"][column] if fx else r["frValueMap"].get(label)
                    series[day] = _number(value)
    except (AttributeError, KeyError, IndexError, TypeError, ValueError):
        warnings.append(f"{label}：历史序列格式不符。")
        series.clear()
    try:
        if snapshot:
            for r in snapshot["records"]:
                if r.get("vrtEName" if fx else "productCode") != label:
                    continue
                day = _day(snapshot["data"]["lastDate"] if fx else r["produceDate"])
                value = _number(r.get("price" if fx else "value"))
                if day and day <= today and value is not None:
                    current = (day, value)
                    if fx and (bp := _number(r.get("bpDouble"))) is not None:
                        reported_change = bp / 10000
                    break
    except (AttributeError, KeyError, TypeError):
        warnings.append(f"{label}：当期记录格式不符。")

    points = _recent(series)
    if current:
        day, value = current
        if not points or day >= points[0][0]:
            if series.get(day) != value:
                # The snapshot is newer than the history or differs from its published fixing.
                # Without an overlapping observation we cannot date the previous daily fixing.
                points = [current]
            series[day] = value
        else:
            reported_change = None
    if len(points) < 2 or any(v is None for _, v in points):
        warnings.append(f"{label}：缺少可核对的连续两期观测。")
    return points, series, reported_change


def _cgb(session, url, timeout, warnings, today):
    params = {"lang": "CN", "reference": "1", "bondType": "CYCC000", "termId": "1",
              "startDate": (today - timedelta(days=21)).isoformat(), "endDate": today.isoformat(),
              "pageSize": 50}
    series = {}
    # Each day has 54 tenor points with termId=1. The official page size is limited to 50.
    for page in range(1, 4):
        doc = _get(session, url, timeout, warnings, "CGB 10Y", params={**params, "pageNum": page})
        if not doc:
            break
        try:
            meta = doc["data"]
            if meta["firstBondType"] != "CYCC000":
                raise ValueError("curve type")
            for row in doc["records"]:
                if _number(row.get("yearTermStr")) == 10:
                    day = _day(row.get("newDateValueCN"))
                    if day and day <= today:
                        series[day] = _number(row.get("maturityYieldStr"))
            if len(series) >= 2 or page >= int(meta["pageTotal"]):
                break
        except (KeyError, TypeError, ValueError, AttributeError):
            warnings.append("CGB 10Y：国债到期收益率曲线格式不符。")
            break
    points = _recent(series)
    if len(points) < 2:
        warnings.append("CGB 10Y：可用的国债收盘收益率不足两期。")
    return points


# Since 2026-11-02 the fixed-rate operation is overnight, not the variable 7-day auction.
_OVERNIGHT_START = date(2026, 11, 2)
_AMOUNT = r"(\d+(?:\.\d+)?)亿元"


def _omo_values(body, day):
    text = re.sub(r"\s+", "", body.get_text("", strip=True))
    stamp = re.search(r"(20\d\d)年(\d{1,2})月(\d{1,2})日", text)
    if not stamp or tuple(map(int, stamp.groups())) != (day.year, day.month, day.day):
        return None, None, None, None
    overnight = day >= _OVERNIGHT_START
    # Only explicitly identified aggregate figures can represent overall open-market liquidity.
    total = None
    stated = re.search(r"(?:当日|今日|当天|本日)公开市场(?:操作)?(?:实现|共计|合计)?净(投放|回笼)" + _AMOUNT, text)
    both = re.search(r"(?:当日|今日|当天|本日)公开市场(?:操作)?(?:合计|共计)投放" + _AMOUNT
                     + r"[，,、](?:合计|共计)?到期" + _AMOUNT, text)
    if stated:
        total = Decimal(stated[2]) * (1 if stated[1] == "投放" else -1)
    elif both:
        total = Decimal(both[1]) - Decimal(both[2])

    rate = net = award = None
    if "逆回购" in text:
        for table in body.find_all("table"):
            rows = [[re.sub(r"\s+", "", c.get_text("", strip=True)) for c in tr.select("td,th")]
                    for tr in table.select("tr")]
            if not rows or "期限" not in rows[0]:
                continue
            for cells in rows[1:]:
                record = dict(zip(rows[0], cells))
                tenors = ("隔夜", "隔夜期") if overnight else ("7天", "7天期")
                if record.get("期限") not in tenors:
                    continue
                published = record.get("操作利率") or record.get("中标利率") or ""
                if match := re.fullmatch(r"(\d+(?:\.\d+)?)[%％]", published):
                    rate = Decimal(match[1])
                allotment = re.fullmatch(_AMOUNT, record.get("中标量", ""))
                if overnight:
                    if allotment:
                        award = Decimal(allotment[1])
                    continue
                maturity = re.search(r"(?:当日|今日|当天)(?:有)?" + _AMOUNT + r"(?:的)?7天(?:期)?逆回购到期", text)
                if allotment and maturity:
                    net = Decimal(allotment[1]) - Decimal(maturity[1])
    return rate, net, total, award


def _omo(session, url, timeout, warnings, today, fixing_days):
    rates, tenor_nets, totals, awards = {}, {}, {}, {}
    index = _get(session, url, timeout, warnings, "央行 OMO", html=True)
    links = {}
    if index is not None:
        for a in index.select(".newslist_style a[href]"):
            if not re.search(r"公开市场业务交易公告\s*[\[〔【]", a.get_text(strip=True)):
                continue
            cell = a.find_parent("td")
            stamp = re.search(r"\b20\d\d-\d\d-\d\d\b", cell.get_text(" ", strip=True)) if cell else None
            day = _day(stamp[0]) if stamp else None
            if not day or day > today or (today >= _OVERNIGHT_START > day):
                continue
            articles = links.setdefault(day, set())
            try:
                article = urljoin(url, a["href"])
                parts = urlsplit(article)
                if parts.scheme in ("https", "http") and parts.netloc == urlsplit(url).netloc:
                    articles.add(article)
            except (TypeError, ValueError):
                warnings.append(f"央行 OMO {day}：公告链接格式不符。")

    # At 09:23 the day's FDR has not been set. Include prior notices for a common observation day.
    days = sorted(links, reverse=True)[:3]
    for day in days:
        for article in sorted(links[day]):
            page = _get(session, article, timeout, warnings, f"央行 OMO {day}", html=True)
            body = page.select_one("#zoom") if page is not None else None
            if body is None:
                continue
            for bucket, value in zip((rates, tenor_nets, totals, awards), _omo_values(body, day)):
                if value is not None:
                    bucket[day] = value
    if today >= _OVERNIGHT_START:
        # Only subtract a confirmed prior trading day's overnight award. A missing
        # notice must not turn a multi-day move into a one-day net injection.
        for day, previous in zip(days, days[1:]):
            if (day in awards and previous in awards
                    and max((d for d in fixing_days if d < day), default=None) == previous):
                tenor_nets[day] = awards[day] - awards[previous]
        if not days or days[0] not in rates:
            warnings.append("央行 OMO：最近一期公告未取得可核实的隔夜逆回购利率。")
        if not days or days[0] not in tenor_nets:
            tenor_nets.clear()
            warnings.append("央行 OMO：缺少连续交易日的隔夜逆回购中标量，无法核实净投放。")
        return rates, tenor_nets, {}
    if not days or days[0] not in rates:
        warnings.append("央行 OMO：最近一期公告未取得可核实的7天逆回购操作利率。")
    if not days or days[0] not in totals:
        warnings.append("央行 OMO：缺少公开市场整体净投放或完整投放、到期数据。")

    # Publish only the latest announcement day's net, never a previous day's flow as today's.
    if not days or days[0] not in totals:
        totals.clear()
    if not days or days[0] not in tenor_nets:
        tenor_nets.clear()
    return rates, tenor_nets, totals


def fetch(session: requests.Session, cfg: dict, timeout: float, *, language: str = "Mandarin") -> tuple[str, list[str]]:
    english = language == "English"
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()
    warnings, alerts = [], []
    fdr, fdr_series, _ = _fixing(session, cfg, timeout, warnings, today, fx=False)
    fx, _, fx_change = _fixing(session, cfg, timeout, warnings, today, fx=True)
    cgb = _cgb(session, cfg["cgb_url"], timeout, warnings, today)
    rates, tenor_nets, totals = _omo(session, cfg["omo_url"], timeout, warnings, today, fdr_series)
    tenor = "隔夜" if today >= _OVERNIGHT_START else "7D"
    rows = [daily_en.TABLE if english else "| 指标（来源） | 频率 | 单位 | 最新值（观测日） | 前值（观测日） | 较前值变化 |",
            "|---|---|---|---:|---:|---:|"]

    def row(name, url, unit, points, decimals, reported=None):
        # Source awards are in units of CNY 100 million. Scale both levels before differencing.
        if english and unit == "亿元":
            points = [(day, v / 10 if v is not None else None) for day, v in points]
            unit, decimals = "CNY bn", 1
        fmt = "f" if decimals is None else f".{decimals}f"
        values = ["—" if v is None else f"{v:{fmt}} ({day})" if english else f"{v:{fmt}}（{day}）"
                  for day, v in points]
        values.extend(["—"] * (2 - len(values)))
        change = reported
        if len(points) == 2 and all(v is not None for _, v in points):
            change = points[0][1] - points[1][1]
        delta = "—"
        if change is not None:
            if unit == "%":
                change *= 100
            precision = {"元/美元": 4, "CNY bn": 1}.get(unit, 2)
            suffix = "bp" if unit == "%" else unit
            if english:
                suffix = daily_en.UNITS.get(suffix, suffix)
            delta = f"{change:+.{precision}f} {suffix}"
        if english:
            name = daily_en.CN_NAMES[name]
            unit = daily_en.UNITS.get(unit, unit)
        frequency = "Daily" if english else "日度"
        rows.append(f"| [{name}]({url}) | {frequency} | {unit} | {values[0]} | {values[1]} | {delta} |")
        return change

    fdr_change = row("FDR007（CFETS）", cfg["fdr_url"], "%", fdr, 2)
    fx_change = row("USD/CNY 中间价（CFETS）", cfg["ccpr_url"], "元/美元", fx, 4, fx_change)
    if fdr_change is not None and fdr_change >= 20:
        alerts.append("FDR007 up ≥ 20 bp on the day" if english else "FDR007 单日上升 ≥ 20 bp")
    if fx_change is not None and fx_change >= Decimal("0.0300"):
        alerts.append("USD/CNY fixing up ≥ 0.0300 on the day" if english else "USD/CNY 中间价单日上升 ≥ 0.0300")
    if cgb:
        change = row("CGB 10Y 国债收盘到期收益率（CFETS）", cfg["cgb_url"], "%", cgb, 2)
        if change is not None and change >= 5:
            alerts.append("10Y CGB yield up ≥ 5 bp on the day" if english else "CGB 10Y 单日上升 ≥ 5 bp")
    if rates:
        row(f"OMO {tenor} 逆回购操作利率（央行）", cfg["omo_url"], "%", _recent(rates), 2)
        spread = {d: (fdr_series[d] - rates[d]) * 100 for d in fdr_series.keys() & rates.keys()
                  if fdr_series[d] is not None}
        if spread:
            common = _recent(spread)
            row(f"FDR007 − OMO {tenor}", cfg["omo_url"], "bp", common, 2)
            if common[0][1] >= 30:
                label = f"FDR007 − OMO {tenor}"
                alerts.append(f"{daily_en.CN_NAMES[label] if english else label} ≥ 30 bp")
        else:
            warnings.append(f"FDR007 − OMO {tenor}：缺少共同观测日。")
    if totals:
        row("公开市场当日净投放（央行）", cfg["omo_url"], "亿元", _recent(totals), None)
    elif tenor_nets:
        label = "隔夜" if tenor == "隔夜" else "7天"
        row(f"{label}逆回购净投放（央行）", cfg["omo_url"], "亿元", _recent(tenor_nets), None)
    if alerts:
        rows.extend(["", "⚠️ Liquidity Alert: " + "; ".join(alerts) if english else "⚠️ 流动性警戒：" + "；".join(alerts)])
    return "\n".join(rows), [daily_en.warning(w) for w in warnings] if english else warnings
