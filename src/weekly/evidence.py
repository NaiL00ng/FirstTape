"""Evidence checks scoped to one weekly news story or column, never the whole feed."""
import calendar
from decimal import Decimal
import re
import unicodedata

from ..summarizer import SummaryError
from .news import (TITLE_STOPS, _MULTIPLIER, _NON_US_DOLLAR, _NUMBER, _SCALE,
                   normalize_usd, unescape_dollars)

_ISSUERS = ("OpenAI", "Anthropic", "Cloudflare", "NVIDIA")
_NAMES = (*_ISSUERS, "SpotGamma", "SemiAnalysis", "Fedguy", "Pekingnology", "Brad Setser",
          "Codex", "Claude", "ChatGPT")
_CENTRAL_BANKS = {
    "欧洲央行|欧央行": r"欧洲央行|欧央行|\bECB\b|European Central Bank",
    "美联储|联邦储备": r"美联储|联邦储备|\bFed\b|Federal Reserve|\bFOMC\b",
    "中国人民银行|中国央行": r"人民银行|中国央行|\bPBoC\b|People.s Bank of China",
}
# Restrict pinyin hints to prominent names in titles or bylines. Never reconstruct Hanzi.
_BYLINE = re.compile(
    r"(?:^|\b[Bb]y )((?:Bi|Cai|Chen|Deng|Gao|Guo|He|Hu|Huang|Jin|Li|Lin|Liu|Ma|Wang|Wu|Xi|Xu|Yang|"
    r"Zhang|Zhao|Zhou|Zhu) [A-Z][a-z]{1,14})\b"
)
_WORDS = {name: str(i) for i, name in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve".split())}
_WORD_RE = re.compile(r"\b(" + "|".join(_WORDS) + r")\b", re.I)
_MONTHS = {name: str(i) for i, name in enumerate(calendar.month_name) if i}
_MONTH_RE = re.compile(r"\b(" + "|".join(_MONTHS) + r")\b")
# Keep currency, magnitude and rate units together. A 25 bp move cannot license 25%.
_VALUE = re.compile(
    rf"(?:(?P<currency>{_NON_US_DOLLAR}|US\$|USD|RMB|CNY|HKD|人民币|\$)\s*)?"
    rf"(?P<sign>(?<!\d)[-+])?(?P<number>{_NUMBER})(?:\s*(?P<scale>{_SCALE}))?"
    r"(?:\s*(?P<unit>美元|人民币|港元|元|%|percent(?:age points?)?\b|bps?(?![a-z])|basis points?"
    r"|个?基点|个百分点))?", re.I,
)
_UNITS = {
    "人民币": "CNY", "元": "CNY", "rmb": "CNY", "cny": "CNY", "港元": "HKD", "hkd": "HKD", "hk$": "HKD",
    "美元": "USD", "usd": "USD", "$": "USD", "us$": "USD", "%": "%", "percent": "%",
    "percentage point": "pp", "percentage points": "pp", "个百分点": "pp",
}
_LATIN = re.compile(r"[A-Za-z][A-Za-z0-9]*")
_UNITS_EN = {"bp", "bps", "usd", "rmb", "cny", "hkd"}


def _english_amount(match: re.Match) -> str:
    amount = Decimal(match[2].replace(",", "")) / 10
    return ("about " if match[1] else "") + f"${amount:,.2f} billion"


def material_item(item: dict, *, english: bool = False) -> dict:
    """Keep the exact same evidence for the model and validator, without URLs or hidden text."""
    entry = {k: item[k][:1200] for k in ("id", "title", "summary", "source", "date")}
    for key in ("title", "summary"):
        content = re.sub(r"(?:https?://|www\.)[^\s，。；]+", "", entry[key], flags=re.I)
        entry[key] = normalize_usd(unescape_dollars(content))
        if english:
            # Use the same rounded USD evidence as the Chinese edition, with English units.
            entry[key] = re.sub(r"(约)?([\d,]+\.\d) 亿美元", _english_amount, entry[key])
    text = entry["title"] + " " + entry["summary"]
    entry["keep_names"] = [name for name in _NAMES if name in text or
                           (entry["source"] == name and name in _ISSUERS)]
    for name in dict.fromkeys(_BYLINE.findall(text)):
        if not re.search(re.escape(name) + r"\s*[(（][一-鿿]{2,6}[)）]", text):
            entry["keep_names"].append(name)
    return entry


def _has_decision(news: list[dict], bank: str, decision: str) -> bool:
    uncertain = (r"\b(?:may(?!\s+\d)|might|could|would|not|expect\w*|forecast\w*|propos\w*)\b"
                 r"|预计|可能|并未|拟议|预期")
    for item in news:
        for line in re.split(r"(?<=[.!?])\s+|[。\n]", item["title"] + "\n" + item["summary"]):
            if not re.search(decision, line, re.I) or re.search(uncertain, line, re.I):
                continue
            # A Fed release can discuss the ECB. Prefer the named bank over the publisher.
            if any(re.search(b, line, re.I) for b in _CENTRAL_BANKS.values() if b != bank):
                continue
            if re.search(bank, item["source"] + " " + line, re.I):
                return True
    return False


def check_policy_actions(news: list[dict], text: str, *, english: bool = False) -> None:
    """Require a matching decision for explicit rate-change claims, excluding forecasts."""
    for alias, bank in _CENTRAL_BANKS.items():
        for action, direction, verbs in (
            ("加息", "上调", r"rais(?:e|es|ed|ing)|hik(?:e|es|ed|ing)|increas(?:e|es|ed)"),
            ("降息", "下调", r"lower(?:s|ed|ing)?|reduc(?:e|es|ed|ing)|cut(?:s|ting)?"),
        ):
            claim = rf"(?:{alias})(?:本周|已|决定|宣布|再次){{0,2}}(?:{action}|{direction}[^，。]{{0,6}}利率)"
            if english:
                claim = (rf"(?:{bank})\s+(?:(?:has|just|again|also|this week|decided to)\s+)*"
                         rf"(?:{verbs})\s+(?:\w+\s+){{0,3}}(?:rates?|target range)\b")
            if not re.search(claim, text, re.I if english else 0):
                continue
            decision = (rf"{action}|{direction}[^，。]{{0,15}}利率|利率[^，。]{{0,6}}{direction}|"
                        rf"\b(?:{verbs})\b.{{0,35}}?\b(?:rates?|target range)\b|"
                        rf"\brates?\b.{{0,12}}?\b(?:{verbs})\b")
            if not _has_decision(news, bank, decision):
                if english:
                    raise SummaryError("A rate decision needs matching evidence for this bank and direction")
                raise SummaryError("央行利率操作缺少对应机构与方向的新闻依据")


def _values(text: str) -> dict[tuple[Decimal, str], set[str]]:
    """Associate numeric evidence with its nearest explicit statistical or auction scope."""
    text = unicodedata.normalize("NFKC", text).replace("−", "-")
    text = re.sub(r"\bCUSIP:\s*[A-Za-z0-9]{9}\b", "", text, flags=re.I)
    text = _MONTH_RE.sub(lambda m: _MONTHS[m[0]], text)
    text = _WORD_RE.sub(lambda m: _WORDS[m[0].lower()], text)
    values = {}
    for token in _VALUE.finditer(text):
        n = Decimal((token["sign"] or "") + token["number"].replace(",", ""))
        n *= _MULTIPLIER.get((token["scale"] or "").lower(), 1)
        unit = (token["unit"] or token["currency"] or "").lower()
        if unit.endswith("$") and unit not in _UNITS:
            unit = unit.strip("$ ").upper()
        key = n, _UNITS.get(unit, "bp" if token["unit"] else unit)
        prefix = text[max(0, token.start()-30):token.start()]
        scope = ""
        for label, pattern in (("同比", "同比"), ("环比", "环比"),
                               ("投标", "Total Tendered|投标总额|总投标额|投标额"),
                               ("获配", "Total Accepted|获配总额|获配额|中标总额")):
            if re.search(rf"(?:{pattern})[^\d,。；]{{0,7}}$", prefix, re.I):
                scope = label
                break
        values.setdefault(key, set()).add(scope)
        if key[1] == "USD" and re.search(r"(?:约[为合]?|近)\s*$", prefix):
            values[key].add("约数")
    return values


def _check_item(item: dict, text: str, other_sources: list[str]) -> None:
    # Only a locally generated ID and a fixed diagnostic can enter logs or the retry prompt.
    key = item["id"] if re.fullmatch(r"[nd]\d+", item["id"]) else "item"
    original = item["title"] + " " + item["summary"]
    evidence = item["source"] + " " + original
    words = set(_LATIN.findall(evidence))
    if (any(name not in text for name in item["keep_names"])
            or any(word not in words and word.lower() not in _UNITS_EN for word in _LATIN.findall(text))
            or re.search("开放人工智能公司|安索匹克|英伟达", text)
            or any(re.search(alias, text) and not re.search(pattern, evidence, re.I)
                   for alias, pattern in _CENTRAL_BANKS.items())):
        raise SummaryError(f"{key} 专名须保留该条 keep_names，不借用或翻译其他名称")
    if re.sub(r"[\s,]", "", normalize_usd(text)) != re.sub(r"[\s,]", "", text):
        raise SummaryError(f"{key} 大额美元金额请使用本条已换算的一位小数和亿美元单位")
    available = _values(original)
    for amount, scopes in _values(text).items():
        if amount not in available:
            raise SummaryError(f"{key} 数字、金额或单位未见于该条素材")
        if "约数" in available[amount] and "约数" not in scopes:
            raise SummaryError(f"{key} 折算金额须保留约数限定")
        known = available[amount] - {"", "约数"}
        if known and scopes - {"", "约数"} - known:
            raise SummaryError(f"{key} 同比、环比或投标与获配口径不符")
    if (re.search("货物贸易|goods trade|trade in goods", original, re.I)
            and not re.search("服务|services", original, re.I)
            and re.search("货物.{0,2}服务|贸易总逆差", text)):
        raise SummaryError(f"{key} 不得扩大货物贸易统计范围")
    if (re.search("未经季节调整|未季调|not seasonally adjusted", original, re.I)
            and re.search("季调后|经季节调整后", text)):
        raise SummaryError(f"{key} 季调口径不符")
    if (re.search("合计罚没|罚没共计|含责任人", original)
            and re.search("单独罚没|单罚|仅对.{1,12}罚没", text)):
        raise SummaryError(f"{key} 合计罚没不得写为单罚")
    for figure in re.findall(r"[零一二三四五六七八九十百千万亿点]+(?:万|亿)(?:美元|元|吨|件|台)", text):
        if figure not in original:
            raise SummaryError(f"{key} 数字或量纲未见于本条素材")
    # Reject clear copy swaps in Chinese even when neither numbers nor names identify the item.
    phrases = re.findall(r"(?=([一-鿿]{8}))", text) if re.search("[一-鿿]", original) else []
    if phrases and not any(p in original for p in phrases) and any(
            p in other for p in phrases for other in other_sources):
        raise SummaryError(f"{key} 正文疑似串用其他条目的原文")


def check_title(source: dict, title: str) -> None:
    """Locate a title defect after the complete article has already failed validation."""
    if not title.strip() or title.strip()[-1] in TITLE_STOPS:
        raise SummaryError("标题不得为空或以停顿、句末标点结尾")
    # Required names may legitimately appear only in the adjacent fact.
    _check_item(material_item(source) | {"keep_names": []}, title, [])


def check_items(sources: list[dict], copy: list[dict]) -> None:
    """Collect per-ID diagnostics so a single bounded rewrite can fix several issues."""
    by_id = {item["id"]: material_item(item) for item in sources}
    if len(by_id) != len(sources):
        raise SummaryError("原始稿件编号重复")
    errors = []
    for row in copy:
        key = row["id"]
        label = key if re.fullmatch(r"[nd]\d+", key) else "item"
        if "title" in row:
            title = row["title"].strip()
            if not title or title[-1] in TITLE_STOPS:
                errors.append(f"{label} 标题不得为空或以停顿、句末标点结尾")
            if not re.fullmatch(r"[^。？！\r\n]+。", row["fact"]):
                errors.append(f"{label} fact 须为一个完整句")
            text = title + "。" + row["fact"]
        else:
            text = row["note"]
        others = [i["title"]+" "+i["summary"] for k, i in by_id.items() if k != key]
        try:
            _check_item(by_id[key], text, others)
        except SummaryError as exc:
            errors.append(str(exc))
    if errors:
        raise SummaryError("。".join(errors))


_EN_SCOPE = {
    r"\b(?:y/y|yoy|year[- ]on[- ]year|from a year (?:ago|earlier))\b": "同比",
    r"\b(?:m/m|mom|month[- ]on[- ]month|from the previous month)\b": "环比",
    r"\b(?:total tendered|tendered|bids? (?:totaled|totalled|received)|received bids? (?:for|of))\b": "投标额",
    r"\b(?:total accepted|accepted|allotted|awarded)\b": "获配额",
    r"\b(?:about|around|roughly|approximately|nearly)\b": "约",
}
_EN_INSTITUTIONS = {
    "PBoC": r"PBoC|People.s Bank of China|人民银行", "NBS": "NBS|National Bureau of Statistics|国家统计局",
    "HKMA": "HKMA|Hong Kong Monetary Authority|香港金融管理局|香港金管局",
    "CSRC": "CSRC|China Securities Regulatory Commission|证监会", "MOFCOM": "MOFCOM|商务部",
    "MIIT": "MIIT|工信部|工业和信息化部", "CFETS": "CFETS|外汇交易中心", "CATL": "CATL|宁德时代",
    "Fed": r"\bFed\b|FOMC|Federal Reserve|美联储", "ECB": r"\bECB\b|European Central Bank|欧洲央行",
}


def _english_values(text: str) -> dict:
    # Keep statistical scope and units attached to the numeral across languages.
    # A hyphen in mid-December or GPT-6.3 is not a negative sign.
    text = re.sub(r"(?<=[A-Za-z])-(?=[A-Za-z0-9])", " ", text)
    for pattern, replacement in _EN_SCOPE.items():
        text = re.sub(pattern, replacement, text, flags=re.I)
    for word, n in zip("一二三四五六七八九十两", (*range(1, 11), 2)):
        text = re.sub(word + r"(?=个月|年期|周|种|项|类|个|家|名|只)", str(n), text)
    text = re.sub(r"(?<=\d)厘", "%", text)
    text = re.sub(r"(\d[\d,.]*%?)\s*(同比|环比)", r"\2\1", text)
    text = re.sub(r"(\d[\d,.]*) (?:billion|million) yuan\b", lambda m: "CNY " + m[0][:-5], text, flags=re.I)
    return _values(text)


def check_english_item(source: dict, copy: dict, sources: list[dict], *, title_only: bool = False) -> None:
    """Bind a translation to a single public record without treating English prose as new names."""
    item = material_item(source, english=True)
    original = item["title"] + " " + item["summary"]
    text = " ".join(v for k, v in copy.items() if k != "id")
    if not title_only and any(name not in text for name in item["keep_names"]):
        raise SummaryError("Keep the exact source names listed in keep_names")
    evidence = item["source"] + " " + original
    for name, pattern in _EN_INSTITUTIONS.items():
        if re.search(rf"\b{name}\b", text) and not re.search(pattern, evidence, re.I):
            raise SummaryError("Institution is not supported by this article")
    if any(n in text and n not in evidence for n in _NAMES):
        raise SummaryError("Do not import a proper name from another article")
    available = _english_values(original)
    for amount, scopes in _english_values(text).items():
        if amount not in available:
            raise SummaryError("Use only numbers, signs, currencies and units from this item")
        if "约数" in available[amount] and "约数" not in scopes:
            raise SummaryError("Keep 'about' before rounded amounts")
        known = available[amount] - {"", "约数"}
        if known and scopes - {"", "约数"} - known:
            raise SummaryError("Do not swap comparison periods or amounts tendered and accepted")
    if (re.search("货物贸易|goods trade|trade in goods", original, re.I)
            and not re.search("服务|services", original, re.I)
            and re.search("goods and services|total trade deficit", text, re.I)):
        raise SummaryError("Keep the goods-only scope")
    if (re.search("未经季节调整|未季调|not seasonally adjusted|unadjusted", original, re.I)
            and re.search(r"(?<!not )seasonally adjusted", text, re.I)):
        raise SummaryError("Seasonal adjustment is not supported")
    if (re.search("合计罚没|罚没共计|含责任人", original)
            and re.search("company alone|solely|only the company", text, re.I)):
        raise SummaryError("Do not present a combined fine as a company-only fine")
    # Guard against verbatim swaps even if both articles mention the same issuer.
    phrases = re.findall(r"(?=(\b[a-z]+(?: [a-z]+){7}\b))", text.lower())
    if phrases and not any(p in original.lower() for p in phrases) and any(
            p in (s["title"] + " " + s["summary"]).lower()
            for s in sources if s["id"] != item["id"] for p in phrases):
        raise SummaryError("Do not borrow wording from another item")
