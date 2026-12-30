"""Weekly print contract. All positions, font sizes and stroke widths are points."""
from collections.abc import Iterator
from contextlib import contextmanager
from math import ceil, floor, log10
from types import MappingProxyType
from typing import Final

import matplotlib as mpl
from matplotlib import font_manager
from matplotlib.axes import Axes
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from matplotlib.patches import Patch
from matplotlib.ticker import FuncFormatter, MaxNLocator

CHART_TEMPLATE_VERSION: Final = "academic-v1"
# A4 at 72 pt/in, with the same two 38 pt margins as weekly_digest.typ.
WIDTH_PT: Final = 210 / 25.4 * 72 - 2 * 38
HEIGHTS_PT = MappingProxyType({"liquidity": 260, "markets": 204})
# Axes in print points, from bottom left. Keep at least 8 pt around the ink,
# including the outer stroke of the spread badge, without rescaling either SVG.
MARGIN = 10
BOXES = MappingProxyType({
    "liquidity": ((46, 145, WIDTH_PT - 92, 85), (46, 25, WIDTH_PT - 92, 85)),
    "markets": ((68, 24, 180, 142), (307, 49, WIDTH_PT - 321, 104)),
})
PANEL, AXIS, TICK, ANNOTATION = 8.5, 8, 7.5, 7
NAVY, BRICK, TEAL, OCHRE, GRAY = "#1B365D", "#A63A50", "#2A6F68", "#B87D2B", "#6C757D"
THRESHOLDS = ((0, GRAY, "-"), (5, OCHRE, (0, (5, 3))), (10, BRICK, (0, (2, 2))))
CURVES = ((TEAL, "-", "o", 1.45), (NAVY, "--", "s", 1), (OCHRE, ":", "^", 1))
GROUPS = (("权益", NAVY, ("spx", "ndx", "rut", "csi300", "hstech")),
          ("汇率", TEAL, ("dxy", "usdcny")), ("商品", OCHRE, ("gold", "wti")))
BAR_ALPHA, RETURN_HEIGHT = .77, .55
BAR_DAYS = (1.25, 3.9)
HEADER_OFFSET, LABEL_PAD, LABEL_GAP = 15, 9, 3
LINE_WIDTH, REFERENCE_WIDTH, BASE_WIDTH = 1.25, .8, .55
LAST_MARKER, CURVE_LABEL_GAP = 4, .045
LEADER = MappingProxyType({"arrowstyle": "-", "lw": BASE_WIDTH, "color": TEAL})
HEADROOM = .25  # .25 / (1 + .25 + .25) = 16.67% on either side.
SPREAD_BOX = MappingProxyType({"boxstyle": "round,pad=.45", "ec": NAVY, "fc": "#F3F6F9", "lw": .45})
ANNOTATION_BOX = MappingProxyType({"facecolor": "white", "edgecolor": "none", "pad": .7})
CJK = ("Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", "Noto Sans SC",
       "Noto Sans CJK JP", "SimHei")
RC = MappingProxyType({
    "font.size": AXIS, "text.color": NAVY, "text.usetex": False,
    "axes.labelsize": AXIS, "axes.labelcolor": NAVY, "axes.edgecolor": GRAY,
    "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": .6,
    "axes.axisbelow": True, "axes.grid": False, "axes.grid.axis": "y", "axes.grid.which": "major",
    "axes.unicode_minus": True, "grid.color": GRAY, "grid.alpha": .22,
    "grid.linewidth": .5, "grid.linestyle": "--",
    "lines.linewidth": LINE_WIDTH, "lines.markersize": 3, "patch.linewidth": 0,
    "legend.fontsize": ANNOTATION, "legend.frameon": False, "legend.borderpad": 0,
    "legend.handletextpad": .5, "legend.handlelength": 1.9, "legend.columnspacing": 1.5,
    "legend.borderaxespad": 0, "figure.facecolor": "white", "axes.facecolor": "white",
    "figure.autolayout": False, "figure.constrained_layout.use": False,
    "svg.fonttype": "path", "svg.hashsalt": CHART_TEMPLATE_VERSION,
    "savefig.bbox": None, "savefig.transparent": False,
    **{axis + "tick." + key: value for axis in ("x", "y") for key, value in {
        "direction": "out", "major.size": 2.5, "major.pad": 3, "major.width": .6,
        "labelsize": TICK, "color": GRAY,
    }.items()},
})


@contextmanager
def academic(english: bool = False, *, synthetic: bool = False) -> Iterator[None]:
    """Isolate local matplotlibrc and avoid mutating the caller's interactive style."""
    available = {f.name for f in font_manager.fontManager.ttflist}
    candidates = (name for name in CJK if not synthetic or name.startswith("Noto Sans"))
    cjk = next((name for name in candidates if name in available), None)
    if not english and synthetic and cjk is None:
        raise RuntimeError("Install Noto Sans CJK or Noto Sans SC before generating the demo")
    if not english and cjk is None:
        raise RuntimeError("周报绘图需要 Noto CJK、微软雅黑或苹方")
    with mpl.rc_context():
        mpl.rcdefaults()
        mpl.rcParams.update(RC)
        # Use explicit Latin and CJK families. A TTC on Linux may expose the JP face first.
        mpl.rcParams["font.family"] = ["DejaVu Sans"] if english else ["DejaVu Sans", cjk]
        yield


def canvas(name: str) -> Figure:
    fig = Figure(figsize=(WIDTH_PT / 72, HEIGHTS_PT[name] / 72), dpi=72)
    FigureCanvasAgg(fig)
    return fig


def panel(fig: Figure, name: str, index: int, *, english: bool = False) -> Axes:
    x, y, width, height = BOXES[name][index]
    if english and name == "markets" and index == 0:
        x, width = x + 16, width - 16  # Allow for Hang Seng Tech without shrinking the SVG.
    h = HEIGHTS_PT[name]
    ax = fig.add_axes((x / WIDTH_PT, y / h, width / WIDTH_PT, height / h))
    ax.set_gid(("panel-a", "panel-b")[index])
    ax.grid(axis="y", which="major")
    return ax


def text(fig: Figure, x: float, y: float, label: str, **kwargs) -> None:
    fig.text(x / WIDTH_PT, y / (fig.get_figheight()*72), label, va="center", **kwargs)


def letter(fig: Figure, index: int, x: float, y: float) -> None:
    text(fig, x, y, ("(a)", "(b)")[index], fontsize=PANEL, weight="bold")


def key(fig: Figure, handles: list, x: float, y: float, *, compact: bool = False) -> None:
    opts = dict(fontsize=6.7, columnspacing=.85, handlelength=1.5, handletextpad=.35) if compact else {}
    fig.legend(handles=handles, ncols=len(handles), loc="center", **opts,
               bbox_to_anchor=(x / WIDTH_PT, y / (fig.get_figheight()*72)))


def spread_scale(lo: float, hi: float) -> tuple[float, float, list[int]]:
    """The interval includes 0, 5 and 10 bp. Equalize margins *after* rounding ticks."""
    span = hi - lo
    step = 10 if span <= 40 else 10 ** floor(log10(span))
    step *= max(1, ceil(span/(4*step)))
    first = floor((lo - HEADROOM*span)/step)
    last = ceil((hi + HEADROOM*span)/step)
    margin = max(lo - first*step, last*step - hi)
    return lo-margin, hi+margin, [i*step for i in range(first, last+1)]


def limits(ax: Axes, values: list[float], series: str) -> None:
    """Keep at least a sixth of each axis clear at both ends."""
    if not values:
        ax.set_yticks([])
        return
    lo, hi = min(values), max(values)
    if series == "funding":
        bottom, top, ticks = spread_scale(lo, hi)
        ax.set_ylim(bottom, top)
        ax.set_yticks(ticks)
    else:
        pad = (hi-lo)*HEADROOM if hi > lo else max(abs(lo)*.025, .01)
        ax.set_ylim(lo-pad, hi+pad)
        ax.yaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.ticklabel_format(axis="y", style="plain", useOffset=False)
    if series == "reserves":
        ticks = ax.get_yticks()
        places = max(0, -floor(log10(ticks[1]-ticks[0])))
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:,.{places}f}"))
    elif series == "srf":
        ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}" if v >= 0 else ""))
    elif series == "tga":
        signed_ticks(ax)


def liquidity_labels(fig: Figure, ax: Axes, index: int, *, english: bool = False) -> None:
    label_y = ax.bbox.y1 + HEADER_OFFSET
    letter(fig, index, MARGIN, label_y)
    if index == 0:
        handles = [ax.axhline(y, label=f"+{y} bp" if y else "0 bp", color=color,
                              ls=ls, lw=REFERENCE_WIDTH) for y, color, ls in THRESHOLDS]
    else:
        handles = [Patch(fc=BRICK, label="Drain (+)" if english else "回笼 (+)"),
                   Patch(fc=TEAL, label="Injection (−)" if english else "投放 (−)")]
    key(fig, handles, WIDTH_PT/2, label_y)


def market_labels(fig: Figure, curves: list, spread: list[str], *, english: bool = False) -> None:
    """Do not let the legend or spread box consume space inside the axes."""
    title_y = HEIGHTS_PT["markets"] - HEADER_OFFSET
    letter(fig, 0, MARGIN, title_y)
    text(fig, 30, title_y, "1W return (%)" if english else "周涨跌幅（%）", weight="bold")
    labels = ("Equities", "FX", "Commodities") if english else tuple(g[0] for g in GROUPS)
    key(fig, [Patch(fc=g[1], label=n) for n, g in zip(labels, GROUPS)], 185, title_y, compact=english)
    letter(fig, 1, 270, title_y)
    text(fig, 290, title_y, "US Treasury yields (%)" if english else "美国国债收益率（%）", weight="bold")
    key(fig, curves, 395, 170, compact=english)
    change = "1W change" if english else "周变动"
    text(fig, 395, 19, f"10Y − 2Y    {spread[0]}      {change}    {spread[1]}",
         ha="center", fontsize=AXIS, weight="bold", bbox=dict(SPREAD_BOX))


def signed_ticks(ax: Axes) -> None:
    # Tick objects report position 0 until drawn. The locator already has the final coordinates.
    for v, tick in zip(ax.get_yticks(), ax.yaxis.get_major_ticks()):
        color = TEAL if v < 0 else BRICK
        tick.label2.set_color(color)
        tick.tick2line.set_markeredgecolor(color)


def twin(ax: Axes, left_label: str, right_label: str, right_color: str) -> Axes:
    right = ax.twinx()
    ax.set_zorder(2)
    ax.patch.set_visible(False)
    right.spines["left"].set_visible(False)
    right.spines["bottom"].set_visible(False)
    right.spines["right"].set_visible(True)
    for side, a, color, label in (("left", ax, NAVY, left_label), ("right", right, right_color, right_label)):
        a.tick_params(axis="y", colors=color)
        a.spines[side].set_color(color)
        a.set_ylabel(label, rotation=0, ha=side, va="center", color=color, weight="bold")
        a.yaxis.set_label_coords(int(side == "right"), 1 + HEADER_OFFSET / a.bbox.height)
    return right
