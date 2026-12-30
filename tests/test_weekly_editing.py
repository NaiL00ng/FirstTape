"""Weekly V1.1. Small source excerpts and deliberately mismatched copy, never a live API."""
from copy import deepcopy
from datetime import date, timedelta
import json

import pytest

pytest.importorskip("jsonschema")
from src.summarizer import SummaryError
from src.weekly import editorial as ed
from src.weekly.metrics import dashboard


FRI = date(2026, 12, 18)


def issue():
    prev, peak = FRI-timedelta(days=7), FRI-timedelta(days=18)
    data = dashboard({
        "srf": {peak: 41.668, prev: .001, FRI: 1.002},
        "sofr": {peak: 4.13, prev: 3.98, FRI: 4.02}, "iorb": {peak: 4, prev: 4, FRI: 4},
        "y10": {prev: 4.88, FRI: 4.98}, "spx": {prev: 100, FRI: 102},
    }, FRI)

    def item(key, name, title, summary):
        return dict(id=key, source=name, title=title, summary=summary,
                    date="2026-12-17", url="https://example.org/"+key)

    data.update(edition="2026-12-20", cutoff="2026-12-19 19:33 EST",
                news=[dict(name="宏观与央行", items=[
                    item("n1", "Fed", "Federal Reserve Board invites comment on banking regulations",
                         "The proposal covers more than 20 thresholds."),
                    item("n7", "OpenAI", "Measuring human oversight of agent-mediated AI research",
                         "OpenAI measures how researchers identify decisions Codex makes."),
                    item("n20", "TreasuryDirect", "8-Week Bill Treasury Auction Results",
                         "High Rate: 4.245% Total Tendered: $274,637,681,800 Total Accepted: $102,806,074,300"),
                ])], depth=[dict(name="SpotGamma", items=[
                    item("n36", "SpotGamma", "NVDA $180 resistance", "NVIDIA options. Return was 47.5%."),
                ])])
    return data


def draft():
    def paragraph(quote, text):
        return {"quotes": [quote] if quote else [], "comment": text}

    return dict(themes=[
        paragraph("十年期美债收益率上行 10 bp", "长端上行抬高发债成本。"),
        paragraph("标普 500 涨 2.00%", "大盘上涨。"),
        paragraph("隔夜融资利差走阔 4 bp", "回购融资相对准备金付息变贵。")],
        liquidity=paragraph("SRF 用量增加 10.01 亿美元", "SRF用量仍低于四周峰值，本周则回升。"),
        cross=paragraph("十年期美债收益率报 4.98%", "长端上行与大盘上涨并存。"),
        next=paragraph(None, "下周若回购成本续升，核对常备回购用量是否同步增加。"),
        news=[dict(id="n1", title="美联储拟调整银行监管门槛", fact="征求意见稿涉及逾20项门槛。"),
              dict(id="n7", title="OpenAI评估研究人员的监督能力", fact="研究跟踪研究人员识别Codex决策的频率。"),
              dict(id="n20", title="美国八周期国库券拍卖结果", fact="最高中标利率为4.245%，获配总额约1,028.1 亿美元。")],
        depth=[dict(id="n36", note=["NVIDIA期权案例涉及$180阻力位。", "收益占最大风险的47.5%。"])])


def assembled(data, raw):
    return ed._assemble(ed._request_schema(data, ed.facts(data)), raw)


def test_model_sees_dated_peaks_and_converted_auction_not_urls_or_raw_charts(monkeypatch):
    data = issue()
    snapshot = deepcopy(data)
    sent = []

    def capture(endpoint, key, body):
        sent.append(json.loads(body["messages"][1]["content"]))
        return draft()

    monkeypatch.setattr(ed, "_post", capture)
    ed.generate(data, {"LLM_API_KEY": "test"})
    payload, = sent
    assert data == snapshot
    assert "charts" not in payload and "example.org" not in json.dumps(payload)
    assert payload["liquidity_context"]["srf"]["peak_4w"]["date"] == "2026-11-30"
    assert payload["liquidity_context"]["funding"]["change_1w"] == 4
    assert "SRF 四周峰值 416.68 亿美元（11/30）" in payload["facts"]
    assert "隔夜融资利差四周峰值 +13 bp（11/30）" in payload["facts"]
    assert "Total Accepted: 约1,028.1 亿美元" in payload["news"][2]["summary"]
    assert "102,806,074,300" not in str(payload)
    assert payload["news"][1]["keep_names"] == ["OpenAI", "Codex"]


def test_old_archive_rebuilds_peak_facts_without_assuming_latest_equals_max():
    data = issue()
    data.pop("liquidity_context")
    data["charts"]["history"]["srf"].append(["2026-12-21", 999])
    assert "SRF 四周峰值 416.68 亿美元（11/30）" in ed.facts(data)
    data["charts"]["history"]["srf"] = [["2026-11-30", 41.668]]
    assert not any("SRF 四周峰值" in fact for fact in ed.facts(data))


def test_valid_peak_quote_and_weekly_direction_can_coexist():
    data, raw = issue(), draft()
    raw["liquidity"]["quotes"].insert(0, "SRF 四周峰值 416.68 亿美元（11/30）")
    raw["liquidity"]["comment"] = "SRF回落至近四周峰值下方。SRF本周回升。"
    result = assembled(data, raw)
    ed.validate(data, result)
    assert result["liquidity"].endswith("SRF本周回升。")


@pytest.mark.parametrize("comment", [
    "SRF用量本周减少。", "SRF本周下降，仍低于四周峰值。", "SRF较四周峰值上升。",
    "隔夜融资利差较四周峰值走阔。", "SRF本周峰值低于上周峰值。",
    "短端利差本周收窄。", "SRF较上周末回落。",
])
def test_peak_comparison_cannot_mask_incorrect_week_or_wrong_comparator(comment):
    data, raw = issue(), draft()
    raw["liquidity"]["comment"] = comment
    with pytest.raises(SummaryError, match="冲突"):
        ed.validate(data, assembled(data, raw))


def test_quote_minima_and_no_phantom_history_on_degraded_data():
    data = issue()
    spec = ed._request_schema(data, ed.facts(data))
    for section in ("themes", "liquidity", "cross"):
        raw = draft()
        (raw[section][0] if section == "themes" else raw[section])["quotes"] = []
        with pytest.raises(SummaryError):
            ed._assemble(spec, raw)
    assert ed._assemble(spec, draft())["next"].startswith("下周")
    data.update(dashboard({"spx": {FRI: 100}}, FRI))
    assert not any("峰值" in fact for fact in ed.facts(data))
    with pytest.raises(SummaryError, match="峰值"):
        ed.validate(data, dict(ed._assemble(spec, draft()), themes=["市场。"]*3,
                               liquidity="SRF回落至近四周峰值下方。", cross="资产表现分化。"))


def test_weekly_return_does_not_prove_post_announcement_move():
    data, raw = issue(), draft()
    raw["themes"][0]["comment"] = "欧央行上调关键利率后长端利率走高，抬升企业长期发债的基准成本。"
    with pytest.raises(SummaryError, match="归因|时序"):
        ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize(("index", "changes", "reason"), [
    (0, {"title": "OpenAI披露编程代理人工监督测试", "fact": "研究跟踪Codex设计实验时的关键决策。"}, "专名"),
    (0, {"fact": "拟调整200项门槛。"}, "数字"),
    (0, {"fact": "拟调整２０％的银行监管门槛。"}, "数字"),
    (0, {"fact": "拟调整17项门槛。"}, "数字"),  # a publication date is not a license to invent a count
    (0, {"fact": "最高中标利率为4.245%。"}, "数字"),
    (0, {"title": "欧洲央行调整监管门槛"}, "专名"),
    (0, {"fact": "门槛将调整。提案已发布。"}, "完整句"),
    (1, {"title": "开放人工智能公司评估监督能力"}, "专名"),
    (1, {"fact": "研究跟踪代理设计实验时的关键决策。"}, "专名"),
    (1, {"fact": "研究比较Codex与Claude的决策。"}, "专名"),
    (1, {"fact": "研究跟踪Codex和AcmeLabs的决策。"}, "专名"),
    (2, {"fact": "获配总额约102.8亿美元。"}, "数字"),
    (2, {"fact": "获配总额约1028.1亿元。"}, "数字"),
    (2, {"fact": "获配总额约2,746.4亿美元。"}, "投标|获配"),
    (2, {"fact": "最高中标利率为4.245个百分点。"}, "数字"),
    (2, {"fact": "最高中标利率为4.245个基点。"}, "数字"),
    (2, {"fact": "获配额为$102,806,074,300。"}, "金额|数字"),
])
def test_news_evidence_is_local_to_one_id(index, changes, reason):
    data = issue()
    result = assembled(data, draft())
    result["news"][index].update(changes)
    with pytest.raises(SummaryError, match=reason) as err:
        ed.validate(data, result)
    assert result["news"][index]["id"] in str(err.value)
    assert "AcmeLabs" not in str(err.value)


def test_evidence_follows_ids_not_array_position_and_checks_depth_as_well():
    data, raw = issue(), draft()
    raw["news"].reverse()
    raw["news"][0]["fact"] = "获配总额约1028.1亿美元，最高中标利率为4.245%。"
    result = assembled(data, raw)
    ed.validate(data, result)
    for note in ("NVIDIA合约获利47.5个百分点。波动率上升。",
                 "NVIDIA合约获利4.245%。波动率上升。",
                 "OpenAI跟踪Codex决策。研究讨论反馈机制。"):
        with pytest.raises(SummaryError, match="n36"):
            ed.validate(data, result | {"depth": [dict(id="n36", note=note)]})


def test_reject_swapped_chinese_material_without_english_brand_or_numbers():
    data = issue()
    a, b, _ = data["news"][0]["items"]
    a.update(source="国家统计局", title="规模以上工业增加值", summary="工业增加值实现增长。")
    b.update(source="人民银行", title="中越金融与货币合作工作组", summary="双方讨论跨境支付合作。")
    result = assembled(data, draft())
    result["news"][0].update(title="中越金融合作工作组开会", fact="双方讨论跨境支付合作。")
    result["news"][1].update(title="工业增加值增长", fact="规模以上工业增加值回升。")
    with pytest.raises(SummaryError, match="n1"):
        ed.validate(data, result)


@pytest.mark.parametrize(("source", "good", "bad"), [
    ("规上工业增加值同比增长4.6%，环比增长0.31%。", "同比增加4.6%，环比增加0.31%。", "环比增加4.6%。"),
    ("货物贸易逆差为92亿美元。", "货物贸易逆差为92.0亿美元。", "货物和服务贸易逆差为92.0亿美元。"),
    ("Total output was 12 million units.", "产量为1200万件。", "产量为1200亿件。"),
    ("Revenue was RMB 6.5 billion.", "收入为65亿元。", "收入为65亿美元。"),
    ("Payments increased by 25 basis points.", "支付费率上行25个基点。", "支付费率上行25%。"),
    ("The plan covers seven principles.", "提案包括7项原则。", "提案包括8项原则。"),
    ("The total decreased by 3.5%.", "总额下降3.5%。", "总额下降-3.5亿美元。"),
])
def test_scope_and_unit_checks(source, good, bad):
    data = issue()
    data["news"][0]["items"][0].update(source="机构", title="统计公告", summary=source)
    result = assembled(data, draft())
    result["news"][0].update(title="机构发布公告", fact=good)
    ed.validate(data, result)
    result["news"][0]["fact"] = bad
    with pytest.raises(SummaryError, match="n1"):
        ed.validate(data, result)


def test_corrupted_item_gets_one_targeted_retry_without_echoing_untrusted_material(monkeypatch):
    data = issue()
    messages = []

    def model(endpoint, key, body):
        messages.append(body["messages"][0]["content"])
        raw = draft()
        if len(messages) == 1:
            raw["news"][0]["fact"] = "冒用AcmeLabs的材料。"
            return raw
        return {"news_0": {"fact": raw["news"][0]["fact"]}}

    monkeypatch.setattr(ed, "_post", model)
    result = ed.generate(data, {"LLM_API_KEY": "mock"})
    assert result["news"][0]["fact"] == "征求意见稿涉及逾20项门槛。"
    assert len(messages) == 2 and "n1" in messages[-1] and "AcmeLabs" not in messages[-1]


def test_one_retry_receives_all_bad_ids_but_no_untrusted_copy(monkeypatch):
    sent = []

    def model(endpoint, key, body):
        sent.append(body["messages"][0]["content"])
        raw = draft()
        if len(sent) == 1:
            raw["news"][0]["fact"] = "引用UnsafeContent的决策。"
            raw["news"][2]["fact"] = "获配总额为400亿美元。"
            raw["depth"][0]["note"][0] = "NVIDIA提到ForeignContent的观点。"
            return raw
        return {"news_0": {"fact": raw["news"][0]["fact"]}, "news_2": {"fact": raw["news"][2]["fact"]},
                "depth_0": {"note": raw["depth"][0]["note"]}}

    monkeypatch.setattr(ed, "_post", model)
    ed.generate(issue(), {"LLM_API_KEY": "test"})
    assert len(sent) == 2
    retry = sent[1][len(sent[0]):]
    assert all(key in retry for key in ("n1", "n20", "n36"))
    assert "UnsafeContent" not in retry and "ForeignContent" not in retry


@pytest.mark.parametrize(("field", "value"), [
    ("themes", "融资成本上行。投资可能放缓。"),
    ("liquidity", "高点回落！"), ("cross", "股债如何变化？"),
    ("next", "关注后续政策变化。"), ("next", "持续观察市场走势。"),
    ("depth", "期权案例涉及NVIDIA合约！"),
])
def test_reject_loose_sentences_and_vague_next(field, value):
    data, raw = issue(), draft()
    if field == "themes":
        raw[field][0]["comment"] = value
    elif field == "depth":
        raw[field][0]["note"][0] = value
    else:
        raw[field]["comment"] = value
    with pytest.raises(SummaryError):
        ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize(("phrase", "wrong"), [
    ("中昊芯英等主体拟被合计罚没3.9亿元。", "中昊芯英被单独罚没3.9亿元。"),
    ("未经季节调整的产值同比增长4.6%。", "季调后产值同比增长4.6%。"),
    ("Goods trade deficit was $42 billion.", "货物和服务贸易逆差为420.0亿美元。"),
    ("香港融资额为HK$122,000,000。", "融资额为122,000,000美元。"),
    ("原煤产量为4.0亿吨。", "原煤产量为四万亿吨。"),
])
def test_do_not_widen_source_scope_or_change_currency(phrase, wrong):
    data = issue()
    data["news"][0]["items"][0].update(source="机构", title="统计", summary=phrase)
    draft_copy = assembled(data, draft())
    draft_copy["news"][0].update(title="统计报告发布", fact=wrong)
    with pytest.raises(SummaryError, match="n1"):
        ed.validate(data, draft_copy)


def test_do_not_guess_pinyin_name_but_allow_supplied_chinese_spelling():
    data = issue()
    item = data["depth"][0]["items"][0]
    item.update(title="Bi Xunlei on drug pricing", summary="By Bi Xunlei. Price reform.")
    result = assembled(data, draft())
    result["depth"][0]["note"] = "毕迅雷讨论药品降价。降价与准入条件有关。"
    with pytest.raises(SummaryError, match="n36"):
        ed.validate(data, result)
    item["summary"] = "By Bi Xunlei (毕迅雷). Price reform."
    ed.validate(data, result)
    item["summary"] = "Price reform."
    result["depth"][0]["note"] = "Bi Xunlei讨论药品降价。降价与准入条件有关。"
    ed.validate(data, result)


def test_comparing_weekly_peak_is_not_comparing_week_end():
    data = issue()
    data.update(dashboard({"srf": {FRI: 1., FRI-timedelta(days=3): 2., FRI-timedelta(days=7): 0.,
                                    FRI-timedelta(days=9): 4.}}, FRI))
    result = dict(assembled(issue(), draft()), themes=["市场。"]*3, cross="市场分化。",
                  liquidity="SRF本周峰值回落，SRF用量较上周末回升。")
    ed.validate(data, result)
    with pytest.raises(SummaryError, match="峰值"):
        ed.validate(data, result | {"liquidity": "SRF本周峰值走高。"})


def test_no_claim_of_easing_from_a_peak_equal_to_latest():
    data = issue()
    data.update(dashboard({"srf": {FRI: 1., FRI-timedelta(days=7): 0.}}, FRI))
    result = dict(assembled(issue(), draft()), themes=["市场。"]*3, cross="市场分化。",
                  liquidity="SRF本周仍低于四周峰值。")
    with pytest.raises(SummaryError, match="峰值"):
        ed.validate(data, result)


@pytest.mark.parametrize("source,bad", [
    ("The committee may raise fees.", "委员会讨论了5项收费。"),
    ("CUSIP: 912797WZ6 Term and Type: Bill", "发行6批国库券。"),
    ("The bank raised rates by 25 basis points.", "央行上调利率25个百分点。"),
    ("The budget is $100 million.", "预算为$100,000,000。"),
    ("A bond of CAD $200 million.", "发行规模为2.0亿美元。"),
    ("Details at https://example.org/secret/627.html", "公告涉及627家机构。"),
    ("Rate unchanged at 2%.", "利率为2%，参见www.example.com。"),
])
def test_non_evidence_must_not_license_quantities_or_links(source, bad):
    data = issue()
    data["news"][0]["items"][0].update(title="公告", source="机构", summary=source)
    result = assembled(data, draft())
    result["news"][0].update(title="公告发布", fact=bad)
    with pytest.raises(SummaryError):
        ed.validate(data, result)


def test_basis_points_adjacent_to_hanzi_remain_basis_points():
    data = issue()
    data["news"][0]["items"][0].update(title="利率公告", source="机构",
                                        summary="A cut of 25 basis points to 4.5%.")
    result = assembled(data, draft())
    result["news"][0].update(title="政策利率下调", fact="利率下降25bp至4.5%。")
    ed.validate(data, result)


@pytest.mark.parametrize("comment", ["SRF仍远高于近四周峰值。", "SOFR−IORB利差本周收窄。",
                                     "SRF低于四周高点，但本周回落。"])
def test_peak_wording_keeps_weekly_claims_checkable(comment):
    data, raw = issue(), draft()
    raw["liquidity"]["comment"] = comment
    with pytest.raises(SummaryError, match="冲突"):
        ed.validate(data, assembled(data, raw))


def test_missing_previous_does_not_license_weekly_change():
    data = issue()
    data.update(dashboard({"srf": {FRI: 1.}}, FRI))
    result = dict(assembled(issue(), draft()), themes=["市场。"]*3, cross="市场分化。", liquidity="SRF本周上升。")
    with pytest.raises(SummaryError, match="周变动"):
        ed.validate(data, result)


def test_preview_excerpts_and_model_use_the_same_conversion_without_mutating_input():
    data = issue()
    row = data["news"][0]["items"][2]
    row["title"] = "Total accepted: $102,806,074,300"
    row["summary"] = "Total accepted: $102,806,074,300"
    original = deepcopy(data)
    excerpt = ed.excerpts(data)["news"][2]
    assert excerpt["fact"] == excerpt["title"] == "Total accepted: 约1,028.1 亿美元"
    assert data == original


def test_proxy_reading_and_peak_quotes_disclose_identical_coverage():
    data = issue()
    data["sources"] = {"srf": "FRED RPONTSYD"}
    srf = [q for q in ed.facts(data) if q.startswith("SRF")]
    assert len(srf) == 3
    assert all("国债代理" in q for q in srf)


def test_final_composite_limit_includes_quote_separators_and_dates():
    data = issue()
    raw = draft()
    raw["liquidity"]["quotes"] = ["SRF 四周峰值 416.68 亿美元（11/30）", "SRF 用量增加 10.01 亿美元"]
    raw["liquidity"]["comment"] = "流" * 70 + "。"
    with pytest.raises(SummaryError, match="字段长度|请求格式"):
        assembled(data, raw)
    raw["liquidity"]["comment"] = "用量本周回升，仍低于月末峰值。"
    ed.validate(data, assembled(data, raw))


def test_numeric_fact_approximation_cannot_be_silently_dropped():
    data, raw = issue(), draft()
    raw["news"][2]["fact"] = "获配总额精确为1,028.1亿美元。"
    with pytest.raises(SummaryError, match="约数"):
        ed.validate(data, assembled(data, raw))


def test_same_weekly_total_cannot_validate_a_false_central_bank_decision():
    data, raw = issue(), draft()
    raw["themes"][1]["comment"] = "美联储本周加息，大盘股同期上涨。"
    with pytest.raises(SummaryError, match="央行"):
        ed.validate(data, assembled(data, raw))
    data["news"][0]["items"][0]["summary"] += (
        " The Federal Reserve decided to raise the target range for the federal funds rate.")
    ed.validate(data, assembled(data, raw))
    raw["themes"][1]["comment"] = "美联储本周降息，大盘股同期上涨。"
    with pytest.raises(SummaryError, match="央行"):
        ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize("original", [
    "The Fed may raise rates at the next meeting.",
    "The Fed did not raise rates.",
    "Market participants expect the Fed to raise rates.",
    "The Fed left rates unchanged. It may raise rates in the coming months.",
    "Federal Reserve Board raises penalty thresholds for banks with noncompliant rates.",
])
def test_preview_or_negation_is_not_a_policy_decision(original):
    data, raw = issue(), draft()
    data["news"][0]["items"][0]["summary"] += " " + original
    raw["themes"][1]["comment"] = "美联储本周加息，大盘股同期上涨。"
    with pytest.raises(SummaryError, match="央行"):
        ed.validate(data, assembled(data, raw))


def test_policy_news_from_another_bank_cannot_support_a_recap_claim():
    data, raw = issue(), draft()
    data["news"][0]["items"][0]["summary"] += " Fed officials discussed the ECB decision to raise rates."
    raw["themes"][1]["comment"] = "美联储本周加息，大盘股同期上涨。"
    with pytest.raises(SummaryError, match="央行"):
        ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize(("agency", "decision", "claim"), [
    ("ECB", "The Governing Council today decided to raise the three key ECB interest rates by 25 basis points.",
     "欧洲央行本周上调关键利率，美元长端利率同期走高。"),
    ("Fed", "On May 1, the Committee decided to lower the target range for the federal funds rate.",
     "美联储本周降息，大盘股同期上涨。"),
    ("人民银行", "中国人民银行决定下调公开市场七天期逆回购操作利率。", "中国人民银行本周降息，大盘股同期上涨。"),
])
def test_official_decision_and_parallel_return_can_be_reported(agency, decision, claim):
    data, raw = issue(), draft()
    data["news"][0]["items"].append(dict(source=agency, title="决议", summary=decision, id="n2",
                                         date="2026-12-18", url="https://example.org/n2"))
    raw["news"].append(dict(id="n2", title="央行发布决议", fact="央行调整政策利率。"))
    raw["themes"][1]["comment"] = claim
    ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize("qualifier", ["约为", "约合", "约", "大约", "接近"])
def test_rounded_amount_allows_normal_chinese_qualifiers(qualifier):
    data, raw = issue(), draft()
    raw["news"][2]["fact"] = f"获配总额{qualifier}1,028.1 亿美元。"
    ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize("value", ["长端上行抬高发债成本", "长端上行抬高发债成本.", "长端上行抬高发债成本。"])
def test_only_clear_theme_endings_are_normalized(value):
    data, raw = issue(), draft()
    raw["themes"][0]["comment"] = value
    assert assembled(data, raw)["themes"][0] == "十年期美债收益率上行 10 bp。长端上行抬高发债成本。"


@pytest.mark.parametrize("bad", ["资金增加。融资变贵", "融资变贵.需求下降", "资金改善？", "融资上升!", "资金成本，",
                                  "资金成本…", "利率上行导致", "股价向上，但", "利率上行抬高了企业的",
                                  "资金增加，融资是", "收入能否兑现，是", "成本上涨..", "融资上行\n承压", "利率上行；"])
def test_normalization_never_completes_fragments_or_multiple_sentences(bad):
    raw = draft()
    raw["themes"][0]["comment"] = bad
    with pytest.raises(SummaryError):
        assembled(issue(), raw)


def test_request_limits_cover_final_note_and_longest_quotes_including_separator():
    data = issue()
    facts = ed.facts(data)
    spec = ed._request_schema(data, facts)
    validator = ed.Draft202012Validator(spec)
    raw = draft()
    raw["depth"][0]["note"] = ["甲" * 49 + "。"] * 3
    assert validator.is_valid(raw)
    assert len(assembled(data, raw)["depth"][0]["note"]) == 150
    raw["depth"][0]["note"][2] = "甲" * 50 + "。"
    assert validator.is_valid(raw)
    with pytest.raises(SummaryError, match="150"):
        assembled(data, raw)
    raw["depth"][0]["note"][2] = "甲" * 80 + "。"
    assert not validator.is_valid(raw)
    for field, total in (("themes", 62), ("liquidity", 110), ("cross", 110), ("next", 90)):
        raw = draft()
        item = spec["properties"][field]
        slot = raw[field]
        if field == "themes":
            slot, item = slot[0], item["items"]
        fields = item["properties"]
        chosen = sorted(facts, key=len, reverse=True)[:fields["quotes"]["maxItems"]]
        room = fields["comment"]["maxLength"]
        slot.update(quotes=chosen, comment="资" * (room - 3) + "上升。")
        assert validator.is_valid(raw)
        out = assembled(data, raw)[field]
        assert len(out[0] if field == "themes" else out) <= total
        slot["comment"] = "资" + slot["comment"]
        assert not validator.is_valid(raw)


def test_repairs_only_invalid_theme_comment_once_and_freezes_the_rest(monkeypatch, caplog):
    caplog.set_level("INFO")
    data, initial = issue(), draft()
    expected = assembled(data, initial)
    initial["themes"][0]["comment"] = "错误主线。泄露敏感原稿。"
    sent = []

    def model(endpoint, key, body):
        sent.append(deepcopy(body))
        if len(sent) == 1:
            return initial
        assert list(body["response_format"]["json_schema"]["schema"]["properties"]) == ["themes_0"]
        assert "n36" not in body["messages"][1]["content"]
        return {"themes_0": {"comment": "长端上行抬高发债成本。"}}

    monkeypatch.setattr(ed, "_post", model)
    assert ed.generate(data, {"LLM_API_KEY": "never-log-me"}) == expected
    assert len(sent) == 2 and sent[0]["reasoning_effort"] == sent[1]["reasoning_effort"] == "medium"
    assert "泄露敏感原稿" not in str(sent[1]) + caplog.text
    assert "never-log-me" not in caplog.text
    assert "path=$.themes[0].comment" in caplog.text and "attempts=2" in caplog.text


@pytest.mark.parametrize("tamper", ["depth", "bad_quote", "number", "bad_direction", "truncated"])
def test_repair_cannot_change_other_fields_or_bypass_revalidation(monkeypatch, tamper):
    raw = draft()
    raw["themes"][0]["comment"] = "违规句。再来一句。"
    patch = {"themes_0": {"comment": "长端成本上移。"}}
    if tamper == "depth":
        patch["depth"] = [{"id": "n36", "note": ["超"*60+"。"]*3}]
    elif tamper == "bad_quote":
        patch["themes_0"]["quotes"] = ["虚假行情"]
    else:
        patch["themes_0"]["comment"] = {"number": "涨了9%。", "bad_direction": "标普下跌。",
                                        "truncated": "利率变化导致"}[tamper]
    calls = iter([raw, patch])
    monkeypatch.setattr(ed, "_post", lambda *_: next(calls))
    with pytest.raises(SummaryError):
        ed.generate(issue(), {"LLM_API_KEY": "mock"})


def test_bad_depth_length_reports_path_and_id_without_copy_and_retries_only_note(monkeypatch, caplog):
    raw = draft()
    raw["depth"][0]["note"][1] = "密" * 80 + "。"
    sent = []

    def model(endpoint, key, body):
        sent.append(body)
        if len(sent) == 1:
            return raw
        payload = json.loads(body["messages"][1]["content"])
        assert "n36" in str(payload) and "n20" not in str(payload)
        return {"depth_0": {"note": draft()["depth"][0]["note"]}}

    monkeypatch.setattr(ed, "_post", model)
    assert ed.generate(issue(), {"LLM_API_KEY": "mock"}) == assembled(issue(), draft())
    assert len(sent) == 2 and "密密" not in caplog.text + str(sent[1])
    for part in ("path=$.depth[0].note[1]", "id=n36", "length=81", "limit=80", "category=maxLength",
                 "sentences=1", "tail=U+3002"):
        assert part in caplog.text


def test_next_can_fit_a_full_condition_even_with_a_long_peak_fact():
    data, raw = issue(), draft()
    raw["next"]["comment"] = "若短端利率继续上行，核对新一周财政缴款与准备金变动能否解释隔夜融资相对成本的上升。"
    assert assembled(data, raw)["next"] == raw["next"]["comment"]


@pytest.mark.parametrize("title", [
    "美债拍卖最高中标利率4.245%", "美国国库券拍卖(八周)", "美国国库券拍卖（八周）",
    "财政部公布“拍卖结果”", "财政部发布《拍卖结果》",
])
def test_financial_title_endings_survive_cleanup_and_evidence_checks(title):
    data, raw = issue(), draft()
    raw["news"][2]["title"] = title + "，。"
    result = assembled(data, raw)
    assert result["news"][2]["title"] == title
    ed.validate(data, result)
    ed.check_title(data["news"][0]["items"][2], title)


def test_title_stops_removed_before_both_schema_checks_without_touching_evidence(monkeypatch):
    data, raw = issue(), draft()
    clean = "银行" * 20
    raw["news"][0]["title"] = clean + "，。、；：,.;:!?！？ "
    calls = iter([raw])
    monkeypatch.setattr(ed, "_post", lambda *_: next(calls))
    out = ed.generate(data, {"LLM_API_KEY": "mock"})
    assert out["news"][0]["title"] == clean
    out["news"][0]["title"] += ","
    ed.validate(data, out)
    assert ed.material_item(data["news"][0]["items"][0])["summary"].endswith("thresholds.")
    for invalid in ("，。", "监管\n门槛，", "监管门槛99%，"):
        raw["news"][0]["title"] = invalid
        with pytest.raises(SummaryError):
            ed.validate(data, assembled(data, raw))


@pytest.mark.parametrize("end", ["", ".", "。"])
def test_fact_and_note_normalize_terminators_without_altering_decimal_evidence(end):
    data, raw = issue(), draft()
    raw["news"][2]["fact"] = "最高中标利率为4.245%" + end
    raw["depth"][0]["note"] = ["NVIDIA期权案例涉及$180阻力位" + end, "收益占最大风险的47.5%" + end]
    out = assembled(data, raw)
    ed.validate(data, out)
    assert out["news"][2]["fact"] == "最高中标利率为4.245%。"
    assert out["depth"][0]["note"] == "".join(draft()["depth"][0]["note"])


def test_depth_sentences_counted_after_joining_uneven_items(monkeypatch):
    data, raw = issue(), draft()
    lead = "NVIDIA期权案例涉及$180阻力位。" + "期权合约的价格变化还受标的股价和剩余期限影响，期限缩短会改变期权的时间价值。"
    assert 50 < len(lead) <= 80
    raw["depth"][0]["note"] = [lead, "收益占最大风险的47.5%"]
    raw["news"][0]["fact"] = "监管门槛拟作调整."
    calls = iter([raw])
    monkeypatch.setattr(ed, "_post", lambda *_: next(calls))
    out = ed.generate(data, {"LLM_API_KEY": "mock"})
    assert out["depth"][0]["note"] == lead + "收益占最大风险的47.5%。"
    assert out["news"][0]["fact"] == "监管门槛拟作调整。"


@pytest.mark.parametrize("bad", [
    "银行融资成本上升导致", "企业客户收入合计超过.", "贷款增加，但。", "收入能否兑现，是",
    "监管范围包括", "准备金规模，", "成交价格上行…", "原油价格上升..", "融资需求。回落？",
    "银行融资利率。导致。", "资金成本上行\n", "利率上行.成本回升。", "披露的", "银行结算头",
])
@pytest.mark.parametrize("group", ["news", "depth"])
def test_body_normalization_rejects_truncated_or_malformed_sentences(group, bad):
    data, raw = issue(), draft()
    if group == "news":
        raw[group][0]["fact"] = bad
    else:
        raw[group][0]["note"][1] = bad
    with pytest.raises(SummaryError):
        ed.validate(data, assembled(data, raw))


def test_note_repair_reports_joined_count_and_has_unambiguous_instructions(monkeypatch, caplog):
    data, raw = issue(), draft()
    raw["depth"][0]["note"] = ["敏感内容。会计口径调整。", "利润下降。现金流回落。"]
    raw["news"][2]["title"] = "国库券拍卖利率99%"
    sent = []

    def model(endpoint, key, body):
        sent.append(body)
        if len(sent) == 1:
            return raw
        return {"depth_0": {"note": draft()["depth"][0]["note"]},
                "news_2": {"title": draft()["news"][2]["title"] + "，"}}

    monkeypatch.setattr(ed, "_post", model)
    assert ed.generate(data, {"LLM_API_KEY": "secret-for-test"}) == assembled(data, draft())
    assert len(sent) == 2
    instruction = sent[1]["messages"][0]["content"]
    assert "最多 1 句" not in instruction
    assert "2–3" in instruction and "150" in instruction and "80" in instruction
    assert "path=$.depth[0].note id=n36" in caplog.text
    assert "category=sentence_count" in caplog.text and "sentences=4" in caplog.text
    assert "path=$.news[2].title id=n20" in caplog.text and "tail=U+0025" in caplog.text
    for secret in ("敏感内容", "secret-for-test", "国库券拍卖利率99%"):
        assert secret not in caplog.text + str(sent[1])


def test_joined_budget_includes_normalized_periods_and_reports_actual_length(caplog):
    data, raw = issue(), draft()
    raw["depth"][0]["note"] = ["甲" * 77 + "回落", "乙" * 68 + "上升"]
    spec = ed._request_schema(data, ed.facts(data))
    with pytest.raises(SummaryError, match="150"):
        ed._assemble(spec, raw)
    issues = ed._diagnose(data, raw, spec)
    assert len(issues) == 1
    assert "path=$.depth[0].note id=n36 length=151 limit=150 category=maxLength" in caplog.text
    assert "sentences=2" in caplog.text and "tail=U+3002" in caplog.text
    assert "甲甲" not in caplog.text


def test_fragment_diagnosis_pinpoints_item_without_echoing_prose(caplog):
    data, raw = issue(), draft()
    raw["depth"][0]["note"][0] = "私有样本文字超过"
    issues = ed._diagnose(data, raw, ed._request_schema(data, ed.facts(data)))
    assert len(issues) == 1 and "私有样本" not in caplog.text
    assert "path=$.depth[0].note[0] id=n36" in caplog.text
    assert "category=fragment" in caplog.text and "tail=U+8FC7" in caplog.text


@pytest.mark.parametrize("fact", ["资金压力缓和", "资金压力缓和。", "银行提交书面意见.", "规则适用于合格标的。"])
def test_clear_terminators_do_not_reject_valid_chinese_words(fact):
    data, raw = issue(), draft()
    raw["news"][0]["fact"] = fact
    out = assembled(data, raw)
    ed.validate(data, out)
    assert out["news"][0]["fact"] == fact.rstrip("。.") + "。"


def test_fact_budget_includes_repaired_period_and_diagnoses_only_fact(caplog):
    data, raw = issue(), draft()
    raw["news"][0]["fact"] = "文" * 86 + "下降"
    spec = ed._request_schema(data, ed.facts(data))
    with pytest.raises(SummaryError):
        ed.validate(data, ed._assemble(spec, raw))
    issues = ed._diagnose(data, raw, spec)
    assert len(issues) == 1
    assert "path=$.news[0].fact id=n1 length=89 limit=88 category=maxLength" in caplog.text
    assert "sentences=1" in caplog.text and "tail=U+3002" in caplog.text
    assert "文文" not in caplog.text
