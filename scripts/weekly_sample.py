"""Reprint a local snapshot with a matching editorial draft. No API, ledger or mail."""
import argparse
from datetime import datetime
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from src.weekly import editorial, english, metrics, render
from src.weekly.rules import Signal


def replay(snapshot: Path, draft: Path, output: Path) -> Path:
    if output.resolve() == snapshot.resolve().parent:
        raise ValueError("请将样刊输出到原始快照以外的目录")
    data = json.loads(snapshot.read_text(encoding="utf-8"))
    copy = json.loads(draft.read_text(encoding="utf-8"))
    en = data.get("language") == "English"
    data.update(preview=True, mode="Offline replay" if en else "模拟中文预览", editor_model=None,
                generated=datetime.now(ZoneInfo("America/New_York")).strftime("%Y-%m-%d %H:%M %Z"))
    data["liquidity_context"] = metrics.liquidity_context(data["charts"])
    if en:
        data["liquidity_context"]["srf"]["unit"] = "USD bn"
    rows = data["markets"] + data["pipes"]
    peers = {row["key"]: row["changes"][0] for row in rows}
    for row in rows:
        # Keep the archived curve shape. The two yields may have different as-of dates.
        if row["key"] != "curve":
            metrics.present(row, peers)
            if en:
                row.update(english.signal(row["key"], Signal(row["tag"], row["note"], row["tone"]))._asdict())
    editorial.validate(data, copy)
    return render.publish(output, data, copy)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="用本地周报数据与同语言稿件复排 PDF")
    parser.add_argument("snapshot", type=Path, help="原始 weekly_data.json")
    parser.add_argument("draft", type=Path, help="与原始条目编号一致的 weekly_editorial.json")
    parser.add_argument("--output", type=Path, default=Path("output/weekly-review"))
    args = parser.parse_args()
    print(replay(args.snapshot, args.draft, args.output))
