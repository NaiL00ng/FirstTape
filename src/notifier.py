"""Deliver the brief to each configured channel and confirm every delivery."""

from __future__ import annotations

import json
import math
import smtplib
import ssl
import time
from collections.abc import Iterator, Mapping
from email.message import EmailMessage
from typing import Any

import requests

from . import daily_en
from .email_render import render_email
from .telegram_render import telegram_chunks


class NotificationError(RuntimeError):
    """Safe to log. Delivery may already have succeeded for earlier chunks."""


def _chunks(text: str, limit: int) -> Iterator[str]:
    """Prefer paragraph and line breaks. Preserve code points even at hard cuts."""
    rest = text.strip()
    while rest:
        units = 0
        for cut, char in enumerate(rest):
            units += 2 if ord(char) > 0xFFFF else 1
            if units > limit:
                break
        else:
            yield rest
            return
        for boundary in ("\n\n", "\n", " "):
            pos = rest.rfind(boundary, 0, cut + 1)
            if pos > 0:
                cut = pos
                break
        yield rest[:cut].rstrip()
        rest = rest[cut:].lstrip()


def _read_json(response: requests.Response) -> dict[str, Any]:
    raw = bytearray()
    for chunk in response.iter_content(4096):
        raw.extend(chunk)
        if len(raw) > 64 * 1024:
            raise ValueError
    result = json.loads(raw)
    if not isinstance(result, dict):
        raise ValueError
    return result


def _retry_delay(response: requests.Response, fallback: float) -> float:
    delay = response.headers.get("Retry-After")
    if delay is None:
        try:
            delay = _read_json(response).get("retry_after")
        except (ValueError, RecursionError):
            pass
    try:
        seconds = float(delay) if delay is not None else fallback
    except (ValueError, TypeError, OverflowError):
        seconds = fallback
    if not math.isfinite(seconds) or seconds < 0 or seconds > 30:
        raise NotificationError("Discord 限流等待超出本次重试范围")
    return seconds


def send_discord(text: str, webhook: str) -> None:
    if not webhook.strip() or not text.strip():
        raise NotificationError("Discord 通知缺少地址或正文")
    for number, chunk in enumerate(_chunks(text, 1899), 1):
        body = {"content": chunk, "allowed_mentions": {"parse": []}, "flags": 4}
        for attempt in range(3):
            delay = float(2 ** attempt)
            try:
                with requests.post(webhook, params={"wait": "true"}, json=body, timeout=(5, 20),
                                   allow_redirects=False, stream=True) as response:
                    status = response.status_code
                    if 200 <= status < 300:
                        break
                    if (status != 429 and not 500 <= status < 600) or attempt == 2:
                        raise NotificationError(f"Discord 第 {number} 段发送失败（HTTP {status}）")
                    if status == 429:
                        delay = _retry_delay(response, delay)
            except requests.ConnectTimeout:
                if attempt == 2:
                    raise NotificationError(f"Discord 第 {number} 段连接超时") from None
            except (requests.RequestException, ValueError, UnicodeError):
                # A read timeout can occur after Discord has already stored this message.
                raise NotificationError(f"Discord 第 {number} 段未确认送达") from None
            time.sleep(delay)


def _post_json(
    service: str, endpoint: str, body: dict[str, Any], headers: dict[str, str] | None = None,
) -> dict[str, Any]:
    try:
        with requests.post(endpoint, headers=headers, json=body, timeout=(5, 20),
                           allow_redirects=False, stream=True) as response:
            if not 200 <= response.status_code < 300:
                raise NotificationError(f"{service} 发送失败（HTTP {response.status_code}）")
            return _read_json(response)
    except (requests.RequestException, ValueError, UnicodeError, RecursionError):
        raise NotificationError(f"{service} 未确认送达") from None


def _setting(env: Mapping[str, str], name: str) -> str:
    return env.get(name, "").strip()


def enabled_channels(env: Mapping[str, str]) -> list[str]:
    channels = []
    recipient = _setting(env, "EMAIL_TO")
    if recipient and _setting(env, "SMTP_USER") and _setting(env, "SMTP_PASSWORD"):
        channels.append("smtp")
    elif _setting(env, "RESEND_API_KEY") and (recipient or _setting(env, "RESEND_TO")):
        channels.append("resend")
    if _setting(env, "TELEGRAM_BOT_TOKEN") and _setting(env, "TELEGRAM_CHAT_ID"):
        channels.append("telegram")
    if _setting(env, "DISCORD_WEBHOOK_URL"):
        channels.append("discord")
    return channels


def _send_smtp(message: EmailMessage, env: Mapping[str, str]) -> None:
    host = _setting(env, "SMTP_HOST") or "smtp.gmail.com"
    try:
        port = int(_setting(env, "SMTP_PORT") or "465")
        if not 1 <= port <= 65535:
            raise ValueError
    except ValueError:
        raise NotificationError("SMTP_PORT 须为 1 至 65535 的端口号") from None

    # Port 587 uses explicit STARTTLS. Other ports use TLS from connection start.
    context = ssl.create_default_context()
    if port == 587:
        connection = smtplib.SMTP(host, port, timeout=20)
    else:
        connection = smtplib.SMTP_SSL(host, port, timeout=20, context=context)
    with connection as server:
        if port == 587:
            server.starttls(context=context)
        server.login(_setting(env, "SMTP_USER"), env["SMTP_PASSWORD"])
        refused = server.send_message(message)
        if refused:
            raise NotificationError("SMTP 未接受全部收件人")


def send_email(subject: str, report: str, html: str, env: Mapping[str, str], provider: str) -> None:
    sender, recipients = _setting(env, "EMAIL_FROM"), _setting(env, "EMAIL_TO")
    if provider == "resend":
        sender = sender or _setting(env, "RESEND_FROM") or "Daily Brief <onboarding@resend.dev>"
        recipients = recipients or _setting(env, "RESEND_TO")
    else:
        sender = sender or _setting(env, "SMTP_USER")
    message = EmailMessage()
    message["From"] = sender
    message["To"] = recipients
    for header in (message["From"], message["To"]):
        if header.defects or not header.addresses or any(not a.domain for a in header.addresses):
            raise NotificationError(f"{provider.upper()} 邮件地址配置无效")
    if len(message["From"].addresses) != 1:
        raise NotificationError(f"{provider.upper()} 须配置一个发件人")

    if provider == "resend":
        result = _post_json("Resend", "https://api.resend.com/emails",
                            {"from": sender, "to": [str(a) for a in message["To"].addresses],
                             "subject": subject, "html": html, "text": report},
                            {"Authorization": "Bearer " + _setting(env, "RESEND_API_KEY")})
        message_id = result.get("id")
        if not isinstance(message_id, str) or not message_id.strip():
            raise NotificationError("Resend 未确认送达")
    else:
        message["Subject"] = subject
        message.set_content(report)
        message.add_alternative(html, subtype="html")
        _send_smtp(message, env)


def send_test_email(report: str, env: Mapping[str, str], *, brief_title: str, provider: str) -> None:
    """Send one marked copy through the email transport only."""
    header, _, body = report.partition("\n\n")
    english = brief_title in daily_en.TITLES.values()
    notice = ("[TEST] Delivery check only. This does not reserve the live edition."
              if english else "【测试】本邮件用于验证投递，不占用正式早报期次。")
    marked = f"{header}\n\n{notice}\n\n{body}"
    subject, html = render_email(marked, brief_title=brief_title)
    send_email(("[TEST] " if english else "【测试】") + subject, marked, html, env, provider)


def _send_telegram(report: str, env: Mapping[str, str]) -> None:
    endpoint = f"https://api.telegram.org/bot{_setting(env, 'TELEGRAM_BOT_TOKEN')}/sendMessage"
    chat_id = _setting(env, "TELEGRAM_CHAT_ID")
    sent = False
    for number, chunk in enumerate(telegram_chunks(report), 1):
        result = _post_json("Telegram", endpoint, {"chat_id": chat_id, "text": chunk,
                            "parse_mode": "HTML", "disable_web_page_preview": True})
        if result.get("ok") is not True:
            raise NotificationError(f"Telegram 第 {number} 段未确认送达")
        sent = True
    if not sent:
        raise NotificationError("Telegram 缺少可发送的正文")


def deliver(report: str, env: Mapping[str, str], *, brief_title: str | None = None) -> None:
    channels = enabled_channels(env)
    if not channels:
        raise NotificationError("请至少配置一个投递渠道（邮件、Telegram 或 Discord）")
    if not report.strip():
        raise NotificationError("简报正文为空")
    failures = []
    for channel in channels:
        try:
            if channel in ("smtp", "resend"):
                subject, html = render_email(report, brief_title=brief_title)
                send_email(subject, report, html, env, channel)
            elif channel == "telegram":
                _send_telegram(report, env)
            else:
                send_discord(report, _setting(env, "DISCORD_WEBHOOK_URL"))
        except NotificationError as exc:
            failures.append(str(exc))
        except Exception:
            # SMTP replies, HTTP URLs and parser exceptions can include private data.
            failures.append(f"{channel.upper()} 未确认送达")
    if failures:
        raise NotificationError("；".join(failures))
