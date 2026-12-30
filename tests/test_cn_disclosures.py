"""Issuer-scoped, offline replays of CNINFO and HKEX disclosure responses."""
import json
import logging
from datetime import UTC, datetime
from unittest.mock import Mock

import pytest
import requests

from src.fetchers import cn_disclosures


CN = {"code": "688981", "name": "中芯国际", "org_id": "gshk0000981", "exchange": "sse"}
SZ = {"code": "300750", "name": "宁德时代", "org_id": "GD165627", "exchange": "szse"}
HK = {"code": "00700", "name": "腾讯控股", "stock_id": "7609"}
SINCE = datetime(2026, 12, 2, 1, tzinfo=UTC)  # 09:00 Shanghai/Hong Kong


@pytest.fixture(autouse=True)
def fixed_now(monkeypatch):
    class FixedDatetime(datetime):
        @classmethod
        def now(cls, tz):
            return datetime(2026, 12, 4, 1, 23, tzinfo=UTC).astimezone(tz)

    monkeypatch.setattr(cn_disclosures, "datetime", FixedDatetime)


def cfg(cn=(), hk=()):
    return {"cninfo": {"url": "https://www.cninfo.com.cn/new/hisAnnouncement/query", "companies": cn},
            "hkex": {"url": "https://www1.hkexnews.hk/search/titleSearchServlet.do", "companies": hk}}


def cn_row(seq="1225704517", **fields):
    return {"secCode": "688981", "orgId": "gshk0000981", "announcementId": seq,
            "announcementTitle": "中芯国际：<em>定期报告</em>", "announcementTime": 1796212570000,
            "adjunctUrl": f"finalpage/2026-12-02/{seq}.PDF", **fields}


def hk_row(seq="12443276", **fields):
    return {"NEWS_ID": seq, "STOCK_CODE": "00700<br/>80700", "TITLE": "業績公告",
            "DATE_TIME": "02/12/2026 09:01",
            "FILE_LINK": f"/listedco/listconews/sehk/2026/1202/{seq}_c.pdf", **fields}


def response(payload):
    res = requests.Response()
    res.status_code = 200
    res._content = json.dumps(payload, ensure_ascii=False).encode()
    return res


def cn_page(rows, more=False):
    return response({"announcements": rows or None, "hasMore": more,
                     "totalAnnouncement": len(rows) + int(more)})


def hk_page(rows, more=False):
    return response({"result": json.dumps(rows), "hasNextRow": more, "loadedRecord": len(rows),
                     "recordCnt": len(rows) + int(more)})


def test_cninfo_pages_keep_official_title_file_and_publication_precision(caplog):
    session = Mock(spec=requests.Session)
    date_only = cn_row("1225710222", announcementTime=1796140800000)
    session.post.side_effect = [
        cn_page([cn_row(), cn_row("old", announcementTime=1796166000000)], more=True),
        cn_page([date_only]), cn_page([]),
    ]
    with caplog.at_level(logging.INFO):
        items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN, SZ]), SINCE, 20)
    assert not warnings
    assert [i.title for i in items] == ["中芯国际：定期报告"] * 2
    assert items[0].url == "https://static.cninfo.com.cn/finalpage/2026-12-02/1225704517.PDF"
    assert items[0].published == datetime(2026, 12, 2, 11, 56, 10, tzinfo=UTC)
    assert not items[0].date_only
    assert items[1].date_only and items[1].published.isoformat() == "2026-12-02T00:00:00+08:00"
    assert "中芯国际" in items[0].source and "688981" in items[0].source
    assert all(not i.summary for i in items)
    calls = [c.kwargs for c in session.post.call_args_list]
    assert [(v["data"]["stock"], v["data"]["column"], v["data"]["plate"], int(v["data"]["pageNum"]))
            for v in calls] == [("688981,gshk0000981", "sse", "sh", 1),
                                ("688981,gshk0000981", "sse", "sh", 2),
                                ("300750,GD165627", "szse", "sz", 1)]
    assert all(v["timeout"] == 20 and v["data"]["seDate"] == "2026-12-02~2026-12-04" for v in calls)
    assert "688981" in caplog.text and "300750" in caplog.text


def test_hkex_expands_cumulative_range_using_stock_id_and_deduplicates():
    session = Mock(spec=requests.Session)
    rows = [hk_row(), hk_row("1", DATE_TIME="02/12/2026 08:59"), hk_row("3", DATE_TIME="04/12/2026 09:24")]
    session.get.side_effect = [hk_page(rows, more=True),
                               hk_page([*rows, hk_row("2", TITLE="翌日披露報表 - [股份購回]")])]
    items, warnings = cn_disclosures.fetch(session, cfg(hk=[HK]), SINCE, 20)
    assert not warnings
    assert [i.title for i in items] == ["業績公告", "翌日披露報表 - [股份購回]"]
    assert items[0].published == datetime(2026, 12, 2, 1, 1, tzinfo=UTC) and not items[0].date_only
    assert items[0].url == "https://www1.hkexnews.hk/listedco/listconews/sehk/2026/1202/12443276_c.pdf"
    query = [c.kwargs["params"] for c in session.get.call_args_list]
    assert all(v["stockId"] == "7609" and (v["fromDate"], v["toDate"]) == ("20261202", "20261204") for v in query)
    assert int(query[1]["rowRange"]) > int(query[0]["rowRange"])


@pytest.mark.parametrize(("source", "title"), [
    ("cninfo", "关于使用部分闲置募集资金进行现金管理的进展公告"),
    ("cninfo", "关于使用自有资金购买银行理财产品的公告"),
    ("cninfo", "为全资子公司提供担保的进展公告"),
    ("cninfo", "关于召开2026年第二次临时股东会的通知"),
    ("cninfo", "律师事务所关于公司股东大会的法律意见书"),
    ("cninfo", "董事会换届选举非独立董事候选人的公告"),
    ("cninfo", "关于年度募集资金存放与实际使用情况的专项报告"),
    ("hkex", "致非登記股東之通知信函及回條"),
    ("hkex", "委任代表表格"),
    ("hkex", "二零二六年股東週年大會適用之代表委任表格"),
    ("hkex", "有關以電子方式發佈公司通訊之安排"),
])
def test_procedural_titles_excluded_before_editor(source, title):
    session = Mock(spec=requests.Session)
    session.post.return_value = cn_page([cn_row(announcementTitle=title)])
    session.get.return_value = hk_page([hk_row(TITLE=title)])
    config = cfg(cn=[CN]) if source == "cninfo" else cfg(hk=[HK])
    assert cn_disclosures.fetch(session, config, SINCE, 10) == ([], [])


def test_bad_links_and_other_issuers_do_not_replace_valid_records():
    session = Mock(spec=requests.Session)
    session.post.return_value = cn_page([cn_row("a", adjunctUrl="//outside.example/foo.pdf"),
                                         cn_row("b", secCode="600519"), cn_row("c")])
    session.get.return_value = hk_page([hk_row("d", FILE_LINK="https://outside.example/wrong.pdf"),
                                        hk_row("e", STOCK_CODE="80700"), hk_row("f")])
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN], hk=[HK]), SINCE, 10)
    assert [i.url.rsplit("/", 1)[-1] for i in items] == ["c.PDF", "f_c.pdf"]
    assert any("688981" in w for w in warnings) and any("00700" in w for w in warnings)


def test_http_failure_identifies_official_service_and_status_without_echoing_remote_content():
    session = Mock(spec=requests.Session)
    denied = requests.Response()
    denied.status_code = 403
    denied.url = "https://unit.example/private"
    session.post.return_value = denied
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN]), SINCE, 10)
    assert not items and len(warnings) == 1
    assert all(word in warnings[0] for word in ("巨潮资讯", "688981", "403"))
    assert "private" not in warnings[0]


def test_failed_later_page_keeps_first_page_and_does_not_block_other_issuers():
    session = Mock(spec=requests.Session)
    session.post.side_effect = [cn_page([cn_row()], more=True), requests.Timeout("private"),
                                response({"unexpected": None})]
    session.get.return_value = hk_page([hk_row()])
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN, SZ], hk=[HK]), SINCE, 10)
    assert len(items) == 2 and items[-1].title == "業績公告"
    assert any("688981" in w for w in warnings) and any("300750" in w for w in warnings)
    assert "private" not in str(warnings)


def test_pagination_stops_and_warns_if_endpoint_repeats_the_same_rows():
    session = Mock(spec=requests.Session)
    session.get.side_effect = [hk_page([hk_row()], more=True), hk_page([hk_row()], more=True)]
    items, warnings = cn_disclosures.fetch(session, cfg(hk=[HK]), SINCE, 10)
    assert len(items) == 1 and any("00700" in w for w in warnings)


def test_continuously_growing_result_is_bounded_and_partial_results_are_reported():
    session = Mock(spec=requests.Session)
    session.post.side_effect = [cn_page([cn_row(str(i))], more=True) for i in range(11)]
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN]), SINCE, 10)
    assert len(items) == 10
    assert len(warnings) == 1 and "上限" in warnings[0] and "688981" in warnings[0]


@pytest.mark.parametrize(("market", "title"), [
    ("cn", "关于闲置自有资金购买的理财产品逾期未兑付的公告"),
    ("cn", "关于为子公司提供担保出现违约的进展公告"),
    ("hk", "須予披露交易：收購子公司股權及股東大會之代表委任表格"),
])
def test_material_events_in_mixed_titles_survive_filter(market, title):
    session = Mock(spec=requests.Session)
    session.post.return_value = cn_page([cn_row(announcementTitle=title)])
    session.get.return_value = hk_page([hk_row(TITLE=title)])
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN]) if market == "cn" else cfg(hk=[HK]), SINCE, 10)
    assert not warnings and [i.title for i in items] == [title]


def test_missing_original_file_and_nontitle_data_are_never_candidates():
    session = Mock(spec=requests.Session)
    session.get.return_value = hk_page([hk_row(FILE_LINK="/listedco/"), hk_row("b", TITLE=None)])
    session.post.return_value = cn_page([cn_row(adjunctUrl="finalpage/2026-12-02/")])
    items, warnings = cn_disclosures.fetch(session, cfg(cn=[CN], hk=[HK]), SINCE, 10)
    assert not items
    assert any("688981" in w for w in warnings) and any("00700" in w for w in warnings)
