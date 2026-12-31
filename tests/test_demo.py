"""End-to-end release smoke test, including the Windows font handle boundary."""
from datetime import timedelta

from bs4 import BeautifulSoup
import pytest

pytest.importorskip("matplotlib")
pymupdf = pytest.importorskip("pymupdf")

from scripts.demo_copy import weekly
from scripts.demo_data import CLOSE, prices, snapshot
from scripts.generate_demo import ROOT, _offline, generate
from src.language import CJK


def test_scenario_is_deterministic_and_shared_between_languages():
    assert prices() == prices()
    zh = snapshot("Mandarin")
    en = snapshot("English")
    assert len(zh["markets"]) == 13 and len(zh["pipes"]) == 6
    assert en["charts"] == zh["charts"]
    assert [len(line) for line in en["charts"]["history"].values()] == [130, 130, 26, 26]
    for line in en["charts"]["history"].values():
        assert line[0][0] >= str(CLOSE - timedelta(weeks=26)) and line[-1][0] <= str(CLOSE)
    assert all(len(c["points"]) == 5 and None not in c["points"] for c in en["charts"]["curve"])
    for left, right in zip(en["markets"], zh["markets"], strict=True):
        assert left["trend"] == right["trend"] and len(left["trend"]) == 6
        assert left["value"] == left["trend"][-1]
        assert (left["trend"][-1] - left["trend"][0]) * left["changes"][0] > 0
        assert None not in left["changes"] and left["display"] == right["display"]
    pipes = {r["key"]: r for r in en["pipes"]}
    assert pipes["funding"]["value"] == 6 and pipes["tga"]["changes"][0] == 62.4
    assert pipes["reserves"]["changes"] == [-52.5, -110.4]
    assert pipes["ratio"]["display"] == ["12.16%", "-0.23 pp", "-0.53 pp"]
    assert pipes["srf"]["value"] == 1.75
    assert en["markets"][8]["changes"][0] == 11


@pytest.mark.parametrize("language,spx_note,badge,assessment,amount", [
    ("English", "Large caps lead", "Declining", "Smaller cash buffer", "$52.5bn"),
    ("Mandarin", "大盘跑赢小盘", "回落", "银行结算缓冲收窄", "525 亿美元"),
])
def test_chart_balances_table_and_commentary_agree(language, spx_note, badge, assessment, amount):
    data, editorial = weekly(language)
    rows = {r["key"]: r for r in data["pipes"] + data["markets"]}
    assert rows["spx"]["note"] == spx_note
    reserves = rows["reserves"]
    assert (reserves["tag"], reserves["note"]) == (badge, assessment)
    history = data["charts"]["history"]["reserves"]
    assert history[-1] == [reserves["as_of"], reserves["value"]]
    for n, delta in zip((1, 4), reserves["changes"], strict=True):
        assert history[-1][1] - history[-1-n][1] == pytest.approx(delta)
    assert amount in editorial["themes"][2] and amount in editorial["liquidity"]
    assert rows["ratio"]["display"][0] in editorial["liquidity"]


def test_no_network_in_demo():
    for name in ("socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.gethostbyname"):
        with pytest.raises(RuntimeError, match="network"):
            _offline(name, ())
    for language in ("English", "Mandarin"):
        data, draft = weekly(language)
        assert data["synthetic"] and data["editor_model"] is None
        assert len(draft["news"]) == 20 and len(draft["depth"]) == 6
        assert data["coverage"] == data["sources"] == {}
        assert all(item["url"].startswith("https://firsttape.invalid/")
                   for group in data["news"] + data["depth"] for item in group["items"])


def test_static_daily_preview_fits_readme():
    preview = ROOT / "docs/assets/daily-en-demo.png"
    assert preview.is_file() and preview.stat().st_size > 0
    image = pymupdf.Pixmap(str(preview))
    assert 960 <= image.width <= 1100
    # Include the L3 watchlist and stop before the scenario notes.
    assert 1.2 < image.height / image.width < 1.3


def test_publications_rebuild_in_empty_workspace(tmp_path, monkeypatch):
    for name in ("LLM_API_KEY", "SEC_USER_AGENT", "FRED_API_KEY", "SMTP_USER", "EMAIL_TO"):
        monkeypatch.delenv(name, raising=False)
    generate(tmp_path)
    assert {p.name for p in tmp_path.iterdir()} == {"examples", "docs"}
    output = tmp_path / "examples"
    assert len(list(output.iterdir())) == 4
    for language in ("en", "zh"):
        html = (output / f"daily-brief-{language}-demo.html").read_text("utf-8")
        doc = BeautifulSoup(html, "html.parser")
        assert doc.html["lang"] == ("en" if language == "en" else "zh-CN")
        assert [f"L{n}" in h.text for n, h in enumerate(doc.select("h2"), start=1)] == [True] * 3
        assert len(doc.select("tbody tr")) == 7
        assert doc.h1.time["datetime"] == str(CLOSE)
        captions = ["Latest", "Prior", "Change"] if language == "en" else ["最新值", "前值", "变化"]
        for row in doc.select("tbody tr"):
            cells = row.find_all("td")
            assert len(cells) == 6
            assert cells[0]["data-unit"] == f"{cells[1].text} · {cells[2].text}"
            assert [cell["data-label"] for cell in cells[3:]] == captions
        policy = doc.find("meta", attrs={"http-equiv": "Content-Security-Policy"})
        assert "default-src 'none'" in policy["content"]
        assert "SYNTHETIC DEMO" in doc.header.text and doc.select_one("#scenario")
        assert "2,999.3" in doc.table.text and "-52.5" in doc.table.text
        assert not doc.select("script, iframe, img, [src], form, link")
        assert all(tag["href"] == "#scenario" for tag in doc.select("[href]"))
        assert bool(CJK.search(doc.get_text())) == (language == "zh")
        with pymupdf.open(output / f"weekly-digest-{language}-demo.pdf") as pdf:
            assert len(pdf) == 4 and "SYNTHETIC DEMO" in pdf.metadata["title"]
            assert pdf.metadata["author"] == "FirstTape" and not pdf.metadata["creationDate"]
            for page in pdf:
                assert not page.get_images() and "SYNTHETIC DEMO" in page.get_text()
                assert bool(CJK.search(page.get_text())) == (language == "zh")
                assert all(any(open_face in f[3] for open_face in ("NotoSans", "DejaVuSans"))
                           for f in page.get_fonts())
            assert len(pdf[2].get_links()) >= 20 and len(pdf[3].get_links()) >= 6
            text = pdf[0].get_text()
            assert "2,946.8" in text and "12.16%" in text and "+47 bp" in text
            assert "N/A" not in text
            note, badge, detail, loss = (("Large caps lead", "Declining", "Smaller cash buffer", "$52.5bn")
                                         if language == "en" else
                                         ("大盘跑赢小盘", "回落", "银行结算缓冲收窄", "525 亿美元"))
            assert all(label in text for label in (note, badge, detail, "-52.5", "-110.4", loss))
            assert loss in pdf[1].get_text()
            assert "Bucked the decline" not in text and "大盘逆势上涨" not in text
    for i in (1, 2):
        pic = pymupdf.Pixmap(str(tmp_path / f"docs/assets/weekly-en-p{i}.png"))
        assert pic.width >= 1750 and pic.height >= 2500
