# Reliability validation — 2026-09-10

This is the first-pass validation record, retained as history. The review follow-up
changes batch extraction, short-page evidence and audit schema; see
[the follow-up validation](reliability-followup.md) for current results and limits.

Work was performed in the existing repository, starting from a clean `main`,
on `codex/reliability-page-recovery`. No applicable AGENTS.md was found in the
repository or its ancestor directories. No clone, repository move, push,
publication, paid service or fixture download was used.

## Findings and coverage

All six reported problems were present at baseline. Existing configuration-banner
filtering and exclusion of unavailable parsers were already implemented and are
retained. The former test expecting a bounding Poppler range was replaced with
the exact sparse-selection assertion required by the corrected contract.

| Problem | Change and verification |
| --- | --- |
| Bulk recovery masks unresolved pages | Per-page primary calls and fallback; missing/empty/exception cases retain exact page numbers; real normal/blank/normal PDF remains MIXED |
| Sparse selection widens scope | Separate `-f N -l N` calls; injected command checks and real PDFs prove page 2 is absent for `1,3` |
| Default/per-page empty-output divergence | Shared `extract_scope`; both modes cover whitespace, absent results, exceptions, image placeholders and real blank pages |
| Chinese and short-text validity | Unspaced CJK count and context-sensitive short mode; real short English and Chinese CID PDF tests; OCR title crumbs and mojibake remain rejected |
| Poppler loses diagnostics | Both adapters retain full stderr, returncode and partial text; nonzero results remain errors; real unsupported PDF operator produces a warning without `-q` and none with it |
| Messages mistaken for disclosure | Schema `ingest-audit/2` separates raw messages and matched disclosure; noise, cache misses, banners, negation and unrelated warnings have negative controls |

## Actual results

- Baseline: 49 tests passed after resolving sandbox temporary-directory access.
- Final full suite: **119 passed, 1 warning in 14.49 seconds**, no skips.
- Explicit Windows PowerShell **5.1.26100.9444** subprocess: **36 integration
  and diagnostic tests passed, 1 warning in 1.32 seconds**, no skips.
- Warning: existing pypdf dependency imports deprecated cryptography ARC4.
- `git diff --check` passed.

Environment: Windows, Python 3.13.14, pytest 9.1.1, pdf-inspector 1.17.0,
ReportLab 4.4.10, pypdfium2 5.13.0, Poppler 21.11.0.

The first full integration run had 113 passes and two Chinese CID failures.
Calibre's existing Poppler binary lacked Adobe-GB1 mapping data and emitted
`Missing language pack`; the reader correctly retained page 1 as unresolved.
The successful run used that same binary together with the already installed
runtime CMap data in a local `artifacts/poppler/{bin,share/poppler}` layout.
The Chinese assertions were kept unchanged. No data was downloaded.

## Reproduce in this workspace (PowerShell 5.1)

```powershell
Set-Location 'C:\path\to\pdf-inspector-read'
$env:PDFREAD_POPPLER_BIN = Join-Path (Get-Location) 'artifacts\poppler\bin'
$env:PATH = "$env:PDFREAD_POPPLER_BIN;$env:PATH"
python -m pytest -ra
python -m pytest tests/test_reliability_integration.py tests/test_benchmark_signals.py -ra
```

In a restricted environment, use a fresh dedicated temporary directory:
`python -m pytest -ra --basetemp artifacts/pytest-reproduce -p no:cacheprovider`.
Pytest clears the specified basetemp, so reserve that directory for this run.
The desktop sandbox required elevated execution access to pytest temporary
directories on this machine; this was an environment failure, not a test failure.

On another machine, point PATH and PDFREAD_POPPLER_BIN to its installed Poppler,
including CJK mapping data. The local copied binary/data are ignored test
artifacts, not redistributed repository dependencies.

## Remaining limits

Generated real PDFs establish regression behaviour, not prevalence in third-party
corpora. Heuristics cannot prove full extraction or rule out plausible mojibake.
Short OCR candidates remain conservative. Per-page calls may reparse long files
and cost more than the former bulk path. English disclosure matching can miss
unrecognised wording; raw messages remain available for review. See the
[behaviour contract](behaviour-contract.md). Historical benchmark tables are
labelled as historical and were not presented as newly measured disclosure rates.
