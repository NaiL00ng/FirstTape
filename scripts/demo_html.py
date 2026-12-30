"""The sample email uses the production article blocks and a local, synthetic macro table."""
from html import escape

from bs4 import BeautifulSoup

from src import daily_en
from src.email_render import render_email
from src.impact import render_stories, select_stories

from .demo_copy import stories
from .demo_data import CLOSE, prices


def table(en: bool) -> str:
    series = prices()
    series["funding"] = {d: round(100 * (v - series["iorb"][d])) for d, v in series["sofr"].items()}
    header = daily_en.TABLE if en else "| 指标 | 频率 | 单位 | 最新值（观测日） | 前值（观测日） | 较前值变化 |"
    lines = [header, "|---|---|---|---:|---:|---:|"]
    for key, label, zh in (
        ("sofr", "Secured overnight rate", "担保隔夜融资利率"),
        ("iorb", "Interest on reserves", "准备金余额利率"),
        ("tga", "Treasury cash", "财政账户余额"),
        ("rrp", "Overnight reverse repo", "隔夜逆回购"),
        ("reserves", "Bank reserves", "银行准备金"),
        ("srf", "Standing repo", "常备回购"),
        ("funding", "SOFR − IORB", "SOFR − IORB"),
    ):
        t, prev = sorted(series[key], reverse=True)[:2]
        now, prior = series[key][t], series[key][prev]
        weekly = key in ("reserves", "tga")
        freq = ("Weekly" if weekly else "Daily") if en else ("周度" if weekly else "日度")
        unit = ("USD bn" if en else "十亿美元")
        delta_unit = unit
        if key in ("sofr", "iorb"):
            unit, delta_unit = "%", "pp" if en else "个百分点"
        if key == "funding":
            unit = delta_unit = "bp"
        places = 0 if key == "funding" else 1 if weekly else 2
        sign = "+" if key == "funding" else ""
        lines.append(f"| {label if en else zh} | {freq} | {unit} | {now:{sign},.{places}f} ({t}) | "
                     f"{prior:{sign},.{places}f} ({prev}) | {now-prior:+,.{places}f} {delta_unit} |")
    return "\n".join(lines)


STYLE = """
* { box-sizing: border-box }
body { margin:0; background:#eef2f5; color:#152d43; font:16px/1.6 system-ui,sans-serif }
main { max-width:950px; margin:30px auto; background:white; padding:32px 40px; border-top:5px solid #1b365d }
header { display:flex; flex-wrap:wrap; align-items:center; gap:10px; margin-bottom:18px }
header b { font-size:22px; letter-spacing:-.7px }
header strong { font:700 12px/1.4 system-ui,sans-serif; padding:4px 8px; background:#98334a; color:white; letter-spacing:.06em }
header small { margin-left:auto; color:#526677; font-variant-numeric:tabular-nums }
aside { background:#f0f6f5; border-left:3px solid #2a6f68; padding:10px 15px; font-size:14px; margin:0 0 24px }
h2 { border-top:1px solid #cfdae2; padding-top:16px }
h3 { font-size:17px; color:#2a6f68 }
.sheet { overflow:auto; font-variant-numeric:tabular-nums; margin:10px 0 18px }
.sheet:focus-visible, a:focus-visible { outline:3px solid #b87d2b }
th, td { white-space:nowrap }
a { text-underline-offset:3px }
a:hover { color:#2a6f68 !important }
footer { border-top:1px solid #c1d0dc; padding-top:14px; margin-top:25px; font-size:14px; color:#42596c }
footer:target { background:#fff7dc }
@media screen and (max-width:800px) {
  main { margin:0; padding:20px 16px }
  header small { width:100%; margin:0 }
  h1 { font-size:21px !important }
  time { display:block; font-weight:500; font-size:14px; color:#526677; margin-top:6px }
  .sep { display:none }
  table, tbody { display:block }
  thead { position:absolute; width:1px; height:1px; overflow:hidden; clip-path:inset(50%) }
  tr { display:grid; grid-template-columns:repeat(3,minmax(0,1fr)); border-top:1px solid #b8cbd5 }
  td { border:0 !important; padding:6px 3px !important; text-align:left !important; white-space:normal }
  td:first-child { grid-column:1/-1; grid-row:1; background:#f1f5f7; font-weight:bold; padding-left:6px !important }
  td:nth-child(2),td:nth-child(3) { display:none }
  td:first-child::after { content:attr(data-unit); float:right; color:#526677; font-size:12px; font-weight:400 }
  td[data-label] { font-size:13px; padding:7px 3px 10px !important }
  td[data-label]::before, td span { display:block; font-size:11px; color:#526677 }
  td[data-label]::before { content:attr(data-label); font-weight:bold; letter-spacing:.05em }
  td span { white-space:nowrap }
  @media(max-width:360px) {
    td[data-label] { font-size:12px }
    td:first-child::after { display:block; float:none }
  }
}
@media print { main { padding:0; margin:0 } p, tr { break-inside:avoid } h2 { break-after:avoid } }
"""


def daily(language: str) -> str:
    en = language == "English"
    title = daily_en.TITLES["us"] if en else "每日一手投研早报"
    body, _ = render_stories(select_stories(stories(en)), language)
    heading = "### Macro liquidity" if en else "### 宏观流动性"
    alert = ("**Liquidity alert** · SOFR − IORB closed at +6 bp, above the +5 bp threshold."
             if en else "**流动性警戒** · SOFR − IORB 收于 +6 bp，高于 +5 bp 警戒线。")
    report = "\n\n".join((f"# {title} · {CLOSE}", heading, table(en), alert, body))
    subject, email = render_email(report, brief_title=title)
    doc = BeautifulSoup(email, "html.parser")
    doc.h1.clear()
    doc.h1.append(title)
    sep = doc.new_tag("span", attrs={"class": "sep"})
    sep.string = " · "
    stamp = doc.new_tag("time", datetime=str(CLOSE))
    stamp.string = str(CLOSE)
    doc.h1.extend([sep, stamp])
    labels = ("Latest", "Prior", "Change") if en else ("最新值", "前值", "变化")
    for row in doc.select("tbody tr"):
        cells = row.find_all("td")
        cells[0]["data-unit"] = f"{cells[1].text} · {cells[2].text}"
        for cell, caption in zip(cells[3:], labels, strict=True):
            cell["data-label"] = caption
            value, _, date = cell.text.partition(" (")
            if date:
                cell.string = value + " "
                date_label = doc.new_tag("span")
                date_label.string = "(" + date
                cell.append(date_label)
    label = "Simulated indicators" if en else "模拟指标"
    doc.table.wrap(doc.new_tag("div", attrs={"class": "sheet", "role": "region",
                                            "aria-label": label, "tabindex": "0"}))
    for link in doc.find_all("a"):
        link["href"] = "#scenario"
    warning = ("Fictional data and events. Each headline links to the scenario notes below."
               if en else "数据、机构和事件均为虚构。点击标题可查看页末情景说明。")
    note = ("FirstTape used a fixed seed and invented closing prices. The daily and weekly samples share "
            "the same scenario. No news feed, model or delivery service was used. For demonstration only."
            if en else "本刊使用固定随机种子和虚构收盘价，与周报样刊采用同一模拟情景。"
            "生成过程没有调用新闻源、模型或投递服务。仅供演示，不构成投资建议。")
    return f"""<!doctype html>
<html lang="{'en' if en else 'zh-CN'}">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'">
<title>SYNTHETIC DEMO · {escape(subject)}</title>
<style>{STYLE}</style>
</head>
<body>
<main>
<header><b>FirstTape</b><strong>SYNTHETIC DEMO</strong><small>L1 · 1 &nbsp; / &nbsp; L2 · 1 &nbsp; / &nbsp; L3 · 1</small></header>
<aside>{warning}</aside>
{doc}
<footer id="scenario" tabindex="-1"><strong>{'Scenario notes' if en else '情景说明'}</strong> · {note}</footer>
</main>
</body>
</html>
"""
