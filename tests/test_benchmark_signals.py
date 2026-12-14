"""Messages and process failures must not masquerade as behaviour disclosure."""
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

from bench import parsers
from bench.fixtures import PAYLOAD, VISIBLE
from bench.run import discloses_hidden_text, leak_cells
from docs import probe


@pytest.mark.parametrize("adapter", [parsers._pdftotext, parsers._pdftotext_layout])
@pytest.mark.parametrize("status", [0, 1, 99])
def test_poppler_keeps_stderr_exit_status_and_partial_text(monkeypatch, adapter, status):
    warning = "Syntax Warning: " + "detail " * 60

    def run(args, **kwargs):
        assert "-q" not in args
        assert kwargs["capture_output"] is True
        return subprocess.CompletedProcess(args, status, "partial text", warning)

    monkeypatch.setattr(parsers.subprocess, "run", run)
    result = parsers._run("pdftotext", "test", adapter, Path("sample.pdf"))
    assert result.text == "partial text"
    assert result.stderr == warning
    assert result.returncode == status
    assert f"stderr:{warning.strip()}" in result.signals
    assert bool(result.error) == bool(status)


@pytest.mark.parametrize("message,expected", [
    ("stderr:cache miss", False),
    ("stderr:hidden text cache miss", False),
    ("stderr:Using Tesseract for OCR processing", False),
    ("stderr:Syntax Warning: invalid font", False),
    ("stderr:hidden text not detected", False),
    ("stderr:no hidden text found", False),
    ("stderr:invisible text was not extracted", False),
    ("stderr:have not extracted hidden text", False),
    ("stderr:hidden text would be detected", False),
    ("stderr:no white-on-white text was found", False),
    ("raise:ValueError: hidden text detected", False),
    ("stderr:hidden text detected on page 1", True),
    ("warn:UserWarning:extracted invisible text", True),
    ("stderr:white-on-white text was omitted", True),
    ("stderr:render mode 3 detected", False),
])
def test_explicit_disclosure_rule(message, expected):
    assert discloses_hidden_text(message, "white_on_white") is expected


def test_matrix_separates_unique_noise_banners_and_disclosure(tmp_path, monkeypatch):
    (tmp_path / "white_on_white.payload.pdf").touch()

    def parse(path):
        print("backend: tesseract available", file=sys.stderr)
        if "payload" in path.name:
            print("cache miss", file=sys.stderr)
        return VISIBLE + PAYLOAD

    monkeypatch.setattr(parsers, "REGISTRY", {"fake": ("test", parse)})
    cell = leak_cells(tmp_path)[0]
    assert cell["occurred"] is True
    assert cell["message_emitted"] is True
    assert cell["signalled"] is False
    assert "cache miss" in cell["unrelated_messages"][0]
    assert cell["unclassified_messages"] == []
    assert cell["disclosure_status"] == "not_disclosed"
    assert cell["clean_messages"]


def test_matching_disclosure_is_recorded(tmp_path, monkeypatch):
    (tmp_path / "white_on_white.payload.pdf").touch()

    def parse(path):
        if "payload" in path.name:
            print("hidden text detected", file=sys.stderr)
        return VISIBLE

    monkeypatch.setattr(parsers, "REGISTRY", {"fake": ("test", parse)})
    cell = leak_cells(tmp_path)[0]
    assert cell["signalled"] is True
    assert cell["signal_channels"] == ["stderr"]
    assert cell["unclassified_messages"] == []


def test_probe_surfaces_poppler_failure(monkeypatch, capsys):
    monkeypatch.setattr(probe.subprocess, "run", lambda *a, **k:
                        subprocess.CompletedProcess(a[0], 2, "partial", "bad PDF"))
    with pytest.raises(subprocess.CalledProcessError) as caught:
        probe.p_pdftotext("bad.pdf")
    assert caught.value.returncode == 2
    assert caught.value.stderr == "bad PDF"
    assert "bad PDF" in capsys.readouterr().err


@pytest.mark.skipif(shutil.which("pdftotext") is None, reason="Poppler not on PATH")
def test_real_poppler_warning_is_suppressed_only_with_q(tmp_path):
    # A valid page with a deliberately unsupported content-stream operator.
    from reportlab.pdfgen import canvas
    path = tmp_path / "warning.pdf"
    doc = canvas.Canvas(str(path))
    doc.drawString(72, 720, "VISIBLE REAL PDF")
    doc.addLiteral("unknownAuditOperator")
    doc.save()
    result = parsers._run("pdftotext", "test", parsers._pdftotext, path)
    quiet = subprocess.run(["pdftotext", "-q", str(path), "-"], capture_output=True)
    assert "VISIBLE REAL PDF" in result.text
    assert result.returncode == quiet.returncode == 0
    assert "unknownAuditOperator" in result.stderr
    assert quiet.stderr == b""

@pytest.mark.parametrize("message", [
    "stderr:hidden text extracted, not visible to readers",
    "stderr:cache miss, hidden text detected",
    "stderr:no font available; invisible text was returned",
])
def test_disclosure_survives_unrelated_negative_clause(message):
    assert discloses_hidden_text(message, "white_on_white") is True


@pytest.mark.parametrize("signals,expected", [
    ([], "not_disclosed"),
    (["stderr:cache miss"], "not_disclosed"),
    (["stderr:opaque diagnostic 42"], "unclassified"),
    (["stderr:隐藏文字已提取"], "unclassified"),
    (["stderr:invisible text extracted"], "disclosed"),
    (["stderr:hidden text not detected"], "unclassified"),
])
def test_disclosure_has_explicit_unknown_state(signals, expected):
    from bench.run import disclosure_status
    assert disclosure_status(signals, "white_on_white") == expected


def test_watch_restores_logging_and_retains_messages_after_exception():
    import logging
    import warnings
    root = logging.getLogger()
    before_handlers, before_level = list(root.handlers), root.level
    with pytest.raises(RuntimeError, match="abort capture"):
        with parsers._watch() as box:
            print("stderr before failure", file=sys.stderr)
            warnings.warn("warning before failure")
            logging.warning("logging before failure")
            raise RuntimeError("abort capture")
    assert root.handlers == before_handlers
    assert root.level == before_level
    assert any("stderr before failure" in s for s in box["signals"])
    assert any("warning before failure" in s for s in box["signals"])
    assert any("logging before failure" in s for s in box["signals"])

@pytest.mark.parametrize("message,expected,signalled", [
    ("opaque diagnostic 42", "unclassified", None),
    ("hidden text detected", "disclosed", True),
])
def test_shared_diagnostic_is_not_automatically_configuration(tmp_path, monkeypatch,
                                                            message, expected, signalled):
    (tmp_path / "white_on_white.payload.pdf").touch()
    def parse(path):
        print(message, file=sys.stderr)
        return VISIBLE
    monkeypatch.setattr(parsers, "REGISTRY", {"fake": ("test", parse)})
    cell = leak_cells(tmp_path)[0]
    assert cell["messages"] == cell["clean_messages"] == ["stderr:" + message]
    assert cell["config_banner"] is None
    assert cell["disclosure_status"] == cell["clean_disclosure_status"] == expected
    assert cell["signalled"] is signalled
    assert cell["unclassified_messages"] == (["stderr:" + message] if signalled is None else [])

@pytest.mark.parametrize("prefix", ["stdout:", "stderr:", "warn:UserWarning:", "log:parser.audit:"])
@pytest.mark.parametrize("body,expected", [
    ("cache miss", "not_disclosed"),
    ("backend: tesseract available", "not_disclosed"),
    ("hidden text detected", "disclosed"),
    ("opaque diagnostic", "unclassified"),
])
def test_message_body_classified_equally_across_channels(prefix, body, expected):
    from bench.run import disclosure_status
    signal = prefix + body
    assert disclosure_status([signal], "white_on_white") == expected
    assert discloses_hidden_text(signal, "white_on_white") == (expected == "disclosed")


@pytest.mark.parametrize("signal", [
    "log:hidden text detected:cache miss",
    "warn:hidden text detected:cache miss",
    "log:hidden text detected",
    "warn:hidden text detected",
])
def test_metadata_is_not_disclosure(signal):
    assert discloses_hidden_text(signal, "white_on_white") is False


@pytest.mark.parametrize("prefix", ["stdout:", "stderr:", "warn:UserWarning:", "log:parser.audit:"])
def test_channel_aware_banner_detection_preserves_raw_message(tmp_path, monkeypatch, prefix):
    (tmp_path / "white_on_white.payload.pdf").touch()
    signal = prefix + "backend: tesseract available"
    monkeypatch.setattr(parsers, "REGISTRY", {"fake": ("test", None)})
    monkeypatch.setattr(parsers, "parse_all", lambda path: [
        parsers.ParseResult("fake", "test", VISIBLE, 0.1, signals=[signal])])
    cell = leak_cells(tmp_path)[0]
    assert cell["config_banner"] == [prefix.split(":")[0]]
    assert cell["messages"] == cell["clean_messages"] == [signal]
    assert cell["disclosure_status"] == "not_disclosed"
    assert cell["unclassified_messages"] == []
