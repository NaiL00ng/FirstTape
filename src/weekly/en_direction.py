"""Check English weekly observations, keeping close-to-close moves separate from peaks."""
import re

from ..summarizer import SummaryError

_SUBJECT = {
    "spx": r"S&P(?:\s*500)?|SPX|large[- ]caps",
    "ndx": r"Nasdaq(?:[- ]100)?|NDX",
    "rut": r"Russell(?:\s*2000)?|small[- ]caps",
    "vix": r"VIX|implied volatility",
    "csi300": r"CSI\s*300", "hstech": r"Hang Seng Tech|HSTECH",
    "y2": r"(?:US\s+)?(?:2Y|(?:two|2)[- ]year|short[- ]end|front[- ]end)(?:\s+(?:US\s+)?Treasury)?(?:\s+(?:yields?|rates?))?",
    "y10": r"(?:US\s+)?(?:10Y|(?:ten|10)[- ]year|long(?:[- ](?:term|end))?)(?:\s+(?:US\s+)?Treasury)?(?:\s+(?:yields?|rates?))?",
    "yields": r"(?:US )?Treasury yields",
    "curve": r"(?:Treasury |yield )?curve|(?:10Y\s*[-–−/]\s*2Y|2s10s|term) (?:slope|spread)|2s10s",
    "dxy": r"DXY|(?:US )?dollar index", "usdcny": r"USD\s*/\s*CNY",
    "yuan": r"(?:Chinese )?yuan|renminbi|(?<!/)CNY",
    "gold": r"gold(?: prices?)?", "wti": r"(?:WTI(?: crude)?|crude(?: oil)?|oil)(?: prices?)?",
    "tga": r"(?:TGA|Treasury General Account|Treasury cash)(?: balance)?",
    "ratio": r"reserv(?:e|es)(?:[- /]+(?:to[- ]+)?(?:bank )?assets?)?[- ]ratio|reserves / bank assets",
    "reserves": r"(?:bank(?:ing system)? )?(?:reserves|reserve balances?)",
    "funding": r"SOFR\s*(?:[-–−/]|minus)\s*IORB(?: spread| gap)?|(?:overnight |repo |short[- ]term )?(?:funding |repo )spread",
    "srf": r"(?:SRF|standing repo(?: facility)?)(?: usage| use| borrowing| volumes?| take[- ]?up)?",
    "rrp": r"(?:ON RRP|overnight reverse repo|reverse repo)(?: usage| use| balances?| volumes?| take[- ]?up)?",
}
_UP = (r"rose|ris(?:es?|ing)|risen|climb(?:s|ed|ing)?|gain(?:s|ed|ing)?|ralli(?:ed|es)|rally(?:ing)?|"
       r"advance(?:s|d)?|surge(?:s|d)?|jump(?:s|ed)?|rebound(?:s|ed)?|increas(?:e|es|ed|ing)|"
       r"widen(?:s|ed|ing)?|steepen(?:s|ed|ing|er)?|expand(?:s|ed)?|higher|grew|"
       r"steeper|wider|stronger|strengthen(?:s|ed|ing)?|appreciat(?:e|es|ed)|firm(?:s|ed)?|moved up|went up|up")
_DOWN = (r"fell|fall(?:s|en|ing)?|lost(?: ground)?|declin(?:e|es|ed|ing)|dropped|drops?|slid|slip(?:s|ped)?|"
         r"ebbed|eased|retreat(?:ed|s)?|shrank|decreas(?:e|es|ed|ing)|lower|down|"
         r"narrow(?:s|ed|ing)?|flatten(?:s|ed|ing|er)?|contract(?:s|ed)?|compress(?:es|ed)?|"
         r"flatter|narrower|weaker|sold off|weaken(?:s|ed|ing)?|soften(?:s|ed)?|depreciat(?:e|es|ed)|moved down|went down")
_MOVE = rf"(?P<up>{_UP})|(?P<down>{_DOWN})"
_CONNECT = (r"(?:\s+(?:also|both|further|again|sharply|slightly|marginally|modestly|still|"
            r"then|edged|moved|ended|finished|closed|traded|have|had|has|was|were|is|are|"
            r"saw a|posted a|recorded a|turned|became|bull|bear|continued to|"
            r"this week|over the week|week on week|on the week)){0,3}\s+")
_PEAK = r"(?:(?:its|the|their) )?(?:(?:four|4)[- ]week |(?:last|this|prior) week.s |weekly )?(?:high|peak|maximum)\b"
_CONDITIONAL = re.compile(r"\b(?:(?:if|unless|whether)\b[^.;]*|(?:could|might|would|should|may|expect\w*)\b[^.,;]*)$", re.I)
_FORWARD = {k: re.compile(rf"\b(?:{name})\b{_CONNECT}(?:{_MOVE})\b", re.I) for k, name in _SUBJECT.items()}
_REVERSE = {k: re.compile(rf"\b(?:{_MOVE})\s+(?:(?:in|of) (?:the )?)?(?:{name})\b", re.I)
            for k, name in _SUBJECT.items()}


def _peak_gap(context: dict, comparison: str) -> float | None:
    peak = context.get("peak_prev" if re.search(r"(?:last|prior) week", comparison, re.I)
                       else "peak_1w" if re.search(r"this week|weekly", comparison, re.I) else "peak_4w")
    latest = context.get("latest")
    return latest["value"] - peak["value"] if latest and peak else None


def _check_peak(text: str, key: str, context: dict) -> None:
    pattern = (rf"\b(?:{_SUBJECT[key]})\b(?: [a-z]+){{0,4}}? "
               rf"(?P<sign>above|below|exceeded|matched|back at|higher than|lower than) {_PEAK}")
    for match in re.finditer(pattern, text, re.I):
        if _CONDITIONAL.search(text[:match.start()]):
            continue
        diff = _peak_gap(context, match[0])
        sign = match["sign"].lower()
        if (diff is None or (sign in ("above", "exceeded", "higher than") and diff <= 0)
                or (sign in ("below", "lower than") and diff >= 0)
                or (sign in ("matched", "back at") and diff != 0)):
            raise SummaryError("Liquidity peak comparison conflicts with the dated observations")


def check_directions(data: dict, text: str) -> None:
    rows = {r["key"]: r for r in data["markets"] + data["pipes"]}
    # A general statement about Treasury yields is testable only when both quoted tenors agree.
    short, long = (rows.get(k, {}).get("changes", [None])[0] for k in ("y2", "y10"))
    if short and long and short * long > 0:
        rows["yields"] = rows["y10"]
    contexts = data.get("liquidity_context", {})
    for key in _SUBJECT:
        row = rows.get("usdcny" if key == "yuan" else key)
        if not row:
            continue
        week = row["changes"][0]
        if key in ("funding", "srf"):
            _check_peak(text, key, contexts.get(key, {}))
        for rx in (_FORWARD[key], _REVERSE[key]):
            for match in rx.finditer(text):
                if _CONDITIONAL.search(text[:match.start()]):
                    continue
                # Avoid reading a tenor within a named spread as a yield move.
                if key in ("y2", "y10") and (re.search(r"10Y\s*[-–−/]\s*$", text[:match.start()], re.I)
                                            or re.match(r"\s*[-–−/]\s*2Y", text[match.end():], re.I)):
                    continue
                if key == "reserves" and re.match(r" / bank assets", text[match.end():], re.I):
                    continue
                direction = 1 if match["up"] else -1
                basis = re.match(rf"\s+(?:from|off|relative to|versus|vs\.?) {_PEAK}", text[match.end():], re.I)
                delta = _peak_gap(contexts.get(key, {}), basis[0]) if basis and key in contexts else week
                if key == "yuan":
                    direction *= -1
                if delta is None or direction * delta <= 0:
                    raise SummaryError(f"Direction conflicts with {key} observations or comparison period")
    tga = rows.get("tga", {}).get("tag")
    if ((tga == "Drain" and re.search(r"\b(?:TGA|Treasury) (?:injected|released) (?:cash|liquidity)", text, re.I))
            or (tga == "Injection" and re.search(r"\b(?:TGA|Treasury) (?:drained|absorbed) (?:cash|liquidity)", text, re.I))):
        raise SummaryError("Fiscal cash flow conflicts with the TGA signal")
    if re.search(r"\b(?:rate (?:hike|cut)|policy decision|data release) (?:drove|caused|sparked|lifted)\b", text, re.I):
        raise SummaryError("A weekly move does not establish event causality")
