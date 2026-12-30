import json
from datetime import date
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from src.summarizer import SummaryError
from src.weekly.metrics import MARKETS, dashboard

pytest.importorskip("jsonschema")
from src.weekly import editorial, render

FRI = date(2026, 12, 18)
SUN = "2026-12-20"


def packet():
    data = dashboard({"spx": {FRI: 99, date(2026, 12, 11): 100}}, FRI)
    data.update(edition=SUN, start="2026-12-13", cutoff="2026-12-20 16:00 EST",
                generated="2026-12-20 16:15 EST", sources={}, warnings=["公开源暂缺"],
                coverage={"A": 1, "B": None}, mode="无密钥样刊", preview=True)
    for group in ("news", "depth"):
        data[group] = []
        for i in range(5):
            key = group[0] + str(i)
            items = [dict(id=key, title='正常标题 #panic("x") $ * @ \\', date=str(FRI),
                          source="原始来源", url=f"https://example.org/{key}?a=1&b=2", summary="供给调整。")]
            data[group].append(dict(name=f"栏目{i}", status="ok", items=items if not i else []))
    return data


def example():
    return {"themes": ["资本开支调整。", "期限溢价变化。", "商品波动。"],
            "liquidity": "观察资金传导。", "cross": "观察股债相关性。", "next": "跟踪财政缴款。",
            "news": [{"id": "n0", "title": "市场动态", "fact": "供给调整。"}],
            "depth": [{"id": "d0", "note": "采购价回落。设备交付提前，库存占款随之下降。"}]}


def wire(draft):
    def paragraph(text):
        return {"quotes": [], "comment": text}
    return {**draft, "themes": [paragraph(t) for t in draft["themes"]],
            **{k: paragraph(draft[k]) for k in ("liquidity", "cross", "next")},
            "depth": [{"id": d["id"], "note": [s+"。" for s in d["note"].split("。") if s]}
                      for d in draft["depth"]]}


def mock_model(monkeypatch, finish="stop"):
    resp = MagicMock(status_code=200)
    result = {"choices": [{"finish_reason": finish, "message": {"content": json.dumps(wire(example()))}}]}
    resp.iter_content.return_value = [json.dumps(result).encode()]
    post = MagicMock()
    post.return_value.__enter__.return_value = resp
    monkeypatch.setattr(editorial.requests, "post", post)
    return post


def test_weekly_model_usage_and_validation_are_auditable(monkeypatch, caplog):
    caplog.set_level("INFO")
    post = mock_model(monkeypatch)
    response = post.return_value.__enter__.return_value
    body = json.loads(response.iter_content.return_value[0])
    body.update(model="gpt-6.2-sol-2026-12-01",
                usage=dict(prompt_tokens=115, completion_tokens=23, total_tokens=138,
                           completion_tokens_details={"reasoning_tokens": 9},
                           prompt_tokens_details={"cached_tokens": 10}))
    response.iter_content.return_value = [json.dumps(body).encode()]
    assert editorial.generate(packet(), {"LLM_API_KEY": "private-key"}) == example()
    for value in ("requested=gpt-6.2-sol", "returned=gpt-6.2-sol-2026-12-01", "elapsed_s=",
                  "reasoning_effort=medium", "strict=True", "finish=stop", "prompt_tokens=115",
                  "completion_tokens=23", "total_tokens=138", "reasoning_tokens=9",
                  "cached_tokens=10", "validation=passed attempts=1"):
        assert value in caplog.text
    assert "private-key" not in caplog.text and "资本开支调整" not in caplog.text


def test_optional_usage_never_leaks_free_text_or_requires_a_usage_object(monkeypatch, caplog):
    caplog.set_level("INFO")
    post = mock_model(monkeypatch)
    response = post.return_value.__enter__.return_value
    body = json.loads(response.iter_content.return_value[0])
    body.update(model="private-key", usage={"prompt_tokens": "private-key", "completion_tokens_details": None})
    response.iter_content.return_value = [json.dumps(body).encode()]
    assert editorial.generate(packet(), {"LLM_API_KEY": "private-key"}) == example()
    assert "private-key" not in caplog.text and "prompt_tokens=N/A" in caplog.text
    assert "returned=N/A" in caplog.text and "total_tokens=N/A" in caplog.text


def test_sol_payload_and_stop(monkeypatch):
    post = mock_model(monkeypatch)
    assert editorial.generate(packet(), {"LLM_API_KEY": "test"}) == example()
    kw = post.call_args.kwargs
    body = kw["json"]
    assert body["model"] == "gpt-6.2-sol" and body["max_completion_tokens"] >= 16384
    assert body["reasoning_effort"] == "medium" and body["response_format"]["json_schema"]["strict"]
    assert not kw["allow_redirects"] and kw["timeout"] == (5, 240)
    assert "https://example.org" not in body["messages"][1]["content"]
    system = body["messages"][0]["content"]
    for term in ("OFAC", "缉毒", "社区银行", "会议预告", "零售支付", "利率", "算力", "跨国监管"):
        assert term in system
    for phrase in ("给出了不同信号", "是本周的两个观察点", "将决定", "承受力", "值得关注的是",
                   "展现出韧性", "在……背景下", "凸显了", "提供了重要参考", "不能单独推断价格方向",
                   "单笔案例无法说明长期胜率", "定价仍需等待可执行措施", "统一免责声明"):
        assert phrase in system
    props = body["response_format"]["json_schema"]["schema"]["properties"]
    assert set(props["depth"]["items"]["properties"]) == {"id", "note"}
    assert "标普 500 跌 1.00%" in json.loads(body["messages"][1]["content"])["facts"]
    mock_model(monkeypatch, "length")
    with pytest.raises(SummaryError, match="截断"):
        editorial.generate(packet(), {"LLM_API_KEY": "test"})


@pytest.mark.parametrize("edit", [
    {"themes": ["过少"]}, {"next": "长"*400}, {"news": []}, {"typst": "#panic()"},
    {"news": [{"id": "d0", "title": "冒用", "fact": "伪造"}]}, {"depth": []},
    {"cross": "https://example.org/注入"}, {"liquidity": "没有依据的数字 2.8%"},
    {"news": example()["news"]*2}, {"depth": [dict(example()["depth"][0], url="替换链接")]},
])
def test_reject_edits(edit):
    with pytest.raises(SummaryError):
        editorial.validate(packet(), example() | edit)


@pytest.mark.parametrize("text", [
    "不同行业给出了不同信号。", "流动性和盈利是本周的两个观察点。", "融资将决定估值的承受力。",
    "值得关注的是，收入增长。", "企业展现出韧性。", "在美债利率上升的背景下，波动放大。",
    "订单凸显了交付压力。", "这为定价提供了重要参考。", "不能单独推断价格方向。",
    "单笔案例无法说明长期胜率。", "定价仍需等待可执行措施。", "本报告不构成投资建议。",
])
def test_reject_boilerplate_even_in_individual_items(text):
    with pytest.raises(SummaryError, match="套话|免责"):
        editorial.validate(packet(), example() | {"news": [dict(id="n0", title="行业", fact=text)]})


@pytest.mark.parametrize("note", ["只有一个判断。", "一句。二句。三句。四句。", "要点。另起一段。\n结束。",
                                  "核心论点：股价下跌。关键机制：资金流出。", "设备价格下调。" * 30])
def test_depth_requires_one_short_research_paragraph(note):
    with pytest.raises(SummaryError):
        editorial.validate(packet(), example() | {"depth": [dict(id="d0", note=note)]})


def test_only_complete_python_facts_can_supply_numbers_in_top_copy():
    data = packet()
    editorial.validate(data, example() | {"cross": "标普 500 跌 1.00%，美债数据暂缺。"})
    for prose in ("标普 500 涨 1.00%。", "标普 500 跌 2.00%。", "黄金跌 1.00%。", "标普 500 跌 1.00% 至 90。"):
        with pytest.raises(SummaryError):
            editorial.validate(data, example() | {"cross": prose})


def test_request_schema_rejects_single_sentence_and_modified_market_numbers(monkeypatch):
    """Catch both first cloud preview failures before accepting a complete draft."""
    data = packet()
    funding = next(r for r in data["pipes"] if r["key"] == "funding")
    funding.update(display=["+2 bp", "+4 bp", "N/A"])
    post = mock_model(monkeypatch)
    editorial.generate(data, {"LLM_API_KEY": "mock"})
    schema = post.call_args.kwargs["json"]["response_format"]["json_schema"]["schema"]
    editorial.Draft202012Validator.check_schema(schema)
    validator = editorial.Draft202012Validator(schema)
    assert "pattern" not in json.dumps(schema)
    valid = "标普 500 跌 1.00%"
    original = wire(example())
    for field in ("themes", "liquidity", "cross", "next"):
        def draft(text):
            paragraph = dict(quotes=[text], comment="观察资金流向。")
            return original | {field: [paragraph, *original["themes"][1:]] if field == "themes" else paragraph}
        assert validator.is_valid(draft(valid))
        for invalid in ("标普 500 涨 1.00%", "标普 500 跌 1x00%", "利差为 2 bp", "涨幅 １％"):
            assert not validator.is_valid(draft(invalid))
    for note in (["交付提前。", "库存回落。"], ["交付提前", "库存回落", "现金占用下降"]):
        assert validator.is_valid(original | {"depth": [dict(id="d0", note=note)]})
    for note in (["仅一句。"], ["一", "二", "三", "四"], "只有一句"):
        assert not validator.is_valid(original | {"depth": [dict(id="d0", note=note)]})
    # News and specialist notes draw on their own material, not the market table.
    assert validator.is_valid(original | {"news": [dict(id="n0", title="产能", fact="交付 9 台。")]})
    original["cross"] = dict(quotes=[valid, "隔夜融资利差报 +2 bp"], comment="对照资金价格。")
    original["depth"][0]["note"] = ["交付提前。", "库存回落。", "现金占用下降。"]
    draft = editorial._assemble(schema, original)
    editorial.validate(data, draft)
    assert draft["cross"] == "标普 500 跌 1.00%，隔夜融资利差报 +2 bp。对照资金价格。"
    assert draft["depth"][0]["note"] == "交付提前。库存回落。现金占用下降。"
    for invalid in ("利差走阔至 3 bp。", "利差走阔至 ３ bp。", "美元指数涨一％。"):
        original["cross"]["comment"] = invalid
        with pytest.raises(SummaryError):
            editorial.validate(data, editorial._assemble(schema, original))
    original["cross"]["comment"] = "观察资金价格。"
    original["cross"]["quotes"] = ["标普 500 涨 1.00%"]
    with pytest.raises(SummaryError):
        editorial._assemble(schema, original)


def test_transport_validation_cannot_bypass_direction_or_sentence_check(monkeypatch, caplog):
    post = mock_model(monkeypatch)
    data = packet()
    response = post.return_value.__enter__.return_value

    def packet_bytes(draft):
        choice = dict(finish_reason="stop", message={"content": json.dumps(draft)})
        return [json.dumps({"choices": [choice]}).encode()]

    for invalid, reason in [("标普上涨。", "冲突"), ("标普涨了 9%。", "不得含数字")]:
        draft = wire(example())
        draft["cross"]["comment"] = invalid
        response.iter_content.side_effect = [packet_bytes(draft), packet_bytes({"cross": {"comment": "观察股债相关性。"}})]
        assert editorial.generate(data, {"LLM_API_KEY": "mock"}) == example()
        assert reason in caplog.text
    spec = editorial._request_schema(data, editorial.facts(data))
    for note in (["一句。二句。", "第三句。第四句。"], [" ", "库存回落。"], ["交付。", "。"]):
        with pytest.raises(SummaryError):
            editorial._assemble(spec, wire(example()) | {"depth": [dict(id="d0", note=note)]})
    duplicate = dict(quotes=["标普 500 跌 1.00%"] * 2, comment="观察资金流向。")
    with pytest.raises(SummaryError, match="重复"):
        editorial._assemble(spec, wire(example()) | {"cross": duplicate})


def test_finish_stop_cannot_hide_a_mid_sentence_field_cutoff(monkeypatch):
    post = mock_model(monkeypatch)
    data = packet()
    spec = editorial._request_schema(data, editorial.facts(data))
    fields = spec["properties"]
    assert fields["themes"]["items"]["properties"]["comment"]["maxLength"] < 62
    assert fields["news"]["items"]["properties"]["fact"]["maxLength"] == 88
    assert fields["depth"]["items"]["properties"]["note"]["items"]["maxLength"] == 80
    for slot in ("themes", "cross", "liquidity", "next", "news", "depth"):
        draft = wire(example())
        if slot == "news":
            draft[slot][0]["fact"] = "统计局发布数据。" + "产业" * 38 + "汽车制造"
        elif slot == "depth":
            draft[slot][0]["note"] = ["企业客户收入合计超过", "数十亿元。"]
        elif slot == "themes":
            draft[slot][0]["comment"] = "大盘科技股跑赢小盘股。收入能否兑现，是"
        else:
            draft[slot]["comment"] = "财政存款继续增加。银行结算头"
        choice = dict(finish_reason="stop", message={"content": json.dumps(draft)})
        post.return_value.__enter__.return_value.iter_content.return_value = [json.dumps({"choices":[choice]}).encode()]
        with pytest.raises(SummaryError):
            editorial.generate(data, {"LLM_API_KEY": "test"})
    assert post.call_count == 12
    overlong = wire(example())
    overlong["news"][0]["fact"] = "原油产量" * 23 + "。"
    with pytest.raises(SummaryError, match="字段长度|请求格式"):
        editorial.validate(data, editorial._assemble(spec, overlong))


def test_model_copy_normalizes_titles_before_archiving(monkeypatch):
    post = mock_model(monkeypatch)
    draft = example()
    data = packet()
    data["news"][0]["items"][0]["title"] = "NVIDIA $180 contract"
    draft["news"][0]["title"] = r"NVIDIA \$180 合约"
    payload = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(wire(draft))}}]}
    post.return_value.__enter__.return_value.iter_content.return_value = [json.dumps(payload).encode()]
    result = editorial.generate(data, {"LLM_API_KEY": "mock"})
    assert result["news"][0]["title"] == "NVIDIA $180 合约"


def test_offline_replay_refreshes_copy_without_network_or_rewriting_original(tmp_path, monkeypatch):
    from scripts.weekly_sample import replay
    data = packet()
    data.update(editor_model="previous-model", mode="previous-model", preview=False)
    data.pop("liquidity_context")  # A pre-V1.1 snapshot only archived chart history.
    data["charts"]["history"]["srf"] = [["2026-11-30", 41.668], ["2026-12-18", 1.002]]
    data["markets"][0]["note"] = "过期措辞"
    data["markets"][9].update(value=106.29, display=["106.2900"]*4)
    snapshot, draft = tmp_path/"snapshot.json", tmp_path/"editorial.json"
    render.save(snapshot, data)
    render.save(draft, example())
    monkeypatch.setattr(editorial.requests.Session, "request", lambda *_a, **_kw: pytest.fail("network"))
    publish = MagicMock()
    monkeypatch.setattr(render, "publish", publish)
    replay(snapshot, draft, tmp_path/"sample")
    result = publish.call_args.args[1]
    assert result["preview"] and not result["editor_model"] and "模拟" in result["mode"]
    assert result["cutoff"] == data["cutoff"] and result["edition"] == SUN
    assert result["liquidity_context"]["srf"]["peak_4w"]["value"] == 41.668
    assert result["markets"][0]["note"] == "大盘走低"
    assert result["markets"][9]["display"][0] == "106.29"
    assert json.loads(snapshot.read_text("utf-8")) == data
    with pytest.raises(ValueError):
        replay(snapshot, draft, tmp_path)
    render.save(draft, example() | {"news": []})
    with pytest.raises(SummaryError):
        replay(snapshot, draft, tmp_path/"sample")
    publish.assert_called_once()


def test_invalid_copy_is_repaired_only_once(monkeypatch, caplog):
    caplog.set_level("INFO")
    post = mock_model(monkeypatch)
    response = post.return_value.__enter__.return_value
    good = response.iter_content.return_value
    bad = [json.dumps({"choices": [{"finish_reason": "stop", "message": {"content": "{}"}}]}).encode()]
    response.iter_content.side_effect = [bad, good, bad, bad]
    assert editorial.generate(packet(), {"LLM_API_KEY": "test"}) == example()
    assert post.call_count == 2
    assert "validation=retry" in caplog.text and "validation=passed attempts=2" in caplog.text
    with pytest.raises(SummaryError):
        editorial.generate(packet(), {"LLM_API_KEY": "test"})
    assert post.call_count == 4


def test_model_cannot_reverse_observed_flows():
    data = packet()
    data["pipes"][1].update(tag="抽水", value=850, changes=[100, 44])
    with pytest.raises(SummaryError):
        editorial.validate(data, example() | {"liquidity": "财政账户下降，财政净投放。"})


def test_sample_volume_uses_every_id_once(monkeypatch):
    data = packet()
    result = example()
    for section, n in [("news", 30), ("depth", 8)]:
        row = data[section][0]["items"][0]
        for i in range(1, n):
            key = section[0] + str(i)
            data[section][i % 5]["items"].append(row | {"id": key, "url": "https://example.org/" + key})
            result[section].append(result[section][0] | {"id": key})
    post = mock_model(monkeypatch)
    payload = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(wire(result))}}]}
    post.return_value.__enter__.return_value.iter_content.return_value = [json.dumps(payload).encode()]
    assert editorial.generate(data, {"LLM_API_KEY": "test"}) == result
    assert post.call_count == 1


def test_refusal_no_redirects_or_downgrade(monkeypatch):
    post = mock_model(monkeypatch)
    with pytest.raises(SummaryError, match="HTTPS"):
        editorial.generate(packet(), {"LLM_API_KEY": "test", "LLM_BASE_URL": "http://example.org"})
    post.assert_not_called()
    post.return_value.__enter__.return_value.status_code = 401
    with pytest.raises(SummaryError, match="401"):
        editorial.generate(packet(), {"LLM_API_KEY": "test"})
    assert post.call_count == 1


@pytest.mark.parametrize("model", [False, True])
def test_compile_safe_vectors_and_pdf(tmp_path, model, monkeypatch):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data = packet()
    mock_model(monkeypatch)
    copy = editorial.generate(data, {"LLM_API_KEY": "test"}) if model else editorial.excerpts(data)
    path = render.publish(tmp_path, data, copy)
    assert path.name == "weekly-digest-2026-12-20.pdf"
    assert len(list(tmp_path.glob("*.svg"))) == 2
    for svg in tmp_path.glob("*.svg"):
        xml = svg.read_text(encoding="utf-8")
        assert "<svg" in xml and "<image" not in xml
    with fitz.open(path) as doc:
        full = "".join(page.get_text() for page in doc).replace(" ", "")
        assert 2 <= len(doc) <= 5 and "本周无新更" in full and "数据暂缺" in full
        assert "深度与专栏精选" in doc[-1].get_text().replace(" ", "")
        assert "资本市场" in full and "人工智能生成声明" in full and "\ufffd" not in full
        assert "#panic" in full and ("资本开支调整" in full if model else "供给调整" in full)
        assert {link["uri"] for p in doc for link in p.get_links() if "uri" in link} >= {
            "https://example.org/n0?a=1&b=2", "https://example.org/d0?a=1&b=2"}
        assert all(page.get_pixmap().width > 500 for page in doc)
    template = Path("templates/weekly_digest.typ").read_text(encoding="utf-8")
    assert template.count("#pagebreak(") == 2 and "eval(" not in template


@pytest.fixture(scope="module")
def academic_pdf(tmp_path_factory):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data, copy = packet(), example()
    data["news"][0]["items"][0].update(source="TreasuryDirect", title="发行公告")
    copy["news"][0]["title"] = r"美债 \$180 # * @ %"
    data["depth"][0]["items"][0]["title"] = r"NVDA \\$180 # * @ % 及 sample\reports"
    data["depth"][1].update(name="Brad Setser (CFR)")
    data["depth"][2].update(name="Fedguy")
    data["depth"][3].update(name="专栏甲", status="failed")
    data["depth"][4].update(name="专栏乙", status="filtered")
    folder = tmp_path_factory.mktemp("academic")
    with fitz.open(render.publish(folder, data, copy)) as pdf:
        for file in folder.glob("*.json"):
            assert r"\$" not in file.read_text("utf-8")
        yield pdf


def test_paper_sections_and_disclosures(academic_pdf):
    pages = ["".join(p.get_text().split()) for p in academic_pdf]
    assert len(pages) == 4
    assert "表1" in pages[0] and "表2" in pages[0]
    assert "图1" in pages[1] and "图2" in pages[1] and "周度余额" in pages[1]
    assert "流动性传导与跨资产定价" in pages[1] and "新闻全览" not in pages[1]
    assert "本周资本市场新闻全览" in pages[2] and "美财政部" in pages[2]
    assert "TreasuryDirect" not in pages[2]
    assert "深度与专栏精选" in pages[-1] and "本周无新更：BradSetser(CFR)·Fedguy" in pages[-1]
    assert "来源暂不可用：专栏甲" in pages[-1] and "本周未入选：专栏乙" in pages[-1]
    assert "本周要点" in pages[0] and "数据覆盖" not in "".join(pages)
    for text in ("MARKETBRIEF", "MARKETMECHANICS", "NEWSMONITOR", "LONGREADS",
                 "核心论点", "关键机制", "定价含义", "19/19", "100.0%"):
        assert text not in "".join(pages)
    for text in ("公开来源", "降级说明", "人工智能生成声明", "产出日期", "投资免责声明"):
        assert [text in page for page in pages] == [False, False, False, True]
    assert pages[-1].index("公开来源") < pages[-1].index("降级说明") < pages[-1].index("人工智能生成声明")
    assert "产出日期：2026-12-20（生成于2026-12-2016:15EST）" in pages[-1]
    assert "本报告仅供信息整理与研究参考，不构成任何证券、衍生品或资产配置的投资建议、要约或买卖依据" in pages[-1]
    assert "无密钥" in pages[-1] and "未调用" in pages[-1] and "gpt-" not in pages[-1]
    assert "采购价回落。设备交付提前，库存占款随之下降。" in pages[-1]
    assert academic_pdf[-1].search_for("投资免责声明")[0].y0 > 720


def test_arrow_is_a_real_glyph_in_prompt_and_article_links(academic_pdf):
    for page, count in [(academic_pdf[2], 2), (academic_pdf[3], 1)]:
        arrows = [(span["font"], glyph[1]) for span in page.get_texttrace()
                  for glyph in span["chars"] if glyph[0] == ord("↗")]
        assert len(arrows) == count
        assert all(font.startswith(("DejaVuSans", "NotoSansSymbols", "SegoeUISymbol")) and gid > 0
                   for font, gid in arrows)


@pytest.mark.parametrize("preview,model", [(False, "research-model"), (True, "gpt-6.2-sol"), (True, None)])
def test_model_attribution_and_clean_edition_without_gap_line(tmp_path, preview, model):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data = packet()
    data.update(editor_model=model, mode=model or "模拟中文预览", preview=preview, warnings=[], coverage={"Fed": 1},
                generated="2027-04-04 17:05 EDT", edition="2027-04-04")
    for row in data["markets"] + data["pipes"]:
        row.update(value=1, changes=[1, 2, 3])
    for c in data["charts"]["curve"]:
        c["points"] = [1]*5
    with fitz.open(render.publish(tmp_path, data, example())) as doc:
        text = "".join(doc[-1].get_text().split())
        assert "降级说明" not in text
        assert "产出日期：2027-04-04（生成于2027-04-0417:05EDT）" in text
        if model:
            assert model in text and "辅助生成" in text and "未调用" not in text
        else:
            assert "模拟" in text and "未调用" in text and "gpt-" not in text


def test_underlined_academic_links_and_literal_special_characters(academic_pdf):
    assert "可点击" in academic_pdf[2].get_text()
    for page, title, key in [(academic_pdf[2], "美债", "n0"), (academic_pdf[3], "NVDA", "d0")]:
        text = "".join(page.get_text().split())
        assert "$180#*@%" in text and r"\$" not in text and "↗" in text
        if key == "d0":
            assert r"sample\reports" in text
        hits = page.search_for(title)
        assert hits
        link, = page.get_links()
        assert link["uri"] == f"https://example.org/{key}?a=1&b=2"
        assert link["from"].intersects(hits[0])
        spans = [s for b in page.get_text("dict")["blocks"] for l in b.get("lines", []) for s in l["spans"]]
        inside = [s for s in spans if link["from"].intersects(s["bbox"])]
        assert title in inside[0]["text"] and all(s["color"] == 0x1B4F72 for s in inside)
        assert inside[-1]["text"] == "↗" and inside[-1]["size"] < inside[0]["size"]
        assert any(abs(d["width"]-.45) < .01 and d["rect"].x0 <= hits[0].x0+1
                   and abs(d["rect"].y0 - link["from"].y1 - 2) < .05
                   for d in page.get_drawings() if d["width"])


def test_booktabs_geometry_and_fixed_evaluation_column(academic_pdf):
    page = academic_pdf[0]
    widths = [round(d["width"], 2) for d in page.get_drawings()
              if d["width"] and d["rect"].width > 510 and d["rect"].height < .01]
    assert widths.count(1.2) == 4 and widths.count(.7) == 2 and widths.count(.35) == 4
    assert "周变动" in page.get_text() and "4周变动" in page.get_text().replace(" ", "")
    assert len(page.search_for("信号")) >= 2 and len(page.search_for("评价")) >= 2
    notes = [*page.search_for("缺少有效观测"), *page.search_for("大盘走低")]
    assert len(notes) >= 16 and max(r.x0 for r in notes)-min(r.x0 for r in notes) < .25
    assert not any(d["rect"].width < .01 and d["rect"].height > 100 for d in page.get_drawings())
    # At 1:1, the two left spines in the first vector panel span exactly 85 pt.
    spines = [d["rect"] for d in academic_pdf[1].get_drawings() if d["width"] and
              abs(d["width"]-.6) < .01 and abs(d["rect"].height-85) < .05]
    assert sum(abs(r.x0-84) < .05 for r in spines) == 2


def test_coverage_lists_real_fallbacks_and_omits_transport_details():
    data = packet()
    data.update(sources={"tga": "Fed DDP H41", "srf": "FRED RPONTSYD", "spx": "Yahoo Finance ^GSPC"},
                warnings=["B: ConnectTimeout", "B: private response ignored"])
    cover = render._coverage(data)
    assert "B（连接超时）" in cover["gaps"] and "private" not in cover["gaps"]
    assert "美联储" in cover["gaps"] and "纽约联储" not in cover["gaps"]
    assert "SRF" in cover["gaps"] and "国债代理" in cover["gaps"]
    assert "FRED" in cover["quotes"] and "Yahoo Finance" in cover["quotes"]
    assert cover["liquidity"] == "FRED、美联储" and cover["markets"] == "Yahoo Finance"
    assert "美债曲线暂缺" in cover["gaps"]
    data["charts"]["curve"][0]["points"][0] = 4
    data["sources"].update(sofr="NY Fed SOFR", usdcny="Frankfurter · ECB")
    data["warnings"].append("usdcny 暂缺")
    cover = render._coverage(data)
    assert "纽约联储" in cover["liquidity"] and "Frankfurter" not in cover["markets"]
    assert "美债曲线部分期限或时点缺失" in cover["gaps"]


def test_column_alignment_and_header_rules_in_rendered_pdf(academic_pdf):
    page = academic_pdf[0]
    words = page.get_text("words")
    # In the missing-observation fixture, N/A fills all numeric and date columns.
    for start, end, columns in (("表 1", "表 2", 5), ("表 2", "准备金占比按", 4)):
        first = page.search_for(start)[0].y1
        last = page.search_for(end)[0].y0
        ends = {round(x1, 1) for _, y0, x1, _, word, *_ in words if word == "N/A" and first<y0<last}
        assert len(ends) == columns
    # The figure bounds must reflect the actual template margins, not just the original SVG.
    right = [d["rect"].x1 for d in academic_pdf[1].get_drawings()
             if d["width"] and abs(d["rect"].height - 85)<.05 and d["rect"].x0>500]
    assert right == pytest.approx([page.rect.width - 84]*2, abs=.05)


def test_long_news_and_columns_paginate_without_orphan_headings(tmp_path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data, copy = packet(), example()
    data["coverage"] = {f"机构{i}": 2 for i in range(22)}
    copy.update(themes=["中国市场流动性" * 8] * 5, liquidity="宏观政策" * 27,
                cross="跨市场观察" * 22, next="下周观察点" * 18)
    for section, count in (("news", 6), ("depth", 3)):
        seed, entry = data[section][0]["items"][0], copy[section][0]
        copy[section] = []
        for i, group in enumerate(data[section]):
            group["name"] = ("专题" if section == "news" else "专栏") + chr(65+i)
            group["items"] = []
            for n in range(count):
                key = f"{section}{i}_{n}"
                group["items"].append(seed | dict(id=key, source="TreasuryDirect",
                    title=f"原文{key} " + "带有美元 $180、百分号 % 和斜杠 / 的长标题" * 5,
                    url="https://example.org/"+key))
                row = entry | dict(id=key)
                if section == "news":
                    row.update(title=f"新闻{key} 交易规则调整", fact="公开市场操作投放规模上升。" * 6)
                copy[section].append(row)
    with fitz.open(render.publish(tmp_path, data, copy)) as doc:
        texts = ["".join(p.get_text().split()) for p in doc]
        assert "表2" in texts[0] and "下周观察" in texts[1]
        assert "新闻全览" in texts[2] and "投资免责声明" in texts[-1]
        assert len(doc) > 4 and all("公开来源" not in t for t in texts[:-1])
        for section in ("news", "depth"):
            for i, group in enumerate(data[section]):
                p, = [page for page in doc if group["name"] in "".join(page.get_text().split())]
                assert group["items"][0]["url"] in {link.get("uri") for link in p.get_links()}
        assert all(0 <= b[0] < b[2] <= p.rect.width for p in doc for b in p.get_text("blocks"))


@pytest.mark.parametrize("count", [8, 9])
def test_last_note_and_disclosure_move_together_when_page_fills(tmp_path, count):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data, copy = packet(), example()
    data["coverage"] = {f"机构{i}": 2 for i in range(22)}
    row = data["depth"][0]["items"][0]
    data["depth"][0]["items"] = []
    copy["depth"] = []
    for n in range(count):
        key = f"note{n}"
        url = "https://example.org/" + key
        data["depth"][n//3]["items"].append(row | dict(id=key, title="产业研究周记", url=url))
        copy["depth"].append(dict(id=key, note="设备订购时间通常早于工厂投产。" * 8))
    with fitz.open(render.publish(tmp_path, data, copy)) as pdf:
        assert url in {link.get("uri") for link in pdf[-1].get_links()}
        assert pdf[-1].search_for("投资免责声明")[0].y0 > 720
        assert sum("人工智能生成声明" in p.get_text() for p in pdf) == 1


@pytest.mark.parametrize("setting,want", [("", "medium"), ("low", "low"), ("high", "high"), ("medium", "medium")])
def test_weekly_reasoning_setting_only_applies_to_reasoning_models(monkeypatch, setting, want):
    post = mock_model(monkeypatch)
    env = {"LLM_API_KEY": "test", "WEEKLY_REASONING_EFFORT": setting}
    editorial.generate(packet(), env)
    assert post.call_args.kwargs["json"]["reasoning_effort"] == want
    editorial.generate(packet(), env | {"LLM_MODEL": "gpt-4o-mini"})
    assert "reasoning_effort" not in post.call_args.kwargs["json"]


def test_invalid_effort_is_rejected_before_http(monkeypatch):
    post = mock_model(monkeypatch)
    with pytest.raises(SummaryError, match="WEEKLY_REASONING_EFFORT"):
        editorial.generate(packet(), {"LLM_API_KEY": "test", "WEEKLY_REASONING_EFFORT": "unbounded"})
    post.assert_not_called()


def test_invalid_patch_reports_its_own_length_instead_of_echoing_response(monkeypatch, caplog):
    initial = wire(example())
    initial["depth"][0]["note"] = ["一段。多余句。", "库存回落。采购提前。"]
    calls = iter([initial, {"depth_0": {"note": ["甲" * 80 + "。", "库存回落。"]}}])
    monkeypatch.setattr(editorial, "_post", lambda *_: next(calls))
    with pytest.raises(SummaryError):
        editorial.generate(packet(), {"LLM_API_KEY": "key-not-in-output"})
    assert "path=$.depth[0].note[0] id=d0 length=81 limit=80 category=maxLength" in caplog.text
    assert "甲甲" not in caplog.text and "key-not-in-output" not in caplog.text


def test_invalid_title_repairs_only_the_title(monkeypatch):
    initial = wire(example())
    initial["news"][0]["title"] = "错用UnavailableCompany"
    calls = iter([initial, {"news_0": {"title": "市场动态"}}])
    monkeypatch.setattr(editorial, "_post", lambda *_: next(calls))
    assert editorial.generate(packet(), {"LLM_API_KEY": "test"}) == example()


def test_market_cell_area_vectors_match_signed_changes_without_a_date_column(tmp_path):
    pytest.importorskip("matplotlib")
    pytest.importorskip("typst")
    fitz = pytest.importorskip("pymupdf")
    data = packet()
    base, mid = date(2026, 12, 11), date(2026, 12, 14)
    data.update(dashboard({
        **{k: {base: 100} for k in MARKETS},
        "spx": {base: 7400, mid: 7399, FRI: 7401},
        "vix": {base: 16, mid: 15.5, FRI: 15},
        "dxy": {base: 103, mid: 103, FRI: 103},
    }, FRI))
    with fitz.open(render.publish(tmp_path, data, example())) as doc:
        page = doc[0]
        first, second = "".join(page.get_text().split()).split("表2", 1)
        assert "1W走势" in first and "数据日期" not in first and "数据日期" in second
        assert "12.14–12.18" in first and "2026-12-18" not in first
        assert len(doc) == 4 and "图1" in "".join(doc[1].get_text().split())
        paths = page.get_drawings()
        fills = sorted([p for p in paths if p["fill"] and abs(p["fill_opacity"]-.2) < .002],
                       key=lambda p: p["rect"].y0)
        strokes = sorted([p for p in paths if p["width"] and 1 <= p["width"] <= 1.2
                          and 49 < p["rect"].width < 53], key=lambda p: p["rect"].y0)
        assert "休市日沿用前一交易日收盘价" in first
        start, = page.search_for("日期范围为")
        end, = page.search_for("桶计")
        assert start.y0 == pytest.approx(end.y0, abs=.1)
        assert len(strokes) == len(fills) == len(MARKETS) == 13
        for key, line, fill in zip(MARKETS, strokes, fills):
            rgb = {"spx": (42, 111, 104), "vix": (166, 58, 80)}.get(key, (83, 106, 123))
            assert len(line["items"]) == 5
            assert all(op == "l" and b.x-a.x == pytest.approx(10, abs=.01)
                       for op, a, b in line["items"])
            assert line["color"] == pytest.approx([x/255 for x in rgb], abs=.002)
            assert fill["fill"] == pytest.approx(line["color"], abs=.002)
            assert fill["rect"].y1 > line["rect"].y1
            if key in ("spx", "vix"):
                assert line["rect"].height == pytest.approx(8, abs=.05)
            else:
                assert line["rect"].height == 0
                assert fill["rect"].height == pytest.approx(5, abs=.05)
