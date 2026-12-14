#!/usr/bin/env python3
"""Classify a PDF, then extract Markdown or report which pages need visual reading.

Usage:
    python3 pdfread.py FILE.pdf                 # verdict + full Markdown
    python3 pdfread.py FILE.pdf --pages 3,4,5   # 1-indexed page subset
    python3 pdfread.py FILE.pdf --detect-only   # verdict only, no extraction
    python3 pdfread.py FILE.pdf --per-page      # Markdown split per page
    python3 pdfread.py FILE.pdf --json          # machine-readable verdict

Exit codes: 0 = text extracted, 2 = read these pages visually, 1 = error.

The decision helpers below (looks_like_text, decide_route, try_poppler,
parse_pages) are pure or dependency-injected so they can be tested without a
PDF; see tests/.
"""
import argparse, json, re, subprocess, sys, unicodedata as ud
from collections import Counter

# Recovery of an OCR candidate needs substantial text; a clean short page
# only needs readable content. Neither test proves that all visible text survived.
MIN_LETTER_RATIO = 0.85
MIN_WORDS = 40
MIN_CJK_CHARS = 40
CROSS_CHECK_MIN_OVERLAP = 0.8

WORD_RE = re.compile(r"[^\W_]{2,}")
KEEP_PUNCT = "。、，.,%()（）:：-—/"


def is_cjk_letter(c):
    """Unicode letter ranges, including supplementary ideographs."""
    cp = ord(c)
    return ud.category(c).startswith("L") and any(a <= cp <= b for a, b in (
        (0x3400, 0x4DBF), (0x4E00, 0x9FFF), (0xF900, 0xFAFF),
        (0x20000, 0x323AF), (0x3040, 0x30FF), (0x31F0, 0x31FF),
        (0xFF66, 0xFF9D), (0x1100, 0x11FF), (0x3130, 0x318F),
        (0xA960, 0xA97F), (0xAC00, 0xD7AF), (0xD7B0, 0xD7FF)))


def ensure_lib():
    """Import pdf-inspector, installing it on first use if necessary."""
    try:
        import pdf_inspector  # noqa: F401
        return
    except ImportError:
        pass
    for extra in (["--break-system-packages"], []):
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-q", "pdf-inspector"] + extra,
                           capture_output=True, text=True)
        if r.returncode == 0:
            return
    sys.stderr.write("pdf-inspector could not be installed. Fall back to pdftotext -layout "
                     "or pdfplumber, and rasterize with scripts/render_pages.py.\n")
    sys.exit(1)


def looks_like_text(t, allow_short=False):
    """Tell real text apart from mojibake and from an empty scan.

    CJK prose need not contain spaces. Count CJK letters separately instead
    of requiring forty whitespace-delimited words. Short text is acceptable
    on clean pages or during encoding recovery, but not sufficient evidence
    to resolve a page classified as needing OCR.

    Returns (usable, ratio, word_count).
    """
    t = (t or "").strip()
    ns = [c for c in t if not c.isspace()]
    if not ns:
        return False, 0.0, 0
    good = sum(1 for c in ns if ud.category(c)[0] in ("L", "N", "M") or c in KEEP_PUNCT)
    words = len(WORD_RE.findall(t))
    ratio = good / len(ns)
    letters = sum(ud.category(c).startswith("L") for c in ns)
    digits = sum(ud.category(c) == "Nd" for c in ns)
    cjk = sum(is_cjk_letter(c) for c in ns)
    enough = words >= MIN_WORDS or cjk >= MIN_CJK_CHARS or (
        allow_short and (letters >= 2 or digits >= 4))
    return (ratio >= MIN_LETTER_RATIO and enough), round(ratio, 3), words


def decide_route(page_count, pages_needing_ocr, has_encoding_issues, wanted_pages=None):
    """Turn a classification into a routing decision. Pure.

    Returns (route, pages_needing_visual_read, scope) where route is one of
    TEXT (extract, do not rasterize), MIXED (extract the sound pages, look at
    the rest) or VISUAL (the text layer is not usable at all).

    A broken encoding outranks the per-page OCR list: pdf-inspector can report
    `has_encoding_issues` while still calling the document text-based, and in
    that case none of its text can be trusted.
    """
    scope = [int(p) for p in wanted_pages] if wanted_pages else list(range(1, (page_count or 0) + 1))
    ocr = set(pages_needing_ocr or ())
    if has_encoding_issues:
        return "VISUAL", list(scope), scope
    visual = sorted(p for p in scope if p in ocr)
    if scope and set(scope) <= ocr:
        return "VISUAL", visual, scope
    return ("MIXED" if visual else "TEXT"), visual, scope


def try_poppler(path, page, runner=subprocess.run):
    """Ask poppler for the text pdf-inspector could not decode.

    poppler reconstructs Unicode from a font's embedded CMap rather than
    relying on /ToUnicode, so it sometimes reads a page pdf-inspector calls
    garbled. Cheap enough to always try before paying to rasterize.

    Takes exactly one positive, one-indexed page number. Returns (status, text)
    with status in {"ok", "missing", "failed"}; never aggregates page evidence.
    Distinguishing "missing" matters: poppler is not installed by default on
    Windows or macOS, and reporting that as "recovery failed" would hide the
    fact that installing it may well read the document.
    """
    if not isinstance(page, int) or isinstance(page, bool) or page < 1:
        raise ValueError("recovery requires one positive page number")
    cmd = ["pdftotext", "-layout", "-enc", "UTF-8", "-f", str(page), "-l", str(page)]
    try:
        r = runner(cmd + [path, "-"], capture_output=True, text=True,
                   encoding="utf-8", errors="replace", timeout=60)
    except FileNotFoundError:
        return "missing", None
    except (OSError, subprocess.SubprocessError):
        return "failed", None
    if getattr(r, "stderr", "").strip():
        print(f"pdftotext page {page}: {r.stderr.strip()}", file=sys.stderr)
    if getattr(r, "returncode", 1) != 0:
        return "failed", None
    return "ok", r.stdout


def recovery_note(status, ratio, words):
    """The one-line explanation for a failed recovery attempt. Pure."""
    if status == "missing":
        return ("(pdftotext is not installed, so the poppler recovery path was skipped -- "
                "installing poppler-utils may well read this document)")
    if status == "failed":
        return "(pdftotext failed on this file)"
    return f"(pdftotext ran but its output is unusable too: letter-ratio {ratio}, {words} words)"


def parse_pages(spec):
    """Parse a 1-indexed page spec like '1,3,5-9'. Pure. None means 'all'."""
    if not spec:
        return None
    out = []
    for part in spec.split(","):
        part = part.strip()
        if not part:
            continue
        if "-" in part:
            a, b = part.split("-", 1)
            if int(a) < 1 or int(b) < int(a):
                raise ValueError("page ranges must be positive and ascending")
            out.extend(range(int(a), int(b) + 1))
        else:
            page = int(part)
            if page < 1:
                raise ValueError("page numbers must be positive")
            out.append(page)
    return out


class PageStructure:
    """Lazy independent PDFium check, shared across all short pages in a run.

    Images/shading or a depth-limited Form make short output inconclusive.
    This is a conservative screen, not visual/OCR completeness certification.
    """
    def __init__(self, path):
        self.path, self.doc, self.cache = path, None, {}

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        if self.doc is not None:
            self.doc.close()

    def safe(self, page):
        if page in self.cache:
            return self.cache[page]
        safe = False
        try:
            import pypdfium2 as pdfium
            if self.doc is None:
                self.doc = pdfium.PdfDocument(self.path)
            pg = self.doc[page - 1]
            try:
                safe = True
                for obj in pg.get_objects(max_depth=15):
                    if (obj.type in (pdfium.raw.FPDF_PAGEOBJ_IMAGE, pdfium.raw.FPDF_PAGEOBJ_SHADING)
                            or (obj.type == pdfium.raw.FPDF_PAGEOBJ_FORM and obj.level >= 14)):
                        safe = False
                        break
            finally:
                pg.close()
        except Exception:
            safe = False  # missing dependency, unreadable page or unsupported structure
        self.cache[page] = safe
        return safe


def _attempt_recovery(path, page, enabled, structure, allow_short=False, poppler_result=None):
    """Recover one page, never let a neighbour validate its output."""
    if not enabled:
        return None, "(recovery disabled with --no-fallback)"
    status, alt = poppler_result if poppler_result is not None else try_poppler(path, page)
    ok, ratio, words = looks_like_text(alt)
    if status == "ok" and not ok and allow_short and looks_like_text(alt, allow_short=True)[0]:
        ok = structure.safe(page)
        if not ok:
            return None, "short recovery cannot establish completeness: image content or unavailable structure check"
    if status == "ok" and ok:
        return alt, f"pdftotext -layout; letter-ratio {ratio}, {words} words"
    return None, recovery_note(status, ratio, words)


def primary_pages(lib, path, pages):
    """Batch the normal path; bisect exceptions to isolate individual failures.

    Missing/duplicate page records remain failures, never borrow a neighbour's
    content. The returned map associates each requested page with its own result.
    """
    records, failures = {}, {}

    def extract(group):
        if not group:
            return
        try:
            result = lib.extract_pages_markdown(path, pages=[p - 1 for p in group])
            by_page = {}
            for item in result.pages:
                by_page.setdefault(item.page + 1, []).append(item)
        except Exception as exc:
            if len(group) == 1:
                failures[group[0]] = f"extraction failed: {type(exc).__name__}: {exc}"
            else:
                middle = len(group) // 2
                extract(group[:middle])
                extract(group[middle:])
            return
        for page in group:
            matches = by_page.get(page, [])
            if len(matches) == 1:
                records[page] = (matches[0], result)
            else:
                failures[page] = "extraction returned no unique result for this page"

    extract(pages)
    return records, failures


def markdown_text(md):
    """Remove common Markdown decoration without treating link URLs as content."""
    plain = re.sub(r"<!--.*?-->|!\[[^\]]*\]\([^)]*\)", "", md or "", flags=re.S)
    plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", plain)
    return re.sub(r"[#*`_|>~]", "", plain)


def compare_text_layers(primary, status, alternative, min_overlap=CROSS_CHECK_MIN_OVERLAP):
    """A negative signal only: character multiset overlap ignores layout/order.

    Score = shared normalized letter/number/mark occurrences / longer count.
    This screens gross disagreement; identical omissions/reordered characters
    and plausible shared errors remain invisible. The threshold is hand-set.
    """
    def characters(text):
        return Counter(c for c in ud.normalize("NFKC", text or "").casefold()
                       if ud.category(c)[0] in ("L", "N", "M"))
    left, right = characters(primary), characters(alternative)
    lengths = (sum(left.values()), sum(right.values()))
    result = {"primary_chars": lengths[0], "poppler_chars": lengths[1],
              "min_overlap": min_overlap, "overlap": None}
    if status != "ok" or not all(lengths):
        result.update(status="unavailable", reason=(f"pdftotext {status}" if status != "ok"
                      else "one or both text layers are empty"))
    else:
        overlap = sum((left & right).values()) / max(lengths)
        result.update(overlap=round(overlap, 6), status=("no_large_disagreement"
                      if overlap >= min_overlap else "disagreement"))
    return result


def extract_scope(lib, path, scope, visual, ocr, enabled, cross_checks=None,
                  min_overlap=CROSS_CHECK_MIN_OVERLAP):
    """One normal extraction call, independent page checks and isolated recovery."""
    content, unresolved, notes = [], [], []
    records, failures = primary_pages(lib, path, scope if cross_checks is not None
                                     else [p for p in scope if p not in visual])
    with PageStructure(path) as structure:
        for page in scope:
            md, recovered = None, False
            poppler_result = None
            reason = failures.get(page, "classified as requiring visual reading")
            if page in records and page not in visual:
                p, result = records[page]
                plain = markdown_text(p.markdown)
                flagged = (getattr(p, "needs_ocr", False)
                           or page in (getattr(result, "pages_needing_ocr", ()) or ()))
                if flagged:
                    ocr.add(page)
                readable = looks_like_text(plain)[0]
                if not readable and looks_like_text(plain, allow_short=True)[0]:
                    readable = not flagged and structure.safe(page)
                if (not flagged and not getattr(p, "has_encoding_issues", False)
                        and not getattr(result, "has_encoding_issues", False) and readable):
                    md = p.markdown
                else:
                    reason = "empty/unusable or incomplete output, or extraction flagged this page"
                if page in (getattr(result, "pages_with_tables", ()) or ()):
                    notes.append(f"page {page}: tables detected; verify numbers and column order against the rendered page")
            if md is None:
                if enabled:
                    poppler_result = try_poppler(path, page)
                md, note = _attempt_recovery(path, page, enabled, structure,
                    allow_short=page not in ocr, poppler_result=poppler_result)
                notes.append(f"page {page}: {reason}; {note}")
                recovered = md is not None
            if cross_checks is not None:
                if poppler_result is None:
                    poppler_result = try_poppler(path, page)
                primary = markdown_text(records[page][0].markdown) if page in records else ""
                check = compare_text_layers(primary, *poppler_result, min_overlap=min_overlap)
                cross_checks[page] = check
                notes.append(f"page {page}: cross-check {check['status']}; "
                             f"overlap={check['overlap']}, minimum={min_overlap}")
                if check["status"] != "no_large_disagreement":
                    md = None  # requested validation failed; never substitute the agreeing engine
            if md is None:
                unresolved.append(page)
            else:
                content.append((page, md, recovered))
    return content, unresolved, notes


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pdf")
    ap.add_argument("--pages", help="1-indexed, e.g. 1,3,5-9")
    ap.add_argument("--detect-only", action="store_true")
    ap.add_argument("--per-page", action="store_true")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--max-chars", type=int, default=0, help="truncate Markdown output")
    ap.add_argument("--no-fallback", action="store_true", help="skip the pdftotext recovery attempt")
    ap.add_argument("--cross-check", action="store_true",
                    help="compare each selected page with Poppler; disagreement/unavailable check needs visual review")
    ap.add_argument("--cross-check-min-overlap", type=float,
                    help="minimum normalized character overlap (0 < value <= 1; default 0.8)")
    a = ap.parse_args(argv)
    if a.cross_check and a.detect_only:
        ap.error("--cross-check requires extraction and cannot be combined with --detect-only")
    if a.cross_check_min_overlap is not None and (
            not a.cross_check or not 0 < a.cross_check_min_overlap <= 1):
        ap.error("--cross-check-min-overlap requires --cross-check and a value in (0, 1]")
    min_overlap = a.cross_check_min_overlap if a.cross_check_min_overlap is not None else CROSS_CHECK_MIN_OVERLAP

    ensure_lib()
    import pdf_inspector

    d = pdf_inspector.detect_pdf(a.pdf)
    try:
        want = parse_pages(a.pages)
        if a.pages is not None and not want:
            raise ValueError("page selection is empty")
        if want and any(p < 1 or p > d.page_count for p in want):
            raise ValueError(f"pages must be between 1 and {d.page_count}")
        if a.max_chars < 0:
            raise ValueError("--max-chars must be nonnegative")
    except ValueError as exc:
        ap.error(str(exc))
    want = list(dict.fromkeys(want)) if want else None
    broken = bool(getattr(d, "has_encoding_issues", False))
    route, visual, scope = decide_route(d.page_count, d.pages_needing_ocr, broken, want)
    ocr = set(d.pages_needing_ocr or ())

    verdict = {
        "file": a.pdf, "pdf_type": d.pdf_type, "confidence": round(d.confidence, 3),
        "page_count": d.page_count, "has_encoding_issues": broken,
        "pages_needing_visual_read": visual, "route": route,
    }
    content, notes = [], []
    if not a.detect_only:
        cross_checks = {} if a.cross_check else None
        content, visual, notes = extract_scope(
            pdf_inspector, a.pdf, scope, set(visual), ocr, not a.no_fallback,
            cross_checks=cross_checks, min_overlap=min_overlap)
        route = ("MIXED" if content else "VISUAL") if visual else (
            "RECOVERED" if any(p[2] for p in content) else "TEXT")
        verdict.update(route=route, pages_needing_visual_read=visual)
        if cross_checks is not None:
            verdict["cross_check"] = cross_checks
    if a.json:
        print(json.dumps(verdict, ensure_ascii=False))
    else:
        print("=== VERDICT ===")
        for k, v in verdict.items():
            print(f"{k}: {v}")
    if a.detect_only:
        return 0

    for note in notes:
        print(note)
    remaining = a.max_chars
    if content:
        print("\n=== MARKDOWN ===")
    for page, md, recovered in content:
        if a.per_page or want or recovered:
            print(f"\n<!-- page {page} -->")
        if recovered:
            print("=== RECOVERED TEXT (pdftotext -layout) ===")
        if not a.max_chars:
            print(md)
        elif remaining > 0:
            print(md[:remaining])
            remaining -= min(remaining, len(md))
    if a.max_chars and sum(len(p[1]) for p in content) > a.max_chars:
        print(f"(text truncated by --max-chars {a.max_chars}; all selected pages were checked)")
    if visual:
        print(f"Pages {visual} still need a visual read. "
              "Render the pages with scripts/render_pages.py and read the images.")
    return 2 if visual else 0


if __name__ == "__main__":
    sys.exit(main())
