"""An isolated Sunday edition. A preview never reserves, sends or persists links."""
import argparse
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from email.message import EmailMessage
from html import escape
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

from ..config import ROOT
from ..dedup import load_seen, normalize_url, write_seen
from ..late_notice import delivery_window
from ..notifier import NotificationError, _send_smtp, enabled_channels
from ..summarizer import SummaryError
from . import config, editorial, english, render
from .feeds import load_prices
from .metrics import dashboard
from .news import load_news

NY = ZoneInfo("America/New_York")
STATE = ROOT / "state" / "seen_urls_weekly.json"
OUT = ROOT / "output" / "weekly"


def clock() -> datetime:
    return datetime.now(UTC)


def _outcome(env: Mapping[str, str], key: str, value: str = "true") -> None:
    if env.get("GITHUB_OUTPUT"):
        with open(env["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            stream.write(f"{key}={value}\n")


def _message(env: Mapping[str, str], data: dict, copy: dict, pdf: Path) -> EmailMessage:
    msg = EmailMessage()
    msg["From"] = env.get("EMAIL_FROM", "").strip() or env["SMTP_USER"]
    msg["To"] = env["EMAIL_TO"]
    for h in (msg["From"], msg["To"]):
        if h.defects or not h.addresses or any(not a.domain for a in h.addresses):
            raise NotificationError("无法识别周报邮箱")
    if len(msg["From"].addresses) != 1:
        raise NotificationError("周报只允许一个发件人")
    en = data.get("language") == "English"
    title = config.TITLE_EN if en else "资本市场与美元流动性周报"
    msg["Subject"] = f"[Weekly Digest] {title} · " + data["edition"]
    alerts = [r["name"] + " · " + r["tag"] + (". " if en else "，") + r["note"] for r in data["pipes"]
              if r["tone"] in ("amber", "red")]
    lang, heading = ("en", "Executive Highlights") if en else ("zh-CN", "本周市场主线")
    reminder = "Liquidity watch · " if en else "流动性提示  "
    footer = "The full weekly report is attached as a PDF." if en else "完整周报见 PDF 附件。"
    intro = [*copy["themes"], *(reminder + text for text in alerts)]
    msg.set_content("\n".join(intro) + "\n" + footer)
    msg.add_alternative(f'<div lang="{lang}" style="color:#193852"><h2>{heading}</h2><ul>' +
                        "".join(f"<li>{escape(line)}</li>" for line in intro) +
                        f"</ul><p>{footer}</p></div>", subtype="html")
    msg.add_attachment(pdf.read_bytes(), maintype="application", subtype="pdf", filename=pdf.name)
    return msg


def run(preview: bool, env: Mapping[str, str], *, prepare: bool = False) -> None:
    language = config.language(env)
    location = config.report_location(env)
    if prepare and (preview or not env.get("LLM_API_KEY", "").strip()):
        raise SummaryError("正式编译需要模型密钥，不能使用预览")
    if not preview and not prepare and env.get("GITHUB_ACTIONS") == "true":
        raise ValueError("Actions 需要先编译、预留，再投递周报")
    now = clock()
    today = now.astimezone(NY).date()
    sunday = today - timedelta(days=(today.weekday()+1) % 7)
    day = env.get("BRIEF_EDITION_DATE") or str(sunday)
    start, end = delivery_window("weekly", day)
    automatic = env.get("BRIEF_AUTOMATIC") == "true"
    if not preview:
        if automatic and now >= end:
            _outcome(env, "expired")
            return
        if day != str(sunday) or (automatic and now < start):
            raise ValueError("周报期次或投递窗口不匹配")
        if not prepare and "smtp" not in enabled_channels(env):
            raise NotificationError("正式周报需要 SMTP_USER、SMTP_PASSWORD 和 EMAIL_TO")
    # Keep the editorial cutoff at 21:00 UTC, independent of the 21:17 delivery slot.
    cutoff = min(now, start.replace(hour=21, minute=0))
    friday = start.date() - timedelta(days=2)
    if friday > today:
        raise ValueError("尚未到达该期市场数据截止日")
    seen = load_seen(STATE, now, 365)
    with ThreadPoolExecutor(max_workers=2) as pool:
        news = pool.submit(load_news, cutoff, set(seen))
        prices, sources, errors = load_prices(friday)
        data = dashboard(prices, friday, language=language) | news.result()
    rows = data["markets"] + data["pipes"]
    if not any(r["value"] is not None for r in rows):
        raise ValueError("本期没有任何可用指标，停止出刊")
    for row in rows:
        key = row["key"]
        if key in ("srf", "rrp") and sources.get(key, "").startswith("FRED"):
            row["name"] = ("SRF" if key == "srf" else "ON RRP") + " 国债代理"
    stamp = "%Y-%m-%d %H:%M %Z"
    data.update(edition=day, report_location=location, preview=preview, sources=sources,
                start=(cutoff-timedelta(days=7)).astimezone(NY).strftime("%m-%d %H:%M"),
                cutoff=cutoff.astimezone(NY).strftime(stamp))
    data["warnings"].extend(errors)
    if language == "English":
        english.localize(data)
    for problem in data["warnings"]:
        logging.warning("%s", problem)
    coverage = data["coverage"]
    logging.info("weekly series=%d/%d feeds=%d/%d nonempty=%d",
                 sum(bool(p) for p in prices.values()), len(prices),
                 sum(n is not None for n in coverage.values()), len(coverage), sum(bool(n) for n in coverage.values()))
    logging.info("期次 %s | 指标 %s/19 | 新闻 %s | 深度 %s", day, sum(r["value"] is not None for r in rows),
                 [len(g["items"]) for g in data["news"]], [len(g["items"]) for g in data["depth"]])
    offline = preview and not env.get("LLM_API_KEY", "").strip()
    data["editor_model"] = None if offline else editorial.model_name(env)
    data["mode"] = data["editor_model"] or ("Offline preview" if language == "English" else "无密钥预览")
    OUT.mkdir(parents=True, exist_ok=True)
    render.save(OUT / "weekly_data.json", data)
    copy = editorial.excerpts(data) if offline else editorial.generate(data, env)
    # The issue date and news cutoff stay fixed. Timestamp the completed text at typesetting.
    data["generated"] = clock().astimezone(NY).strftime(stamp)
    pdf = render.publish(OUT, data, copy)
    logging.info("%s | %s", data["mode"], pdf)
    if preview:
        logging.info("weekly dry_run=true smtp=skipped state=unchanged")
        return
    if prepare:
        finish = clock()
        if automatic and finish >= end:
            _outcome(env, "expired")
            return
        if finish.astimezone(NY).date() != today:
            raise ValueError("已跨美东午夜，周报预留失效")
        _outcome(env, "prepared", _package_digest(day, env))
        return
    _deliver(env, data, copy, pdf, seen, today, end)


def _package_digest(day: str, env: Mapping[str, str]) -> str:
    """Bind the three files to this run, attempt and delivery mode across Actions steps."""
    digest = hashlib.sha256()
    for name in ("GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "BRIEF_AUTOMATIC"):
        digest.update(env[name].encode("ascii") + b"\0")
    for filename in ("weekly_data.json", "weekly_editorial.json", f"weekly-digest-{day}.pdf"):
        digest.update(hashlib.sha256((OUT/filename).read_bytes()).digest())
    return digest.hexdigest()


def deliver_prepared(env: Mapping[str, str]) -> None:
    """Consume this runner's compiled issue only after the reservation upload succeeded."""
    day = env["BRIEF_EDITION_DATE"]
    _, end = delivery_window("weekly", day)
    reservation = env.get("BRIEF_RESERVATION_ID", "")
    if (env.get("DRY_RUN", "false") != "false" or env.get("BRIEF_AUTOMATIC") not in {"true", "false"}
            or not reservation.isdecimal() or int(reservation) <= 0):
        raise ValueError("周报投递预留未确认")
    record = json.loads((Path(env["RUNNER_TEMP"])/"delivery.json").read_text("utf-8"))
    if record != dict(market="weekly", date=day, run_id=env["GITHUB_RUN_ID"], attempt=env["GITHUB_RUN_ATTEMPT"]):
        raise ValueError("周报投递预留与本次运行不符")
    if _package_digest(day, env) != env.get("BRIEF_PACKAGE_SHA256"):
        raise ValueError("周报文件与已编译的版本不符")
    data = json.loads((OUT/"weekly_data.json").read_text("utf-8"))
    copy = json.loads((OUT/"weekly_editorial.json").read_text("utf-8"))
    pdf = OUT/f"weekly-digest-{day}.pdf"
    now = clock()
    today = now.astimezone(NY).date()
    if data["generated"][:10] != today.isoformat():
        raise ValueError("已跨美东午夜，周报预留失效")
    if (data["edition"] != day or data["preview"] is not False or not data["editor_model"]
            or day != str(today - timedelta(days=(today.weekday()+1) % 7))):
        raise ValueError("拒绝投递预览或错误期次")
    if "smtp" not in enabled_channels(env):
        raise NotificationError("正式周报需要 SMTP_USER、SMTP_PASSWORD 和 EMAIL_TO")
    _deliver(env, data, copy, pdf, load_seen(STATE, now, 365), today, end)


def _deliver(env: Mapping[str, str], data: dict, copy: dict, pdf: Path, seen: dict,
             today: date, end: datetime) -> None:
    msg = _message(env, data, copy, pdf)
    finish = clock()
    if env.get("BRIEF_AUTOMATIC") == "true":
        if finish >= end:
            _outcome(env, "expired")
            return
        if finish < end - timedelta(hours=2):
            raise ValueError("尚未到达自动投递时间")
    if finish.astimezone(NY).date() != today:
        raise ValueError("已跨美东午夜，周报预留失效")
    _send_smtp(msg, env)
    logging.info("weekly smtp=accepted edition=%s", data["edition"])
    for section in ("news", "depth"):
        for item in editorial.items(data, section):
            seen[normalize_url(item["url"])] = finish
    write_seen(STATE, seen)
    _outcome(env, "delivered")


def cli() -> int:
    parser = argparse.ArgumentParser(description="周日资本市场与美元流动性周报")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", help="生成本地样刊，不发送、不写去重")
    mode.add_argument("--prepare", action="store_true", help="仅编译本次 Actions 正式周报")
    mode.add_argument("--deliver-prepared", action="store_true", help="仅发送已预留的本次编译产物")
    args = parser.parse_args()
    load_dotenv(ROOT / ".env")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    if sys.platform == "win32":
        import truststore
        truststore.inject_into_ssl()
    try:
        if args.deliver_prepared:
            deliver_prepared(os.environ)
        else:
            run(args.dry_run, os.environ, prepare=args.prepare)
    except (NotificationError, SummaryError, ValueError) as exc:
        logging.error("周报中止，%s", exc)
        return 1
    except Exception as exc:
        logging.error("周报未确认完成，%s", type(exc).__name__)
        return 1
    return 0
