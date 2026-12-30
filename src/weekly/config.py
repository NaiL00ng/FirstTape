"""The weekly language is independent of both daily markets."""
from collections.abc import Mapping

from ..language import resolve_language

WEEKLY_DIGEST_LANGUAGE = "Mandarin"
REPORT_LOCATION = "Global"
TITLE_EN = "Capital Markets & USD Liquidity Weekly"


def language(env: Mapping[str, str]) -> str:
    return resolve_language("WEEKLY_DIGEST_LANGUAGE", WEEKLY_DIGEST_LANGUAGE, env)


def report_location(env: Mapping[str, str]) -> str:
    """A display label only. Cutoffs and timestamps stay on the New York clock."""
    label = env.get("REPORT_LOCATION", "").strip() or REPORT_LOCATION
    if not label.isprintable() or len(label) > 32:
        raise ValueError("REPORT_LOCATION must be a printable label of at most 32 characters")
    return label
