import json
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest

pytest.importorskip("jsonschema")
pytest.importorskip("matplotlib")
from src.weekly import main
from src.summarizer import SummaryError


NOW = datetime(2026, 12, 20, 21, 22, tzinfo=UTC)
ENV = {"BRIEF_AUTOMATIC": "true", "BRIEF_EDITION_DATE": "2026-12-20",
       "SMTP_USER": "a@example.org", "SMTP_PASSWORD": "unused", "EMAIL_TO": "b@example.org"}


@pytest.fixture
def app(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "STATE", tmp_path/"state"/"seen_urls_weekly.json")
    monkeypatch.setattr(main, "OUT", tmp_path/"preview")
    monkeypatch.setattr(main, "clock", lambda: NOW)
    monkeypatch.setattr(main, "load_prices", lambda d: ({"srf": {d: 12}}, {}, []))
    story = dict(id="n1", source="A", title="标题", summary="摘要", date="2026-12-18",
                 url="https://example.org/link?utm_source=rss")
    batch = dict(news=[dict(name="A", items=[story])], depth=[], coverage={"A": 1}, warnings=[])
    monkeypatch.setattr(main, "load_news", MagicMock(return_value=batch))
    monkeypatch.setattr(main.editorial, "generate", MagicMock(return_value={"themes": ["主线"]*3}))
    pdf = tmp_path/"weekly-digest-2026-12-20.pdf"
    pdf.write_bytes(b"%PDF-fake")
    monkeypatch.setattr(main.render, "publish", MagicMock(return_value=pdf))
    sender = MagicMock()
    monkeypatch.setattr(main, "_send_smtp", sender)
    return sender, ENV | {"GITHUB_OUTPUT": str(tmp_path/"out")}


def test_previews_do_not_write_and_week_uses_edition_cutoff(app, tmp_path):
    sender, env = app
    main.run(True, env)
    sender.assert_not_called()
    main.editorial.generate.assert_not_called()
    main.load_news.assert_called_once_with(NOW-timedelta(minutes=22), set())
    assert not main.STATE.exists() and not (tmp_path/"out").exists()
    with pytest.raises(ValueError):
        main.run(True, env | {"BRIEF_EDITION_DATE": "2026-12-19"})


def test_keyed_preview_reports_real_source_health_without_sending(app, caplog):
    caplog.set_level("INFO")
    sender, env = app
    main.load_news.return_value["coverage"] = {"A": 1, "B": 0, "C": None}
    main.run(True, env | {"LLM_API_KEY": "private-key"})
    main.editorial.generate.assert_called_once()
    sender.assert_not_called()
    assert not main.STATE.exists()
    assert "series=1/1" in caplog.text and "feeds=2/3" in caplog.text and "nonempty=1" in caplog.text
    assert "dry_run=true smtp=skipped state=unchanged" in caplog.text and "private-key" not in caplog.text


def test_email_and_published_only_ledger(app, tmp_path):
    sender, env = app
    daily = tmp_path/"state"/"seen_urls.json"
    daily.parent.mkdir()
    daily.write_bytes(b"unchanged")
    main.run(False, env)
    msg, _ = sender.call_args.args
    assert msg["Subject"] == "[Weekly Digest] 资本市场与美元流动性周报 · 2026-12-20"
    assert "紧张" in msg.get_body(("html",)).get_content()
    assert next(msg.iter_attachments()).get_payload(decode=True) == b"%PDF-fake"
    assert daily.read_bytes() == b"unchanged"
    assert list(json.loads(main.STATE.read_text())) == ["https://example.org/link"]
    assert (tmp_path/"out").read_text().strip() == "delivered=true"
    main.run(True, env)
    assert main.load_news.call_args.args[1] == {"https://example.org/link"}


@pytest.mark.parametrize("failure", ["smtp", "pdf", "model"])
def test_delivery_failure_preserves_state(app, tmp_path, failure):
    sender, env = app
    target = {"smtp": sender, "pdf": main.render.publish, "model": main.editorial.generate}[failure]
    target.side_effect = SummaryError("拒绝")
    with pytest.raises(SummaryError):
        main.run(False, env)
    assert not main.STATE.exists() and not (tmp_path/"out").exists()
    if failure != "smtp":
        sender.assert_not_called()


def test_finish_after_deadline(app, tmp_path, monkeypatch):
    sender, env = app
    monkeypatch.setattr(main, "clock", MagicMock(side_effect=[NOW, NOW, NOW.replace(hour=23, minute=17)]))
    main.run(False, env)
    sender.assert_not_called()
    assert (tmp_path/"out").read_text().strip() == "expired=true"
    assert not main.STATE.exists()


def test_manual_date_and_midnight(app, monkeypatch):
    sender, env = app
    start = datetime(2026, 12, 22, 4, 59, tzinfo=UTC)
    monkeypatch.setattr(main, "clock", MagicMock(side_effect=[start, start, start+timedelta(minutes=2)]))
    with pytest.raises(ValueError, match="午夜"):
        main.run(False, env | {"BRIEF_AUTOMATIC": "false"})
    sender.assert_not_called()
    assert not main.STATE.exists()


def test_late_run_skips_ingestion_and_never_marks_delivery(app, monkeypatch, tmp_path):
    sender, env = app
    monkeypatch.setattr(main, "clock", lambda: NOW.replace(hour=23))
    main.run(False, env)
    assert (tmp_path/"out").read_text().strip() == "expired=true"
    main.load_news.assert_not_called()
    sender.assert_not_called()


def test_empty_data_cannot_trigger_mail_or_model(app, monkeypatch):
    sender, env = app
    monkeypatch.setattr(main, "load_prices", lambda d: ({}, {}, []))
    with pytest.raises(ValueError, match="可用指标"):
        main.run(False, env)
    main.editorial.generate.assert_not_called()
    sender.assert_not_called()


def test_automatic_cannot_send_before_slot(app, monkeypatch):
    sender, env = app
    monkeypatch.setattr(main, "clock", lambda: NOW.replace(minute=16, second=59))
    with pytest.raises(ValueError):
        main.run(False, env)
    sender.assert_not_called()


def test_weekly_dashboard_on_disk_before_editing(app):
    _, env = app

    def check(data, env):
        assert json.loads((main.OUT/"weekly_data.json").read_text("utf-8")) == data
        return {"themes": ["主线"]*3}

    main.editorial.generate.side_effect = check
    main.run(True, env | {"LLM_API_KEY": "mock"})
    main.editorial.generate.assert_called_once()


@pytest.mark.parametrize("env,expected", [({}, None), ({"LLM_API_KEY": "mock"}, "gpt-6.2-sol"),
                                         ({"LLM_API_KEY": "mock", "LLM_MODEL": "  custom-name "}, "custom-name")])
def test_disclosure_records_only_the_requested_model(app, env, expected):
    sender, base = app
    main.run(True, base | env)
    data = main.render.publish.call_args.args[1]
    assert data["editor_model"] == expected
    assert data["generated"] == "2026-12-20 16:22 EST"
    sender.assert_not_called()


def test_issue_and_cutoff_do_not_shift_when_editing_takes_minutes(app, monkeypatch):
    _, env = app
    monkeypatch.setattr(main, "clock", MagicMock(side_effect=[NOW, NOW + timedelta(minutes=3)]))
    main.run(True, env | {"LLM_API_KEY": "mock"})
    data = main.render.publish.call_args.args[1]
    assert data["edition"] == "2026-12-20"
    assert data["cutoff"] == "2026-12-20 16:00 EST"
    assert data["generated"] == "2026-12-20 16:25 EST"


def prepare(app, tmp_path, *, automatic="true"):
    sender, env = app
    env = env | {"BRIEF_AUTOMATIC": automatic, "GITHUB_RUN_ID": "88", "GITHUB_RUN_ATTEMPT": "1",
                 "RUNNER_TEMP": str(tmp_path), "GITHUB_ACTIONS": "true", "LLM_API_KEY": "test"}
    pdf = main.OUT/"weekly-digest-2026-12-20.pdf"

    def publish(folder, data, copy):
        main.render.save(folder/"weekly_data.json", data)
        main.render.save(folder/"weekly_editorial.json", copy)
        pdf.write_bytes(b"%PDF-test")
        return pdf

    main.render.publish.side_effect = publish
    main.run(False, {k: v for k, v in env.items() if not k.startswith(("SMTP_", "EMAIL_"))}, prepare=True)
    assert not main.STATE.exists() and not sender.called
    digest = (tmp_path/"out").read_text().strip().removeprefix("prepared=")
    assert len(digest) == 64
    main.render.save(tmp_path/"delivery.json", dict(market="weekly", date="2026-12-20", run_id="88", attempt="1"))
    return env | {"BRIEF_PACKAGE_SHA256": digest, "BRIEF_RESERVATION_ID": "227"}


def test_prepared_package_only_sends_after_reservation_and_never_regenerates(app, tmp_path, caplog):
    caplog.set_level("INFO")
    env = prepare(app, tmp_path)
    env.pop("LLM_API_KEY")
    main.deliver_prepared(env)
    sender, _ = app
    sender.assert_called_once()
    assert next(sender.call_args.args[0].iter_attachments()).get_payload(decode=True) == b"%PDF-test"
    assert main.editorial.generate.call_count == main.render.publish.call_count == 1
    assert "weekly smtp=accepted" in caplog.text and "example.org" not in caplog.text
    assert main.STATE.exists() and "delivered=true" in (tmp_path/"out").read_text()


@pytest.mark.parametrize("file", ["weekly_data.json", "weekly_editorial.json", "weekly-digest-2026-12-20.pdf"])
def test_tampered_prepared_package_cannot_be_sent(app, tmp_path, file):
    env = prepare(app, tmp_path)
    path = main.OUT/file
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError):
        main.deliver_prepared(env)
    app[0].assert_not_called()
    assert not main.STATE.exists()


@pytest.mark.parametrize("field,value", [("BRIEF_RESERVATION_ID", ""), ("BRIEF_RESERVATION_ID", "0"),
    ("BRIEF_PACKAGE_SHA256", ""), ("GITHUB_RUN_ID", "89"), ("GITHUB_RUN_ATTEMPT", "2"),
    ("BRIEF_EDITION_DATE", "2026-12-13"), ("BRIEF_AUTOMATIC", "false"), ("DRY_RUN", "true")])
def test_reservation_is_bound_to_exact_production_run(app, tmp_path, field, value):
    env = prepare(app, tmp_path)
    with pytest.raises(ValueError):
        main.deliver_prepared(env | {field: value})
    app[0].assert_not_called()
    assert not main.STATE.exists()


def test_send_phase_failure_preserves_original_state(app, tmp_path):
    env = prepare(app, tmp_path)
    main.STATE.parent.mkdir()
    main.STATE.write_text("{}")
    app[0].side_effect = main.NotificationError("SMTP unavailable")
    with pytest.raises(main.NotificationError):
        main.deliver_prepared(env)
    assert main.STATE.read_text() == "{}"
    assert "delivered" not in (tmp_path/"out").read_text()


@pytest.mark.parametrize("automatic,should_send", [("true", False), ("false", True)])
def test_separate_send_step_rechecks_deadline(app, tmp_path, monkeypatch, automatic, should_send):
    env = prepare(app, tmp_path, automatic=automatic)
    monkeypatch.setattr(main, "clock", lambda: NOW.replace(hour=23))
    main.deliver_prepared(env)
    assert app[0].called == main.STATE.exists() == should_send
    assert ("expired=true" in (tmp_path/"out").read_text()) != should_send


def test_preparation_rejects_missing_model_and_implicit_live_send_in_actions(app, tmp_path):
    with pytest.raises(SummaryError):
        main.run(False, app[1], prepare=True)
    with pytest.raises(ValueError):
        main.run(False, app[1] | {"GITHUB_ACTIONS": "true"})
    assert not (tmp_path/"out").exists()
    app[0].assert_not_called()


def test_prepared_issue_cannot_cross_ny_midnight(app, tmp_path, monkeypatch):
    env = prepare(app, tmp_path, automatic="false")
    monkeypatch.setattr(main, "clock", lambda: NOW + timedelta(days=1))
    with pytest.raises(ValueError, match="午夜"):
        main.deliver_prepared(env)
    app[0].assert_not_called()


@pytest.mark.parametrize("which", ["model", "pdf"])
def test_failed_build_never_signals_prepared(app, tmp_path, which):
    target = main.editorial.generate if which == "model" else main.render.publish
    target.side_effect = SummaryError("stopped")
    with pytest.raises(SummaryError):
        main.run(False, app[1] | {"LLM_API_KEY": "test"}, prepare=True)
    assert not (tmp_path/"out").exists()
    assert not main.STATE.exists() and not app[0].called


@pytest.mark.parametrize("hour,minute,second", [(21, 17, 0), (23, 16, 59)])
def test_weekly_shifted_window_preserves_editorial_cutoff(app, monkeypatch, hour, minute, second):
    sender, env = app
    monkeypatch.setattr(main, "clock", lambda: NOW.replace(hour=hour, minute=minute, second=second))
    main.run(False, env)
    sender.assert_called_once()
    main.load_news.assert_called_once_with(NOW.replace(minute=0), set())
