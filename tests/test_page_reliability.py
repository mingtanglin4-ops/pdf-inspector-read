"""Regression contract: only the page which supplied usable text is resolved."""
import json
from types import SimpleNamespace as NS

import pytest

import pdfread


def fake_lib(monkeypatch, pages, *, broken=False, ocr=()):
    calls = []
    def extract(path, pages):
        calls.append(list(pages))
        items = []
        for page in pages:
            value = outputs[page]
            if isinstance(value, Exception):
                raise value
            if value is not None:
                items.append(NS(page=page, markdown=value))
        return NS(pages=items)
    outputs = pages
    lib = NS(detect_pdf=lambda _: NS(page_count=len(pages), pages_needing_ocr=ocr,
             has_encoding_issues=broken, pdf_type="text_based", confidence=1.0),
             extract_pages_markdown=extract)
    monkeypatch.setitem(__import__("sys").modules, "pdf_inspector", lib)
    monkeypatch.setattr(pdfread, "ensure_lib", lambda: None)
    monkeypatch.setattr(pdfread.PageStructure, "safe", lambda self, page: True)
    return calls


@pytest.mark.parametrize("flags", [[], ["--per-page"], ["--pages", "1,2,3"]])
@pytest.mark.parametrize("bad", ["", " \n\t", None, RuntimeError("bad page"), "![image](x.png)"])
def test_unresolved_page_is_retained_in_every_output_mode(monkeypatch, capsys, flags, bad):
    calls = fake_lib(monkeypatch, ["First page", bad, "Third page"])
    code = pdfread.main(["x.pdf", "--no-fallback", "--json"] + flags)
    out = capsys.readouterr().out
    verdict = json.loads(out.splitlines()[0])
    assert code == 2
    assert verdict["route"] == "MIXED"
    assert verdict["pages_needing_visual_read"] == [2]
    assert "First page" in out and "Third page" in out
    assert calls == ([[0, 1, 2], [0], [1, 2], [1], [2]] if isinstance(bad, Exception) else [[0, 1, 2]])
    assert "ToUnicode" not in out  # an empty page does not diagnose a font defect


def test_partial_recovery_cannot_hide_failed_or_blank_pages(monkeypatch, capsys):
    fake_lib(monkeypatch, ["unused"] * 3, broken=True)
    seen = []
    def recover(path, page):
        seen.append(page)
        return {1: ("ok", "A readable cover"), 2: ("ok", ""),
                3: ("failed", None)}[page]
    monkeypatch.setattr(pdfread, "try_poppler", recover)
    assert pdfread.main(["x.pdf", "--json"]) == 2
    out = capsys.readouterr().out
    verdict = json.loads(out.splitlines()[0])
    assert verdict["route"] == "MIXED"
    assert verdict["pages_needing_visual_read"] == [2, 3]
    assert seen == [1, 2, 3]
    assert "A readable cover" in out


def test_sparse_recovery_never_touches_intermediate_page(monkeypatch, capsys):
    calls = fake_lib(monkeypatch, ["unused"] * 3, broken=True)
    seen = []
    def recover(path, page):
        seen.append(page)
        return "ok", "Recovered page text"
    monkeypatch.setattr(pdfread, "try_poppler", recover)
    assert pdfread.main(["x.pdf", "--pages", "1,3", "--json"]) == 0
    verdict = json.loads(capsys.readouterr().out.splitlines()[0])
    assert verdict["route"] == "RECOVERED"
    assert verdict["pages_needing_visual_read"] == []
    assert calls == [] and seen == [1, 3]


def test_ocr_candidate_with_only_title_remains_unresolved(monkeypatch, capsys):
    fake_lib(monkeypatch, ["unused"], ocr=[1])
    monkeypatch.setattr(pdfread, "try_poppler", lambda *a: ("ok", "Order Detail Report by Account"))
    assert pdfread.main(["x.pdf", "--json"]) == 2
    assert json.loads(capsys.readouterr().out.splitlines()[0])["pages_needing_visual_read"] == [1]


def test_truncation_does_not_skip_page_validation(monkeypatch, capsys):
    calls = fake_lib(monkeypatch, ["Readable page", "", "Another page"])
    assert pdfread.main(["x.pdf", "--max-chars", "1", "--no-fallback"]) == 2
    assert calls == [[0, 1, 2]]
    assert "truncated" in capsys.readouterr().out


@pytest.mark.parametrize("text", ["透明物体深度估计与分割", "Annual report", "Résumé", "2026"])
def test_clean_short_text_is_usable(text):
    assert pdfread.looks_like_text(text, allow_short=True)[0]


def test_unspaced_chinese_prose_is_usable():
    assert pdfread.looks_like_text("本文提出一种边缘感知的融合网络，用于透明物体的深度补全。" * 4)[0]


@pytest.mark.parametrize("text", ["...", "\ufffd" * 40, "\ue001" * 100, "123", "§§§ " * 100])
def test_short_mode_still_rejects_noise(text):
    assert not pdfread.looks_like_text(text, allow_short=True)[0]


@pytest.mark.parametrize("spec", ["0", "-1", "3-1", "1-0"])
def test_invalid_page_specs_are_rejected(spec):
    with pytest.raises(ValueError):
        pdfread.parse_pages(spec)


def test_two_hundred_clean_pages_use_one_primary_call(monkeypatch, capsys):
    calls = fake_lib(monkeypatch, [f"Page number {p}" for p in range(200)])
    assert pdfread.main(["x.pdf", "--no-fallback", "--json"]) == 0
    assert calls == [list(range(200))]
    assert json.loads(capsys.readouterr().out.splitlines()[0])["pages_needing_visual_read"] == []


def test_short_page_without_independent_evidence_is_unresolved(monkeypatch, capsys):
    fake_lib(monkeypatch, ["Annual report"])
    monkeypatch.setattr(pdfread.PageStructure, "safe", lambda self, page: False)
    monkeypatch.setattr(pdfread, "try_poppler", lambda *args: ("ok", "Annual report"))
    assert pdfread.main(["x.pdf", "--json"]) == 2
    verdict = json.loads(capsys.readouterr().out.splitlines()[0])
    assert verdict["pages_needing_visual_read"] == [1]


def test_batch_reordered_and_duplicate_results_are_associated_by_page():
    result = NS(pages=[NS(page=2, markdown="Third"), NS(page=0, markdown="First"),
                       NS(page=1, markdown="Duplicate one"), NS(page=1, markdown="Duplicate two")])
    lib = NS(extract_pages_markdown=lambda *a, **k: result)
    records, failures = pdfread.primary_pages(lib, "x.pdf", [1, 2, 3, 4])
    assert records[1][0].markdown == "First"
    assert records[3][0].markdown == "Third"
    assert set(failures) == {2, 4}


def test_ideographic_spaces_do_not_merge_words():
    assert pdfread.looks_like_text("报告\u3000年度\u3000结果")[2] == 3
    assert pdfread.looks_like_text("\u3000" * 40)[2] == 0


@pytest.mark.parametrize("text", ["\U00020000" * 40, "한글" * 20, "あいうえお" * 8])
def test_cjk_ranges_preserve_supplementary_kana_and_hangul(text):
    assert pdfread.looks_like_text(text)[0]
