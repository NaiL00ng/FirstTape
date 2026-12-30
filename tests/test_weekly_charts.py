"""Contract of the two physical, print-size figures. No display or network required."""
from datetime import date, timedelta
from xml.etree import ElementTree as ET

import pytest

from src.weekly.metrics import dashboard

mpl = pytest.importorskip("matplotlib")
from src.weekly import chart_style as style, charts

END = date(2026, 12, 18)
WIDTH_PT = 210 * 72 / 25.4 - 76
HEIGHTS = {"liquidity": 260, "markets": 204}
PALETTE = ("#1B365D", "#A63A50", "#2A6F68", "#B87D2B", "#6C757D")


def panel_data(case="normal"):
    if case == "empty":
        return dashboard({}, END)
    days = [END - timedelta(weeks=i) for i in range(26)]
    moves = [-12, 0, 5, 13, -2, 9, 2]
    prices = {
        "srf": {d: 41.68 if i == 3 else 0 for i, d in enumerate(days)},
        "sofr": {d: 4 + moves[i % len(moves)] / 100 for i, d in enumerate(days)},
        "iorb": {d: 4 for d in days},
        "reserves": {d: 2890 + i*10 for i, d in enumerate(days)},
        "tga": {d: 980 if i % 2 else 830 for i, d in enumerate(days)},
    }
    for i, name in enumerate(("y3m", "y2", "y5", "y10", "y30")):
        prices[name] = {d: 4 + .2*i - j*.06 for j, d in enumerate(days)}
    for i, name in enumerate(("spx", "ndx", "rut", "csi300", "hstech", "gold", "wti", "dxy", "usdcny")):
        prices[name] = {days[1]: 100, END: 96+i}
    if case == "flat":
        prices = {k: {d: 0 if k in ("srf", "tga") else 1 for d in days} for k in prices}
    if case == "extreme":
        prices["ndx"][END] = 2700
        prices["gold"][END] = .02
        prices["sofr"][END] = 7.5
        prices["tga"][END] = 25
        prices["y2"][days[1]] = 8.0
        prices["y10"][END] = .04
    return dashboard(prices, END)


def test_academic_v1_parameters_are_locked_and_scoped():
    assert style.CHART_TEMPLATE_VERSION == "academic-v1"
    assert (style.NAVY, style.BRICK, style.TEAL, style.OCHRE, style.GRAY) == PALETTE
    assert (style.PANEL, style.AXIS, style.TICK, style.ANNOTATION) == (8.5, 8, 7.5, 7)
    assert style.WIDTH_PT == pytest.approx(WIDTH_PT, abs=1e-8)
    assert style.HEIGHTS_PT == HEIGHTS
    assert (style.LAST_MARKER, style.CURVE_LABEL_GAP, style.LABEL_GAP) == (4, .045, 3)
    assert style.LEADER == {"arrowstyle": "-", "lw": .55, "color": style.TEAL}
    assert (style.BAR_ALPHA, style.RETURN_HEIGHT, style.BAR_DAYS) == (.77, .55, (1.25, 3.9))
    assert [y for y, _, _ in style.THRESHOLDS] == [0, 5, 10]
    with mpl.rc_context({"axes.linewidth": 4, "savefig.bbox": "tight", "font.size": 24}):
        with style.academic():
            for key, value in {
                "font.size": 8, "axes.spines.top": False, "axes.spines.right": False,
                "axes.linewidth": .6, "axes.grid.axis": "y", "axes.grid.which": "major",
                "grid.alpha": .22, "grid.linewidth": .5, "grid.linestyle": "--",
                "xtick.direction": "out", "ytick.direction": "out", "xtick.labelsize": 7.5,
                "ytick.labelsize": 7.5, "axes.labelsize": 8, "legend.fontsize": 7,
                "svg.fonttype": "path", "savefig.bbox": None, "text.usetex": False,
            }.items():
                assert mpl.rcParams[key] == value, key
            assert mpl.rcParams["font.family"][0] == "DejaVu Sans"
        assert mpl.rcParams["axes.linewidth"] == 4


@pytest.mark.filterwarnings("error:Glyph .* missing from font")
def test_exactly_two_vector_files_with_physical_viewboxes(tmp_path):
    charts.draw(panel_data(), tmp_path)
    assert {p.stem for p in tmp_path.iterdir()} == set(HEIGHTS)
    for stem, height in HEIGHTS.items():
        xml = (tmp_path / (stem + ".svg")).read_text(encoding="utf-8")
        root = ET.fromstring(xml)
        assert root.get("width").endswith("pt") and root.get("height") == f"{height}pt"
        assert float(root.get("width")[:-2]) == pytest.approx(WIDTH_PT, abs=1e-5)
        assert list(map(float, root.get("viewBox").split())) == pytest.approx(
            [0, 0, WIDTH_PT, height], abs=1e-5)
        assert not root.findall(".//{*}image") and not root.findall(".//{*}text")
        assert style.CHART_TEMPLATE_VERSION in xml
        assert sorted(e.get("id") for e in root.iter() if (e.get("id") or "").startswith("panel-")) == [
            "panel-a", "panel-b"]
        assert "(a)" in xml and "(b)" in xml and "来源" not in xml and "图 1" not in xml
        if stem == "markets":
            assert all(word in xml for word in ("3M", "2Y", "5Y", "10Y", "30Y", "周变动"))
        else:
            assert all(word in xml for word in ("0 bp", "+5 bp", "+10 bp", "SOFR", "TGA"))


@pytest.mark.parametrize("case", ["normal", "empty", "flat", "extreme"])
@pytest.mark.filterwarnings("error:Glyph .* missing from font")
def test_axes_annotations_and_legends_stay_in_print_area(case):
    with style.academic():
        figures = charts.figures(panel_data(case))
        for stem, fig in figures.items():
            fig.canvas.draw()
            renderer = fig.canvas.get_renderer()
            size = fig.get_tightbbox(renderer).transformed(fig.dpi_scale_trans)
            assert size.x0 >= -.1 and size.y0 >= -.1
            assert size.x1 <= fig.bbox.x1+.1 and size.y1 <= fig.bbox.y1+.1
            assert len(fig.axes) == (4 if stem == "liquidity" else 2)
            for ax in fig.axes:
                assert not ax.spines["top"].get_visible()
                if stem == "markets":
                    assert not ax.spines["right"].get_visible()
                for text in ax.texts:
                    bbox = text.get_window_extent(renderer)
                    assert bbox.x0 >= ax.bbox.x0-.1 and bbox.x1 <= ax.bbox.x1+.1, text.get_text()
                    assert bbox.y0 >= ax.bbox.y0-.1 and bbox.y1 <= ax.bbox.y1+.1, text.get_text()
            extras = [*fig.legends, *fig.texts]
            if stem == "markets":
                extras.extend(fig.axes[1].texts)
            for n, text in enumerate(extras):
                bbox = text.get_window_extent(renderer)
                for other in extras[n+1:]:
                    assert not bbox.overlaps(other.get_window_extent(renderer))
        f = figures["liquidity"]
        assert len(f.legends) == 2
        if case != "empty":
            for ax in f.axes:
                low, high = ax.get_ylim()
                data_low, data_high = ax.dataLim.intervaly
                assert (data_low-low) / (high-low) >= .15
                assert (high-data_high) / (high-low) >= .15
            ticks = f.axes[0].get_yticks()
            assert len(set(round(b-a, 6) for a, b in zip(ticks, ticks[1:]))) == 1
            if case == "normal":
                assert list(ticks) == [-20, -10, 0, 10, 20]
            assert all(a.spines["right"].get_visible() == (i % 2 == 1) for i, a in enumerate(f.axes))
            assert all(a.spines["left"].get_visible() == (i % 2 == 0) for i, a in enumerate(f.axes))
            for ax, color in zip(f.axes, (style.NAVY, style.OCHRE, style.NAVY, style.BRICK)):
                assert ax.yaxis.label.get_color() == color
                assert ax.yaxis.label.get_fontsize() == 8
                labels = [t for t in ax.get_yticklabels() if t.get_text()]
                assert len(labels) == len({t.get_text() for t in labels})
                for label in labels:
                    negative_tga = ax is f.axes[3] and label.get_position()[1] < 0
                    assert label.get_color() == (style.TEAL if negative_tga else color)


@pytest.mark.parametrize("case", ["normal", "flat", "empty", "extreme"])
def test_print_gutter_includes_labels_and_stroked_boxes(case):
    """At 72 dpi renderer coordinates are physical points. Include the badge, not only its text."""
    with style.academic():
        for stem, fig in charts.figures(panel_data(case)).items():
            fig.canvas.draw()
            r = fig.canvas.get_renderer()
            bounds = fig.bbox
            elements = [*fig.legends, *fig.texts]
            if stem == "liquidity":
                elements.extend(a.yaxis.label for a in fig.axes)
                header = [fig.legends[1], fig.texts[1], *[a.yaxis.label for a in fig.axes[2:]]]
                for obj in header:
                    b = obj.get_window_extent(r)
                    assert b.y0 - fig.axes[2].bbox.y1 >= 8
                    assert fig.axes[0].bbox.y0 - b.y1 >= 8
            else:
                elements.extend(fig.axes[0].get_yticklabels())
                assert any(t.get_text() == "纳斯达克 100" for t in elements if hasattr(t, "get_text"))
                patch = fig.texts[-1].get_bbox_patch()
                assert patch is not None
                box = patch.get_window_extent(r).padded(patch.get_linewidth()/2)
                assert box.y0 >= 8
                assert min(t.get_window_extent(r).y0 for t in fig.axes[1].get_xticklabels()) - box.y1 >= 6
            for element in elements:
                b = element.get_window_extent(r)
                assert min(b.x0, b.y0, bounds.x1-b.x1, bounds.y1-b.y1) >= 8, (stem, element, b)
            # Include all visible ticks and axis furniture, too.
            box = fig.get_tightbbox(r).transformed(fig.dpi_scale_trans)
            assert min(box.x0, box.y0, bounds.x1-box.x1, bounds.y1-box.y1) >= 8, (stem, box)


def test_actual_rules_and_glyphs_in_svg(tmp_path):
    charts.draw(panel_data(), tmp_path)
    xml = (tmp_path/"liquidity.svg").read_text("utf-8")
    assert "stroke-opacity: 0.22" in xml and "stroke-dasharray:" in xml and "stroke-width: 0.5" in xml
    for name in HEIGHTS:
        root = ET.parse(tmp_path / f"{name}.svg")
        # Matplotlib emits <use href="...-0"> for the .notdef glyph.
        glyphs = {e.get("{http://www.w3.org/1999/xlink}href", "") for e in root.iter() if e.tag.endswith("}use")}
        assert not any(k.endswith("-0") for k in glyphs)
        # Depending on the Matplotlib version, SVG IDs use Unicode or FreeType glyph indices.
        from matplotlib.font_manager import findfont, get_font
        face = get_font(findfont("DejaVu Sans"))
        for char in ("10Y" if name == "markets" else "10"):
            assert face.get_char_index(ord(char)) > 0
            assert any(f"#DejaVuSans-{idx:x}" in glyphs for idx in (ord(char), face.get_char_index(ord(char))))


def test_outward_tick_rounding_always_preserves_fifteen_percent_each_side():
    # An outward round to -100 and +200 by itself would leave only 13.3% above +160.
    for lo in range(-80, 1):
        for hi in range(10, 161):
            bottom, top, marks = style.spread_scale(lo, hi)
            assert bottom <= marks[0] and top >= marks[-1]
            assert min(lo-bottom, top-hi) >= .15*(top-bottom)
            assert 0 in marks and len(set(b-a for a, b in zip(marks, marks[1:]))) == 1
