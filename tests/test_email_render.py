from bs4 import BeautifulSoup

from src.email_render import render_email


HEADER = "# 每日一手投研早报 · 2026-10-19\n\n回看窗口：74h（周一自动扩展）"
MACRO = """## 宏观流动性

| 指标（来源） | 频率 | 单位 | 最新值（观测日） | 前值（观测日） | 较前值变化 |
|---|---|---|---:|---:|---:|
| [SOFR](https://fred.stlouisfed.org/series/SOFR) | 日度 | % | 4.31（2026-10-16） | 4.32（2026-10-15） | -0.01 个百分点 |"""
URL = "https://issuer.example/filing_(A)?raw=A%2FB&part=_'(B)'#Item.1"
NEWS = f"""【L1 系统冲击与风控】

标题：公司修订资本开支计划
事实与数据：公司披露年度预算。
潜在传导：设备需求可能变化。
原文：{URL}

标题：央行公布操作结果
事实与数据：公告列示本期操作规模。
潜在传导：短期资金需求有待观察。
原文：https://central.example/result

【L2 基本面与产业修正】

标题：交易所更新名录
事实与数据：名录中含 L1 和 L2 字样。
潜在传导：传导尚待观察。
原文：https://exchange.example/list"""


def test_email_counts_items_and_preserves_report_layout_and_links():
    coverage = "### 数据覆盖提示\n- L2 来源暂缺。"
    subject, html = render_email("\n\n".join((HEADER, MACRO, NEWS, coverage)))
    assert subject == "[每日一手投研早报] 2026-10-19（L1: 2 / L2: 1 / L3: 0）"
    body = BeautifulSoup(html, "html.parser")
    assert [h.get_text() for h in body.find_all("h2")] == [
        "宏观流动性", "【L1 系统冲击与风控】", "【L2 基本面与产业修正】",
    ]
    assert body.find("li").get_text() == "L2 来源暂缺。"
    assert body.find("a", string="SOFR")["href"] == "https://fred.stlouisfed.org/series/SOFR"
    assert body.find("a", string="公司修订资本开支计划 ↗")["href"] == URL
    assert URL not in body.get_text() and "原文：" not in body.get_text()
    assert len(body.select("p > span")) == 3
    cells = body.table.find_all("td")
    headers = body.table.find_all("th")
    assert len(cells) == len(headers) == 6
    assert all("border" in cell.get("style", "") for cell in [*headers, *cells])
    assert all("background" in cell["style"] for cell in headers)
    assert all("text-align:right" in cell["style"].replace(" ", "") for cell in cells[3:])
    assert "4.31（2026-10-16）" == cells[3].get_text()
    assert html.count("<br") >= 9


def test_quiet_day_has_zero_counts_and_preserves_coverage_text():
    note = "今日无重大系统或产业变动。"
    subject, html = render_email(f"{HEADER}\n\n{MACRO}\n\n{note}\n\n### 数据覆盖提示\n- L1 来源暂缺。")
    assert subject == "[每日一手投研早报] 2026-10-19（L1: 0 / L2: 0 / L3: 0）"
    assert note in html


def test_source_material_cannot_embed_html_images_or_unsafe_links():
    coverage = """### 数据覆盖提示
- <i>来源原样</i> ![远程图](https://issuer.example/img.png) [占位](file:///local)
"""
    report = "\n\n".join((HEADER, MACRO, NEWS.replace(URL, "file:///local"), coverage))
    _, html = render_email(report)
    body = BeautifulSoup(html, "html.parser")
    assert "<i>来源原样</i>" in body.get_text()
    assert "公司修订资本开支计划" in body.get_text() and not body.find("a", href="file:///local")
    assert not body.find(["img", "i"])
    assert all(a.get("href", "").startswith(("https://", "http://")) for a in body.find_all("a"))
