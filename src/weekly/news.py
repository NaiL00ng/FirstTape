"""A separate seven-day edition. Read publisher feeds, never the daily ledgers."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from decimal import Decimal, ROUND_HALF_UP
from itertools import zip_longest
import json
import os
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
import feedparser
import requests
import yaml

from src.config import ROOT
from src.dedup import normalize_url
from src.endpoints import require_official
from src.fetchers import cn_official, rss
from src.models import Item


BUCKETS = {
    "宏观与央行": ("Fed", "ECB", "BEA", "BIS"),
    "美股与科技算力": ("OpenAI", "NVIDIA", "Anthropic", "Cloudflare"),
    "中国与港股政策与产业": ("人民银行", "国家统计局", "证监会", "香港金管局"),
    "债市、汇率与大宗商品": ("EIA", "TreasuryDirect", "CFTC"),
    "地缘、监管与市场异动快讯": ("美国财政部", "SEC"),
}
DEPTH = ("SemiAnalysis", "Brad Setser (CFR)", "Pekingnology", "Fedguy", "SpotGamma")
DEPTH_LIMIT = 3
AUCTION_LIMIT = 2
NY = ZoneInfo("America/New_York")

# Match specific types of release, not all sanctions, payment or enforcement news.
_NOISE = re.compile(
    r"\b(?:mark your calendars?|save the date|register (?:now|today)|invitation to|upcoming webinar)\b"
    r"|会议预告|活动预告|报名通知"
    r"|\b(?:drug traffick\w*|narcotics traffick\w*|drug cartel\w*)\b|缉毒|贩毒"
    r"|\b(?:OFAC|Treasury)\b.*\b(?:cartel|fentanyl trafficker|criminal network|money launderer|gang leader)s?\b"
    r"|(?:enforcement action|bars?|prohibits?|fines?).{0,50}former .{0,50}(?:employee|bank|executive|officer)"
    r"|(?:former|ex-).{0,35}bank.{0,35}(?:barred|banned|prohibited)|银行前.{0,8}(?:禁业|禁止从业)"
    r"|SEC charges (?:an? )?(?:investment adviser|individual|former employee)\b"
    r"|(?:支付卡|信用卡|[储儲]值支付工具|零售支付).{0,30}(?:[统統][计計]资?料?|月[报報]|季[报報])"
    r"|(?:monthly|quarterly|statistics).{0,40}(?:credit cards?|payment cards?|stored value facilities|retail payments)"
    r"|(?:credit cards?|payment cards?|stored value facilities|retail payments).{0,40}statistics"
    r"|^How we (?:built|designed) .{0,40}\bUI\b|^(?:Observing|Debugging|Troubleshooting) (?:BGP|DNS|RPKI)\b",
    re.I,
)
# Exclude greeting cards and publisher retrospectives, not year-end market research.
_PUBLISHER = r"(?:CCG|CFR|SemiAnalysis|Pekingnology|Fedguy|SpotGamma)"
_DEPTH_PROMO = re.compile(
    r"\b(?:season['’‘]?s greetings|holiday greetings|happy (?:holidays|new year|lunar new year)"
    r"|merry christmas|(?:christmas|new year|holiday|year[-– ]end) (?:message|wishes|greetings)"
    r"|(?:annual|year[-– ]end) letter to (?:our )?(?:readers|subscribers|supporters))\b"
    rf"|\b(?:our|{_PUBLISHER})(?:['’]s)?\s+"
    r"(?:20\d{2}\s+)?(?:year in review|annual (?:highlights|report)|impact report|wrapped)\b"
    rf"|\byear in review (?:at|from) {_PUBLISHER}\b|{_PUBLISHER}\s*年度(?:工作回顾|大事记)"
    r"|(?:新年|新春|春节|元旦|圣诞节?|年末|年终|岁末)(?:贺词|致辞|寄语|祝福|快乐|问候)|年度宣传(?:片|稿)",
    re.I,
)
_COUPON = re.compile(r"\b(?:notes?|bonds?|TIPS|FRN)\b", re.I)
_MARKET = re.compile(
    r"\b(?:inflation|rates?|liquidity|reserves?|treasur\w*|yields?|gdp|monetary|capital|credit|wages?"
    r"|AI|GPU|chips?|semiconductors?|compute|capex|energy|oil|gas|nuclear|trade|tariffs?|exports?"
    r"|regulations?|rules?|cross-border|sanctions?|IPO|equity|funding|bonds?|gamma|options?|drug pric\w*)\b"
    r"|货币|通胀|利率|流动性|准备金|宏观|国债|汇率|资本|信贷|监管|跨境|关税|工业|能源|算力|芯片|人工智能",
    re.I,
)


def _priority(item: Item) -> int:
    if item.source == "TreasuryDirect":
        return 2 if _COUPON.search(item.title) else 1
    if _MARKET.search(item.title):
        return 2
    return int(bool(_MARKET.search(item.summary[:600])))


def market_candidates(items: list[Item]) -> list[Item]:
    """Prioritize title evidence, then excerpts, preserving recency within each rank."""
    eligible = (i for i in items if not _NOISE.search(i.title)
                and not (i.source in DEPTH and _DEPTH_PROMO.search(i.title)))
    return sorted(eligible, key=lambda i: (_priority(i), i.published), reverse=True)


# Short display names also keep the tables legible. Reuse the daily URLs/adapters.
DAILY = {
    "Fed": "Federal Reserve press releases",
    "美国财政部": "U.S. Treasury press releases",
    "EIA": "EIA Today in Energy",
    "Cloudflare": "Cloudflare Blog",
    "Anthropic": "Anthropic News",
    "OpenAI": "OpenAI News",
    "人民银行": "中国人民银行新闻",
    "证监会": "中国证监会要闻",
    "国家统计局": "国家统计局最新发布",
    "SemiAnalysis": "SemiAnalysis",
    "Brad Setser (CFR)": "Brad Setser (CFR Follow the Money)",
    "Pekingnology": "Pekingnology",
    "Fedguy": "Joseph Wang (YouTube)",
    "SpotGamma": "SpotGamma (YouTube)",
}
EXTRA = {
    "ECB": "https://www.ecb.europa.eu/rss/press.html",
    "BEA": "https://apps.bea.gov/rss/rss.xml",
    "BIS": "https://www.bis.org/doclist/all_pressrels.rss",
    "NVIDIA": "https://blogs.nvidia.com/feed/",
    "香港金管局": "https://api.hkma.gov.hk/public/press-releases?lang=sc",
    "TreasuryDirect": "https://www.treasurydirect.gov/TA_WS/securities/auctioned/rss",
    "CFTC": "https://www.cftc.gov/RSS/RSSGP/rssgp.xml",
    "SEC": "https://www.sec.gov/news/pressreleases.rss",
}


def _hkma(body: bytes) -> list[Item]:
    rows = json.loads(body)["result"]["records"]
    items = []
    for row in rows:
        try:
            stamp = datetime.strptime(row["date"], "%Y-%m-%d").replace(tzinfo=cn_official.SHANGHAI)
            if row["link"].startswith("https://www.hkma.gov.hk/") and row["title"].strip():
                items.append(Item("香港金管局", row["title"], row["link"], stamp, date_only=True))
        except (AttributeError, KeyError, TypeError, ValueError):
            continue
    if rows and not items:
        raise rss.SourceError("no valid HKMA releases")
    return items


def _auctions(body: bytes) -> list[Item]:
    # The RSS <link> is identical for every auction. Each description links its own PDF.
    items = []
    for entry in feedparser.parse(body).entries:
        soup = BeautifulSoup(entry.get("summary", ""), "html.parser")
        pdf = soup.select_one('a[href^="https://www.treasurydirect.gov/"][href$=".pdf"]')
        if not pdf or not entry.get("published_parsed") or not entry.get("title"):
            continue
        url = pdf["href"]
        for link in soup.select("a"):
            link.decompose()
        stamp = datetime(*entry.published_parsed[:6], tzinfo=UTC)
        summary = soup.get_text(" ", strip=True).split(" CUSIP:")[0].rstrip(" |")
        items.append(Item("TreasuryDirect", entry.title, url, stamp, summary))
    if not items:
        raise rss.SourceError("no dated Treasury auction PDFs")
    return items


def _fetch(session: requests.Session, feed: dict) -> tuple[list[Item], list[str]]:
    name = feed["name"]
    if not feed.get("enabled", True) or not feed.get("url"):
        raise rss.SourceError("来源缺失或已停用")
    if name == "香港金管局":
        return _hkma(rss.read_bytes(session, feed["url"], 12)), []
    if name == "TreasuryDirect":
        session.headers["Accept"] = "application/rss+xml, application/xml, text/xml"
        return _auctions(rss.read_bytes(session, feed["url"], 12)), []
    if feed.get("kind") in {"csrc", "pbc", "nbs"}:
        return cn_official.fetch(session, [feed], 12)
    return rss.fetch(session, {"feeds": [feed]}, 12)


# Only visit known publishers, with no redirects. Never fetch an arbitrary feed URL.
ARTICLE = {
    "www.pbc.gov.cn": "#zoom p",
    "www.stats.gov.cn": ".txt-content p",
    "www.hkma.gov.hk": ".template-content-area p",
    "home.treasury.gov": "main .field--name-body p",
    "www.cfr.org": ".rich-text p",
    "www.pekingnology.com": "article .body.markup p",
    "newsletter.semianalysis.com": "article .body.markup p",
    "www.federalreserve.gov": "#article p:not(.article__time):not(.releaseTime)",
    "www.ecb.europa.eu": "main .section p",
    "www.cftc.gov": ".press-release .field--name-body p",
}


def _plain(value: str, limit: int) -> str:
    if "<" in value:
        value = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
    clean = " ".join(value.split())
    return clean if len(clean) <= limit else clean[:limit - 1] + "…"


# Large, explicit US dollar amounts only. Never treat e.g. HK$, C$ or a price as a total.
_NUMBER = r"(?:\d{1,3}(?:,\d{3}){1,6}|\d{1,20})(?:\.\d{1,12})?"
_NON_US_DOLLAR = r"(?<![a-z])(?:(?:HKD?|CAD|AUD|NZD?|SGD?|TWD?|RMB|CNY)\s*|[ACS])\$"
_SCALE = r"(?:trillion|billion|million|thousand|bn|mn|[bmtk])(?![a-z])|万亿|十亿|百万|亿|万"
_USD = re.compile(
    rf"(?P<foreign>{_NON_US_DOLLAR})|(?P<sign>[-+−]?)(?<![A-Za-z])"
    rf"(?:US\$|USD\s*\$?|\$)\s*(?P<inner>[-+−]?)(?P<amount>{_NUMBER})(?!\d|[.,]\d)"
    rf"(?:\s*(?P<scale>{_SCALE}))?(?:\s*美元)?"
    rf"|(?<!\d)(?P<value>{_NUMBER})\s*(?P<unit>{_SCALE})?\s*(?:美元|USD\b|U\.?S\.? dollars?\b)",
    re.I,
)
_MULTIPLIER = {s: 10**n for n, names in (
    (3, ("thousand", "k")), (4, ("万",)), (6, ("million", "mn", "m", "百万")), (8, ("亿",)),
    (9, ("billion", "bn", "b", "十亿")), (12, ("trillion", "t", "万亿"))) for s in names}


def normalize_usd(text: str) -> str:
    """Express USD 100 million and above in 亿美元, without changing the archive."""
    def convert(match: re.Match) -> str:
        if match["foreign"]:
            return match[0]
        sign = match["sign"] or match["inner"] or ""
        scale = (match["scale"] or match["unit"] or "").lower()
        number = Decimal((match["amount"] or match["value"]).replace(",", ""))
        amount = number * _MULTIPLIER.get(scale, 1) / 100_000_000
        if amount < 1:
            return match[0]
        rounded = amount.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
        approx = "约" if rounded != amount and not text[:match.start()].rstrip().endswith(("约", "约为", "约合", "近")) else ""
        return f"{approx}{sign}{rounded:,.1f} 亿美元"

    return _USD.sub(convert, text)


TITLE_STOPS = "，。、；：,.;:!?！？"


def unescape_dollars(text: str) -> str:
    return re.sub(r"\\+\$", "$", text)


def clean_title(title: str) -> str:
    """Keep percentages and closing punctuation. Never strip control characters."""
    return unescape_dollars(title).rstrip(TITLE_STOPS + " 　")


def _summary(item: Item, agent: str) -> str:
    limit = 1200 if item.source in DEPTH else 600
    summary = _plain(item.summary, limit)
    if item.source in ("Fedguy", "SpotGamma"):
        summary = re.split(r"\s+(?:Start SpotGamma|Try SpotGamma|###|https?://)", summary, 1,
                           flags=re.I)[0].strip()
    parts = urlsplit(item.url)
    if parts.scheme != "https" or parts.netloc not in ARTICLE:
        return summary
    try:
        with requests.Session() as session:
            session.headers["User-Agent"] = agent
            session.max_redirects = 0
            body = rss.read_bytes(session, item.url, 6, limit=2 * 1024 * 1024)
        soup = BeautifulSoup(body, "html.parser", from_encoding="utf-8")
        sep = "" if item.source in BUCKETS["中国与港股政策与产业"] else " "
        text = " ".join(p.get_text(sep, strip=True) for p in soup.select(ARTICLE[parts.netloc]))
        meta = soup.select_one('meta[name="description"][content]')
        if not text and meta:
            text = meta["content"]
        return _plain(text, limit) or summary
    except (requests.RequestException, ValueError, TypeError):
        return summary


def load_news(as_of: datetime, seen: set[str]) -> dict:
    """Coverage counts precede deduplication. None indicates a failed feed, 0 a quiet week."""
    if as_of.utcoffset() is None:
        raise ValueError("weekly news requires a timezone-aware as_of")
    window_end = as_of.astimezone(UTC)
    window_start = window_end - timedelta(days=7)
    issue_day = window_end.astimezone(NY).date()
    us, cn = [yaml.safe_load((ROOT / file).read_text("utf-8"))
              for file in ("config.yaml", "config.cn.yaml")]
    agent = cn["user_agent"]
    daily = {f["name"]: f for f in cn["rss"]["feeds"] + us["rss"]["feeds"] + cn["cn_official"]}
    feeds = [{**daily.get(key, {}), "name": name} for name, key in DAILY.items()]
    feeds.extend({"name": name, "url": url} for name, url in EXTRA.items())

    def in_window(item: Item) -> bool:
        # Shanghai Monday midnight can precede the NY Sunday cutoff. Date-only notices
        # belong to one Mon–Sun issue, not to a synthetic instant in the preceding week.
        printed = item.published.date()
        if item.published > window_end or printed > issue_day:
            return False
        if item.date_only:
            return printed > issue_day - timedelta(days=7)
        return item.published >= window_start

    def recent(feed: dict) -> tuple[list[Item] | None, list[str]]:
        try:
            with requests.Session() as session:
                session.headers["User-Agent"] = agent
                if feed["name"] == "SEC" and (ua := os.getenv("SEC_USER_AGENT", "").strip()):
                    require_official("sec", feed["url"])
                    # This session is scoped to this feed only. Reject cross-host and local redirects.
                    session.max_redirects = 0
                    session.headers["User-Agent"] = ua
                rows, warnings = _fetch(session, feed)
            if warnings and not rows:
                return None, warnings
            if rows and (latest := max(i.published for i in rows)) < as_of - timedelta(days=60):
                warnings.append(f"{feed['name']} 最近更新于 {latest.date()}，来源可能停更")
            current = [i for i in rows if in_window(i) and normalize_url(i.url)]
            return current, warnings
        except Exception as exc:  # Bound one publisher's failure to its own coverage entry.
            return None, [f"{feed['name']}: {rss.failure_reason(exc)}"]

    coverage, sources, warnings = {}, {}, []
    with ThreadPoolExecutor(max_workers=5) as pool:
        for feed, (batch, issues) in zip(feeds, pool.map(recent, feeds)):
            name = feed["name"]
            coverage[name] = None if batch is None else len(batch)
            sources[name] = market_candidates(batch or [])
            warnings.extend(issues)

    taken = set(seen)
    chosen = []

    def select(names: tuple[str, ...], limit: int) -> list[dict]:
        # A stable sort keeps publisher rotation within each relevance tier.
        batches = zip_longest(*(sources[n] for n in names))
        candidates = (item for batch in batches for item in batch if item is not None)
        result = []
        auctions = 0
        for item in sorted(candidates, key=_priority, reverse=True):
            if (key := normalize_url(item.url)) in taken:
                continue
            if item.source == "TreasuryDirect":
                if auctions >= AUCTION_LIMIT:
                    continue
                auctions += 1
            taken.add(key)
            entry = {"id": f"n{len(chosen) + 1}", "source": item.source,
                     "date": item.published.date().isoformat(), "url": item.url,
                     "title": _plain(unescape_dollars(item.title), 240)}
            result.append(entry)
            chosen.append((item, entry))
            if len(result) == limit:
                break
        return result

    groups = [{"name": name, "items": select(names, 6)} for name, names in BUCKETS.items()]
    depth = []
    for name in DEPTH:
        items = select((name,), DEPTH_LIMIT)
        status = "ok"
        if coverage[name] is None:
            status = "failed"
        elif coverage[name] and not items:
            status = "seen" if sources[name] else "filtered"
        depth.append({"name": name, "items": items, "status": status})
    with ThreadPoolExecutor(max_workers=5) as pool:
        excerpts = pool.map(lambda pair: _summary(pair[0], agent), chosen)
        for (item, entry), summary in zip(chosen, excerpts):
            entry["summary"] = summary
            if not summary:
                warnings.append(f"{item.source} {entry['id']} 仅有标题")
    return {"news": groups, "depth": depth, "coverage": coverage, "warnings": warnings}
