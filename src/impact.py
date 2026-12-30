"""One daily edition, ranked by market impact after both editors have returned."""
from collections import Counter
from dataclasses import dataclass
import re
import unicodedata
from urllib.parse import parse_qsl, urlencode, urlsplit

from . import daily_en
from .dedup import normalize_url

HEADINGS = {"L1": "【L1 系统冲击与风控】", "L2": "【L2 基本面与产业修正】", "L3": "【L3 前瞻信号与观察】"}
LIMITS = {"L1": 4, "L2": 6, "L3": 8}
TOTAL = 15
_CORE_NAMES = {"国家统计局最新发布": "国家统计局", "中国人民银行新闻": "中国人民银行", "中国证监会要闻": "中国证监会"}
NO_NEWS = "今日无重大系统或产业变动。"
AUTHORITY = {"官方": 3, "通讯社": 2, "综合财经": 1, "科技媒": 1, "独立研究": 1, "原文": 1, "HN线索": 0}


def article_key(url: str) -> str:
    """Ignore BBC channel tracking for comparisons only. Keep the exact evidence URL."""
    key = normalize_url(url)
    parts = urlsplit(key)
    if parts.hostname in {"www.bbc.com", "www.bbc.co.uk", "bbc.com", "bbc.co.uk"}:
        params = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True)
                  if k.lower() not in {"at_medium", "at_campaign"}]
        key = parts._replace(netloc="www.bbc.com", query=urlencode(params)).geturl()
    return key


def fingerprint(value: str) -> str:
    return re.sub(r"[\W_]+", "", unicodedata.normalize("NFKC", value).casefold())


@dataclass(frozen=True, slots=True)
class Story:
    tier: str
    title: str
    facts: str
    impact: str
    url: str
    category: str = ""
    source: str = ""
    badge: str = "原文"
    subject: str = ""
    entity: str = ""
    event: str = ""
    publisher: str = ""
    wide: bool = False
    same_event_urls: tuple[str, ...] = ()

    def reference(self) -> dict[str, str]:
        return {k: getattr(self, k) for k in ("title", "subject", "facts", "url", "entity", "event", "badge")}

    def block(self, language: str = "Mandarin") -> str:
        category, source = self.category, self.source
        if not self.wide and self.tier != "L3":
            category, source = "核心追踪", _CORE_NAMES.get(source, source)
        if language == "English":
            if not self.wide and self.tier != "L3":
                category = "Core Watch"
            label = f"{category} · [{daily_en.BADGES[self.badge]}] {daily_en.source(source)}"
            if self.tier == "L3":
                return f"{label}\n{self.title}\n{self.facts}\n↗ {self.url}"
            values = (self.title, self.facts, self.impact, self.url)
            return "\n".join([label, *(k + v for k, v in zip(daily_en.FIELDS, values))])
        label = f"{category} · [{self.badge}] {source}".rstrip()
        if self.tier == "L3":
            return f"{label}\n{self.title}\n{self.facts}\n↗ {self.url}"
        return (f"{label}\n标题：{self.title}\n事实与数据：{self.facts}\n"
                f"潜在传导：{self.impact}\n原文：{self.url}")


def _events(stories: list[Story]) -> list[list[Story]]:
    """Cluster exact event keys and URL aliases, keeping the best complete, verified story."""
    groups: list[tuple[set[str], list[Story]]] = []
    for row in stories:
        keys = {"url:" + article_key(u) for u in (row.url, *row.same_event_urls)}
        keys.update("text:" + token for s in (row.title, row.subject) if (token := fingerprint(s)))
        if event := fingerprint(row.event):
            keys.add("event:" + event)
        members = [row]
        for i in range(len(groups) - 1, -1, -1):
            group_keys, group = groups[i]
            if keys & group_keys:
                groups.pop(i)
                keys.update(group_keys)
                members.extend(group)
        groups.append((keys, members))
    # A quota may block the best source. Keep the next complete story as a fallback.
    return [sorted(reversed(group), key=lambda r: (-AUTHORITY[r.badge], r.wide)) for _, group in groups]


def select_stories(stories: list[Story]) -> list[Story]:
    """Apply publication ceilings in tier order. A wide L1 can displace a lower-tier story."""
    chosen = []
    order = {row: i for i, row in enumerate(stories)}
    pending = _events(stories)
    levels: Counter[str] = Counter()
    publishers: Counter[str] = Counter()
    entities: set[str] = set()
    wide_l1 = 0
    while pending and len(chosen) < TOTAL:
        event = min(pending, key=lambda group: (group[0].tier, order[group[0]]))
        pending.remove(event)
        row = event.pop(0)
        entity = fingerprint(row.entity)
        blocked = levels[row.tier] >= LIMITS[row.tier] or (row.wide and (
            (row.tier == "L1" and wide_l1 >= 2) or entity in entities
            or publishers[row.publisher] >= (1 if row.badge == "HN线索" else 2)
        ))
        if blocked:
            if event:
                pending.append(event)
            continue
        if row.wide:
            publishers[row.publisher] += 1
            entities.add(entity)
            wide_l1 += int(row.tier == "L1")
        chosen.append(row)
        levels[row.tier] += 1
    return sorted(chosen, key=lambda r: r.tier)


def render_stories(chosen: list[Story], language: str = "Mandarin") -> tuple[str, list[str]]:
    headings, empty = (daily_en.HEADINGS, daily_en.EMPTY) if language == "English" else (HEADINGS, NO_NEWS)
    sections = [] if any(r.tier in ("L1", "L2") for r in chosen) else [empty]
    urls = []
    for tier, heading in headings.items():
        group = [row for row in chosen if row.tier == tier]
        if group:
            sections.extend([heading, *(row.block(language) for row in group)])
            urls.extend(row.url for row in group)
    return "\n\n".join(sections), urls
