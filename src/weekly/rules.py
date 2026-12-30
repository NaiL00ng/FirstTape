"""Signals use unrounded changes in percent, points, basis points or USD billions."""
from typing import NamedTuple


class Signal(NamedTuple):
    tag: str
    note: str
    tone: str  # badge palette, not a trade recommendation


MISSING = Signal("数据暂缺", "缺少有效观测", "gray")
LEVELS = {
    "funding": [
        (10, "紧张", "检测到流动性紧张迹象", "red"),
        (5, "趋紧", "隔夜融资溢价抬升", "amber"),
        (-5, "平稳", "回购利率贴近准备金利率", "blue"),
        (-float("inf"), "宽松", "隔夜回购折价成交", "green"),
    ],
    "ratio": [(11.5, "充裕", "银行仍有结算余量", "green"),
              (10, "偏紧", "对财政回笼更敏感", "amber"),
              (0, "警戒", "准备金接近稀缺区", "red")],
    "vix": [(25, "高波", "对冲成本高企", "red"), (18, "中性", "隐含波动居中", "blue"),
            (0, "低波", "隐含波动偏低", "green")],
}

EQUITY_NAMES = {"spx": "大盘", "ndx": "科技大盘", "rut": "小盘",
                "csi300": "沪深大盘", "hstech": "港股科技"}


def _equity_note(key: str, week: float, peers: dict[str, float | None]) -> str:
    name = EQUITY_NAMES[key]
    spx, ndx, rut = (peers.get(k) for k in ("spx", "ndx", "rut"))
    if key == "spx" and week > 0 and rut is not None and rut < 0:
        # A small-cap loss alone does not establish a broad market decline.
        return "大盘逆势上涨" if ndx is not None and ndx < 0 else "大盘跑赢小盘"
    if abs(week) < .5:
        if abs(week) < .05:
            return name + ("持平" if not week else "近乎持平")
        return name + ("微涨" if week > 0 else "微跌")
    if key == "ndx" and spx is not None and rut is not None:
        if week > max(spx, rut) and week > 0:
            return "科技大盘领涨"
        if week < min(spx, rut) and week < 0:
            return "科技大盘领跌"
        if 0 < week < spx:
            return "科技大盘跟涨"
    if key in ("spx", "rut") and spx is not None and rut is not None and abs(spx-rut) >= 1:
        large = key == "spx"
        if spx > 0 and rut > 0:
            if spx > rut:
                return "大盘跑赢小盘" if large else ("小盘温和跟涨" if rut < 2 else "小盘涨幅落后")
            if large:
                return "大盘落后小盘"
            return "小盘领涨" if ndx is not None and rut > ndx else "小盘跑赢大盘"
        if spx < 0 and rut < 0:
            return name + ("相对抗跌" if week == max(spx, rut) else "跌幅更深")
        if not large and spx < 0 < rut:
            return "小盘逆势上涨"
    return name + ("走高" if week > 0 else "走低")


def assess(key: str, value: float | None, week: float | None,
           peers: dict[str, float | None] | None = None) -> Signal:
    peers = peers or {}
    if value is None:
        return MISSING
    if key == "vix" and week is not None and week >= 3:
        return Signal("跳升", "高波区继续升温" if value >= 25 else "对冲需求升温", "red")
    if key in LEVELS:
        return next((Signal(*fields) for floor, *fields in LEVELS[key] if value >= floor), MISSING)
    if key == "srf":
        if value >= 10:
            return Signal("紧张", "常备回购用量偏高", "red")
        if value > 0:
            return Signal("关注", "出现零星融资需求", "amber")
        return Signal("常态", "当日未动用", "green") if value == 0 else MISSING
    if key == "rrp":
        if value < 50:
            return Signal("耗尽", "逆回购缓冲所剩无几", "red")
        if value <= 200:
            return Signal("低位", "剩余逆回购缓冲有限", "amber")
        return Signal("充足", "逆回购仍能缓冲抽水", "green")
    if key == "curve":
        s, l = peers.get("y2"), peers.get("y10")
        if s is None or l is None:
            shape = "周形态暂缺"
        elif l == s:
            shape = "平移" if s else "斜率持平"
        else:
            shape = ("扭转" if s*l < 0 else "牛" if min(s, l) < 0 else "熊") + ("陡" if l > s else "平")
        return Signal("倒挂", shape, "amber") if value < 0 else Signal("正常", shape, "blue")
    if week is None:
        return MISSING
    if key == "tga":
        if week >= 50:
            return Signal("抽水", "国库吸收银行资金", "red")
        if week <= -50:
            return Signal("投放", "财政支出释放资金", "green")
        return Signal("中性", "财政账户周变动有限", "blue")
    if key == "reserves":
        if week <= -50:
            return Signal("回落", "银行结算缓冲收窄", "red")
        if week >= 50:
            return Signal("回补", "银行结算缓冲增厚", "green")
        return Signal("平稳", "准备金周变动有限", "blue")
    if key in {"y2", "y10"}:
        if week >= 15:
            return Signal("上行", "紧缩路径重估" if key == "y2" else "长端贴现率上行", "amber")
        if week <= -15:
            return Signal("下行", "宽松预期增强" if key == "y2" else "关注避险买盘", "green")
        end = "短端" if key == "y2" else "长端"
        return Signal("震荡", end + ("小幅上移" if week > 0 else "小幅回落" if week < 0 else "利率持平"), "blue")
    if key in {"dxy", "usdcny", "gold", "wti"}:
        fx = key in {"dxy", "usdcny"}
        cut = 1 if fx else 2 if key == "gold" else 3
        if abs(week) < cut:
            asset = {"dxy": "美元", "usdcny": "人民币", "gold": "金价", "wti": "油价"}[key]
            if abs(week) < .1:
                move = "窄幅盘整" if week else "持平"
            elif key == "usdcny":
                move = "小幅走弱" if week > 0 else "小幅走强"
            elif key == "dxy":
                move = "温和走强" if week > 0 else "温和走弱"
            else:
                move = "小幅上行" if week > 0 else "小幅回落"
            return Signal("盘整", asset + move, "blue")
        up = week > 0
        notes = {"dxy": ("美元承压", "美元升值"), "usdcny": ("人民币升值", "人民币贬值"),
                 "gold": ("金价承压", "金价走强"), "wti": ("能源成本回落", "能源成本上升")}
        return Signal((("走弱", "走强") if fx else ("回落", "走高"))[up], notes[key][up], "amber")
    note = _equity_note(key, week, peers)
    tag = "大涨" if week >= 2 else "上涨" if week >= .5 else "大跌" if week <= -2 else "下跌" if week <= -.5 else "震荡"
    return Signal(tag, note, "green" if week >= .5 else "red" if week <= -.5 else "blue")
