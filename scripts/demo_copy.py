"""Editorial fixture shared by the weekly and daily sample editions."""
from .demo_articles import COLUMNS, NEWS
from .demo_data import snapshot
from src.impact import Story


def _entry(record: tuple, identifier: str, english: bool) -> tuple[dict, dict]:
    day, agency, agency_zh, headline, body, headline_zh, body_zh = record
    source = agency if english else agency_zh
    title, text = (headline, body) if english else (headline_zh, body_zh)
    item = dict(id=identifier, date=f"2032-06-{day:02}", source=source, title=title,
                summary=text, url=f"https://firsttape.invalid/{identifier}")
    field = "fact" if identifier.startswith("n") else "note"
    return item, {"id": identifier, "title": title, field: text}


def weekly(language: str) -> tuple[dict, dict]:
    """Feed the same frozen scenario to both editions, without invoking a model."""
    en = language == "English"
    data = snapshot(language)
    by_name = {g["name"]: g for g in data["news"]}
    briefs, notes = [], []
    for title, translated, items in NEWS:
        name = title if en else translated
        group = by_name.setdefault(name, {"name": name, "items": []})
        for row in items:
            item, copy = _entry(row, f"n{len(briefs) + 1}", en)
            group["items"].append(item)
            briefs.append(copy)
    data["news"] = list(by_name.values())
    for group in data["news"]:
        group["items"].sort(key=lambda item: item["date"], reverse=True)
    for i, row in enumerate(COLUMNS, 1):
        item, copy = _entry(row, f"d{i}", en)
        data["depth"].append({"name": item["source"], "items": [item], "status": "ok"})
        notes.append(copy)

    # The figures and both languages use the same weekly observations.
    pipes = {row["key"]: row for row in data["pipes"]}
    drop = -pipes["reserves"]["changes"][0]
    ratio = pipes["ratio"]["display"][0]
    prose = dict(
        themes=[
            "The Nasdaq 100 rose 2.06% and the S&P 500 gained 1.18%. Small caps fell 0.43%.",
            "The two-year yield fell 9 bp. The ten-year rose 2 bp, widening the spread to 47 bp.",
            f"Treasury cash rose $62.4bn as reserves fell ${drop:.1f}bn. Repo closed 6 bp above the reserve rate.",
            "Gold gained 1.49% as the dollar slipped. Crude lost 2.14% in the week a western loading berth reopened.",
        ],
        liquidity="The repo premium peaked at 12 bp on Tuesday and halved by Friday. Facility use fell from "
                  "$8.75bn to $1.75bn. In the week to Wednesday, reserves fell "
                  f"${drop:.1f}bn to {ratio} of bank assets.",
        cross="Short rates fell while the long end edged higher. A lower near-term funding benchmark helped "
              "little at longer maturities. The equity rally also stopped short of small caps.",
        next="Compare the repo spread after the next transfer with Friday’s reading. A second rise in facility use "
             "would point to a longer funding squeeze.",
    ) if en else dict(
        themes=[
            "纳斯达克 100 上涨 2.06%，罗素 2000 下跌 0.43%。美股反弹集中在大盘科技股。",
            "两年期美债收益率下行 9 个基点，十年期上行 2 个基点，期限利差扩大至 47 个基点。",
            f"财政账户增加 624 亿美元，银行准备金减少 {drop * 10:.0f} 亿美元。周五隔夜回购利率仍高出准备金利率 6 个基点。",
            "美元走弱，黄金上涨 1.49%。西泊位恢复装船当周，原油下跌 2.14%。",
        ],
        liquidity="隔夜回购溢价从周二的 12 个基点降至周五的 6 个基点，常备回购用量也从 87.5 亿美元降至 17.5 亿美元。"
                  f"截至周三的一周，银行准备金减少 {drop * 10:.0f} 亿美元，余额占银行总资产的 {ratio}。",
        cross="短端利率下行，长端小幅上行。短票续作成本回落，长期发债的基准成本仍在抬升。"
              "股票市场也出现分化，大盘科技股的涨幅没有扩散到小盘股。",
        next="比较下一批财政拨款到账后的首个隔夜定盘与周五利差。若常备回购用量再次上升，资金缺口可能持续更久。",
    )
    return data, {**prose, "news": briefs, "depth": notes}


def stories(english: bool) -> list[Story]:
    """Three levels of market impact in each daily edition."""
    rows = (
        ("L1", "Cash Office", "现金局", "官方",
         "Clearing office adds a late cash window",
         "Dealers can settle a missed cash auction in a new 30-minute window. The collateral rules are unchanged.",
         "A second settlement window could reduce the premium for borrowing just before the cutoff.",
         "清算机构增设尾盘现金交收窗口",
         "错过现金拍卖首轮交收的交易商可在新增的半小时窗口补办，抵押品规则保持不变。",
         "尾盘多一次交收机会，有助于降低截止前临时借款的溢价。"),
        ("L2", "Tern Grid", "燕湾电网", "官方",
         "Tern Grid orders transformers in two stages",
         "The first 24 units are due in March. The second batch depends on a separate site approval.",
         "A delay at the second site could push supplier revenue into the next reporting period.",
         "燕湾电网分批采购变压器",
         "首批24台变压器计划在明年三月交付。第二批须等另一处场地获批后才能开工。",
         "若第二处场地审批延后，供应商可能要到下一报告期才能确认相应收入。"),
        ("L3", "Orchard Lab", "果园实验室", "独立研究",
         "A cooling trial moves from a test bench to a live rack",
         "According to Orchard Lab, a prototype cooling loop ran for 600 hours on a single server rack. "
         "The next trial will connect four racks to one pump to measure how a heavier load changes power use.",
         "",
         "液冷试验从测试台转向在役机柜",
         "据果园实验室披露，原型冷却回路已在一台服务器机柜上连续运行六百小时。下一轮试验将让四台机柜共用一台水泵，测量负载增加后整套冷却系统的耗电变化。",
         ""),
    )
    result = []
    for tier, source, zh_source, badge, title, facts, impact, zh_title, zh_facts, zh_impact in rows:
        result.append(Story(tier, title if english else zh_title, facts if english else zh_facts,
                            impact if english else zh_impact, f"https://firsttape.invalid/{tier}",
                            category="Frontier Technology" if english else "前沿科技",
                            source=source if english else zh_source, badge=badge, wide=tier == "L3"))
    return result
