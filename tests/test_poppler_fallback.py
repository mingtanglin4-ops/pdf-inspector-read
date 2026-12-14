"""poppler is the free second chance at a broken text layer -- and on Windows
and macOS it is usually absent. Reporting "not installed" as "recovery failed"
would hide the fix from the user, so the two must stay distinguishable."""
import subprocess

import pytest

import pdfread


class FakeCompleted:
    def __init__(self, returncode=0, stdout=""):
        self.returncode = returncode
        self.stdout = stdout


def test_missing_binary_is_reported_as_missing():
    def runner(*a, **kw):
        raise FileNotFoundError("pdftotext")

    assert pdfread.try_poppler("x.pdf", 1, runner=runner) == ("missing", None)


def test_nonzero_exit_is_reported_as_failed():
    assert pdfread.try_poppler("x.pdf", 1, runner=lambda *a, **k: FakeCompleted(1)) == ("failed", None)


def test_timeout_is_reported_as_failed():
    def runner(*a, **kw):
        raise subprocess.TimeoutExpired(cmd="pdftotext", timeout=60)

    assert pdfread.try_poppler("x.pdf", 1, runner=runner) == ("failed", None)


def test_success_returns_stdout():
    status, text = pdfread.try_poppler("x.pdf", 1, runner=lambda *a, **k: FakeCompleted(0, "hello"))
    assert (status, text) == ("ok", "hello")


def test_sparse_page_selection_is_passed_exactly_to_poppler():
    seen = []

    def runner(cmd, **kw):
        seen.append(cmd)
        return FakeCompleted(0, "")

    for page in [3, 7]:
        pdfread.try_poppler("x.pdf", page, runner=runner)
    assert len(seen) == 2
    assert [(cmd[cmd.index("-f") + 1], cmd[cmd.index("-l") + 1])
            for cmd in seen] == [("3", "3"), ("7", "7")]


@pytest.mark.parametrize("page", [None, [], [1, 3], 0, -1, True])
def test_non_single_page_never_extracts_whole_document(page):
    def runner(*args, **kwargs):
        raise AssertionError("empty scope must not execute poppler")
    with pytest.raises(ValueError):
        pdfread.try_poppler("x.pdf", page, runner=runner)


def test_missing_binary_note_tells_the_user_how_to_fix_it():
    note = pdfread.recovery_note("missing", 0.0, 0)
    assert "not installed" in note and "poppler" in note
    assert "unusable" not in note      # the old bug: blaming the output


def test_bad_output_note_reports_the_score():
    note = pdfread.recovery_note("ok", 0.67, 33)
    assert "0.67" in note and "33" in note
