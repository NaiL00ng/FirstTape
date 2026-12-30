"""Configuration shared by local runs and GitHub Actions."""
from dataclasses import dataclass, field
from math import isfinite
import os
from pathlib import Path
import re
from urllib.parse import urlsplit
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml
from dotenv import load_dotenv

from .endpoints import require_official
from .language import resolve_language

ROOT = Path(__file__).resolve().parents[1]
ENV_KEYS = (
    "US_BRIEF_LANGUAGE", "CN_BRIEF_LANGUAGE",
    "FRED_API_KEY", "SEC_USER_AGENT", "LLM_PROVIDER", "LLM_API_KEY", "LLM_MODEL",
    "LLM_BASE_URL", "DAILY_REASONING_EFFORT", "SMTP_HOST", "SMTP_PORT", "SMTP_USER", "SMTP_PASSWORD",
    "EMAIL_TO", "EMAIL_FROM", "RESEND_API_KEY", "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID", "DISCORD_WEBHOOK_URL", "RESEND_FROM", "RESEND_TO",
)


@dataclass
class Settings:
    data: dict
    env: dict[str, str] = field(repr=False)


def _url(value: object) -> bool:
    parts = urlsplit(str(value))
    return parts.scheme == "https" and bool(parts.hostname) and not parts.username


def _validate_cn(cfg: dict) -> None:
    macro = cfg.get("cn_macro")
    macro_keys = ("fdr_url", "fdr_history_url", "ccpr_url", "ccpr_history_url", "omo_url", "cgb_url")
    if not isinstance(macro, dict) or not all(_url(macro.get(key)) for key in macro_keys):
        raise ValueError("请检查 cn_macro 中的 HTTPS 数据接口")
    for venue, width in (("cninfo", 6), ("hkex", 5)):
        data = cfg.get("disclosures", {}).get(venue, {})
        if not isinstance(data, dict) or not _url(data.get("url")) or not isinstance(data.get("companies"), list):
            raise ValueError(f"请检查 disclosures.{venue} 的接口和公司列表")
        for company in data["companies"]:
            if not isinstance(company, dict):
                raise ValueError(f"{venue}.companies 须包含 code 和名称")
            code = company.get("code")
            if not isinstance(code, str) or not re.fullmatch(rf"[0-9]{{{width}}}", code):
                raise ValueError(f"{venue}.code 须为带引号的 {width} 位 ASCII 数字字符串")
            if not isinstance(company.get("name"), str) or not company["name"].strip():
                raise ValueError(f"{venue} 公司缺少名称")
            if venue == "cninfo":
                org = company.get("org_id")
                if (company.get("exchange") not in ("sse", "szse") or not isinstance(org, str)
                        or not re.fullmatch(r"[A-Za-z0-9]+", org)):
                    raise ValueError("cninfo 公司须配置交易所及官方 org_id")
            elif not re.fullmatch(r"[0-9]+", str(company.get("stock_id", ""))):
                raise ValueError("hkex 公司须配置官方 stock_id")
    feeds = cfg.get("cn_official")
    if not isinstance(feeds, list) or not all(
        isinstance(f, dict) and f.get("kind") in ("pbc", "csrc", "nbs") and f.get("name")
        and _url(f.get("url")) and type(f.get("priority")) is int for f in feeds
    ):
        raise ValueError("请检查 cn_official 来源配置")


def _validate_us(cfg: dict) -> None:
    for name in ("fred", "sec"):
        if not isinstance(cfg.get(name), dict) or not _url(cfg[name].get("url")):
            raise ValueError(f"{name}.url 须为 HTTPS 地址")
        require_official(name, cfg[name]["url"])
    for section, key, fields in (
        ("fred", "series", ("id", "name", "unit", "frequency")),
        ("sec", "companies", ("cik", "ticker")),
    ):
        rows = cfg.get(section, {}).get(key)
        if not isinstance(rows, list) or not all(isinstance(row, dict) and all(f in row for f in fields) for row in rows):
            raise ValueError(f"请检查 {section}.{key} 的字段")
    for company in cfg["sec"]["companies"]:
        cik = company["cik"]
        if not isinstance(cik, str) or not re.fullmatch(r"[0-9]{1,10}", cik) or int(cik) == 0:
            raise ValueError("sec.companies 的 cik 须为带引号的 1 至 10 位 ASCII 数字字符串，且大于零")
    for series in cfg["fred"]["series"]:
        scale = series.get("scale", 1)
        if type(scale) not in (int, float) or scale <= 0 or (isinstance(scale, float) and not isfinite(scale)):
            raise ValueError("fred.series 的 scale 须为有限正数")
        if "decimals" in series and (type(series["decimals"]) is not int or series["decimals"] < 0):
            raise ValueError("fred.series 的 decimals 须为非负整数")
    if not isinstance(cfg["sec"].get("forms"), list) or not set(cfg["sec"]["forms"]).issubset({"8-K", "10-Q", "10-K", "4"}):
        raise ValueError("sec.forms 仅支持 8-K、10-Q、10-K、4")


def load_settings(path: Path = ROOT / "config.yaml") -> Settings:
    load_dotenv(path.parent / ".env", override=False)
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(cfg, dict):
        raise ValueError("config.yaml 顶层须为键值映射")
    cfg.setdefault("lookback_hours", 26)
    cfg.setdefault("monday_lookback_hours", cfg["lookback_hours"])
    for key in ("lookback_hours", "monday_lookback_hours", "retention_days", "timeout_seconds"):
        if type(cfg.get(key)) is not int or cfg[key] < 1:
            raise ValueError(f"{key} 须为正整数")
    try:
        ZoneInfo(cfg.setdefault("schedule_timezone", "America/New_York"))
    except (TypeError, ValueError, ZoneInfoNotFoundError) as exc:
        raise ValueError("schedule_timezone 须为有效的 IANA 时区，如 America/New_York") from exc
    agent = cfg.get("user_agent")
    if not isinstance(agent, str) or not agent.strip() or not agent.isascii() or not agent.isprintable():
        raise ValueError("user_agent 须为可打印 ASCII 文本")
    for key in ("allow", "exclude"):
        terms = cfg.get("keywords", {}).get(key)
        if not isinstance(terms, list) or not all(isinstance(s, str) and s.strip() for s in terms):
            raise ValueError(f"keywords.{key} 须为词语列表")
    cfg.setdefault("market", "us")
    if cfg["market"] not in ("us", "cn"):
        raise ValueError("market 须为 us 或 cn")
    cn = cfg["market"] == "cn"
    key = "CN_BRIEF_LANGUAGE" if cn else "US_BRIEF_LANGUAGE"
    cfg["language"] = resolve_language(key, cfg.get(key, "Mandarin"), os.environ)
    if cfg["language"] == "English":
        from .daily_en import TITLES
        cfg["brief_title"] = TITLES[cfg["market"]]
    cfg.setdefault("brief_title", "每日一手投研早报（A股）" if cn else "每日一手投研早报")
    title = cfg["brief_title"]
    if not isinstance(title, str) or not title.strip() or not title.isprintable():
        raise ValueError("brief_title 须为单行非空文本")
    cfg.setdefault("state_file", "state/seen_urls_cn.json" if cn else "state/seen_urls.json")
    state = cfg["state_file"]
    if not isinstance(state, str) or not state.strip():
        raise ValueError("state_file 须为文件路径")
    if cn:
        if Path(state).resolve() == Path("state/seen_urls.json").resolve():
            raise ValueError("中国市场须使用独立的 state_file")
        _validate_cn(cfg)
    else:
        _validate_us(cfg)
    hn = cfg.get("hn", {})
    if not isinstance(hn, dict) or not isinstance(hn.get("enabled", True), bool):
        raise ValueError("hn.enabled 须为 true 或 false")
    if hn.get("enabled", True) and (not _url(hn.get("url")) or
            type(hn.get("min_points")) is not int or hn["min_points"] < 0):
        raise ValueError("HN 须提供 HTTPS url 与非负整数 min_points")
    feeds = cfg.get("rss", {}).get("feeds")
    if not isinstance(feeds, list) or not all(
        isinstance(row, dict) and all(f in row for f in ("name", "url", "kind", "priority", "group"))
        for row in feeds
    ):
        raise ValueError("请检查 rss.feeds 的字段")
    if any(not _url(row["url"]) or type(row["priority"]) is not int for row in cfg["rss"]["feeds"]):
        raise ValueError("RSS 来源须包含 HTTPS 地址和整数 priority")
    if not isinstance(cfg["rss"].get("exclude_youtube_shorts", True), bool):
        raise ValueError("rss.exclude_youtube_shorts 须为 true 或 false")
    if "p2" in cfg:  # Accept a V3 source config without creating a second pool.
        if "broad" in cfg:
            raise ValueError("广域来源只需配置 broad，请移除旧 p2 键")
        cfg["broad"] = cfg.pop("p2")
    if "broad" in cfg:
        from .fetchers.broad import SOURCES
        if not isinstance(cfg["broad"], dict):
            raise ValueError("broad 须为来源到 HTTPS 地址的映射")
        for source, value in cfg["broad"].items():
            urls = value if isinstance(value, list) else [value]
            if source not in SOURCES or not urls or not all(isinstance(u, str) and _url(u) for u in urls):
                raise ValueError("请核对 broad 来源标识与 HTTPS 地址")
    env = {k: os.getenv(k, "").strip() for k in ENV_KEYS}
    env[key] = cfg["language"]
    env["LLM_PROVIDER"] = env["LLM_PROVIDER"].lower() or "openai"
    if env["LLM_PROVIDER"] not in {"openai", "gemini", "anthropic"}:
        raise ValueError("LLM_PROVIDER 可选 openai、gemini、anthropic")
    env["DAILY_REASONING_EFFORT"] = env["DAILY_REASONING_EFFORT"] or "medium"
    if env["DAILY_REASONING_EFFORT"] not in {"low", "medium", "high"}:
        raise ValueError("DAILY_REASONING_EFFORT 可选 low、medium、high")
    return Settings(cfg, env)
