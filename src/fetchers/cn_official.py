"""Read dated publications from the PBC, CSRC and NBS official listings."""

import json
import logging
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime
from threading import Thread
from time import monotonic
from typing import Any
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from src.fetchers.rss import SourceError, failure_reason, http_url, read_bytes
from src.models import Item

LOG = logging.getLogger(__name__)
SHANGHAI = ZoneInfo("Asia/Shanghai")
_DETAILS = {
    "nbs": ("www.stats.gov.cn", ".txt-content"),
    "pbc": ("www.pbc.gov.cn", "#zoom"),
    "csrc": ("www.csrc.gov.cn", ".detail-news"),
}
_DETAIL_LIMIT = 6
_DETAIL_SECONDS = 10
Row = tuple[str, str, str, str]  # headline, article link, local publication date/time, excerpt


def _listing_rows(kind: str, body: bytes) -> Iterator[Row]:
    if kind == "pbc":
        selector, parent, date_selector = ".newslist_style a[href]", "td", "span.hui12"
    elif kind == "nbs":
        selector, parent, date_selector = "li a[href*='/t'][href$='.html'][title]", "li", "span"
    else:
        raise SourceError("unknown official listing")
    soup = BeautifulSoup(body, "html.parser", from_encoding="utf-8")
    for anchor in soup.select(selector):
        row = anchor.find_parent(parent)
        stamp = row.select_one(date_selector) if row else None
        if stamp:
            title = anchor.get("title") or anchor.get_text(strip=True)
            yield title, anchor["href"], stamp.get_text(strip=True), ""


def _csrc_rows(body: bytes) -> Iterator[Row]:
    document = json.loads(body)
    data = document.get("data") if isinstance(document, dict) else None
    rows = data.get("results") if isinstance(data, dict) else None
    if not isinstance(rows, list):
        raise SourceError("missing CSRC results list")
    for row in rows:
        if isinstance(row, dict):
            title, link, stamp = (row.get(key) for key in ("title", "url", "publishedTimeStr"))
            if isinstance(title, str) and isinstance(link, str) and isinstance(stamp, str):
                summary = row.get("content") or row.get("memo") or ""
                yield title, link, stamp, summary if isinstance(summary, str) else ""


def _read_source(feed: dict[str, Any], body: bytes) -> list[Item]:
    url = feed["url"]
    host = urlsplit(url).hostname
    rows = _csrc_rows(body) if feed["kind"] == "csrc" else _listing_rows(feed["kind"], body)
    items = {}
    for title, href, raw_date, summary in rows:
        try:
            link = urljoin(url, href.strip())
            stamp = datetime.fromisoformat(raw_date.strip())
        except ValueError:
            continue
        if not href.strip() or not http_url(link) or urlsplit(link).hostname != host or link in items:
            continue
        if "<" in title or "&" in title:
            title = BeautifulSoup(title, "html.parser").get_text(strip=True)
        title = " ".join(title.split())
        if title:
            items[link] = Item(source=feed["name"], title=title[:600], url=link,
                               published=stamp if stamp.tzinfo else stamp.replace(tzinfo=SHANGHAI),
                               summary=" ".join(summary.split())[:1800], priority=feed["priority"],
                               date_only=len(raw_date.strip()) == 10)
    if not items:
        raise SourceError("no dated articles matched the official listing")
    return list(items.values())


def fetch(session: requests.Session, feeds: list[dict[str, Any]],
          timeout: float) -> tuple[list[Item], list[str]]:
    items, warnings = [], []
    for feed in feeds:
        if not feed.get("enabled", True):
            continue
        try:
            batch = _read_source(feed, read_bytes(session, feed["url"], timeout))
            items.extend(batch)
            LOG.info("%s: %d dated items", feed["name"], len(batch))
        except (requests.RequestException, ValueError, TypeError) as error:
            warning = f"{feed['name']}: {failure_reason(error)}"
            LOG.warning("%s", warning)
            warnings.append(warning)
    return items, warnings


def _excerpt(body: bytes, selector: str) -> str:
    article = BeautifulSoup(body, "html.parser", from_encoding="utf-8").select_one(selector)
    if not article:
        return ""
    # Keep split numeric spans together. Never flatten statistical tables into prose.
    for node in article.select("script, style, table, noscript, nav"):
        node.decompose()
    paragraphs = []
    for p in article.select("p"):
        if p.find("p"):  # Some NBS releases wrap the full article in a second <p>.
            continue
        text = " ".join(p.get_text("", strip=True).split())
        if text.startswith(("附件：", "附表：")):
            break
        if text:
            paragraphs.append(text)
    return " ".join(paragraphs)[:600]


def enrich(items: list[Item], feeds: list[dict[str, Any]], agent: str, timeout: float) -> list[Item]:
    """Daily Call 1 only. One queue per official host, with a shared hard deadline."""
    kinds = {f["name"]: f["kind"] for f in feeds if f.get("enabled", True)}
    groups: dict[str, list[int]] = {}
    for index, item in enumerate(items):
        kind = kinds.get(item.source)
        if kind not in _DETAILS or item.summary.strip():
            continue
        host, _ = _DETAILS[kind]
        if item.url.startswith(f"https://{host}/"):
            groups.setdefault(kind, []).append(index)

    result = items.copy()
    deadline = monotonic() + min(timeout, _DETAIL_SECONDS)

    def read(kind: str, indices: list[int]) -> None:
        with requests.Session() as session:
            session.headers["User-Agent"] = agent
            session.max_redirects = 0
            for index in indices:
                left = deadline - monotonic()
                if left < .2:
                    break
                item = items[index]
                try:
                    body = read_bytes(session, item.url, min(5, left), limit=2 * 1024 * 1024)
                    text = _excerpt(body, _DETAILS[kind][1])
                    if not text:
                        raise SourceError("missing article text")
                    if monotonic() < deadline:
                        result[index] = replace(item, summary=text)
                except Exception as exc:
                    LOG.warning("core detail=%s title_only reason=%s", kind, failure_reason(exc))
                    if (isinstance(exc, requests.HTTPError) and exc.response is not None
                            and exc.response.status_code == 429):
                        break

    workers = []
    for kind, indices in groups.items():
        worker = Thread(target=read, args=(kind, indices[:_DETAIL_LIMIT]), daemon=True)
        worker.start()
        workers.append(worker)
    for worker in workers:
        worker.join(timeout=max(0, deadline - monotonic()))
    # A stalled DNS lookup or socket must never change the payload after Call 1 starts.
    snapshot = result.copy()
    for kind, indices in groups.items():
        count = sum(bool(snapshot[i].summary) for i in indices)
        LOG.info("core detail=%s enriched=%d/%d title_only=%d", kind, count, len(indices), len(indices) - count)
    return snapshot
