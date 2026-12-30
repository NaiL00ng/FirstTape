"""Build two fixed, headless SVG panels. Titles, sources and commentary live in Typst."""
from datetime import date, timedelta
from pathlib import Path

import matplotlib.dates as mdates
from matplotlib.axes import Axes
from matplotlib.figure import Figure
from matplotlib.font_manager import FontProperties

from . import chart_style as s


def _history_line(ax: Axes, series: list, daily: bool, english: bool) -> None:
    dates, values = [], []
    for day, v in series:
        d = date.fromisoformat(day)
        if dates and (d - dates[-1]).days > (5 if daily else 8):
            dates.append(d)
            values.append(None)
        dates.append(d)
        values.append(v)
    if dates:
        ax.plot(dates, values, color=s.NAVY, marker=None if daily else "o")
        ax.plot(dates[-1], values[-1], "o", color=s.NAVY, ms=s.LAST_MARKER)
    else:
        ax.text(.5, .48, "No line data" if english else "折线数据暂缺", transform=ax.transAxes, ha="center", color=s.GRAY)


def _funding(data: dict) -> Figure:
    en = data.get("language") == "English"
    history = data["charts"]["history"]
    end = date.fromisoformat(data["charts"]["end"])
    rows = {r["key"]: r for r in data["pipes"]}
    fig = s.canvas("liquidity")
    for idx, (left, right) in enumerate((("funding", "srf"), ("reserves", "tga"))):
        repo = idx == 0
        ax = s.panel(fig, "liquidity", idx)
        if en:
            lhs = "SOFR − IORB (bp)" if repo else "Bank reserves (USD bn)"
            rhs = rows["srf"]["name"] + " (USD bn)" if repo else "TGA 1W change (USD bn)"
        else:
            lhs = "SOFR − IORB（bp）" if repo else "银行准备金（十亿美元）"
            rhs = rows["srf"]["name"] + "（十亿美元）" if repo else "TGA 周变动（十亿美元）"
        second = s.twin(ax, lhs, rhs, s.OCHRE if repo else s.BRICK)
        s.liquidity_labels(fig, ax, idx, english=en)
        ax.set_xlim(end-timedelta(days=183), end+timedelta(days=3))
        ax.xaxis.set_major_locator(mdates.MonthLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%m/%d"))
        ax.tick_params(axis="x", labelbottom=not repo)
        values = [v for _, v in history[left] if v is not None]
        if repo:
            values.extend(y for y, _, _ in s.THRESHOLDS)
        s.limits(ax, values, left)
        _history_line(ax, history[left], repo, en)
        bars = [(date.fromisoformat(d), v) for d, v in history[right] if v is not None]
        s.limits(second, [0, *(v for _, v in bars)] if bars else [], right)
        if bars:
            second.bar([d for d, _ in bars], [v for _, v in bars], width=s.BAR_DAYS[idx],
                       color=[s.OCHRE if repo else s.BRICK if v > 0 else s.TEAL for _, v in bars],
                       alpha=s.BAR_ALPHA)
            second.axhline(0, color=s.GRAY, lw=s.BASE_WIDTH)
        else:
            ax.text(.96, .08, "No bar data" if en else "柱状数据暂缺", transform=ax.transAxes, ha="right", color=s.GRAY)
    return fig


def _returns(fig: Figure, rows: dict, english: bool) -> None:
    ax = s.panel(fig, "markets", 0, english=english)
    colors = {k: color for _, color, keys in s.GROUPS for k in keys}
    ordered = sorted(colors, key=lambda k: (rows[k]["changes"][0] is not None,
                                            rows[k]["changes"][0] or 0), reverse=True)
    values = [rows[k]["changes"][0] for k in ordered]
    labels = [f"{v:+.2f}%" if v is not None else "N/A" for v in values]
    # Reserve annotation widths in printer's points even for all-positive or very large moves.
    width = fig.canvas.get_renderer().get_text_width_height_descent
    font = FontProperties(size=s.ANNOTATION)
    reserve = max(width(label, font, False)[0] for label in labels) + s.LABEL_PAD
    lo, hi = min([0] + [v or 0 for v in values]), max([0] + [v or 0 for v in values])
    unit = max(hi-lo, .01) / (ax.bbox.width - 2*reserve)
    ax.set_xlim(lo-reserve*unit, hi+reserve*unit)
    ax.axvline(0, lw=s.BASE_WIDTH, color=s.GRAY)
    labels_y = ["DXY" if english and k == "dxy" else rows[k]["name"] for k in ordered]
    ax.set_yticks(range(len(ordered)), labels_y)
    ax.set_xticks([])
    ax.tick_params(axis="y", colors=s.NAVY)
    ax.set_ylim(len(ordered)-.5, -.5)
    for i, (k, v, label) in enumerate(zip(ordered, values, labels)):
        ax.barh(i, v or 0, height=s.RETURN_HEIGHT, color=colors[k])
        up = (v or 0) >= 0
        ax.annotate(label, (v or 0, i), xytext=(s.LABEL_GAP if up else -s.LABEL_GAP, 0), textcoords="offset points",
                    ha="left" if up else "right", va="center", fontsize=s.ANNOTATION,
                    bbox=dict(s.ANNOTATION_BOX))


def _curve(fig: Figure, data: dict, row: dict) -> None:
    ax = s.panel(fig, "markets", 1)
    ax.set_xticks(range(5), ["3M", "2Y", "5Y", "10Y", "30Y"])
    ax.set_xlim(-.22, 4.22)
    en = data.get("language") == "English"
    curves = data["charts"]["curve"]
    handles = []
    for i, (snapshot, (color, ls, marker, stroke)) in enumerate(zip(curves, s.CURVES)):
        stamp = snapshot["date"]
        periods = ("Current", "1W Ago", "4W Ago") if en else ("本周", "上周", "四周前")
        label = periods[i] + " " + (stamp[5:].replace("-", "/") if stamp != "N/A" else "N/A" if en else "缺")
        line, = ax.plot(range(5), snapshot["points"], color=color, marker=marker, ls=ls,
                        label=label, lw=stroke, zorder=4-i)
        handles.append(line)
    s.market_labels(fig, handles, row["display"], english=en)
    points = [value for snapshot in curves for value in snapshot["points"] if value is not None]
    s.limits(ax, points, "curve")
    if not points:
        ax.text(.5, .5, "No yield data" if en else "曲线数据暂缺", transform=ax.transAxes, ha="center", color=s.GRAY)
    # Keep the current label above all three curves, including the adjacent line segments.
    for j in (1, 3):
        value = curves[0]["points"][j]
        if value is None:
            continue
        ceiling = value
        for snapshot in curves:
            pts = snapshot["points"]
            if pts[j] is not None:
                ceiling = max(ceiling, pts[j], *(pts[j] + .4*(pts[k]-pts[j])
                              for k in (j-1, j+1) if pts[k] is not None))
        gap = s.CURVE_LABEL_GAP * (ax.get_ylim()[1] - ax.get_ylim()[0])
        ax.annotate(f"{value:.2f}%", (j, value), xytext=(j, ceiling + gap),
                    ha="center", color=s.TEAL, fontsize=s.ANNOTATION, weight="bold", bbox=dict(s.ANNOTATION_BOX),
                    arrowprops=dict(s.LEADER), zorder=6)


def figures(data: dict) -> dict[str, Figure]:
    rows = {r["key"]: r for r in data["markets"]}
    market = s.canvas("markets")
    _returns(market, rows, data.get("language") == "English")
    _curve(market, data, rows["curve"])
    return {"liquidity": _funding(data), "markets": market}


def draw(data: dict, folder: Path) -> None:
    with s.academic(english=data.get("language") == "English", synthetic=data.get("synthetic", False)):
        for name, fig in figures(data).items():
            fig.savefig(folder / f"{name}.svg", format="svg",
                        metadata={"Date": None, "Creator": s.CHART_TEMPLATE_VERSION})
