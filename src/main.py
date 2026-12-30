"""Collect, edit, deliver, and only then checkpoint published links."""
import argparse
import logging
import os
import sys
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic
from typing import TypeVar
from zoneinfo import ZoneInfo

import requests
import yaml

from . import daily_en
from .config import Settings, load_settings
from .language import CJK
from .dedup import load_seen, normalize_url, select_items, write_seen
from .email_render import render_email
from .fetchers import broad, cn_disclosures, cn_macro, cn_official, fred, hn, rss, sec
from .late_notice import delivery_window
from .impact import Story, render_stories, select_stories
from .models import Item
from .notifier import NotificationError, deliver, enabled_channels, send_test_email
from .summarizer import SummaryError, summarize, summarize_wide

LOG = logging.getLogger("daily_brief")
T = TypeVar("T")
OUTPUT = Path("output/latest_brief.md")


def _collect(name: str, fallback: T, fetch: Callable[..., tuple[T, list[str]]],
             warnings: list[str], *args: object, **kwargs: object) -> T:
    try:
        value, problems = fetch(*args, **kwargs)
        warnings.extend(problems)
        return value
    except Exception as exc:
        # Last line of isolation. HTTP exceptions may embed API keys in their URL.
        warnings.append(f"{name} 抓取失败（{type(exc).__name__}）")
        return fallback


def _statistics(raw: list[Item], kept: list[Item], hours: int, english: bool = False) -> str:
    before = Counter(item.source for item in raw)
    after = Counter(item.source for item in kept)
    if english:
        lines = [f"## Candidate counts (past {hours} hours)", "",
                 f"{len(raw)} items collected, {len(kept)} retained after filtering and deduplication."]
        lines.extend(f"- {daily_en.source(s)}: {n} → {after[s]}" for s, n in sorted(before.items()))
        return "\n".join(lines)
    lines = [f"## 候选统计（过去 {hours} 小时）", "",
             f"来源共返回 {len(raw)} 条文本，时间、关键词与去重初筛后 {len(kept)} 条。"]
    lines.extend(f"- {source}：{count} → {after[source]}" for source, count in sorted(before.items()))
    return "\n".join(lines)


def _outcome(key: str) -> int:
    if key == "expired":
        LOG.warning("已超出两小时投递窗口，停止正式早报，转交超时简讯步骤")
    if "BRIEF_AUTOMATIC" in os.environ and (path := os.getenv("GITHUB_OUTPUT")):
        with open(path, "a", encoding="utf-8") as stream:
            stream.write(f"{key}=true\n")
    return 0


def _wide(feeds: dict, seen: dict, now: datetime, hours: int, deadline: float | None,
          core: list[Story], editor: dict, diagnostic: bool) -> tuple[str, list[str], str]:
    # Leave time for model connect/read and delivery, including the final window check.
    def tight(extra: int = 0) -> bool:
        return deadline is not None and deadline - monotonic() < 225 + extra

    language = editor.get("language", "Mandarin")
    english = language == "English"
    coverage = f"Broad sources 0/{len(feeds)}" if english else f"广域信源 0/{len(feeds)}"
    if tight(broad.POOL_SECONDS):
        LOG.warning("Call 2 wide=0 reason=budget_skip stage=fetch")
        return "", [], coverage + (". Collection skipped due to the delivery deadline." if english
                                   else "，投递窗口不足，已跳过广域抓取。")
    failure = "collector_failure"
    try:
        excluded = {**seen, **{normalize_url(row.url): now for row in core}}
        pool = broad.fetch(feeds, excluded, now, hours)
        if english:
            coverage = f"Broad sources {pool.ok}/{pool.total} ({hours}h lookback)"
            if pool.degraded:
                coverage += ". Incomplete listings or articles from " + ", ".join(map(daily_en.source, pool.degraded))
        else:
            coverage = f"广域信源 {pool.ok}/{pool.total}（回看 {hours}h）"
            if pool.degraded:
                coverage += "，部分列表或详情缺失：" + "、".join(pool.degraded)
        if diagnostic:
            stats = Counter(broad.SOURCES[item.source][0] for item in pool.items)
            if english:
                parts = [f"## Broad candidates ({len(pool.items)} items)"]
                parts.extend(f"- {daily_en.source(name)}: {count}" for name, count in stats.items())
            else:
                parts = [f"## 广域候选统计（{len(pool.items)} 条）"]
                parts.extend(f"- {name}：{count}" for name, count in stats.items())
            return "\n".join(parts), [], coverage
        if tight():
            LOG.warning("Call 2 wide=0 reason=budget_skip stage=edit")
            return "", [], coverage + (". Call 2 skipped due to the delivery deadline." if english else "。投递窗口不足，已跳过 Call 2。")
        failure = "model_failure"
        wide = summarize_wide(pool.items, [row.reference() for row in core], **editor)
        failure = "merge_failure"
        chosen = select_stories([*core, *wide])
        counts = Counter(row.tier for row in chosen)
        LOG.info("edition L1=%d L2=%d L3=%d total=%d wide=%d",
                 counts["L1"], counts["L2"], counts["L3"], len(chosen), sum(row.wide for row in chosen))
        text, urls = render_stories(chosen, language)
        return text, urls, coverage
    except Exception as exc:
        reason = str(exc) if isinstance(exc, SummaryError) else type(exc).__name__
        LOG.warning("Call 2 wide=0 reason=%s error=%s", failure, reason)
        if english:
            return "", [], coverage + ". Broad coverage unavailable. Core stories retained."
        return "", [], f"{coverage}。广域降级，已跳过广域编辑（{reason}）。"


def _test_email_provider(args: argparse.Namespace, env: dict[str, str]) -> str | None:
    """Only an explicit, unreserved manual Actions run may send a test email."""
    flag = os.getenv("BRIEF_TEST_DELIVERY", "false")
    if flag == "false":
        return None
    if (flag != "true" or os.getenv("GITHUB_ACTIONS") != "true"
            or os.getenv("GITHUB_EVENT_NAME") != "workflow_dispatch"
            or os.getenv("GITHUB_REF") != "refs/heads/main"
            or os.getenv("DRY_RUN") != "false" or os.getenv("BRIEF_AUTOMATIC") != "false"
            or os.getenv("BRIEF_EDITION_DATE") or args.dry_run or args.no_llm or args.update_state):
        raise ValueError("测试邮件仅限 main 手动运行，须关闭 dry_run 并留空 edition_date")
    for channel in enabled_channels(env):
        if channel in ("smtp", "resend"):
            return channel
    raise ValueError("测试邮件须配置 SMTP 或 Resend")


def run(args: argparse.Namespace, settings: Settings) -> int:
    cfg, env = settings.data, settings.env
    language = cfg.get("language", "Mandarin")
    english = language == "English"
    options = {"language": language} if english else {}
    unavailable = "Macro data unavailable." if english else "宏观数据暂不可用。"
    started = monotonic()
    now = datetime.now(UTC)
    local_now = now.astimezone(ZoneInfo(cfg["schedule_timezone"]))
    hours, reason = cfg["lookback_hours"], "常规窗口"
    if args.lookback_hours is not None:
        hours, reason = args.lookback_hours, "命令行覆盖"
    elif local_now.weekday() == 0 and cfg["monday_lookback_hours"] != hours:
        hours = cfg["monday_lookback_hours"]
        reason = "周一自动扩展" if hours > cfg["lookback_hours"] else "周一配置"
    window_note = f"回看窗口：{hours}h（{reason}）"
    if english:
        label = {"常规窗口": "standard window", "周一自动扩展": "Monday extension",
                 "周一配置": "Monday window", "命令行覆盖": "manual override"}[reason]
        window_note = f"Lookback: {hours}h ({label})"
    LOG.info("%s", window_note)
    since = now - timedelta(hours=hours)
    preview = args.dry_run or args.no_llm
    edition_date = os.getenv("BRIEF_EDITION_DATE")
    window = None
    test_provider = _test_email_provider(args, env)
    if test_provider:
        LOG.info("【测试】仅发送 %s 邮件，跳过正式投递与去重状态", test_provider)
    elif not preview:
        if os.getenv("BRIEF_AUTOMATIC") == "true":
            window = delivery_window(cfg["market"], edition_date or "")
            if now < window[0]:
                raise ValueError("尚未到达市场计划时间")
            if now >= window[1]:
                return _outcome("expired")
        if edition_date and edition_date != local_now.date().isoformat():
            raise ValueError("投递预留日期与本市场简报日期不一致")
        channels = enabled_channels(env)
        if not channels:
            raise ValueError("正式发送须配置至少一个完整通道：SMTP、Resend、Telegram 或 Discord")
        LOG.info("本次投递通道：%s", ", ".join(channels))
    state = Path(cfg["state_file"])
    seen = {} if test_provider else load_seen(state, now, cfg["retention_days"])
    warnings: list[str] = []
    timeout = cfg["timeout_seconds"]
    with requests.Session() as session:
        session.headers.update({"User-Agent": cfg["user_agent"]})
        if cfg["market"] == "cn":
            macro = _collect("中国宏观", unavailable, cn_macro.fetch, warnings, session,
                             cfg["cn_macro"], timeout, **options)
            raw = _collect("沪深港公告", [], cn_disclosures.fetch, warnings, session,
                           cfg["disclosures"], since, timeout)
            raw += _collect("监管新闻", [], cn_official.fetch, warnings, session, cfg["cn_official"], timeout)
        else:
            macro = _collect("FRED", unavailable, fred.fetch, warnings, session,
                             cfg["fred"], env["FRED_API_KEY"], timeout, local_now.date(), **options)
            raw = _collect("SEC", [], sec.fetch, warnings, session, cfg["sec"], env["SEC_USER_AGENT"], timeout)
        raw += _collect("RSS", [], rss.fetch, warnings, session, cfg["rss"], timeout)
        if cfg["hn"].get("enabled", True):
            hn_cfg = {**cfg["hn"], "keywords": cfg["keywords"]["allow"]}
            raw += _collect("HN", [], hn.fetch, warnings, session, hn_cfg, since, timeout)
    items = select_items(raw, seen, now, hours, cfg["keywords"]["allow"], cfg["keywords"]["exclude"])
    LOG.info("抓取 %d 条文本，最近 %d 小时初筛与去重后 %d 条", len(raw), hours, len(items))
    editor = dict(provider=env["LLM_PROVIDER"], api_key=env["LLM_API_KEY"], model=env["LLM_MODEL"],
                  base_url=env["LLM_BASE_URL"], reasoning_effort=env["DAILY_REASONING_EFFORT"], **options)
    selected: list[str] = []
    core: list[Story] = []
    core_ok = False
    if args.no_llm:
        body = _statistics(raw, items, hours, english)
    elif not raw and warnings:
        body = "No verifiable items were returned by the core sources." if english else "本次可用来源未返回文本，暂无可核验条目。"
    elif raw and not items and not any(normalize_url(item.url) for item in raw):
        body = "Core sources returned no valid links." if english else "核心来源未提供有效的原文链接，暂无可核验条目。"
    else:
        candidates = items[:40]
        if cfg["market"] == "cn":
            try:
                candidates = cn_official.enrich(candidates, cfg["cn_official"], cfg["user_agent"], timeout)
            except Exception as exc:
                LOG.warning("官方正文补抓失败（%s），保留列表信息", type(exc).__name__)
        try:
            core = summarize(candidates, market=cfg["market"], **editor)
            body, selected = render_stories(core, language)
            core_ok = True
        except Exception as exc:
            body = "News analysis unavailable." if english else "文本分级暂不可用。"
            reason = str(exc) if isinstance(exc, SummaryError) else type(exc).__name__
            warnings.append(f"LLM 编辑失败（{reason}），本次未分级的候选共 {len(items)} 条。")
    sections = [f"# {cfg['brief_title']} · {local_now:%Y-%m-%d}", window_note,
                "## Macro Liquidity" if english else "## 宏观流动性", macro, body]
    coverage = ""
    if feeds := cfg.get("broad"):
        if core_ok or args.no_llm:
            deadline = started + (window[1] - now).total_seconds() if window else None
            if deadline is not None and os.getenv("GITHUB_ACTIONS") == "true":
                deadline = min(deadline, started + 720)  # reserve setup time in the 15-minute job
            wide_hours = 72 if args.lookback_hours is None and local_now.weekday() == 0 else hours
            extra, urls, coverage = _wide(feeds, seen, now, wide_hours, deadline, core, editor, args.no_llm)
            if args.no_llm and extra:
                sections.append(extra)
            elif extra:
                sections[-1], selected = extra, urls
        else:
            coverage = (f"Broad sources 0/{len(feeds)}. Call 2 skipped after a core failure." if english
                        else f"广域信源 0/{len(feeds)}，核心编辑未完成，未执行 Call 2。")
            LOG.warning("Call 2 wide=0 reason=core_failure")
    for problem in warnings:
        LOG.warning("%s", problem)
    if english:
        warnings = [daily_en.warning(w) for w in warnings]
    if coverage:
        warnings.append(coverage)
    if warnings:
        heading = "### Data Coverage Notes\n" if english else "### 数据覆盖提示\n"
        sections.append(heading + "\n".join(f"- {w}" for w in dict.fromkeys(warnings)))
    report = "\n\n".join(sections).strip() + "\n"
    if english and CJK.search(report):
        raise ValueError("English report contains untranslated text")
    output = OUTPUT.with_name("latest_brief_cn.md") if cfg["market"] == "cn" else OUTPUT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(report, encoding="utf-8")
    if preview:
        if not args.no_llm:
            _, html = render_email(report, brief_title=cfg["brief_title"])
            LOG.info("dry_run=true html_sha256=%s", sha256(html.encode("utf-8")).hexdigest())
        print(report)
        if args.update_state:
            LOG.warning("--update-state 已停用；预览跳过去重状态写入")
        return 0
    if edition_date:
        sending = datetime.now(UTC)
        if window and sending >= window[1]:
            return _outcome("expired")
        if window and sending < window[0]:
            raise ValueError("尚未到达市场计划时间")
        if sending.astimezone(ZoneInfo(cfg["schedule_timezone"])).date().isoformat() != edition_date:
            raise ValueError("已跨市场午夜，本期投递预留失效")
    try:
        if test_provider:
            send_test_email(report, env, brief_title=cfg["brief_title"], provider=test_provider)
            LOG.info("【测试】邮件服务已接受，未写入正式回执或去重状态")
            return 0
        deliver(report, env, brief_title=cfg["brief_title"])
    except Exception as exc:
        reason = str(exc) if isinstance(exc, NotificationError) else type(exc).__name__
        LOG.error("投递失败（%s），保留原去重状态", reason)
        return 1
    seen.update({normalize_url(url): now for url in selected})
    write_seen(state, seen)
    return _outcome("delivered")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="每日一手投研早报")
    parser.add_argument("--config", type=Path, help="市场配置文件（默认 config.yaml）")
    parser.add_argument("--dry-run", action="store_true", help="预览 Markdown，跳过推送")
    parser.add_argument("--update-state", action="store_true", help="兼容旧命令；预览始终跳过去重状态写入")
    parser.add_argument("--no-llm", action="store_true", help="仅检查抓取和初筛，输出候选统计")
    parser.add_argument("--lookback-hours", type=int, help="覆盖回看小时数")
    args = parser.parse_args(argv)
    if args.lookback_hours is not None and args.lookback_hours <= 0:
        parser.error("--lookback-hours 必须大于 0")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s %(message)s")
    if sys.platform == "win32":
        import truststore
        truststore.inject_into_ssl()
    try:
        return run(args, load_settings(args.config) if args.config is not None else load_settings())
    except (ValueError, OSError, yaml.YAMLError, OverflowError) as exc:
        LOG.error("配置或本地文件错误：%s", exc)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
