"""A fictional tape for the week ending 18 June 2032. No data files or network."""
from datetime import date, timedelta
from math import sin
from random import Random

from src.weekly.metrics import TENORS, dashboard
from src.weekly.english import localize

SEED = 170341
ISSUE = date(2032, 6, 20)
CLOSE = ISSUE - timedelta(days=2)

# Last Friday's base, followed by Mon–Fri. All paths are invented, including yields.
# Explicit endpoints keep the editorial examples consistent as the engine evolves.
PATHS = {
    "spx":    (5420, 5396, 5455, 5442, 5502, 5484),
    "ndx":    (18400, 18310, 18542, 18630, 18585, 18779),
    "rut":    (2110, 2122, 2102, 2074, 2087, 2101),
    "vix":    (17.45, 18.62, 16.88, 17.24, 15.68, 16.12),
    "csi300": (3940, 3982, 3974, 3956, 3956, 3967),
    "hstech": (4720, 4664, 4712, 4692, 4622, 4672),
    "dxy":    (103.44, 103.71, 103.35, 103.21, 102.78, 102.89),
    "usdcny": (7.0320, 7.0367, 7.0174, 7.0065, 7.0211, 7.0130),
    "gold":   (2784, 2802, 2796, 2816, 2809, 2825.5),
    "wti":    (75.64, 75.20, 74.25, 74.86, 73.41, 74.02),
    "y3m":    (3.93, 3.89, 3.90, 3.88, 3.87, 3.85),
    "y2":     (3.83, 3.80, 3.82, 3.76, 3.78, 3.74),
    "y5":     (3.97, 3.96, 3.95, 3.92, 3.94, 3.93),
    "y10":    (4.19, 4.17, 4.23, 4.22, 4.17, 4.21),
    "y30":    (4.47, 4.48, 4.52, 4.54, 4.52, 4.56),
}
CURVE_4W = (4.07, 4.01, 4.09, 4.28, 4.49)


def prices() -> dict[str, dict[date, float]]:
    """All balances in USD billions, rates in percent. Reset the seed on every call."""
    rng = Random(SEED)
    days = [CLOSE - timedelta(days=n) for n in range(229, -1, -1)]
    dates = [d for d in days if d.weekday() < 5]
    series = {key: {} for key in (*PATHS, "sofr", "iorb", "srf", "rrp", "tga", "reserves", "assets")}
    for key, points in PATHS.items():
        path = series[key]
        value = points[0]
        for day in reversed(dates[:-6]):
            if key in TENORS:
                value += rng.uniform(-0.026, 0.029)
            elif key == "vix":
                value = max(11, value + rng.uniform(-0.55, 0.57))
            else:
                value *= 1.0 + rng.uniform(-0.008, 0.007)
            path[day] = round(value, 4)
        path.update(zip(dates[-6:], points, strict=True))
    for key, rate in zip(TENORS, CURVE_4W, strict=True):
        series[key][CLOSE - timedelta(weeks=4)] = rate

    # Stagger cash settlements and rate spikes so the panels show quiet weeks too.
    for i, day in enumerate(dates):
        pressure = {12: 10, 33: 13, 54: 9, 74: 15, 94: 8, 111: 12}.get(i, 0)
        bp = round(1.7 * sin(i / 6.5) + rng.uniform(-2.8, 3.8) + pressure)
        series["iorb"][day] = 3.85
        series["sofr"][day] = round(3.85 + bp / 100, 2)
        series["srf"][day] = round(max(0, bp - 3) * rng.uniform(0.55, 1.1), 3)
        series["rrp"][day] = round(75 - i / 6 + rng.uniform(-7, 7), 3)
    for key, last in {
        "sofr": (3.86, 3.87, 3.97, 3.94, 3.89, 3.91),
        "srf": (0.25, 0.45, 8.75, 3.60, 0.70, 1.75),
        "rrp": (49.8, 49.2, 43.6, 44.2, 45.5, 43.25),
    }.items():
        series[key].update(zip(dates[-6:], last, strict=True))

    weeks = [d for d in dates if d.weekday() == 2]
    for i, day in enumerate(weeks):
        tga = 712 + 90 * sin(i / 2.1) + rng.uniform(-35, 35)
        series["tga"][day] = round(tga, 1)
        series["reserves"][day] = round(3840 - tga - i * 3.5 + rng.uniform(-24, 24), 1)
        series["assets"][day] = round(23540 + 27 * i + rng.uniform(-55, 55), 1)
    for key, last in {
        "tga": (711.4, 689.6, 732.7, 744.0, 806.4),
        "reserves": (3057.2, 3066.4, 3008.1, 2999.3, 2946.8),
        "assets": (24100, 24150, 24172, 24208, 24240),
    }.items():
        series[key].update(zip(weeks[-5:], last, strict=True))
    return series


def snapshot(language: str) -> dict:
    """Apply the live calculation, grading, chart and translation paths to invented inputs."""
    data = dashboard(prices(), CLOSE, language=language)
    data.update(language=language, synthetic=True, preview=True, report_location="FirstTape",
                edition=ISSUE.isoformat(), start="06-13 17:00", cutoff="2032-06-20 17:00 EDT",
                generated="2032-06-20 17:17 EDT", mode="SYNTHETIC DEMO", editor_model=None,
                sources={}, coverage={}, warnings=[], news=[], depth=[])
    if language == "English":
        localize(data)
    return data
