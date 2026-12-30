"""Render the generated daily brief for Telegram's HTML parse mode."""

from collections.abc import Iterable, Iterator
from html import escape
import re

from . import daily_en
from .impact import HEADINGS

_LIMIT = 4000
_TIERS = set(HEADINGS.values()) | set(daily_en.HEADINGS.values())


def _render_line(line: str, english: bool = False) -> Iterator[str]:
    heading = re.match(r"^#{1,6} +", line)
    bold = bool(heading) or line in _TIERS
    if heading:
        line = line[heading.end():]
    elif line.startswith("|") and line.endswith("|"):
        cells = [cell.strip().replace(r"\|", "|") for cell in re.split(r"(?<!\\)\|", line[1:-1])]
        if all(re.fullmatch(r":?-+:?", cell) for cell in cells):
            return
        # FRED rows contain a Markdown source link. Show its URL for Telegram's link detection.
        cells[0] = re.sub(r"^\[(.*)\]\((https?://[^\s()]+)\)$", r"\1  \2", cells[0])
        line = " · ".join(cells)
    elif match := re.fullmatch(r"(?:↗ |原文：\s*|Source: )(https?://[^\s<>\\]+)", line):
        label = "Source" if english else "原文"
        link = f'<a href="{escape(match[1])}">{label} ↗</a>'
        if len(link.encode("utf-16-le")) // 2 <= _LIMIT:
            yield link
            return
    elif line.startswith("原文："):
        line = "原文： " + line.removeprefix("原文：").lstrip()

    start, end = ("<b>", "</b>") if bold else ("", "")
    budget = _LIMIT - len(start + end)
    parts: list[str] = []
    size = 0
    for char in line:
        escaped = escape(char)
        # An HTML entity is ASCII. An unescaped astral character uses two UTF-16 units.
        cost = len(escaped) + (ord(char) > 0xFFFF)
        if size + cost > budget:
            yield start + "".join(parts) + end
            parts.clear()
            size = 0
        parts.append(escaped)
        size += cost
    if parts:
        yield start + "".join(parts) + end


def _pack(parts: Iterable[str], separator: str) -> Iterator[str]:
    """Pack whole rendered parts until the next one needs a new message."""
    batch: list[str] = []
    size = 0
    for part in parts:
        cost = len(part.encode("utf-16-le")) // 2
        if batch and size + len(separator) + cost > _LIMIT:
            yield separator.join(batch)
            batch.clear()
            size = 0
        size += cost + (len(separator) if batch else 0)
        batch.append(part)
    if batch:
        yield separator.join(batch)


def telegram_chunks(report: str) -> Iterator[str]:
    """Keep paragraphs together, then lines, splitting only oversized lines within text."""
    blocks = re.split(r"\n(?:[ \t]*\n)+", report.replace("\r\n", "\n").strip())
    english = any(report.lstrip().startswith(f"# {t} · ") for t in daily_en.TITLES.values())
    paragraphs = (
        page
        for block in blocks
        for page in _pack((piece for line in block.splitlines() for piece in _render_line(line, english)), "\n")
    )
    yield from _pack(paragraphs, "\n\n")
