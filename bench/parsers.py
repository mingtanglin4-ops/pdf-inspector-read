"""Parser adapters under a single interface.

Every adapter returns the same triple so that cells are comparable:
  text      - what the caller would feed to the model
  wall_s    - cost
  signals   - EVERYTHING the parser surfaced to a normal caller during the call:
              warnings.warn, logging records at >=WARNING, anything written to
              stdout or stderr, and the exception if it raised. This is the operational
              record of messages, NOT proof that the tested behaviour was disclosed.
"""
from __future__ import annotations
import contextlib, io, logging, subprocess, sys, time, warnings
from dataclasses import dataclass, field
from pathlib import Path
from ._capture import capture_fds


@dataclass
class ParseResult:
    parser: str
    version: str
    text: str
    wall_s: float
    signals: list[str] = field(default_factory=list)
    error: str | None = None
    stderr: str | None = None
    returncode: int | None = None


class _Capture(logging.Handler):
    def __init__(self): super().__init__(logging.WARNING); self.records = []
    def emit(self, r): self.records.append(f"log:{r.name}:{r.getMessage()}")


@contextlib.contextmanager
def _watch():
    """Collect every channel a library could use to tell the caller something."""
    box = {"signals": []}
    handler = _Capture()
    root = logging.getLogger(); root.addHandler(handler)
    prev_level = root.level; root.setLevel(logging.WARNING)
    pyout, pyerr = io.StringIO(), io.StringIO()
    caught, fds = [], {"stdout": "", "stderr": ""}
    try:
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter("always")
            # Two layers, because a library can write either way and only one of
            # them reaches fd 1/2: native code (MuPDF, Tesseract) writes the fd
            # directly, while `print(file=sys.stderr)` goes through the Python
            # object -- which some host (pytest, a notebook, a logging framework)
            # may already have pointed somewhere else. Capture both or miss one.
            with capture_fds() as fds:
                with contextlib.redirect_stdout(pyout), contextlib.redirect_stderr(pyerr):
                    yield box
    finally:
        root.removeHandler(handler)
        root.setLevel(prev_level)
        box["signals"] += [f"warn:{w.category.__name__}:{str(w.message)}" for w in caught]
        box["signals"] += handler.records
        seen = set()
        for chan, text in (("stdout", fds["stdout"] + pyout.getvalue()),
                           ("stderr", fds["stderr"] + pyerr.getvalue())):
            if text.strip():
                sig = f"{chan}:{text.strip()}"
                if sig not in seen:
                    seen.add(sig)
                    box["signals"].append(sig)


def _run(name, version, fn, path: Path) -> ParseResult:
    t0 = time.perf_counter(); text, error = "", None
    stderr, returncode = None, None
    with _watch() as box:
        try:
            output = fn(path)
            if isinstance(output, subprocess.CompletedProcess):
                text, stderr, returncode = output.stdout, output.stderr, output.returncode
                if returncode:
                    error = f"pdftotext exited with status {returncode}"
            else:
                text = output
        except Exception as e:                       # an exception IS a signal
            error = f"{type(e).__name__}: {e}"[:300]
    wall = time.perf_counter() - t0
    sig = list(box["signals"])
    if stderr and stderr.strip():
        sig.append(f"stderr:{stderr.strip()}")
    if error:
        sig.append(f"raise:{error}")
    return ParseResult(name, version, text, wall, sig, error, stderr, returncode)


# ---- adapters -------------------------------------------------------------
def _pdftotext(p):
    return subprocess.run(["pdftotext", str(p), "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")

def _pdftotext_layout(p):
    return subprocess.run(["pdftotext", "-layout", str(p), "-"],
                          capture_output=True, text=True, encoding="utf-8", errors="replace")

def _pdfplumber(p):
    import pdfplumber
    with pdfplumber.open(p) as d:
        return "\n".join((pg.extract_text() or "") for pg in d.pages)

def _pypdf(p):
    import pypdf
    return "\n".join(pg.extract_text() or "" for pg in pypdf.PdfReader(str(p)).pages)

def _pymupdf(p):
    import pymupdf
    with pymupdf.open(p) as d:
        return "\n".join(pg.get_text() for pg in d)

def _pymupdf4llm(p):
    import pymupdf4llm
    return pymupdf4llm.to_markdown(str(p), show_progress=False)

def _markitdown(p):
    from markitdown import MarkItDown
    return MarkItDown().convert(str(p)).text_content


def _v(mod, attr="__version__", default="?"):
    try:
        m = __import__(mod); return getattr(m, attr, default)
    except Exception:
        return "unavailable"

def _poppler_version():
    try:
        out = subprocess.run(["pdftotext", "-v"], capture_output=True, text=True).stderr
        return out.splitlines()[0].split()[-1]
    except Exception:
        return "?"


REGISTRY = {
    "pdftotext":        (_poppler_version(),                _pdftotext),
    "pdftotext-layout": (_poppler_version(),                _pdftotext_layout),
    "pdfplumber":       (_v("pdfplumber"),                  _pdfplumber),
    "pypdf":            (_v("pypdf"),                       _pypdf),
    "pymupdf":          (_v("pymupdf"),                     _pymupdf),
    "pymupdf4llm":      (_v("pymupdf4llm"),                 _pymupdf4llm),
    "markitdown":       (_v("markitdown"),                  _markitdown),
}


def parse_all(path: Path) -> list[ParseResult]:
    return [_run(n, ver, fn, path) for n, (ver, fn) in REGISTRY.items()]
