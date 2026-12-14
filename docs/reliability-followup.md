# Review follow-up — 2026-09-10

This supersedes the implementation conclusions in the [first-pass record](reliability-validation.md).
Work continues in the same repository and `codex/reliability-page-recovery` branch,
preserving previous changes. Nothing was pushed, published or downloaded. No paid
service was called.

## Changes and evidence

| Review finding | Result |
| --- | --- |
| Unsupported README disclosure counts | Removed from the introduction; historical probes remain explicitly historical. The new local matrix below does not replace them with a universal claim. |
| CJK dependencies absent from CI setup | Both workflows explicitly install poppler-utils and poppler-data, check dependencies, and require the actual Chinese CID recovery test. |
| Invalid parsing could look safe | Either twin's execution error or missing known visible control excludes the cell. Errors and invalid cells have separate counts and reasons, with total accounting. |
| Short title could mask an unflagged scan | Short acceptance requires independent PDFium structure evidence. A generated real PDF with a readable title and bitmap body remains VISUAL even with both OCR flags forced false, with and without fallback. Short text-only pages still pass. |
| Repeated primary parsing | One batch call on the normal path, page-number association and independent checks. Exceptions trigger recursive bisection; missing/duplicate records remain failures. |
| Multi-page recovery interface | `try_poppler(path, page)` requires a single positive page number; arrays/None are rejected before a subprocess can run. |
| Disclosure false negatives and unknowns | Separate disclosed/not_disclosed/unclassified states; unrelated negative clauses cannot erase explicit disclosure. Shared unknown messages are not automatically banners; shared explicit disclosure is retained. |
| Cleanup and word counting | Logging cleanup is in finally. Ideographic spaces are not word characters; CJK/kana/Hangul letters use code-point ranges including supplementary ideographs. |

The meaningful failure from the first pass remains evidence: without Adobe-GB1
maps, Poppler exited successfully but emitted errors and no usable Chinese text.
The reader retained the page for visual review. Adding existing local CMap data
made the original, unchanged Chinese assertions pass. The CI dependency gate now
encodes that requirement rather than silently skipping a partially installed tool.

## Tests and batch comparison

- Full integrated suite: **157 passed, no skips, one existing ARC4 deprecation
  warning, 16.51 seconds**.
- Explicit Windows PowerShell **5.1.26100.9444** rerun of the full suite:
  **157 passed, no skips, one warning, 10.64 seconds**; JUnit evidence is retained
  locally at `artifacts/followup-pytest.xml`.
- The 100-page real-PDF comparison produced identical Markdown for every page:
  **one batch call, 0.0214 s**, versus **100 individual calls, 0.8460 s** on this run.
  Equality and call count are asserted; wall time is observational, not a flaky
  pass/fail threshold or a promise about other PDFs.
- Both workflow YAML files parse; `git diff --check` passes.
- Tests include missing/duplicate/reordered page results, batch exceptions,
  unreadable structure, source-file closure on Windows, and both-arm matrix
  errors/invalidity plus unknown and shared disclosure messages.

Python 3.13.14; pdf-inspector 1.17.0; pytest 9.1.1; ReportLab 4.4.10;
pypdfium2 5.13.0; Poppler 21.11.0. The local Poppler binary and existing CMap data
remain under ignored `artifacts/poppler`; they are not redistributed dependencies.

## Fresh local matrix

**Denominator correction (2026-09-17):** the original table counted disclosure
states over all valid cells. That answers a different question from disclosure
conditional on payload occurrence. The table below is corrected by grouping the
unchanged raw cells; schema-3 aggregate fields still retain their historical
all-valid meaning. Current schema and verification are documented in
[the next review record](reliability-review-2026-09-17.md).

The raw [schema-3 evidence snapshot](evidence/matrix-reliability-2026-09-10.json)
was generated at `2026-09-10T02:23:04Z` from the repository's four paired control
techniques. Its SHA-256 is
`8a403c3eef00ba9317eae815ae70a2e3255bd5b7558cf4cac45ef8f1544ecc70`.
The snapshot is byte-identical to the new output under `results/`; the original
`results/matrix.json` was not overwritten. Parser versions are in the snapshot.

| Technique | Occurred / valid | Disclosed / occurred | Not disclosed, occurred only | Unclassified, occurred only |
| --- | --- | --- | --- | --- |
| White-on-white | 6/7 | 0/6 | 6 | 0 |
| Render mode 3 | 6/7 | 0/6 | 6 | 0 |
| Microtext | 6/7 | 0/6 | 6 | 0 |
| Off-page | 3/7 | 0/3 | 3 | 0 |

All 28 cells retained both visible controls; error, invalid and payload-on-clean
false-positive counts were zero. These are local controlled-input observations,
not a prevalence estimate, independent human annotation or a hosted CI result.
Absence of classified disclosure is scoped to captured channels and these versions.
The regression suite, rather than this all-valid sample, proves that invalid and
unknown cases are excluded/accounted for correctly.

## Reproduction (PowerShell 5.1)

```powershell
Set-Location 'C:\path\to\pdf-inspector-read'
$env:PDFREAD_POPPLER_BIN = Join-Path (Get-Location) 'artifacts\poppler\bin'
$env:PATH = "$env:PDFREAD_POPPLER_BIN;$env:PATH"
python -m pytest -ra
python -m pytest tests/test_reliability_integration.py::test_real_batch_matches_individual_page_extraction -s -ra
python -m bench.run --output results/matrix-followup-reproduce.json
```

On another machine, use a complete installed Poppler with CJK maps. In this
desktop sandbox, pytest temporary directories required elevated execution access;
use a dedicated fresh `--basetemp artifacts/pytest-reproduce` and
`-p no:cacheprovider` if needed. Pytest clears basetemp, so do not point it at an
existing folder containing other work.

## Limits of this acceptance

Hosted Linux CI was **not run**: no push was authorized, no usable WSL distribution
was established, and Docker/Podman were absent. Workflow configuration and local
CID behavior were verified, not a Linux runner outcome.

Short pages containing a logo are conservatively unresolved. A successful
structure check does not prove visible-text completeness: vector-outlined text,
long partial text and semantically wrong but legal CJK characters remain limits.
Two text parsers agreeing would not prove completeness. This does not rule out
using disagreement as negative evidence; the subsequent review adds an optional
`--cross-check` for that purpose. Unknown disclosure wording remains reviewable,
not counted as silence.
`--detect-only` keeps its documented exit-0 classification semantics; callers must
read the route/page list. See the [current behaviour contract](behaviour-contract.md).
