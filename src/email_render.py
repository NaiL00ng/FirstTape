"""Render the pipeline's Markdown report for HTML email clients."""

import re
from html import escape

import markdown
from bs4 import BeautifulSoup

from . import daily_en
from .impact import HEADINGS

_TIERS = {label: tier for headings in (HEADINGS, daily_en.HEADINGS) for tier, label in headings.items()}
_FIELDS = ("标题：", "事实与数据：", "潜在传导：", "原文：")
_CELL = "border:1px solid #cbd5e1;padding:6px 8px;"
_STYLES = {
    "h1": "font-size:24px;line-height:1.3;margin:0 0 10px;",
    "h2": "font-size:19px;margin:24px 0 8px;color:#164e63;",
    "h3": "font-size:16px;margin:20px 0 6px;",
    "p": "margin:0 0 14px;",
    "table": "width:100%;border-collapse:collapse;font-size:14px;",
    "th": _CELL + "background-color:#e8eff3;",
    "td": _CELL,
    "a": "color:#145985;text-decoration:underline;overflow-wrap:anywhere;",
}


def _article(lines: list[str], *, flash: bool = False, fields: tuple[str, ...] = _FIELDS) -> str:
    # The evidence URL lives only in the headline. Keep all publisher text literal.
    if flash:
        label, title, body, url = map(escape, lines)
        url = url.removeprefix("↗ ")
    else:
        label = escape(lines[0]) if len(lines) == 5 else ("Core Watch" if fields == daily_en.FIELDS else "核心追踪")
        title, facts, impact, url = (escape(line.removeprefix(field))
                                    for field, line in zip(fields, lines[-4:]))
        body = f"<strong>{escape(fields[1])}</strong>{facts}<br><strong>{escape(fields[2])}</strong>{impact}"
    return ('<p style="line-height:1.65;overflow-wrap:anywhere">'
            f'<span style="font-size:13px;color:#526677">{label}</span><br>'
            f'<strong><a href="{url}">{title} ↗</a></strong><br>{body}</p>')


def render_email(report: str, *, brief_title: str | None = None) -> tuple[str, str]:
    report = report.replace("\r\n", "\n").strip()
    if brief_title is None:
        brief_title = next((t for t in daily_en.TITLES.values() if report.startswith(f"# {t} · ")), "每日一手投研早报")
    english = brief_title in daily_en.TITLES.values()
    fields = daily_en.FIELDS if english else _FIELDS
    header = re.match(r"^# " + re.escape(brief_title) + r" · (\d{4}-\d{2}-\d{2})$", report, re.MULTILINE)
    if not header:
        raise ValueError("早报缺少日期标题")

    tier = None
    counts = dict.fromkeys(HEADINGS, 0)
    blocks = []
    for block in re.split(r"\n\s*\n", report):
        lines = block.splitlines()
        if block in _TIERS:
            tier = _TIERS[block]
            blocks.append("## " + block)
        elif tier == "L3" and len(lines) == 4 and lines[3].startswith("↗ "):
            counts[tier] += 1
            blocks.append(_article(lines, flash=True))
        elif tier in {"L1", "L2"} and len(lines) in (4, 5) and all(
            line.startswith(label) for line, label in zip(lines[-4:], fields)
        ):
            counts[tier] += 1
            blocks.append(_article(lines, fields=fields))
        else:
            if block.startswith("#"):
                tier = None
            blocks.append(escape(block, quote=False))

    body = BeautifulSoup(markdown.markdown("\n\n".join(blocks), extensions=["tables"]), "html.parser")
    for img in body.find_all("img"):
        img.replace_with(img.get("alt", ""))
    for link in body.find_all("a"):
        if not re.fullmatch(r"https?://[^\s<>\\]+", link.get("href", ""), re.IGNORECASE):
            link.unwrap()
    for tag in body.find_all(list(_STYLES)):
        # The tables extension supplies the alignment from FRED's Markdown header.
        tag["style"] = _STYLES[tag.name] + tag.get("style", "text-align:left;" if tag.name == "th" else "")

    totals = " / ".join(f"{tier}: {count}" for tier, count in counts.items())
    counts_text = f" ({totals})" if english else f"（{totals}）"
    subject = f"[{brief_title}] {header[1]}{counts_text}"
    lang = "en" if english else "zh-CN"
    wrapper = "font-family:Arial,'Microsoft YaHei',sans-serif;color:#182536;line-height:1.6;"
    return subject, f'<div lang="{lang}" style="{wrapper}">{body}</div>'
