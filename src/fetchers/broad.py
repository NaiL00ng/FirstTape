"""Independent, bounded wide news discovery. Never write the delivery ledger here."""
import ipaddress
import logging
import re
import socket
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import zip_longest
from threading import Thread
from time import monotonic, sleep
from urllib.parse import urlsplit

import requests
import urllib3

from ..dedup import select_items
from ..impact import AUTHORITY, article_key
from ..models import Item
from . import hn, rss
from .broad_parsers import NY, detail, listing

LOG = logging.getLogger(__name__)
SOURCES = {
    "bis": ("Federal Register · BIS", "官方"),
    "wh_facts": ("White House · Fact Sheets", "官方"),
    "wh_actions": ("White House · Presidential Actions", "官方"),
    "ustr": ("USTR", "官方"),
    "ap": ("AP Business", "通讯社"),
    "bbc": ("BBC Business", "综合财经"),
    "bbc_world": ("BBC World", "综合财经"),
    "ars_space": ("Ars Technica · Space", "科技媒"),
    "ars_ai": ("Ars Technica · AI", "科技媒"),
    "hn": ("Hacker News", "HN线索"),
    "mofcom": ("商务部", "官方"),
    "ndrc": ("国家发改委", "官方"),
    "miit": ("工信部", "官方"),
    "hkma": ("香港金管局", "官方"),
    "scmp_economy": ("SCMP · China Economy", "综合财经"),
    "scmp_china": ("SCMP · China", "综合财经"),
    "scmp_business": ("SCMP · Business", "综合财经"),
    "scmp_tech": ("SCMP · Tech", "科技媒"),
    "zaobao": ("联合早报 · 中国财经", "综合财经"),
    "paper": ("澎湃财经", "综合财经"),
}
# Positive signals change queue position, never a required keyword list.
_SHOCK = re.compile(
    r"\b(?:air[- ]?strikes?|bomb(?:s|ed|ing|ardment)|(?:military|missile|drone|naval|air|precision) strikes?|"
    r"(?:launche[ds]|launching|carries out|carry out) (?:an? )?(?:attack|strikes?)|"
    r"attack(?:s|ed)? on (?:a |the )?(?:major |key )?(?:port|shipping|vessels?|tanker|pipeline|refinery)|"
    r"(?:struck|strikes?)\b.{0,130}\b(?:attack|military|naval|weapons?|missiles?)|inva(?:de[ds]?|sion)|"
    r"blockade[ds]?|export (?:controls?|restrictions?|bans?)|(?:limits?|curbs?) on .{0,32}exports?|entity list|"
    r"(?:economic|trade|major|sweeping|secondary|imposes?|imposed|lifts?|new) (?:\w+ ){0,2}(?:sanctions?|tariffs?)|"
    r"(?:tariffs?|sanctions?) (?:on|hit|target|action|hike)|section 301|trade (?:agreement|deal|framework)|"
    r"(?:central bank|fed(?:eral reserve)?|ecb|monetary policy).{0,40}(?:rates?|tightening|easing)|"
    r"rate (?:hikes?|cuts?)|bailout|bank run)\b|"
    r"(?:oil|gas|energy|supply|strait|shipping lane|canal).{0,44}(?:disrupt|closed|halt|cut off|shut|suspend)|"
    r"空袭|军事打击|导弹袭击|轰炸|冲突升级|封锁|战事升级|航运中断|断供|"
    r"出口管制|出口禁令|实体清单|制裁|关税|经贸协议|(?:央行|美联储|人行).{0,15}(?:加息|降息|降准|缩表|扩表)|系统性银行危机",
    re.I | re.S,
)
_FRONTIER = re.compile(
    r"\b(?:AI|machine learning|algorithm).{0,45}\b(?:detect|diagnos|screen)|"
    r"\b(?:breakthrough|first flight|fusion energy|new battery|reusable rocket)\b|"
    r"科研突破|首次实现|可重复使用|核聚变|医学检测|新型电池|可复用发动机",
    re.I,
)
_TRIVIA = re.compile(
    r"\bhackintosh\b|(?:benchmark(?:ing)? (?:my|a single)|single[- ](?:machine|pc) benchmark)|"
    r"(?:christmas|holiday|festive) (?:customs|traditions)|"
    r"(?:\bBHV\b|department store|local (?:store|shop)).{0,50}(?:clos(?:e|ing|ure)|shuts?|shutter)|"
    r"黑苹果|单机跑分|(?:节日|圣诞|新年).{0,8}(?:风俗|习俗|趣闻)|社会奇闻|(?:百货|商店|门店).{0,15}(?:关闭|关门|歇业)",
    re.I,
)
_MATERIAL = re.compile(r"bankrupt|insolven|liquidat|破产|清算|大规模裁员", re.I)


_DETAILS = {"ap", "ustr", "mofcom", "ndrc", "miit", "hkma", "paper", "hn"}
_USTR_LABOR = re.compile(
    r"\b(?:alleged\s+denial\s+of\s+workers['’‘ʼ]?\s+rights|rapid[\s-]+response[\s-]+labor[\s-]+mechanism)\b",
    re.I,
)
_USTR_SITE = re.compile(r"\b(?:plant|facility|factory|worksite)\b", re.I)
_MINISTRY_LISTS = {"mofcom", "ndrc", "miit"}
_SOURCE_SECONDS = 24
POOL_SECONDS = 95
_AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/142.0.0.0 Safari/537.36"


@dataclass
class Pool:
    items: list[Item] = field(default_factory=list)
    ok: int = 0
    total: int = 0
    degraded: list[str] = field(default_factory=list)


def systemic_signal(material: str) -> bool:
    return bool(_SHOCK.search(material))


def noise(title: str) -> bool:
    return bool(_TRIVIA.search(title) and not (_MATERIAL.search(title) or systemic_signal(title)))


def _priority(item: Item) -> int:
    material = item.title + " " + item.summary
    return 2 if systemic_signal(material) else int(bool(_FRONTIER.search(material)))


def _wh_theme(title: str) -> str:
    text = re.sub(r"^(?:fact sheet:\s*)?(?:president donald j\. trump\s+)?", "", title.lower())
    # Normalize the verb and boilerplate only. A changed country/product is a different action.
    words = re.findall(r"[a-z0-9]+", text)
    if words:
        words[0] = re.sub(r"(ing|es|s|ed)$", "", words[0])
    return " ".join(w for w in words if w not in {"a", "an", "the"})


def shortlist(rows: list[Item], limit: int, history: dict | None = None) -> list[Item]:
    """Resolve duplicate URLs by authority, then give each feed a turn before truncating."""
    buckets: dict[str, list[Item]] = {}
    seen = {article_key(url) for url in history or {}}
    white_house: set[tuple[str, str]] = set()

    def priority(item: Item) -> tuple:
        return AUTHORITY[SOURCES[item.source][1]], _priority(item), item.source == "wh_facts", item.published

    for item in sorted(rows, key=priority, reverse=True):
        url = article_key(item.url)
        if not url or url in seen or noise(item.title):
            continue
        if item.source.startswith("wh_"):
            day = item.published.astimezone(NY).date().isoformat()
            theme = _wh_theme(item.title)
            if (day, theme) in white_house:
                continue
            white_house.add((day, theme))
        seen.add(url)
        bucket = buckets.setdefault(item.source, [])
        if len(bucket) < 6:
            bucket.append(item)
    balanced = [item for batch in zip_longest(*buckets.values()) for item in batch if item]
    return sorted(balanced, key=_priority, reverse=True)[:limit]


def hn_original(url: str, deadline: float) -> bytes:
    """Public HTTPS only. Pin the validated peer while keeping TLS hostname verification."""
    target = urlsplit(url)
    host = target.hostname
    if target.scheme != "https" or not host or target.username is not None or target.port not in (None, 443):
        raise rss.SourceError("unsupported original")
    _remaining(deadline)
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    address = ipaddress.ip_address(addresses[0][4][0])
    if not address.is_global or address.is_multicast:
        raise rss.SourceError("non-public original")
    with urllib3.HTTPSConnectionPool(str(address), port=443, server_hostname=host, assert_hostname=host,
                                    cert_reqs="CERT_REQUIRED", timeout=urllib3.Timeout(total=_remaining(deadline))) as client:
        with client.urlopen("GET", target.path + ("?" + target.query if target.query else "") or "/",
                            headers={"Host": host, "User-Agent": _AGENT, "Accept": "text/html"},
                            redirect=False, retries=False, preload_content=False) as reply:
            if reply.status != 200 or "text/html" not in reply.headers.get("Content-Type", "").lower():
                raise rss.SourceError(f"original HTTP {reply.status}")
            return reply.read(256 * 1024)


def _remaining(deadline: float, cap: float = 8.0) -> float:
    remaining = deadline - monotonic()
    if remaining < 0.2:
        raise rss.SourceError("source budget exhausted")
    return min(cap, remaining / 2)


def _get(session: requests.Session, url: str, deadline: float, *, ministry_list: bool = False) -> bytes:
    timeout = _remaining(deadline, 12 if ministry_list else 8)
    # TLS negotiation uses the connect budget, before the first response header arrives.
    connect = min(8 if ministry_list else 4, timeout)
    with session.get(url, stream=True, timeout=(connect, timeout), allow_redirects=False) as response:
        if response.status_code != 200:
            raise rss.SourceError(f"HTTP {response.status_code}")
        buf = bytearray()
        for chunk in response.iter_content(64 * 1024):
            _remaining(deadline)
            if len(buf) + len(chunk) > rss.MAX_BYTES:
                raise rss.SourceError("download size limit reached")
            buf.extend(chunk)
        return bytes(buf)


def _source(key: str, urls: list[str], seen: dict, now: datetime, hours: int,
            deadline: float) -> tuple[list[Item], bool, bool]:
    start = monotonic()
    rows, errors = [], []
    successes = attempts = enriched = 0
    received = False
    with requests.Session() as session:
        session.headers.update({"User-Agent": _AGENT, "Accept": "application/rss+xml,application/xml,"
                                "application/json,text/html;q=0.9,*/*;q=0.5"})
        for url in urls:
            try:
                if key == "hn":
                    hits, problems = hn.fetch(session, {"url": url, "broad": True, "min_points": 250},
                                              now - timedelta(hours=hours), _remaining(deadline), deadline=deadline)
                    errors.extend(problems)
                    rows.extend(Item(key, x.title, x.url, x.published) for x in hits)
                    if problems and not hits:
                        continue
                else:
                    if key in _MINISTRY_LISTS:
                        began = monotonic()
                        try:
                            payload = _get(session, url, deadline, ministry_list=True)
                        finally:
                            LOG.info("wide ministry=%s list_elapsed=%.2fs", key, monotonic() - began)
                    else:
                        payload = _get(session, url, deadline)
                    received = True
                    rows.extend(listing(key, url, payload))
                successes += 1
            except Exception as exc:
                errors.append(rss.failure_reason(exc))
        fresh = select_items(rows, seen, now, hours, [], [])
        labor_filtered = 0
        if key == "ustr":
            before = len(fresh)
            fresh = [item for item in fresh if not _USTR_LABOR.search(item.title)]
            labor_filtered = before - len(fresh)
        candidates = fresh
        if key in _DETAILS:
            candidates = []
            hosts = {urlsplit(url).hostname for url in urls}
            for item in fresh[:10]:
                try:
                    if item.source != "hn" and (urlsplit(item.url).hostname not in hosts
                                                or not item.url.startswith("https://")):
                        raise rss.SourceError("off-site detail")
                    if attempts:
                        sleep(.15)
                    attempts += 1
                    body = (hn_original(item.url, deadline) if key == "hn"
                            else _get(session, item.url, deadline))
                    candidates.append(detail(item, body))
                    enriched += 1
                except Exception as exc:
                    errors.append(rss.failure_reason(exc))
                    if item.summary:
                        candidates.append(item)
                    if monotonic() >= deadline or "HTTP 429" in errors[-1]:
                        break
            candidates = select_items(candidates, seen, now, hours, [], [])
    problems = ", ".join(dict.fromkeys(errors))
    ok = bool(successes) and (not fresh or bool(candidates))
    if key == "ustr":
        # A framework may mention the mechanism without opening a case at a specific plant.
        before = len(candidates)
        candidates = [row for row in candidates if not (
            _USTR_LABOR.search(row.summary) and _USTR_SITE.search(row.title + " " + row.summary)
        )]
        LOG.info("wide USTR labor_filtered=%d", labor_filtered + before - len(candidates))
    LOG.log(logging.WARNING if problems else logging.INFO,
            "wide source=%s lists=%s/%s status=%s rows=%d fresh=%d details=%d/%d eligible=%d elapsed=%.2fs%s",
            key, successes, len(urls), "HTTP 200" if received or successes else "unavailable",
            len(rows), len(fresh),
            enriched, attempts, len(candidates), monotonic() - start, " issues=" + problems if problems else "")
    return candidates, ok, bool(errors)


def fetch(feeds: dict, seen: dict, now: datetime, hours: int) -> Pool:
    """One sequential queue per host. Bound both publisher pressure and total collection time."""
    pool = Pool(total=len(feeds))
    groups: dict[str, list] = {}
    for key, value in feeds.items():
        urls = value if isinstance(value, list) else [value]
        groups.setdefault(urlsplit(urls[0]).hostname, []).append((key, urls))
    deadline = monotonic() + POOL_SECONDS

    def bounded_source(key: str, urls: list[str]) -> tuple[list[Item], bool, bool]:
        # DNS and a trickling response can outlive socket timeouts. Only the host queue
        # consumes results, so a late reader cannot change the pool or delay delivery.
        end = min(deadline, monotonic() + _SOURCE_SECONDS)
        if monotonic() >= end:
            raise TimeoutError
        answer = Future()

        def read():
            try:
                answer.set_result(_source(key, urls, seen, now, hours, end))
            except Exception as exc:
                answer.set_exception(exc)

        Thread(target=read, daemon=True).start()
        result = answer.result(timeout=max(0, end - monotonic()))
        if monotonic() > end:
            raise TimeoutError
        return result

    def collect(group):
        result = []
        for key, urls in group:
            try:
                rows, ok, issues = bounded_source(key, urls)
            except Exception as exc:
                LOG.warning("wide source=%s failure=%s", key, type(exc).__name__)
                rows, ok, issues = [], False, True
            result.append((key, rows, ok, issues))
        return result

    with ThreadPoolExecutor(max_workers=4) as workers:
        for result in workers.map(collect, groups.values()):
            for key, rows, ok, issues in result:
                pool.items.extend(rows)
                pool.ok += int(ok)
                if issues:
                    pool.degraded.append(SOURCES[key][0])
    pool.items = shortlist(pool.items, 52 if hours >= 72 else 40, seen)
    LOG.info("wide coverage=%d/%d lookback=%dh candidates=%d", pool.ok, pool.total, hours, len(pool.items))
    return pool
