"""Read RSS/Atom and dated listings published by the configured sources."""

import logging
import re
from datetime import datetime, timezone
from time import monotonic
from typing import Any
from urllib.parse import urljoin, urlsplit
from xml.etree import ElementTree

import feedparser
import requests
from bs4 import BeautifulSoup, Tag

from src.models import Item


LOG = logging.getLogger(__name__)
MAX_BYTES = 8 * 1024 * 1024
MAX_ITEMS = 100
FeedRecord = tuple[str, str, datetime, str]


class SourceError(ValueError):
    """A diagnostic that contains only application-defined text."""


def read_bytes(session: requests.Session, url: str, timeout: float, *,
               params: dict[str, str | int] | None = None, limit: int = MAX_BYTES) -> bytes:
    deadline = monotonic() + timeout * 2
    with session.get(url, params=params, stream=True, timeout=timeout) as response:
        response.raise_for_status()
        body = bytearray()
        for chunk in response.iter_content(chunk_size=64 * 1024):
            if monotonic() > deadline:
                raise SourceError("download time limit reached")
            if len(body) + len(chunk) > limit:
                raise SourceError("download size limit reached")
            body.extend(chunk)
    return bytes(body)


def failure_reason(error: Exception) -> str:
    if isinstance(error, SourceError):
        return str(error)
    if isinstance(error, requests.HTTPError) and error.response is not None:
        return f"HTTP {error.response.status_code}"
    return type(error).__name__


def http_url(value: object) -> bool:
    if not isinstance(value, str):
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in ("http", "https") and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def _plain(value: str) -> str:
    if "<" in value or "&" in value:
        value = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
    return " ".join(value.split())


def _youtube_summaries(body: bytes) -> dict[str, str]:
    # feedparser combines Atom summary and media:description by encounter order
    # when both exist. Use their XML names to retain the publisher's precedence.
    ns = {"a": "http://www.w3.org/2005/Atom", "m": "http://search.yahoo.com/mrss/"}
    try:
        root = ElementTree.fromstring(body)
    except ElementTree.ParseError:
        return {}  # Keep feedparser's partial recovery for malformed feeds.
    summaries = {}
    for entry in root.findall("a:entry", ns)[:MAX_ITEMS]:
        entry_id = entry.findtext("a:id", namespaces=ns)
        if entry_id:
            for path in ("a:summary", ".//m:description", "a:description"):
                node = entry.find(path, ns)
                if node is not None and (value := "".join(node.itertext()).strip()):
                    summaries[entry_id] = value
                    break
    return summaries


def _read_feed(body: bytes, youtube: bool) -> tuple[list[FeedRecord], bool]:
    feed = feedparser.parse(body)
    if not feed.version:
        raise SourceError("unrecognized feed")
    if feed.bozo and not feed.entries:
        raise SourceError("malformed feed without readable entries")
    entries = feed.entries[:MAX_ITEMS]
    # Native video feeds usually have only a media description and need no second pass.
    summaries = _youtube_summaries(body) if youtube and any(e.get("content") for e in entries) else {}
    records = []
    for entry in entries:
        stamp = entry.get("published_parsed") or entry.get("updated_parsed")
        if not stamp:
            continue
        try:
            date = datetime(*stamp[:6], tzinfo=timezone.utc)
        except (OverflowError, ValueError):
            continue
        summary = (summaries.get(entry.get("id")) or (entry.get("summary") or "").strip()
                   or entry.get("media_description") or entry.get("description") or "")
        records.append((entry.get("title", ""), entry.get("link", ""), date, summary))
    if feed.entries and not records:
        raise SourceError("no entries carry a usable publication date")
    return records, bool(feed.bozo)


def _listing_date(node: Tag) -> datetime:
    raw = node.get("datetime") or node.get_text(strip=True)
    try:
        stamp = datetime.fromisoformat(raw)
    except ValueError:
        # Anthropic's public listing provides a calendar date without a clock time.
        stamp = datetime.strptime(raw, "%b %d, %Y")
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(timezone.utc)


def _read_listing(kind: str, body: bytes, url: str) -> list[FeedRecord]:
    selectors = {"treasury": "[data-news-list] > div",
                 "anthropic": "li[data-listing-row]", "cfr": "article"}
    soup = BeautifulSoup(body.decode("utf-8"), "html.parser")
    records = []
    for card in soup.select(selectors[kind]):
        if kind == "cfr" and (card.find("article") or not re.search(
                r"\bBrad (?:W\.? )?Setser\b", card.get_text(" ", strip=True))):
            continue
        title = card.find("h3")
        if title is None:
            continue
        link = title.find("a", href=True) or title.find_parent("a", href=True)
        time = card.find("time")
        if not link or time is None:
            continue
        article = urljoin(url, link["href"])
        if not http_url(article) or urlsplit(article).hostname != urlsplit(url).hostname:
            continue
        try:
            date = _listing_date(time)
        except ValueError:
            continue
        summary = card.find("p") if kind == "anthropic" else None
        records.append((title.get_text(" ", strip=True), article, date,
                        summary.get_text(" ", strip=True) if summary else ""))
    if not records:
        raise SourceError("no dated articles matched the publisher listing")
    return records[:MAX_ITEMS]


def fetch(session: requests.Session, cfg: dict[str, Any],
          timeout: float) -> tuple[list[Item], list[str]]:
    items = []
    warnings = []
    for source in cfg.get("feeds", []):
        if not source.get("enabled", True):
            continue
        name = source["name"]
        url = source["url"]
        kind = source.get("kind", "rss")
        try:
            body = read_bytes(session, url, timeout)
            youtube = kind == "rss" and urlsplit(url).hostname in {"www.youtube.com", "youtube.com"}
            if kind == "rss":
                records, partial = _read_feed(body, youtube)
                if partial:
                    warnings.append(f"{name}: feed parse warning, kept readable entries")
            elif kind in {"treasury", "anthropic", "cfr"}:
                records = _read_listing(kind, body, url)
            else:
                raise SourceError("unknown source kind")
            batch = [Item(source=name, title=_plain(title)[:600], url=link, published=date,
                          summary=_plain(summary)[:1800], priority=source.get("priority", 0))
                     for title, link, date, summary in records if title.strip() and http_url(link)]
            if records and not batch:
                raise SourceError("no entries carry a usable title and link")
            if youtube and cfg.get("exclude_youtube_shorts", True):
                batch = [item for item in batch if "/shorts/" not in urlsplit(item.url).path]
            items.extend(batch)
            LOG.info("%s (%s): %d dated items", name, source.get("group", "rss"), len(batch))
        except (requests.RequestException, ValueError, TypeError, OverflowError) as error:
            warnings.append(f"{name}: {failure_reason(error)}")
    return items, warnings
