"""Market deadlines and the email-only path for an unfulfilled edition."""
import os
from collections.abc import Mapping
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import yaml

from .config import ROOT
from .daily_en import TITLES
from .language import resolve_language
from .notifier import NotificationError, enabled_channels, send_email

MARKETS = {
    "us": ("美股", "America/New_York", "美东时间", time(12, 17)),
    "cn": ("A 股／港股", "Asia/Shanghai", "北京时间", time(1, 23)),
    "weekly": ("资本市场与美元流动性周报", "America/New_York", "美东时间", time(21, 17)),
}


def delivery_window(market: str, day: str) -> tuple[datetime, datetime]:
    edition = date.fromisoformat(day)
    scheduled = edition.weekday() == 6 if market == "weekly" else edition.weekday() < 5
    if market not in MARKETS or day != edition.isoformat() or not scheduled:
        raise ValueError("自动投递需要有效的计划日期")
    start = datetime.combine(edition, MARKETS[market][3], tzinfo=UTC)
    return start, start + timedelta(hours=2)


def _english_title(market: str, env: Mapping[str, str]) -> str | None:
    if market == "weekly":
        from .weekly.config import TITLE_EN, language
        return TITLE_EN if language(env) == "English" else None
    path = ROOT / ("config.cn.yaml" if market == "cn" else "config.yaml")
    cfg = yaml.safe_load(path.read_text(encoding="utf-8"))
    key = f"{market.upper()}_BRIEF_LANGUAGE"
    return TITLES[market] if resolve_language(key, cfg.get(key, "Mandarin"), env) == "English" else None


def notify(market: str, day: str, env: Mapping[str, str]) -> None:
    start, end = delivery_window(market, day)
    name, zone, label, _ = MARKETS[market]
    local = ZoneInfo(zone)
    subject = f"[{name}] {day} 简报无法按时到达"
    title = name if market == "weekly" else name + "早报"
    text = (f"{day} 的{title}原定于{label} {start.astimezone(local):%H:%M} 发送。"
            f"截至 {end.astimezone(local):%H:%M}，未确认本期送达。"
            "自动投递窗口已结束，本次仅发送提醒。可在 GitHub Actions 查看运行记录。")
    english = _english_title(market, env)
    if english:
        subject = f"[{english}] {day} Delivery window closed"
        text = (f"The {day} edition was scheduled for {start.astimezone(local):%H:%M %Z}. "
                f"Delivery was not confirmed by {end.astimezone(local):%H:%M %Z}. "
                "The automatic delivery window has closed. See GitHub Actions for details.")
    lang = "en" if english else "zh-CN"
    provider = next((c for c in enabled_channels(env) if c in {"smtp", "resend"}), None)
    if not provider:
        raise NotificationError("超时简讯需要配置 SMTP 或 Resend 邮件通道")
    try:
        send_email(subject, text, f'<p lang="{lang}">{text}</p>', env, provider)
    except Exception:
        raise NotificationError("超时简讯未确认送达，请核对邮件服务记录") from None


if __name__ == "__main__":
    market, day = os.environ["MARKET"], os.environ["BRIEF_EDITION_DATE"]
    if datetime.now(UTC) < delivery_window(market, day)[1]:
        raise SystemExit("尚未到达截止时间，拒绝发送超时简讯")
    notify(market, day, os.environ)
    print(f"{market} {day} 超时简讯已获邮件服务确认")
