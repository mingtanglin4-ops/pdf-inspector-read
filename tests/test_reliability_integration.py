"""Generated real PDFs exercise extraction and optional installed Poppler.

Set PDFREAD_POPPLER_BIN to the directory containing pdftotext when it is not
on PATH. No binaries, PDFs or fonts are downloaded by this suite.
"""
import json
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from reportlab.pdfgen import canvas

import pdfread
from conftest import integration_import, require_installed_poppler

pdf_inspector = integration_import("pdf_inspector")


@pytest.fixture
def three_pages(tmp_path):
    def build(blank_middle=False):
        path = tmp_path / ("blank-middle.pdf" if blank_middle else "three.pdf")
        document = canvas.Canvas(str(path))
        for marker in ("FIRSTPAGE", "MIDDLEPAGE", "THIRDPAGE"):
            if not (blank_middle and marker == "MIDDLEPAGE"):
                document.drawString(60, 760, marker)
                for line in range(8):
                    document.drawString(60, 730 - line * 18,
                                        "Reliable extraction preserves every selected page of this document.")
            document.showPage()
        document.save()
        return path
    return build


@pytest.fixture
def installed_poppler(monkeypatch):
    bindir = os.environ.get("PDFREAD_POPPLER_BIN")
    if bindir:
        monkeypatch.setenv("PATH", str(Path(bindir)) + os.pathsep + os.environ.get("PATH", ""))
    require_installed_poppler()


def run_pdf(path, capsys, *flags):
    code = pdfread.main([str(path), "--json", *flags])
    output = capsys.readouterr().out
    return code, json.loads(output.splitlines()[0]), output


@pytest.mark.parametrize("per_page", [False, True])
def test_real_noncontiguous_inspector_selection(three_pages, capsys, per_page):
    flags = ["--per-page"] if per_page else []
    code, verdict, output = run_pdf(three_pages(), capsys, "--pages", "1,3", "--no-fallback", *flags)
    assert code == 0
    assert verdict["route"] == "TEXT"
    assert verdict["pages_needing_visual_read"] == []
    assert "FIRSTPAGE" in output and "THIRDPAGE" in output
    assert "MIDDLEPAGE" not in output


@pytest.mark.parametrize("per_page", [False, True])
def test_real_blank_page_remains_unresolved(three_pages, capsys, per_page):
    flags = ["--per-page"] if per_page else []
    code, verdict, output = run_pdf(three_pages(blank_middle=True), capsys, "--no-fallback", *flags)
    assert code == 2
    assert verdict["route"] == "MIXED"
    assert verdict["pages_needing_visual_read"] == [2]
    assert "FIRSTPAGE" in output and "THIRDPAGE" in output


@pytest.mark.parametrize("per_page", [False, True])
def test_real_clean_short_text(tmp_path, capsys, per_page):
    path = tmp_path / "short.pdf"
    document = canvas.Canvas(str(path))
    document.drawString(60, 760, "Hello world")
    document.save()
    flags = ["--per-page"] if per_page else []
    code, verdict, output = run_pdf(path, capsys, "--no-fallback", *flags)
    assert code == 0
    assert verdict["route"] == "TEXT"
    assert verdict["pages_needing_visual_read"] == []
    assert "Hello world" in output


def test_real_poppler_noncontiguous_selection(three_pages, installed_poppler):
    path = three_pages()
    chunks = [pdfread.try_poppler(str(path), page) for page in [1, 3]]
    assert [status for status, text in chunks] == ["ok", "ok"]
    assert "FIRSTPAGE" in chunks[0][1] and "THIRDPAGE" not in chunks[0][1]
    assert "THIRDPAGE" in chunks[1][1] and "FIRSTPAGE" not in chunks[1][1]
    assert all("MIDDLEPAGE" not in text for status, text in chunks)


@pytest.mark.parametrize("per_page", [False, True])
def test_real_poppler_recovery_cannot_mask_blank_page(
        three_pages, installed_poppler, monkeypatch, capsys, per_page):
    # Force the recovery route, but keep the PDF and extraction subprocess real.
    monkeypatch.setattr(pdf_inspector, "detect_pdf", lambda path: SimpleNamespace(
        page_count=3, pages_needing_ocr=[1, 2, 3], has_encoding_issues=False,
        pdf_type="image_based", confidence=1.0))
    flags = ["--per-page"] if per_page else []
    code, verdict, output = run_pdf(three_pages(blank_middle=True), capsys, *flags)
    assert code == 2
    assert verdict["route"] == "MIXED"
    assert verdict["pages_needing_visual_read"] == [2]
    assert "FIRSTPAGE" in output and "THIRDPAGE" in output


@pytest.mark.parametrize("per_page", [False, True])
def test_real_cid_chinese_is_recovered(broken_cid_pdf, installed_poppler, capsys, per_page):
    # Uses ReportLab's built-in STSong CID font; no external font installation.
    flags = ["--per-page"] if per_page else []
    code, verdict, output = run_pdf(broken_cid_pdf, capsys, *flags)
    assert code == 0
    assert verdict["route"] == "RECOVERED"
    assert verdict["pages_needing_visual_read"] == []
    assert "透明物体深度估计与分割" in output
    assert "本文提出一种边缘感知的融合网络" in output


@pytest.mark.parametrize("per_page", [False, True])
@pytest.mark.parametrize("fallback", [False, True])
def test_missed_scan_with_readable_title_is_not_accepted(
        tmp_path, request, monkeypatch, capsys, per_page, fallback):
    if fallback:
        request.getfixturevalue("installed_poppler")
    from PIL import Image, ImageDraw
    from reportlab.lib.utils import ImageReader
    path = tmp_path / "missed-scan.pdf"
    bitmap = Image.new("RGB", (800, 800), "white")
    draw = ImageDraw.Draw(bitmap)
    for y in range(30, 750, 30):
        draw.text((30, y), "Scanned body contains essential information.", fill="black")
    doc = canvas.Canvas(str(path))
    doc.drawString(60, 780, "Order Detail Report by Account")
    doc.drawImage(ImageReader(bitmap), 60, 120, width=480, height=600)
    doc.save()
    # Model the silent failure at both classifier interfaces, not at the
    # independent PDFium structure check or the real Poppler subprocess.
    monkeypatch.setattr(pdf_inspector, "detect_pdf", lambda _: SimpleNamespace(
        page_count=1, pages_needing_ocr=[], has_encoding_issues=False,
        pdf_type="text_based", confidence=1.0))
    extract = pdf_inspector.extract_pages_markdown
    def missed(path, pages):
        result = extract(path, pages=pages)
        return SimpleNamespace(pages=[SimpleNamespace(page=p.page, markdown=p.markdown,
            needs_ocr=False, has_encoding_issues=False) for p in result.pages], pages_needing_ocr=[])
    monkeypatch.setattr(pdf_inspector, "extract_pages_markdown", missed)
    flags = (["--per-page"] if per_page else []) + ([] if fallback else ["--no-fallback"])
    code, verdict, output = run_pdf(path, capsys, *flags)
    assert code == 2
    assert verdict["route"] == "VISUAL"
    assert verdict["pages_needing_visual_read"] == [1]
    assert "=== MARKDOWN ===" not in output


def test_structure_probe_closes_source_pdf(tmp_path):
    path = tmp_path / "short-structure.pdf"
    doc = canvas.Canvas(str(path))
    doc.drawString(60, 760, "Annual report")
    doc.save()
    with pdfread.PageStructure(str(path)) as probe:
        assert probe.safe(1) is True
        assert probe.safe(1) is True
    path.unlink()
    assert not path.exists()


def test_structure_probe_fails_closed_for_unreadable_pdf(tmp_path):
    path = tmp_path / "bad-structure.pdf"
    path.write_bytes(b"not a PDF")
    with pdfread.PageStructure(str(path)) as probe:
        assert probe.safe(1) is False


def test_real_batch_matches_individual_page_extraction(tmp_path):
    """Check actual Markdown equivalence; timing is evidence, never a pass gate."""
    import time
    path = tmp_path / "batch-100.pdf"
    doc = canvas.Canvas(str(path))
    for page in range(100):
        doc.drawString(60, 760, f"Page {page + 1}: Reliable document extraction")
        doc.drawString(60, 700, "Each page must keep its own content and original number.")
        doc.showPage()
    doc.save()
    calls = []
    def extract(path, pages):
        calls.append(pages)
        return pdf_inspector.extract_pages_markdown(path, pages=pages)
    start = time.perf_counter()
    records, failures = pdfread.primary_pages(SimpleNamespace(extract_pages_markdown=extract),
                                               str(path), list(range(1, 101)))
    batch_s = time.perf_counter() - start
    start = time.perf_counter()
    reference = [pdf_inspector.extract_pages_markdown(str(path), pages=[p]).pages[0].markdown
                 for p in range(100)]
    separate_s = time.perf_counter() - start
    assert failures == {}
    assert [records[p][0].markdown for p in range(1, 101)] == reference
    assert calls == [list(range(100))]
    print(f"100-page primary equivalence: batch={batch_s:.4f}s, individual={separate_s:.4f}s; calls=1 vs 100")
