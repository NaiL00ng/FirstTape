"""Language selection and English prose checks shared by the three editions."""
from collections.abc import Mapping
from decimal import Decimal
import re

CJK = re.compile(r"[\u2e80-\u30ff\u3400-\u9fff\uf900-\ufaff\uff01-\uff60\U00020000-\U000323af]")
_WORD = re.compile(r"[A-Za-z0-9]+(?:[.,'’/\-][A-Za-z0-9]+)*")
_ABBR = re.compile(r"\b(?:(?:[A-Za-z]\.){2,}|(?:Mr|Ms|Mrs|Dr|Prof|St|No|vs|Inc|Co|Corp|Ltd|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.)(?=\s+\S)", re.I)


def resolve_language(key: str, default: object, env: Mapping[str, str]) -> str:
    """An unselected Actions choice is an empty string. No language aliases."""
    def canonical(value: object) -> str:
        if isinstance(value, str) and (normalized := value.strip().lower()) in {"english", "mandarin"}:
            return normalized.title()
        raise ValueError(f"{key} must be 'English' or 'Mandarin'")

    configured = canonical(default)
    if key not in env or (env[key] == "" and env.get("GITHUB_ACTIONS") == "true"):
        return configured
    return canonical(env[key])


def english_text(text: str) -> bool:
    return bool(re.search("[A-Za-z]", text)) and not CJK.search(text)


def word_count(text: str) -> int:
    return len(_WORD.findall(text))


def sentence_count(text: str) -> int:
    """Count terminal stops, ignoring financial decimals and common abbreviations."""
    def mask(m: re.Match) -> str:
        if re.match(r"\s+(?:It|They|He|She|The|This|These|That|Those|Its|But|We)\b", m.string[m.end():]):
            return m[0]
        return m[0].replace(".", "")

    masked = _ABBR.sub(mask, text.strip())
    return len(re.findall(r"""[.!?]+(?=["'’”)]*(?:\s|$))""", masked))


# Only exact unit changes are permitted; do not add converted values to other stories.
_YUAN = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(万亿元|亿元|万元|元)")
_EN_YUAN = re.compile(r"\b(?:CNY|RMB)\s*(\d[\d,]*(?:\.\d+)?)\s*(trillion|tn|billion|bn|million|mn|m)\b"
                      r"|(?<![\d.])(\d[\d,]*(?:\.\d+)?)\s*(trillion|tn|billion|bn|million|mn|m)\s+yuan\b", re.I)


def check_yuan(text: str, source: str) -> str:
    """Remove only amounts which match the source to the yuan before checking other digits."""
    units = {"万亿元": 12, "亿元": 8, "万元": 4, "元": 0, "trillion": 12, "tn": 12,
             "billion": 9, "bn": 9, "million": 6, "mn": 6, "m": 6}

    def amount(m: re.Match) -> Decimal:
        n, unit = m.groups()[:2] if m[1] else m.groups()[2:]
        return Decimal(n.replace(",", "") + "e" + str(units[unit.lower()]))

    amounts = {amount(m) for m in _YUAN.finditer(source.replace(",", ""))}
    amounts.update(amount(m) for m in _EN_YUAN.finditer(source))

    def checked(m: re.Match) -> str:
        if amount(m) not in amounts:
            raise ValueError("unsupported CNY amount")
        return " "

    return _EN_YUAN.sub(checked, text)
