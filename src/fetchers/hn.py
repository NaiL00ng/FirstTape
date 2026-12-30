"""Discover primary links via Hacker News' public Algolia index."""

import json
import logging
import re
from time import monotonic
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlsplit

import requests

from src.fetchers.rss import SourceError, failure_reason, http_url, read_bytes
from src.models import Item


LOG = logging.getLogger(__name__)
MAX_PAGES = 10


def fetch(session: requests.Session, cfg: dict[str, Any], since: datetime,
          timeout: float, *, deadline: float | None = None) -> tuple[list[Item], list[str]]:
    if not cfg.get("enabled", True):
        return [], []
    words = [re.escape(word.strip()) for word in cfg.get("keywords", []) if word.strip()]
    broad = cfg.get("broad", False)
    if not broad and not words:
        return [], ["Hacker News: keyword allowlist is empty"]
    pattern = re.compile(r"(?<!\w)(?:" + "|".join(words) + r")(?!\w)", re.IGNORECASE)
    minimum = cfg.get("min_points", 250 if broad else 200)
    start = int(since.timestamp())
    end = int(datetime.now(timezone.utc).timestamp())
    comparison = ">=" if broad else ">"
    filters = f"points{comparison}{minimum},created_at_i>={start},created_at_i<={end}"
    items = []
    warnings = []
    seen = set()
    for page in range(MAX_PAGES):
        params = {"tags": "story", "numericFilters": filters, "hitsPerPage": 100, "page": page}
        try:
            if deadline is not None:
                timeout = min(timeout, (deadline - monotonic()) / 2)
                if timeout < 0.1:
                    raise SourceError("source budget exhausted")
            body = read_bytes(session, cfg["url"], timeout, params=params, limit=2 * 1024 * 1024)
            data = json.loads(body)
            if (not isinstance(data, dict) or not isinstance(data.get("hits"), list)
                    or not isinstance(data.get("nbPages"), int) or data.get("page") != page):
                raise SourceError("unexpected search response")
        except (requests.RequestException, ValueError) as error:
            warnings.append(f"Hacker News: {failure_reason(error)}")
            break
        for hit in data["hits"]:
            if not isinstance(hit, dict):
                continue
            title, url = hit.get("title"), hit.get("url")
            points, stamp = hit.get("points"), hit.get("created_at_i")
            if (type(points) is not int or (points < minimum if broad else points <= minimum)
                    or type(stamp) is not int
                    or not start <= stamp <= end or not isinstance(title, str) or not title.strip()
                    or not http_url(url) or urlsplit(url).hostname == "news.ycombinator.com"
                    or url in seen):
                continue
            if not broad and not pattern.search(f"{title} {hit.get('story_text') or ''}"):
                continue
            seen.add(url)
            items.append(Item(source="Hacker News", title=title.strip()[:600], url=url,
                              published=datetime.fromtimestamp(stamp, tz=timezone.utc),
                              summary="" if broad else f"Submitted to Hacker News, {points} points.", priority=10))
        if page + 1 >= data["nbPages"]:
            break
    else:
        warnings.append("Hacker News: search page limit reached")
    LOG.info("Hacker News: %d qualifying linked stories", len(items))
    return items, warnings
