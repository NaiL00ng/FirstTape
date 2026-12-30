import json
import smtplib
import ssl
import unittest
from io import BytesIO
from unittest.mock import patch

import pytest
import requests

from src import notifier
from src.notifier import NotificationError, send_discord


HOOK = "https://discord.com/api/webhooks/123/private-token"
REPORT = "# 每日一手投研早报 · 2026-12-07\n\n## 宏观流动性\n\n今日无重大系统或产业变动。\n"
SMTP = {"SMTP_USER": "brief@example.com", "SMTP_PASSWORD": "smtp-secret",
        "EMAIL_TO": "a@example.com, b@example.com"}
RESEND = {"RESEND_API_KEY": "mail-secret", "EMAIL_TO": "a@example.com, b@example.com"}
TELEGRAM = {"TELEGRAM_CHAT_ID": "1234", "TELEGRAM_BOT_TOKEN": "42:secret"}
DISCORD = {"DISCORD_WEBHOOK_URL": HOOK}


@pytest.mark.parametrize("market,day,market_name,start,end", [
    ("us", "2026-12-11", "美股", "07:17", "09:17"),
    ("us", "2026-07-06", "美股", "08:17", "10:17"),
    ("cn", "2026-12-11", "A 股／港股", "09:23", "11:23"),
])
def test_late_notice_is_one_short_email(market, day, market_name, start, end):
    from src.late_notice import notify
    with patch("src.notifier._send_smtp") as smtp, patch("requests.post") as post:
        notify(market, day, SMTP | RESEND | TELEGRAM | DISCORD)
        smtp.assert_called_once()
        post.assert_not_called()
        mail = smtp.call_args.args[0]
        assert all(s in mail["Subject"] for s in (market_name, day, "简报无法按时到达"))
        for kind in ("plain", "html"):
            text = mail.get_body(preferencelist=(kind,)).get_content()
            assert all(s in text for s in (day, start, end))
            assert "L1" not in text and "L2" not in text


def test_resend_late_notice_and_failure_handling():
    from src.late_notice import notify
    with patch("requests.post", return_value=response(200, {"id": "notice"})) as post:
        notify("cn", "2026-12-11", RESEND)
        assert "简报无法按时到达" in post.call_args.kwargs["json"]["subject"]
        with pytest.raises(NotificationError):
            notify("cn", "2026-12-11", TELEGRAM)
        with pytest.raises(ValueError):
            notify("us", "2026-12-12", SMTP)
        post.assert_called_once()
    with patch("src.notifier._send_smtp", side_effect=OSError("secret")):
        with pytest.raises(NotificationError) as error:
            notify("us", "2026-12-11", SMTP)
        assert "secret" not in str(error.value)


def response(status=200, body=None, **headers):
    r = requests.Response()
    r.status_code = status
    r.headers.update(headers)
    r.raw = BytesIO(json.dumps({} if body is None else body).encode())
    return r


class NotificationTests(unittest.TestCase):
    @patch("requests.post")
    def test_discord_keeps_paragraphs_together_and_disables_mentions(self, post):
        post.side_effect = lambda *a, **k: response()
        blocks = ["财" * 1020, "📈" * 620, "@everyone 明细"]
        send_discord("\n\n".join(blocks), HOOK)
        calls = post.call_args_list
        self.assertEqual([c.kwargs["json"]["content"] for c in calls],
                         [blocks[0], "\n\n".join(blocks[1:])])
        for c in calls:
            self.assertEqual(c.kwargs["json"]["allowed_mentions"], {"parse": []})
            self.assertTrue(c.kwargs["timeout"])
            self.assertFalse(c.kwargs["allow_redirects"])

    @patch("requests.post")
    def test_discord_single_oversize_line_and_exact_boundary(self, post):
        for content in ["字" * 1900, "📈" * 1900 + "尾"]:
            post.reset_mock()
            post.side_effect = lambda *a, **k: response()
            send_discord(content, HOOK)
            chunks = [c.kwargs["json"]["content"] for c in post.call_args_list]
            self.assertTrue(all(0 < len(c.encode("utf-16-le")) // 2 < 1900 for c in chunks))
            self.assertEqual("".join(chunks), content)

    @patch("time.sleep")
    @patch("requests.post")
    def test_discord_retries_only_current_chunk_and_obeys_rate_limit(self, post, sleep):
        post.side_effect = [response(), response(429, {"retry_after": 2.5}), response(503), response()]
        send_discord("甲" * 1000 + "\n\n" + "乙" * 1000, HOOK)
        self.assertEqual([c.kwargs["json"]["content"][0] for c in post.call_args_list],
                         ["甲", "乙", "乙", "乙"])
        self.assertEqual(sleep.call_args_list[0].args, (2.5,))

    @patch("time.sleep")
    @patch("requests.post")
    def test_failures_are_bounded_and_do_not_leak_webhook(self, post, sleep):
        for responses, calls in [([response(400)], 1), ([response(500) for _ in range(3)], 3),
                                 ([response(429, {"retry_after": 86400})], 1),
                                 ([requests.ReadTimeout(HOOK)], 1)]:
            with self.subTest(calls=calls):
                post.reset_mock()
                post.side_effect = responses
                with self.assertRaises(NotificationError) as failed:
                    send_discord("简报", HOOK)
                self.assertEqual(post.call_count, calls)
                self.assertNotIn("private-token", str(failed.exception))


@pytest.mark.parametrize(("env", "channels"), [
    ({}, []),
    ({"SMTP_USER": "brief", "RESEND_API_KEY": "key", "TELEGRAM_CHAT_ID": "1234"}, []),
    ({**SMTP, "EMAIL_TO": "", "RESEND_TO": "legacy@example.com"}, []),
    ({**RESEND, "SMTP_PASSWORD": "incomplete"}, ["resend"]),
    (SMTP | RESEND | TELEGRAM | DISCORD, ["smtp", "telegram", "discord"]),
])
def test_detects_complete_channels_and_selects_only_one_email_provider(env, channels):
    assert notifier.enabled_channels(env) == channels


def test_no_configured_channel_fails_before_network():
    with patch("requests.post") as post, patch("smtplib.SMTP_SSL") as smtp:
        with pytest.raises(NotificationError):
            notifier.deliver(REPORT, {"TELEGRAM_BOT_TOKEN": "42:secret"})
        post.assert_not_called()
        smtp.assert_not_called()


@pytest.mark.parametrize(("extra", "sender", "recipients"), [
    ({}, "Daily Brief <onboarding@resend.dev>", ["a@example.com", "b@example.com"]),
    ({"EMAIL_TO": "", "RESEND_FROM": "Legacy <brief@example.com>", "RESEND_TO": "legacy@example.com"},
     "Legacy <brief@example.com>", ["legacy@example.com"]),
    ({"EMAIL_FROM": "Brief <new@example.com>", "RESEND_FROM": "Legacy <brief@example.com>",
      "RESEND_TO": "old@example.com"}, "Brief <new@example.com>", ["a@example.com", "b@example.com"]),
])
def test_resend_only_uses_rendered_mail_and_respects_address_precedence(extra, sender, recipients):
    with patch("requests.post", return_value=response(202, {"id": "mail-123"})) as post:
        assert notifier.deliver(REPORT, RESEND | extra) is None
    url, = post.call_args.args
    assert url == "https://api.resend.com/emails"
    payload = post.call_args.kwargs
    assert payload["headers"]["Authorization"] == "Bearer mail-secret"
    assert payload["json"]["to"] == recipients
    assert payload["json"]["from"] == sender
    assert payload["json"]["text"] == REPORT
    assert "2026-12-07" in payload["json"]["subject"]
    assert "今日无重大系统或产业变动。" in payload["json"]["html"] and "<" in payload["json"]["html"]


@pytest.mark.parametrize("result", [response(200, {}), response(200, {"id": " "}),
                                    response(429), response(401, {"message": "mail-secret"}),
                                    requests.ReadTimeout("mail-secret")])
def test_resend_requires_success_status_and_message_id(result):
    with patch("requests.post", side_effect=[result]) as post, pytest.raises(NotificationError) as exc:
        notifier.deliver(REPORT, RESEND)
    assert post.call_count == 1
    assert "resend" in str(exc.value).lower() and "mail-secret" not in str(exc.value)


def test_telegram_only_sends_every_rendered_chunk_without_previews():
    with patch("requests.post", side_effect=lambda *a, **k: response(200, {"ok": True})) as post:
        notifier.deliver(REPORT + "长" * 5000 + "尾", TELEGRAM)
    assert post.call_count >= 2
    rendered = []
    for call in post.call_args_list:
        assert call.args[0] == "https://api.telegram.org/bot42:secret/sendMessage"
        payload = call.kwargs["json"]
        assert payload["chat_id"] == "1234" and payload["parse_mode"] == "HTML"
        assert payload["disable_web_page_preview"] is True
        rendered.append(payload["text"])
    assert "<b>" in rendered[0] and "尾" in rendered[-1]


def test_discord_only_delivers_via_the_webhook():
    with patch("requests.post", return_value=response(200)) as post:
        notifier.deliver(REPORT, DISCORD)
    assert post.call_count == 1 and post.call_args.args[0] == HOOK
    assert post.call_args.kwargs["json"]["content"] == REPORT.strip()


def test_email_telegram_and_discord_can_all_confirm_one_run():
    with patch("requests.post", side_effect=[
        response(202, {"id": "mail-123"}), response(200, {"ok": True}), response(204),
    ]) as post:
        assert notifier.deliver(REPORT, RESEND | TELEGRAM | DISCORD) is None
    assert [call.args[0] for call in post.call_args_list] == [
        "https://api.resend.com/emails", "https://api.telegram.org/bot42:secret/sendMessage", HOOK]


def test_telegram_requires_confirmation_for_later_chunks():
    with patch("requests.post", side_effect=[
        response(200, {"ok": True}), response(200, {"ok": False}),
    ]) as post, pytest.raises(NotificationError, match="Telegram"):
        notifier.deliver(REPORT + "长" * 8000, TELEGRAM)
    assert post.call_count == 2


def test_all_enabled_channels_attempted_and_errors_collected_without_secrets():
    with patch("requests.post", side_effect=[
        requests.ReadTimeout("a@example.com mail-secret"),
        response(200, {"ok": False, "description": "42:secret"}),
        response(200),
    ]) as post, pytest.raises(NotificationError) as exc:
        notifier.deliver(REPORT, RESEND | TELEGRAM | DISCORD)
    assert [call.args[0] for call in post.call_args_list] == [
        "https://api.resend.com/emails", "https://api.telegram.org/bot42:secret/sendMessage", HOOK]
    error = str(exc.value).lower()
    assert "resend" in error and "telegram" in error
    assert not any(s in error for s in ("mail-secret", "42:secret", "a@example.com", HOOK))


@pytest.mark.parametrize(("extra", "host", "port", "sender"), [
    ({}, "smtp.gmail.com", 465, "brief@example.com"),
    ({"SMTP_HOST": "smtp.example.com", "SMTP_PORT": "2465", "EMAIL_FROM": "Brief <new@example.com>"},
     "smtp.example.com", 2465, "Brief <new@example.com>"),
])
def test_smtp_implicit_tls_delivers_multipart_email_once(extra, host, port, sender):
    with patch("smtplib.SMTP_SSL") as smtp, patch("requests.post") as post:
        server = smtp.return_value.__enter__.return_value
        server.send_message.return_value = {}
        assert notifier.deliver(REPORT, SMTP | RESEND | extra) is None
        post.assert_not_called()
    assert smtp.call_args.args == (host, port)
    context = smtp.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    server.login.assert_called_once_with("brief@example.com", "smtp-secret")
    message, = server.send_message.call_args.args
    assert str(message["From"]) == sender
    assert [str(address) for address in message["To"].addresses] == ["a@example.com", "b@example.com"]
    assert "2026-12-07" in message["Subject"] and message.get_content_type() == "multipart/alternative"
    assert message.get_body(("plain",)).get_content() == REPORT
    assert "今日无重大系统或产业变动。" in message.get_body(("html",)).get_content()


def test_smtp_submission_negotiates_verified_starttls_before_sending_password():
    with patch("smtplib.SMTP") as smtp, patch("smtplib.SMTP_SSL") as implicit:
        server = smtp.return_value.__enter__.return_value
        server.send_message.return_value = {}
        notifier.deliver(REPORT, SMTP | {"SMTP_PORT": "587"})
        implicit.assert_not_called()
    assert smtp.call_args.args == ("smtp.gmail.com", 587)
    methods = [c[0] for c in server.method_calls]
    assert methods.index("starttls") < methods.index("login") < methods.index("send_message")
    context = server.starttls.call_args.kwargs["context"]
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED


@pytest.mark.parametrize("result", [
    {"b@example.com": (550, b"unknown b@example.com")},
    smtplib.SMTPAuthenticationError(535, b"bad smtp-secret for brief@example.com"),
])
def test_smtp_failure_preserves_other_routes_and_never_retries_via_resend(result):
    with patch("smtplib.SMTP_SSL") as smtp, patch("requests.post", return_value=response(204)) as post:
        server = smtp.return_value.__enter__.return_value
        if isinstance(result, Exception):
            server.login.side_effect = result
        else:
            server.send_message.return_value = result
        with pytest.raises(NotificationError) as exc:
            notifier.deliver(REPORT, SMTP | RESEND | DISCORD)
    assert "smtp" in str(exc.value).lower()
    assert "@" not in str(exc.value) and "smtp-secret" not in str(exc.value)
    assert post.call_count == 1 and post.call_args.args[0] == HOOK


@pytest.mark.parametrize("extra", [
    {"SMTP_PORT": "smtp-secret"}, {"SMTP_PORT": "0"}, {"SMTP_PORT": "65536"},
    {"EMAIL_TO": "a@example.com\nBcc: b@example.com"},
])
def test_invalid_smtp_configuration_fails_before_connecting(extra):
    with patch("smtplib.SMTP_SSL") as smtp, patch("smtplib.SMTP") as starttls:
        with pytest.raises(NotificationError) as exc:
            notifier.deliver(REPORT, SMTP | extra)
        smtp.assert_not_called()
        starttls.assert_not_called()
    assert "smtp" in str(exc.value).lower()
    assert "@" not in str(exc.value) and "smtp-secret" not in str(exc.value)
