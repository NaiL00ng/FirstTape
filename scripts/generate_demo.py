"""Build and verify both synthetic editions with the network disabled."""
from multiprocessing import get_context
from pathlib import Path
import os
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def _offline(event: str, args: tuple) -> None:
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname"}:
        raise RuntimeError("The synthetic demo cannot use the network")


if __name__ in {"__main__", "__mp_main__"}:
    sys.addaudithook(_offline)
    sys.path.insert(0, str(ROOT))
    os.environ["MPLBACKEND"] = "Agg"
    os.environ["PYTHON_DOTENV_DISABLED"] = "1"

from bs4 import BeautifulSoup
import pymupdf

from scripts.demo_copy import weekly
from scripts.demo_html import daily
from src.language import CJK
from src.weekly import render


def _chart_fonts(temp: Path, data: dict) -> None:
    """On Windows a variable Noto face can appear to Matplotlib as Thin only."""
    from matplotlib import font_manager

    manager = font_manager.fontManager
    faces = [f for f in manager.ttflist if f.name in ("Noto Sans SC", "Noto Sans CJK SC", "Noto Sans CJK JP")]
    if not faces or any(f.weight in (400, "normal", "regular") for f in faces):
        return
    from fontTools import subset
    from fontTools.ttLib import TTFont
    from fontTools.varLib.instancer import instantiateVariableFont

    with TTFont(faces[0].fname, fontNumber=0) as font:
        if "fvar" not in font:
            return
        # Only the chart glyphs need static weights. Keep these faces in staging.
        labels = str(data["markets"] + data["pipes"])
        for module in ("charts.py", "chart_style.py"):
            labels += (ROOT / "src/weekly" / module).read_text("utf-8")
        options = subset.Options()
        options.name_IDs = options.name_languages = ["*"]
        glyphs = subset.Subsetter(options=options)
        glyphs.populate(text=labels)
        glyphs.subset(font)
        for weight in (400, 700):
            face = instantiateVariableFont(font, {"wght": weight}, updateFontNames=True)
            dest = temp / f"chart-{weight}.ttf"
            face.save(dest)
            manager.addfont(dest)


def _require(condition: bool, reason: str) -> None:
    if not condition:
        raise ValueError(reason)


def _check_pdf(file: Path, english: bool, stage: Path) -> None:
    with pymupdf.open(file) as pdf:
        _require(len(pdf) == 4, f"{file.name} has {len(pdf)} pages, expected four")
        paths = pdf[0].get_drawings()
        lines = [x for x in paths if x["type"] == "s" and round(x["width"], 2) == 1.05]
        fills = [x for x in paths if x["type"] == "f" and round(x["fill_opacity"], 2) == .20]
        _require(len(lines) == len(fills) == 13 and all(len(x["items"]) == 5 for x in lines),
                 "Expected thirteen six-point vector sparklines with 20% fill")
        _require(len(pdf[1].get_drawings()) > 100 and not pdf[1].get_images(), "Missing vector panels")
        for i, page in enumerate(pdf, 1):
            text = page.get_text()
            _require("SYNTHETIC DEMO" in text, "Missing simulation label")
            _require("�" not in text and "□" not in text, "Missing glyphs")
            _require(bool(CJK.search(text)) != english, "Unexpected page language")
            _require(all(page.rect.contains(block[:4]) for block in page.get_text("blocks")),
                     f"Text outside page {i}")
            _require(all(link.get("page") == 3 for link in page.get_links()), "Unexpected external link")
            if english and i < 3:
                page.get_pixmap(dpi=216, alpha=False).save(stage / f"weekly-en-p{i}.png")


def _build(stage: Path) -> None:
    sys.addaudithook(_offline)
    for code, language in (("en", "English"), ("zh", "Mandarin")):
        data, copy = weekly(language)
        if code == "zh":
            _chart_fonts(stage, data)
        pdf = stage / f"weekly-digest-{code}-demo.pdf"
        render.publish(stage / code, data, copy).replace(pdf)
        _check_pdf(pdf, code == "en", stage)
        html = daily(language)
        doc = BeautifulSoup(html, "html.parser")
        _require("SYNTHETIC DEMO" in doc.header.text and len(doc.select("a[href='#scenario']")) == 3,
                 "Missing demo label or story links")
        _require(bool(CJK.search(doc.get_text())) == (code == "zh"), "Unexpected HTML language")
        (stage / f"daily-brief-{code}-demo.html").write_text(html, encoding="utf-8", newline="\n")
        print(f"{language}: 4 pages, 13 six-point charts, 2 vector panels, 3 daily stories")

def generate(destination: Path) -> None:
    """Prepare everything in staging so a failed check never publishes a partial issue."""
    destination.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination) as temp:
        stage = Path(temp).resolve()
        # Matplotlib retains file handles to temporary font instances on Windows.
        # Let the renderer exit before removing any temporary files.
        renderer = get_context("spawn").Process(target=_build, args=(stage,))
        renderer.start()
        renderer.join()
        _require(renderer.exitcode == 0, "The offline renderer failed")

        for folder, names in (
            ("examples", ["weekly-digest-en-demo.pdf", "weekly-digest-zh-demo.pdf",
                          "daily-brief-en-demo.html", "daily-brief-zh-demo.html"]),
            ("docs/assets", ["weekly-en-p1.png", "weekly-en-p2.png"]),
        ):
            target = destination / folder
            target.mkdir(parents=True, exist_ok=True)
            for name in names:
                (stage / name).replace(target / name)


if __name__ == "__main__":
    generate(ROOT)
