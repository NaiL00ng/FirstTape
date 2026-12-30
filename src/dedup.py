"""Use canonical URLs only as comparison keys. Keep original URLs in the report."""
import json
import os
import re
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .models import Item


# Persist only identifiers that distinguish filings, articles and videos. Reject
# unknown parameters (including signed URL variants) rather than guessing which
# future provider-specific names might contain a bearer token.
_IDENTIFIERS = frozenset({
    "id", "v", "articleid", "article_id", "storyid", "announcementid",
    "stockcode", "contid", "cik", "accession_number", "accessionnumber",
    "docid", "newsid", "p", "aid", "itemid", "channel_id", "video_id",
})
_IDENTIFIER_VALUE = re.compile(r"[A-Za-z0-9_-]{1,96}(?:\.[A-Za-z0-9_-]{1,12})?")


def normalize_url(url: str) -> str:
    try:
        parts = urlsplit(url)
        if parts.scheme not in {"http", "https"} or not parts.hostname or parts.username is not None:
            return ""
        host = parts.hostname.lower()
        if ":" in host:
            host = f"[{host}]"
        if parts.port not in (None, 443 if parts.scheme == "https" else 80):
            host += f":{parts.port}"
        query = [(k, v) for k, v in parse_qsl(parts.query, max_num_fields=128)
                 if k.lower() in _IDENTIFIERS and _IDENTIFIER_VALUE.fullmatch(v)]
        return urlunsplit((parts.scheme, host, parts.path or "/", urlencode(sorted(query, key=lambda p: p[0])), ""))
    except ValueError:
        return ""


def _canonical(seen: dict[str, datetime]) -> dict[str, datetime]:
    clean: dict[str, datetime] = {}
    for url, stamp in seen.items():
        key = normalize_url(url)
        if key and (key not in clean or stamp > clean[key]):
            clean[key] = stamp
    return clean


def load_seen(path: Path, now: datetime, days: int) -> dict[str, datetime]:
    if not path.exists():
        return {}
    raw = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict):
        raise ValueError("去重文件必须是 URL 到带时区时间戳的映射")
    cutoff = now - timedelta(days=days)
    seen = {}
    for url, stamp in raw.items():
        date = datetime.fromisoformat(stamp)
        if date.tzinfo is None:
            raise ValueError("去重文件中的时间戳缺少时区")
        if date >= cutoff:
            seen[url] = date
    return _canonical(seen)


def write_seen(path: Path, seen: dict[str, datetime]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile("w", dir=path.parent, delete=False, encoding="utf-8") as out:
        temporary = Path(out.name)
        try:
            json.dump({url: t.isoformat() for url, t in _canonical(seen).items()}, out, sort_keys=True, indent=2)
            out.write("\n")
        except Exception:
            out.close()
            temporary.unlink(missing_ok=True)
            raise
    try:
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def select_items(items: list[Item], seen: dict[str, datetime], now: datetime, hours: int,
                 allow: list[str], exclude: list[str]) -> list[Item]:
    """Official streams qualify by source. Whitelist matches rank candidates within a source tier."""
    def compile_terms(terms: list[str]) -> re.Pattern | None:
        if not terms:
            return None
        return re.compile(r"(?<![a-z0-9])(?:" + "|".join(map(re.escape, terms)) + r")(?![a-z0-9])", re.I)

    positive, negative = compile_terms(allow), compile_terms(exclude)
    cutoff = now - timedelta(hours=hours)
    unique: dict[str, tuple[tuple[int, int, datetime], Item]] = {}
    for item in items:
        if item.published.tzinfo is None or item.published > now:
            continue
        # Date-only publications represent a local calendar day, including its evening.
        if item.date_only and item.published + timedelta(days=1) <= cutoff:
            continue
        if not item.date_only and item.published < cutoff:
            continue
        key = normalize_url(item.url)
        text = f"{item.title} {item.summary}"
        if not key or key in seen or (negative and negative.search(text)):
            continue
        score = (item.priority, len(set(m.casefold() for m in positive.findall(text))) if positive else 0,
                 item.published)
        if key not in unique or score > unique[key][0]:
            unique[key] = score, item
    return [item for _, item in sorted(unique.values(), key=lambda pair: pair[0], reverse=True)]
