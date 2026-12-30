"""English presentation of the existing, unrounded weekly decisions. No second set of thresholds."""
from datetime import date
import re

from .rules import Signal

NAMES = {
    "spx": "S&P 500", "ndx": "Nasdaq 100", "rut": "Russell 2000", "vix": "VIX",
    "csi300": "CSI 300", "hstech": "Hang Seng Tech", "y2": "US 2Y Treasury", "y10": "US 10Y Treasury",
    "curve": "10Y − 2Y Spread", "dxy": "US Dollar Index (DXY)", "usdcny": "USD/CNY", "gold": "Gold",
    "wti": "WTI Crude", "funding": "SOFR − IORB", "tga": "Treasury General Account",
    "reserves": "Bank reserves", "ratio": "Reserves / bank assets", "srf": "SRF usage", "rrp": "ON RRP",
}
_TAG = {
    "数据暂缺": "N/A", "紧张": "Stress", "趋紧": "Tightening", "平稳": "Stable", "宽松": "Easy",
    "充裕": "Ample", "偏紧": "Tight", "警戒": "At risk", "高波": "High Vol", "中性": "Neutral",
    "低波": "Low Vol", "跳升": "Spike", "关注": "Watch", "常态": "Idle", "耗尽": "Depleted",
    "低位": "Low", "充足": "Ample", "倒挂": "Inverted", "正常": "Normal", "抽水": "Drain",
    "投放": "Injection", "回落": "Down", "回补": "Rebuild", "上行": "Up", "下行": "Down",
    "震荡": "Range", "盘整": "Range", "走强": "Up", "走弱": "Down", "走高": "Up", "大涨": "Rally",
    "上涨": "Up", "大跌": "Sell-off", "下跌": "Down",
}
_NOTE = {
    "缺少有效观测": "Data unavailable", "检测到流动性紧张迹象": "Signs of funding stress",
    "隔夜融资溢价抬升": "Elevated repo premium", "回购利率贴近准备金利率": "Repo near IORB",
    "隔夜回购折价成交": "Repo at a discount", "银行仍有结算余量": "Settlement buffer intact",
    "对财政回笼更敏感": "Sensitive to TGA drains", "准备金接近稀缺区": "Near reserve scarcity",
    "对冲成本高企": "Hedges costly", "隐含波动居中": "Mid-range volatility",
    "隐含波动偏低": "Subdued volatility", "高波区继续升温": "Stress building", "对冲需求升温": "Hedge demand up",
    "常备回购用量偏高": "High facility use", "出现零星融资需求": "Sporadic demand", "当日未动用": "No borrowing",
    "逆回购缓冲所剩无几": "Little cushion left", "剩余逆回购缓冲有限": "Limited cushion",
    "逆回购仍能缓冲抽水": "Buffer against drains", "周形态暂缺": "No weekly comparison",
    "平移": "Parallel shift", "斜率持平": "Slope unchanged", "扭转陡": "Twist steeper", "扭转平": "Twist flatter",
    "牛陡": "Bull steepener", "熊陡": "Bear steepener", "牛平": "Bull flattener", "熊平": "Bear flattener",
    "国库吸收银行资金": "Cash flows to Treasury", "财政支出释放资金": "Cash released to banks",
    "财政账户周变动有限": "Little net cash flow", "银行结算缓冲收窄": "Smaller cash buffer",
    "银行结算缓冲增厚": "Larger cash buffer", "准备金周变动有限": "Little weekly change",
    "紧缩路径重估": "Tighter rate outlook", "长端贴现率上行": "Discount rates rise",
    "宽松预期增强": "Easing priced in", "关注避险买盘": "Watch haven demand",
    "美元承压": "Dollar under pressure", "美元升值": "Dollar gains", "人民币升值": "Yuan appreciates",
    "人民币贬值": "Yuan depreciates", "金价承压": "Gold under pressure", "金价走强": "Gold strengthens",
    "能源成本回落": "Energy costs fall", "能源成本上升": "Energy costs rise",
    "科技大盘领涨": "Tech leads gains", "科技大盘领跌": "Tech leads losses", "科技大盘跟涨": "Tech trails rally",
    "大盘跑赢小盘": "Large caps lead", "大盘落后小盘": "Large caps lag", "小盘温和跟涨": "Modest catch-up",
    "小盘涨幅落后": "Small caps lag", "小盘领涨": "Small caps lead", "小盘跑赢大盘": "Beat large caps",
}
_MOVES = {
    "持平": "Unchanged", "近乎持平": "Little changed", "微涨": "Edged higher", "微跌": "Edged lower",
    "相对抗跌": "Smaller drawdown", "跌幅更深": "Steeper decline", "逆势上涨": "Bucked the decline",
    "走高": "Closed higher", "走低": "Closed lower", "小幅上移": "Yield edges up", "利率持平": "Yield unchanged",
    "窄幅盘整": "Narrow range", "小幅上行": "Modest gain", "小幅回落": "Edged lower",
    "小幅走弱": "Yuan softens", "小幅走强": "Yuan firms", "温和走强": "Dollar firms", "温和走弱": "Dollar softens",
}
_FEEDS = {"人民银行": "PBoC", "证监会": "CSRC", "国家统计局": "NBS", "香港金管局": "HKMA", "美国财政部": "US Treasury"}
_GROUPS = {
    "宏观与央行": "Macro, Central Banks & Global Policy",
    "美股与科技算力": "US Equities & Technology",
    "中国与港股政策与产业": "China & Hong Kong",
    "债市、汇率与大宗商品": "Rates, FX & Commodities",
    "地缘、监管与市场异动快讯": "Macro, Central Banks & Global Policy",
}


def signal(key: str, s: Signal) -> Signal:
    tag = _TAG[s.tag]
    note = _NOTE.get(s.note)
    if note is None:
        move = re.sub(r"^(?:科技大盘|沪深大盘|港股科技|大盘|小盘|短端|长端|美元|人民币|金价|油价)", "", s.note)
        note = _MOVES[move]
        if move in ("持平", "利率持平"):
            tag = "Flat"
    if key == "reserves" and tag == "Down":
        tag = "Declining"
    return Signal(tag, note, s.tone)


def caption(days: set[date]) -> str:
    if not days:
        return "No trading observations this week."
    months = "Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split()
    start, end = min(days), max(days)
    span = f"{months[start.month - 1]} {start.day}"
    if end != start:
        span += "–" + (f"{months[end.month - 1]} " if start.month != end.month else "") + str(end.day)
    return f"Date range: {span} (trading days, closed sessions carry forward the prior close)."


def _provider(key: str, label: str) -> str:
    name = label.split("（")[0].replace("腾讯行情", "Tencent Finance")
    name = name.replace("实施说明生效日", "effective dates")
    if "（" not in label:
        return name
    unit = {
        "spx": "points", "ndx": "points", "rut": "points", "vix": "points", "csi300": "points",
        "hstech": "points", "dxy": "ICE DXY, points", "gold": "COMEX futures, USD/oz",
        "wti": "NYMEX futures, USD/bbl", "usdcny": "CNY per USD", "tga": "Wed, USD mn / 1000",
        "reserves": "Wed, USD mn / 1000", "assets": "Wed, SA, USD mn / 1000" if "DDP" in name else "Wed, SA, USD bn",
        "srf": "Treasury proxy, USD bn" if name.startswith("FRED") else "overnight, all collateral, USD / 1e9",
        "rrp": "Treasury proxy, USD bn" if name.startswith("FRED") else "overnight, USD / 1e9",
    }
    return f"{name} ({unit.get(key, '%')})"


def localize(data: dict) -> None:
    """Preserve IDs, original evidence, dates and every number used by the plots."""
    data["language"] = "English"
    for row in data["markets"] + data["pipes"]:
        key = row["key"]
        result = signal(key, Signal(row["tag"], row["note"], row["tone"]))
        row.update(name=NAMES[key], tag=result.tag, note=result.note)
        if key in ("srf", "rrp") and data["sources"].get(key, "").startswith("FRED"):
            row["name"] = ("SRF" if key == "srf" else "ON RRP") + " (Treasury proxy)"
    data["liquidity_context"]["srf"]["unit"] = "USD bn"
    groups = {name: [] for name in _GROUPS.values()}
    for group in data["news"]:
        groups[_GROUPS[group["name"]]].extend(group["items"])
    data["news"] = [dict(name=k, items=v) for k, v in groups.items()]
    for group in data["news"] + data["depth"]:
        for item in group["items"]:
            item["source"] = _FEEDS.get(item["source"], item["source"])
    data["coverage"] = {_FEEDS.get(k, k): v for k, v in data["coverage"].items()}
    data["sources"] = {k: _provider(k, v) for k, v in data["sources"].items()}
    terms = _FEEDS | {"暂缺": "unavailable", "仅有标题": "headline only",
                      "最近更新于": "last updated", "，来源可能停更": ", feed may be stale"}
    for old, new in terms.items():
        data["warnings"] = [s.replace(old, new) for s in data["warnings"]]
