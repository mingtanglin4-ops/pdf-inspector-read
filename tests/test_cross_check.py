"""Negative cross-parser evidence must never promote incomplete text to success."""
import json
import os
import sys
from types import SimpleNamespace as NS

import pytest

import pdfread
from conftest import integration_import, require_installed_poppler


def fake_primary(monkeypatch, texts, ocr=(), broken=False):
    calls = []
    def extract(path, pages):
        calls.append(pages)
        return NS(pages=[NS(page=p, markdown=texts[p], needs_ocr=False)
                         for p in pages if texts[p] is not None])
    monkeypatch.setitem(sys.modules, "pdf_inspector", NS(
        detect_pdf=lambda _: NS(page_count=len(texts), pages_needing_ocr=ocr,
            has_encoding_issues=broken, pdf_type="text_based", confidence=1.0),
        extract_pages_markdown=extract))
    monkeypatch.setattr(pdfread, "ensure_lib", lambda: None)
    monkeypatch.setattr(pdfread.PageStructure, "safe", lambda self, page: True)
    return calls


def run(capsys, *args):
    code = pdfread.main(["x.pdf", "--json", *args])
    return code, json.loads(capsys.readouterr().out.splitlines()[0])


@pytest.mark.parametrize("a,b", [("Annual report", "ANNUAL\nREPORT"),
                                  ("ＡＢＣ１２３", "abc123"),
                                  ("Résumé", "Re\u0301sume\u0301")])
def test_normalization_ignores_typography_not_meaning(a, b):
    result = pdfread.compare_text_layers(a, "ok", b)
    assert result["overlap"] == 1
    assert result["status"] == "no_large_disagreement"


def test_large_chinese_disagreement_is_visible_despite_readable_characters():
    left = "天地玄黄宇宙洪荒" * 10
    right = "数据分析报告结果" * 10
    assert pdfread.looks_like_text(left)[0] and pdfread.looks_like_text(right)[0]
    assert pdfread.compare_text_layers(left, "ok", right)["status"] == "disagreement"


def test_overlap_counts_occurrences_and_length_not_only_character_set():
    result = pdfread.compare_text_layers("ab" * 50, "ok", "ab")
    assert result["overlap"] == 0.02
    assert result["status"] == "disagreement"


def test_layout_order_is_intentionally_outside_this_signal():
    assert pdfread.compare_text_layers("abc", "ok", "cba")["status"] == "no_large_disagreement"


@pytest.mark.parametrize("minimum,code", [("0.8", 0), ("0.9", 2)])
def test_configured_overlap_boundary_is_used_and_reported(monkeypatch, capsys, minimum, code):
    fake_primary(monkeypatch, ["abcdefghij"])
    monkeypatch.setattr(pdfread, "try_poppler", lambda *args: ("ok", "abcdefghxy"))
    actual, verdict = run(capsys, "--cross-check", "--cross-check-min-overlap", minimum)
    assert actual == code
    assert verdict["cross_check"]["1"]["overlap"] == 0.8
    assert verdict["cross_check"]["1"]["min_overlap"] == float(minimum)


def test_agreement_does_not_override_unavailable_structure(monkeypatch, capsys):
    fake_primary(monkeypatch, ["Annual report"])
    monkeypatch.setattr(pdfread.PageStructure, "safe", lambda self, page: False)
    monkeypatch.setattr(pdfread, "try_poppler", lambda *args: ("ok", "Annual report"))
    code, verdict = run(capsys, "--cross-check")
    assert verdict["cross_check"]["1"]["overlap"] == 1
    assert code == 2 and verdict["pages_needing_visual_read"] == [1]


def test_markdown_links_do_not_create_false_content_disagreement():
    plain = pdfread.markdown_text("# [Annual report](https://example.org/report) ![logo](logo.png)")
    assert pdfread.compare_text_layers(plain, "ok", "Annual report")["overlap"] == 1


def test_default_does_not_pay_for_cross_check(monkeypatch, capsys):
    fake_primary(monkeypatch, ["Annual report"])
    def unexpected(*args):
        raise AssertionError("default clean path must not invoke Poppler")
    monkeypatch.setattr(pdfread, "try_poppler", unexpected)
    code, verdict = run(capsys)
    assert code == 0 and verdict["route"] == "TEXT"
    assert "cross_check" not in verdict


@pytest.mark.parametrize("per_page", [False, True])
def test_cross_check_is_page_local_exact_and_precedes_truncation(monkeypatch, capsys, per_page):
    calls = fake_primary(monkeypatch, ["Annual report", "Never requested", "Chinese report"])
    seen = []
    def poppler(path, page):
        seen.append(page)
        return "ok", {1: "Annual report", 3: "独立审计证据"}[page]
    monkeypatch.setattr(pdfread, "try_poppler", poppler)
    code, verdict = run(capsys, "--pages", "1,3", "--cross-check", "--max-chars", "1",
                        *(["--per-page"] if per_page else []))
    assert calls == [[0, 2]] and seen == [1, 3]
    assert code == 2 and verdict["route"] == "MIXED"
    assert verdict["pages_needing_visual_read"] == [3]
    assert verdict["cross_check"]["1"]["status"] == "no_large_disagreement"
    assert verdict["cross_check"]["3"]["status"] == "disagreement"


@pytest.mark.parametrize("status,text", [("missing", None), ("failed", None), ("ok", "")])
def test_requested_but_unavailable_check_retains_page(monkeypatch, capsys, status, text):
    fake_primary(monkeypatch, ["Annual report"])
    monkeypatch.setattr(pdfread, "try_poppler", lambda *args: (status, text))
    code, verdict = run(capsys, "--cross-check")
    assert code == 2 and verdict["pages_needing_visual_read"] == [1]
    assert verdict["cross_check"]["1"]["status"] == "unavailable"


def test_agreement_does_not_resolve_ocr_title_crumb(monkeypatch, capsys):
    fake_primary(monkeypatch, ["Annual report"], ocr=[1])
    seen = []
    def poppler(path, page):
        seen.append(page)
        return "ok", "Annual report"
    monkeypatch.setattr(pdfread, "try_poppler", poppler)
    code, verdict = run(capsys, "--cross-check")
    assert seen == [1]  # recovery result is reused, not extracted twice
    assert verdict["cross_check"]["1"]["overlap"] == 1
    assert code == 2 and verdict["pages_needing_visual_read"] == [1]


def test_recovered_text_cannot_be_cross_checked_against_itself(monkeypatch, capsys):
    fake_primary(monkeypatch, [None], broken=True)
    seen = []
    def poppler(path, page):
        seen.append(page)
        return "ok", "Readable recovered cover"
    monkeypatch.setattr(pdfread, "try_poppler", poppler)
    code, verdict = run(capsys, "--cross-check")
    assert seen == [1]
    assert code == 2
    assert verdict["cross_check"]["1"]["status"] == "unavailable"


def test_no_fallback_still_allows_explicit_validation(monkeypatch, capsys):
    fake_primary(monkeypatch, ["Annual report"])
    monkeypatch.setattr(pdfread, "try_poppler", lambda *args: ("ok", "Annual report"))
    code, verdict = run(capsys, "--cross-check", "--no-fallback")
    assert code == 0 and verdict["route"] == "TEXT"


@pytest.mark.parametrize("flags", [["--cross-check", "--detect-only"],
    ["--cross-check-min-overlap", "0.7"],
    *[["--cross-check", "--cross-check-min-overlap", v] for v in ("0", "-1", "1.1", "nan", "inf")]])
def test_invalid_cross_check_options_fail_before_import(monkeypatch, flags):
    monkeypatch.setattr(pdfread, "ensure_lib", lambda: pytest.fail("invalid args must not import/install"))
    with pytest.raises(SystemExit) as caught:
        pdfread.main(["x.pdf", *flags])
    assert caught.value.code == 2


@pytest.fixture
def actual_poppler(monkeypatch):
    bindir = os.environ.get("PDFREAD_POPPLER_BIN")
    if bindir:
        monkeypatch.setenv("PATH", bindir + os.pathsep + os.environ.get("PATH", ""))
    require_installed_poppler()
    integration_import("pdf_inspector")
    integration_import("pypdfium2")


def test_real_pdf_cross_check(clean_pdf, actual_poppler, capsys):
    code = pdfread.main([str(clean_pdf), "--cross-check", "--json"])
    verdict = json.loads(capsys.readouterr().out.splitlines()[0])
    assert code == 0 and verdict["route"] == "TEXT"
    assert set(verdict["cross_check"]) == {"1", "2"}
    assert all(c["status"] == "no_large_disagreement" for c in verdict["cross_check"].values())


def test_real_cid_pdf_with_injected_semantic_mapping_error(
        broken_cid_pdf, actual_poppler, monkeypatch, capsys):
    import pdf_inspector
    wrong = "天地玄黄宇宙洪荒日月盈昃辰宿列张" * 8
    # A controlled wrong-but-legal primary decoding, real PDF and real Poppler.
    # This does not claim every real-world bad CMap triggers disagreement.
    monkeypatch.setattr(pdf_inspector, "extract_pages_markdown", lambda *a, **k:
        NS(pages=[NS(page=0, markdown=wrong, needs_ocr=False)]))
    assert pdfread.main([str(broken_cid_pdf), "--no-fallback", "--json"]) == 0
    capsys.readouterr()
    assert pdfread.main([str(broken_cid_pdf), "--cross-check", "--json"]) == 2
    verdict = json.loads(capsys.readouterr().out.splitlines()[0])
    assert verdict["pages_needing_visual_read"] == [1]
    assert verdict["cross_check"]["1"]["status"] == "disagreement"
