"""Collect recent company filings from the SEC EDGAR company Atom feed."""

from datetime import datetime, timezone
import logging
import re
import time
from urllib.parse import urlsplit, urlunsplit
from xml.etree import ElementTree as ET

import requests

from src.endpoints import require_official
from src.models import Item


URL = "https://www.sec.gov/cgi-bin/browse-edgar"
ATOM = "{http://www.w3.org/2005/Atom}"
FORMS = {"8-K", "10-K", "10-Q"}
LOG = logging.getLogger(__name__)
CONTACT = re.compile(r"[\w.!#$%&'*+/=?^`{|}~-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+", re.ASCII)


def _declared(user_agent: str) -> bool:
    if not user_agent or not user_agent.isascii() or not user_agent.isprintable():
        return False
    contact = CONTACT.search(user_agent)
    return bool(contact and re.search(r"[A-Za-z]", user_agent[:contact.start()]))


def _filing_url(entry: ET.Element) -> str:
    for link in entry.findall(ATOM + "link"):
        if link.get("rel", "alternate") != "alternate":
            continue
        parts = urlsplit(link.get("href", ""))
        if (parts.scheme in {"https", "http"} and parts.netloc.lower() in {"www.sec.gov", "sec.gov"}
                and parts.path.startswith("/Archives/edgar/")):
            return urlunsplit(("https", parts.netloc, parts.path, parts.query, ""))
    raise ValueError("filing URL")


def _items(root: ET.Element, ticker: str, forms: set[str]) -> tuple[list[Item], int]:
    if root.tag != ATOM + "feed":
        raise ValueError("expected Atom feed")
    items: list[Item] = []
    invalid = 0
    for entry in root.findall(ATOM + "entry"):
        title = " ".join((entry.findtext(ATOM + "title") or "").split())
        category = entry.find(ATOM + "category")
        form = (category.get("term", "") if category is not None else "") or title.split(" - ", 1)[0]
        if form not in forms:
            continue
        try:
            published = datetime.fromisoformat(entry.findtext(ATOM + "updated") or "")
            if published.tzinfo is None:
                raise ValueError("missing time zone")
            url = _filing_url(entry)
        except ValueError:
            invalid += 1
            continue
        description = title.removeprefix(f"{form} - ")
        display = f"{ticker} · {form}"
        if description and description != form:
            display += f" · {description}"
        accession = entry.findtext(".//" + ATOM + "accession-number")
        items.append(Item(source="SEC EDGAR", title=display, url=url,
                          published=published.astimezone(timezone.utc),
                          summary=f"申报编号 {accession}" if accession else "", priority=90))
    return items, invalid


def _company_feed(session: requests.Session, url: str, params: dict, agent: str,
                  timeout: float, ticker: str) -> tuple[int, ET.Element]:
    require_official("sec", url)
    attempt = 0
    while True:
        delay = 0.5 * 2 ** attempt
        try:
            response = session.get(url, params=params, headers={"User-Agent": agent},
                                   timeout=timeout, allow_redirects=False)
            response.raise_for_status()
            if not 200 <= response.status_code < 300:
                raise ValueError("Unexpected financial data redirect")
            return response.status_code, ET.fromstring(response.content)
        except (requests.RequestException, ET.ParseError) as exc:
            response = getattr(exc, "response", None)
            code = response.status_code if response is not None else None
            if attempt == 2 or (code is not None and code not in (408, 429, 500, 502, 503, 504)):
                raise
            if response is not None and (retry := response.headers.get("Retry-After")):
                if not retry.isdecimal() or int(retry) > 5:
                    raise
                delay = max(delay, int(retry))
            LOG.warning("SEC %s: %s retry=%s delay=%.2fs", ticker, code or type(exc).__name__, attempt + 1, delay)
            time.sleep(delay)
            attempt += 1


def fetch(
    session: requests.Session, cfg: dict, user_agent: str, timeout: float,
) -> tuple[list[Item], list[str]]:
    if not _declared(user_agent):
        return [], ["SEC：请在 SEC_USER_AGENT 中填写应用或机构名称和联系邮箱，已跳过 EDGAR 采集。"]
    forms = {str(form) for form in cfg.get("forms", FORMS)}
    items: list[Item] = []
    warnings: list[str] = []
    attempted = False
    for company in cfg.get("companies", []):
        cik = str(company.get("cik", "")) if isinstance(company, dict) else ""
        if not re.fullmatch(r"[0-9]{1,10}", cik) or int(cik) == 0:
            warnings.append("SEC：已跳过缺少有效 CIK 的公司。")
            continue
        ticker = str(company.get("ticker") or cik)
        if attempted:
            time.sleep(0.25)
        attempted = True
        try:
            status, root = _company_feed(session, cfg.get("url", URL), {
                "action": "getcompany", "CIK": cik.zfill(10), "count": 100, "output": "atom",
                "owner": "include" if "4" in forms else "exclude",
            }, user_agent.strip(), timeout, ticker)
            collected, invalid = _items(root, ticker, forms)
            items.extend(collected)
            LOG.info("SEC %s: HTTP %d, %d matching filings", ticker, status, len(collected))
            if invalid:
                warnings.append(f"SEC {ticker}：{invalid} 条申报缺少有效时间或文件链接。")
        except (requests.RequestException, ET.ParseError, ValueError) as exc:
            response = getattr(exc, "response", None)
            cause = f"HTTP {response.status_code}" if response is not None else type(exc).__name__
            warnings.append(f"SEC {ticker}（CIK {cik}）：读取 EDGAR 申报列表失败（{cause}）。")
    return items, warnings
