"""Parse public wide news listings and details without executing publisher scripts."""
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup

from ..models import Item
from .rss import SourceError, _plain, _read_feed, http_url

NY = ZoneInfo("America/New_York")
CN = ZoneInfo("Asia/Shanghai")
HK = ZoneInfo("Asia/Hong_Kong")
_PAPER_NOISE = re.compile(r"牛市早报|A股成交额|开盘|收盘|集体翻红|飘绿", re.I)
_DATE = re.compile(r"\b20\d\d[-/]\d\d[-/]\d\d\b")
_CLOCK = re.compile(r"(20\d\d[-/]\d\d[-/]\d\d)\s+([0-2]\d:\d\d(?::\d\d)?)")
_PATHS = {
    "ustr": r"/press-releases/",
    "mofcom": r"/xwfb/(rcxwfb|xwfyrth|sjfzrfb)/art/",
    "miit": r"/xwfb/gxdt/sjdt/art/",
    "ndrc": r"\.html?$",
}


def _midnight(value: str, zone: ZoneInfo) -> datetime:
    return datetime.fromisoformat(value.replace("/", "-")[:10]).replace(tzinfo=zone)


def _official(key: str, base: str, page: BeautifulSoup):
    for row in page.select("li"):
        anchor = row.select_one("a[href]")
        if not anchor:
            continue
        link = urljoin(base, anchor["href"])
        if not re.search(_PATHS[key], urlsplit(link).path):
            continue
        date = _DATE.search((row if key == "ustr" else row.select_one("span") or row).get_text(" ", strip=True))
        if date:
            title = anchor.get("title") or anchor.get_text(" ", strip=True)
            if key in {"mofcom", "miit"}:
                link = re.sub("^http:", "https:", link)
            yield Item(key, title, link, _midnight(date[0], NY if key == "ustr" else CN), date_only=True)


def _zaobao(base: str, page: BeautifulSoup):
    # Public hydration payload uses integer references into a JSON array.
    for script in page.select("script"):
        text = script.get_text()
        if "timestamp" not in text or "story20" not in text or "enqueue(" not in text:
            continue
        raw, _ = json.JSONDecoder().raw_decode(text.split("enqueue(", 1)[1].lstrip())
        values = json.loads(raw)
        for obj in values:
            if not isinstance(obj, dict):
                continue
            row = {values[int(k[1:])]: values[v] for k, v in obj.items()
                   if k.startswith("_") and k[1:].isdigit() and int(k[1:]) < len(values)
                   and type(v) is int and 0 <= v < len(values)}
            if all(row.get(field) for field in ("timestamp", "title", "href", "id")):
                yield Item("zaobao", row["title"], urljoin(base, row["href"]),
                           datetime.fromtimestamp(int(row["timestamp"]), UTC), _plain(row.get("summary") or ""))


def _rows(key: str, base: str, body: bytes):
    if key == "bis":
        for entry in json.loads(body)["results"]:
            yield Item(key, entry["title"], entry["html_url"], _midnight(entry["publication_date"], NY),
                       _plain(entry.get("abstract") or ""), date_only=True)
        return
    if key not in {*_PATHS, "paper", "ap", "zaobao"}:
        rows, _ = _read_feed(body, False)
        for title, link, stamp, desc in rows:
            if key == "hkma":
                stamp = stamp.astimezone(HK).replace(hour=0, minute=0, second=0, microsecond=0)
            yield Item(key, _plain(title), link, stamp, _plain(desc), date_only=key == "hkma")
        return

    page = BeautifulSoup(body.decode("utf-8-sig"), "html.parser")
    if key in _PATHS:
        yield from _official(key, base, page)
    elif key == "ap":
        for row in page.select("div.PagePromo[data-posted-date-timestamp]"):
            anchor = row.select_one("a[href*='/article/']")
            title = row.select_one(".PagePromo-title")
            desc = row.select_one(".PagePromo-description")
            if title and anchor and row["data-posted-date-timestamp"].isdigit():
                yield Item(key, title.get_text(" ", strip=True), urljoin(base, anchor["href"]),
                           datetime.fromtimestamp(int(row["data-posted-date-timestamp"]) / 1000, UTC),
                           desc.get_text(" ", strip=True) if desc else "")
    elif key == "paper":
        script = page.select_one("#__NEXT_DATA__")
        if not script:
            raise SourceError("missing listing data")
        data = json.loads(script.get_text())["props"]["pageProps"]["data"]
        for row in data.get("data", data)["list"]:
            if row.get("name") and row.get("pubTimeLong") and row.get("contId"):
                yield Item(key, row["name"], urljoin(base, "/newsDetail_forward_" + str(row["contId"])),
                           datetime.fromtimestamp(int(row["pubTimeLong"]) / 1000, UTC))
    else:
        yield from _zaobao(base, page)


def listing(key: str, base: str, body: bytes) -> list[Item]:
    rows = [replace(r, title=r.title.strip()[:600], summary=r.summary[:1800])
            for r in _rows(key, base, body) if r.title.strip() and http_url(r.url)]
    if not rows:
        raise SourceError("no dated records")
    return [r for r in rows if not (key == "paper" and _PAPER_NOISE.search(r.title))]


def detail(item: Item, body: bytes) -> Item:
    page = BeautifulSoup(body.decode("utf-8-sig", errors="replace"), "html.parser")
    meta = {str(node.get("name") or node.get("property")).lower(): node["content"]
            for node in page.select("meta[content]")}
    stamp, date_only = item.published, item.date_only
    if item.source in {"miit", "mofcom", "ndrc"}:
        text = page.get_text(" ", strip=True)[:1600]
        visible = re.search(r"发布时间\s*[:：]?\s*" + _CLOCK.pattern, text)
        if item.source == "mofcom" and not visible:
            visible = _CLOCK.search(text)
        clock = " ".join(visible.groups()) if visible else meta.get("pubdate", "")
        if ":" in clock:
            stamp = datetime.fromisoformat(clock.replace("/", "-"))
            if stamp.tzinfo is None:
                stamp = stamp.replace(tzinfo=CN)
            date_only = False
    elif item.source == "ap" and meta.get("article:published_time"):
        stamp = datetime.fromisoformat(meta["article:published_time"])
        if stamp.tzinfo is None:
            stamp = stamp.replace(tzinfo=UTC)
    article = page.select_one(".art-con, #con_con, .TRS_Editor, .field--name-body, .RichTextStoryBody")
    summary = (article.get_text(" ", strip=True) if article else "") or meta.get("description") or meta.get("og:description")
    if not summary or _plain(summary) == item.title:
        raise SourceError("no article summary")
    return replace(item, summary=_plain(summary)[:1800], published=stamp, date_only=date_only)
