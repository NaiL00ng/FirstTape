"""Stage plain JSON and vectors next to a fixed, trusted Typst template."""
import json
import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from src.config import ROOT
from src.dedup import normalize_url

from .news import clean_title, unescape_dollars


def save(path: Path, obj: dict) -> None:
    path.write_text(json.dumps(obj, ensure_ascii=False, allow_nan=False, indent=2) + "\n", encoding="utf-8")


def _coverage(data: dict) -> dict:
    en = data.get("language") == "English"
    joiner = ", " if en else "、"
    rows = data["markets"] + data["pipes"]
    missing = [r["name"] for r in rows if r["value"] is None]
    partial = [r["name"] for r in rows if r["value"] is not None and None in r["changes"]]
    failures = {"ConnectTimeout": "连接超时", "ReadTimeout": "读取超时", "Timeout": "超时",
                "ConnectionError": "连接失败", "SSLError": "证书验证失败"}
    failed = []
    for name, count in data["coverage"].items():
        if count is None:
            reason = next((label for code, label in failures.items()
                           if f"{name}: {code}" in data["warnings"]), "")
            if en:
                code = next((c for c in failures if f"{name}: {c}" in data["warnings"]), "")
                failed.append(f"{name} ({code})" if code else name)
            else:
                failed.append(f"{name}（{reason}）" if reason else name)
    gaps = []
    for names, label, english in ((missing, "暂无读数", "Missing observations"),
                                  (partial, "部分变动缺失", "Incomplete comparisons"),
                                  (failed, "未能取数", "Unavailable feeds")):
        if names:
            gaps.append(english + ": " + joiner.join(names) if en else joiner.join(names) + label)
    # A missing tenor can leave the two table yields intact but break one curve.
    points = [point for curve in data["charts"]["curve"] for point in curve["points"]]
    if None in points:
        partial_curve = any(p is not None for p in points)
        if en:
            gaps.append("Incomplete Treasury curve" if partial_curve else "Treasury curve unavailable")
        else:
            gaps.append("美债曲线部分期限或时点缺失" if partial_curve else "美债曲线暂缺")
    missing_label = "unavailable" if en else "暂缺"
    sources = {k: v for k, v in data["sources"].items() if f"{k} {missing_label}" not in data["warnings"]}
    backups = [name for prefix, name in ((("Fed DDP", "Fed IORB"), "Fed" if en else "美联储"),
                                       ("NY Fed SOFR", "New York Fed" if en else "纽约联储"))
               if any(s.startswith(prefix) for s in sources.values())]
    if backups:
        gaps.append("FRED gaps filled from the " + " and ".join(backups) if en else
                    "FRED 缺失的序列改用" + "与".join(backups) + "公开数据")
    proxies = [name for key, name in (("srf", "SRF"), ("rrp", "ON RRP"))
               if sources.get(key, "").startswith("FRED")]
    if proxies:
        gaps.append("Treasury collateral proxy for " + joiner.join(proxies) if en else "、".join(proxies) + " 使用国债代理")

    def providers(labels: dict[str, str]) -> list[str]:
        return [name for prefix, name in labels.items() if any(s.startswith(prefix) for s in sources.values())]

    if en:
        markets = providers({"Yahoo Finance": "Yahoo Finance", "Tencent": "Tencent Finance",
                             "US Treasury": "US Treasury", "Frankfurter": "Frankfurter / ECB"})
        liquidity = providers({"FRED": "FRED", "Fed ": "Federal Reserve", "NY Fed": "New York Fed"})
        return dict(gaps=". ".join(gaps) + ("." if gaps else ""), quotes=joiner.join(markets + liquidity),
                    markets=joiner.join(markets) or "unavailable", liquidity=joiner.join(liquidity) or "unavailable",
                    feeds=joiner.join(k for k, count in data["coverage"].items() if count is not None))
    markets = providers({"Yahoo Finance": "Yahoo Finance", "腾讯": "腾讯行情",
                         "US Treasury": "美国财政部", "Frankfurter": "Frankfurter / ECB"})
    liquidity = providers({"FRED": "FRED", "Fed ": "美联储", "NY Fed": "纽约联储"})
    return dict(gaps="。".join(gaps) + ("。" if gaps else ""), quotes="、".join(markets + liquidity),
                markets="、".join(markets) or "来源暂缺", liquidity="、".join(liquidity) or "来源暂缺",
                feeds="、".join(k for k, count in data["coverage"].items() if count is not None))


def _compile_synthetic(tmp: Path, template: Path, name: str, latin_fonts: Path) -> None:
    """Use the locked compiler and restrict public sample fonts to DejaVu and Noto."""
    from matplotlib import font_manager
    import typst

    fonts = tmp / "fonts"
    fonts.mkdir()
    faces = set(latin_fonts.glob("DejaVuSans*.ttf"))
    if template.name == "weekly_digest.typ":
        faces.update(Path(face.fname) for face in font_manager.fontManager.ttflist
                     if face.name in {"Noto Sans CJK SC", "Noto Sans CJK JP", "Noto Sans SC"})
    for face in sorted(faces):
        shutil.copyfile(face, fonts / face.name)
    (tmp / name).write_bytes(typst.compile(str(template), root=str(tmp), font_paths=[str(fonts)],
                                          ignore_system_fonts=True, timestamp=0))


def publish(folder: Path, data: dict, copy: dict) -> Path:
    import matplotlib
    from .charts import draw

    folder.mkdir(parents=True, exist_ok=True)
    name = f"weekly-digest-{data['edition']}.pdf"
    for key in ("news", "depth"):
        for group in data[key]:
            for item in group["items"]:
                if not normalize_url(item["url"]):
                    raise ValueError("周报原文链接无效")
                # Replays may predate feed normalization. Clean titles, never article URLs.
                item["title"] = unescape_dollars(item["title"])
    for entry in copy["news"]:
        entry["title"] = clean_title(entry["title"])
    # Matplotlib already ships DejaVu Sans on all platforms, including a bare Ubuntu runner.
    fonts = Path(matplotlib.get_data_path()) / "fonts" / "ttf"
    # The report only sees source links via data, never via editorial copy.
    with TemporaryDirectory(dir=folder) as staging:
        tmp = Path(staging).resolve()
        save(tmp / "weekly_data.json", data)
        save(tmp / "weekly_editorial.json", copy)
        save(tmp / "coverage.json", _coverage(data))
        draw(data, tmp)
        template = tmp / ("weekly_digest_en.typ" if data.get("language") == "English" else "weekly_digest.typ")
        for filename in (template.name, "weekly_common.typ"):
            shutil.copyfile(ROOT / "templates" / filename, tmp / filename)
        if data.get("synthetic"):
            _compile_synthetic(tmp, template, name, fonts)
        elif cli := shutil.which("typst"):
            subprocess.run([cli, "compile", "--root", str(tmp), "--font-path", str(fonts), template.name, name],
                           cwd=tmp, timeout=90, check=True)
        else:
            import typst
            (tmp / name).write_bytes(typst.compile(str(template), root=str(tmp), font_paths=[str(fonts)]))
        if not (tmp / name).read_bytes().startswith(b"%PDF-"):
            raise ValueError("Typst 未生成有效的 PDF")
        for file in ("weekly_data.json", "weekly_editorial.json", "liquidity.svg", "markets.svg", name):
            (tmp / file).replace(folder / file)
    return folder / name
