from datetime import UTC, datetime, timedelta
from pathlib import Path

from src.dedup import load_seen, normalize_url, select_items, write_seen
from src.models import Item


NOW = datetime(2026, 6, 2, 12, tzinfo=UTC)


def test_canonical_keys_preserve_identity_and_original_links():
    first = "https://EXAMPLE.org:443/doc?id=1&utm_source=rss#read"
    assert normalize_url(first) == normalize_url("https://example.org/doc?id=1")
    assert normalize_url(first) != normalize_url("https://example.org/doc?id=2")
    newer = Item("HN", "chip", "https://example.org/doc?id=1", NOW, priority=10)
    official = Item("SEC", "chip disclosure", first, NOW - timedelta(hours=1), priority=90)
    assert select_items([newer, official], {}, NOW, 26, [], []) == [official]


def test_window_exclusions_and_seen_links():
    def item(i, hours, title="market news"):
        return Item("rss", title, f"https://example.org/{i}", NOW - timedelta(hours=hours))

    boundary = item(1, 26)
    inputs = [boundary, item(2, 27), item(3, -1), item(4, 2), item(5, 2, "Sponsored post")]
    assert select_items(inputs, {"https://example.org/4": NOW}, NOW, 26, [], ["sponsored"]) == [boundary]


def test_state_expires_after_14_days_without_mutating_on_read(tmp_path: Path):
    path = tmp_path / "state" / "seen_urls.json"
    border = NOW - timedelta(days=14)
    write_seen(path, {"https://a.test/": border, "https://b.test/": border - timedelta(seconds=1)})
    before = path.read_bytes()
    assert load_seen(path, NOW, 14) == {"https://a.test/": border}
    assert path.read_bytes() == before
