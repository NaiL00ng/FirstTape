"""Collect issuer filings from the official CNINFO and HKEXnews search forms."""
import json
import logging
import re
from datetime import datetime, time
from urllib.parse import urljoin, urlsplit
from zoneinfo import ZoneInfo

import requests
from bs4 import BeautifulSoup

from src.fetchers.rss import SourceError, failure_reason
from src.models import Item


LOG = logging.getLogger(__name__)
MAX_PAGES = 10
CN = ZoneInfo("Asia/Shanghai")
HK = ZoneInfo("Asia/Hong_Kong")
CN_REFERER = "https://www.cninfo.com.cn/new/commonUrl/pageOfSearch?url=disclosure/list/search"
HK_REFERER = "https://www1.hkexnews.hk/search/titlesearch.xhtml?lang=zh"

CN_PROCEDURAL = re.compile(
    r"(?:闲置|自有)(?:自有|募集)?资金.{0,30}(?:现金管理|理财)"
    r"|子公司.{0,16}担保.{0,8}进展"
    r"|股东(?:大)?会.{0,20}(?:通知|法律意见书)"
    r"|(?:董事|监事|高管|高级管理人员).{0,16}换届.{0,16}(?:选举|提名|聘任|候选人|公告)"
    r"|募集资金.{0,10}存放.{0,18}使用.{0,8}专项报告"
)
HK_PROCEDURAL = re.compile(
    r"(?:股[東东]|[證证]券持有人|登[記记]持有人).{0,32}(?:通知信函|通知函|回[條条])"
    r"|(?:委任代表|代表委任)表格"
    r"|公司通[訊讯].{0,25}(?:安排|發佈方式|发布方式|登載通知|登载通知)"
)
# Keep mixed notices for the editor when the title also reports a material event.
MATERIAL = re.compile(r"逾期|违约|違約|未兑付|未兌付|立案|处罚|處罰|重组|重組|收购|收購|重大合同")


def _cn_page(session, url, company, start, end, page, timeout):
    exchange = company["exchange"]
    response = session.post(url, headers={"Referer": CN_REFERER}, data={
        "stock": f"{company['code']},{company['org_id']}", "column": exchange,
        "plate": {"sse": "sh", "szse": "sz"}[exchange], "tabName": "fulltext",
        "sortName": "time", "sortType": "desc", "seDate": f"{start}~{end}",
        "pageNum": page, "pageSize": 30,
    }, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    rows = data["announcements"]
    if rows is None and data.get("totalAnnouncement") == 0:
        rows = []
    return rows, data["hasMore"]


def _hk_page(session, url, company, start, end, page, timeout):
    # HKEX's "load more" expands a cumulative rowRange rather than taking a page number.
    response = session.get(url, headers={"Referer": HK_REFERER}, params={
        "sortDir": "0", "sortByOptions": "DateTime", "category": "0", "market": "SEHK",
        "stockId": company["stock_id"], "documentType": "-1", "fromDate": start.strftime("%Y%m%d"),
        "toDate": end.strftime("%Y%m%d"), "title": "", "searchType": "0", "t1code": "-2",
        "t2Gcode": "-2", "t2code": "-2", "rowRange": 100 * page, "lang": "ZH",
    }, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    rows = data["result"]
    return json.loads(rows) if isinstance(rows, str) else rows, data["hasNextRow"]


def _file_url(path: str, host: str, prefix: str) -> str:
    url = urljoin(f"https://{host}/", path.strip())
    parsed = urlsplit(url)
    if (parsed.scheme != "https" or parsed.netloc != host or not parsed.path.startswith(prefix)
            or parsed.path.endswith("/")):
        raise ValueError("unexpected filing URL")
    return url


def _title(raw: str) -> str:
    title = BeautifulSoup(raw, "html.parser").get_text().strip()
    if not title:
        raise ValueError("missing title")
    return title


def _cn_item(row: dict, company: dict, source: str, priority: int) -> Item:
    if (row["secCode"], row["orgId"]) != (company["code"], company["org_id"]):
        raise ValueError("unexpected issuer")
    published = datetime.fromtimestamp(int(row["announcementTime"]) / 1000, CN)
    url = _file_url(row["adjunctUrl"], "static.cninfo.com.cn", "/finalpage/")
    if not urlsplit(url).path.lower().endswith(".pdf"):
        raise ValueError("missing original PDF")
    return Item(source, _title(row["announcementTitle"]), url, published, priority=priority,
                date_only=published.time() == time.min)


def _hk_item(row: dict, company: dict, source: str, priority: int) -> Item:
    # The website uses <br/> between multiple share classes.
    if company["code"] not in re.findall(r"(?<!\d)\d{5}(?!\d)", row["STOCK_CODE"]):
        raise ValueError("unexpected issuer")
    published = datetime.strptime(row["DATE_TIME"], "%d/%m/%Y %H:%M").replace(tzinfo=HK)
    url = _file_url(row["FILE_LINK"], "www1.hkexnews.hk", "/listedco/")
    return Item(source, _title(row["TITLE"]), url, published, priority=priority)


def fetch(session: requests.Session, cfg: dict, since: datetime, timeout: float) -> tuple[list[Item], list[str]]:
    items: list[Item] = []
    warnings: list[str] = []
    now = datetime.now(CN)
    start, end = since.astimezone(CN).date(), now.date()
    for key, label, get_page, parse, id_key, procedural in (
        ("cninfo", "巨潮资讯", _cn_page, _cn_item, "announcementId", CN_PROCEDURAL),
        ("hkex", "港交所披露易", _hk_page, _hk_item, "NEWS_ID", HK_PROCEDURAL),
    ):
        settings = cfg.get(key, {})
        for company in settings.get("companies", []):
            source = f"{label} · {company['code']} {company['name']}"
            seen = set()
            kept = filtered = invalid = outside = pages = 0
            try:
                while True:
                    page = pages + 1
                    rows, more = get_page(session, settings["url"], company, start, end, page, timeout)
                    if not isinstance(rows, list) or not isinstance(more, bool):
                        raise SourceError("公告列表或分页字段异常")
                    pages += 1
                    before = len(seen)
                    for row in rows:
                        try:
                            record_id = row[id_key]
                            if not record_id:
                                raise ValueError("missing filing ID")
                            if record_id in seen:
                                continue
                            seen.add(record_id)
                            item = parse(row, company, source, settings.get("priority", 90))
                        except (KeyError, ValueError, TypeError, OverflowError, OSError, AttributeError):
                            invalid += 1
                            continue
                        before_start = item.published.date() < start if item.date_only else item.published < since
                        if before_start or item.published > now:
                            outside += 1
                        elif procedural.search(item.title) and not MATERIAL.search(item.title):
                            filtered += 1
                        else:
                            items.append(item)
                            kept += 1
                    if not more:
                        break
                    if len(seen) == before:
                        raise SourceError("接口重复返回同一页或空页")
                    if pages >= MAX_PAGES:
                        warnings.append(f"{source}：已达到 {MAX_PAGES} 页上限，保留已读取公告。")
                        break
            except (requests.RequestException, ValueError, KeyError, TypeError) as exc:
                warnings.append(f"{source}：第 {page} 页公告读取未完成（{failure_reason(exc)}）。")
            if invalid:
                warnings.append(f"{source}：跳过 {invalid} 条发行人、时间、标题或原文链接无效的记录。")
            LOG.info("%s：读取 %d 页，公告 %d，程序性过滤 %d，窗口外 %d，无效 %d，候选 %d",
                     source, pages, kept + filtered + outside + invalid, filtered, outside, invalid, kept)
    return items, warnings
