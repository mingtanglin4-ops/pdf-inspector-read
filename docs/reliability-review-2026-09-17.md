# Review corrections — 2026-09-17

Implemented on the existing `codex/reliability-page-recovery` branch, preserving
earlier changes and evidence. No push, publication or paid service was performed.

## Conditional disclosure statistics

Schema `ingest-audit/4` stores all six combinations of occurrence (true/false)
and disclosure (disclosed/not_disclosed/unclassified), using valid cells only.
`disclosure_when_occurred` contains an explicit numerator, denominator and rate;
zero occurrence yields null, not a measured zero rate. The CLI labels the
conditional denominator. The ambiguous all-valid `n_signalled` and related
aggregate fields from schema 3 were removed rather than silently redefined.

Fresh local [raw evidence](evidence/matrix-reliability-2026-09-17.json), generated
`2026-09-17T05:42:04Z`, has SHA-256
`07db3155c7bd1e8f21044f18a6a132d3e35e283c93d2cd8bf389a8718179620b`.

| Technique | Occurred / valid | Disclosed / occurred | Not disclosed / occurred | Unknown / occurred | Not occurred |
| --- | --- | --- | --- | --- | --- |
| White-on-white | 6/7 | 0/6 | 6/6 | 0/6 | 1 |
| Render mode 3 | 6/7 | 0/6 | 6/6 | 0/6 | 1 |
| Microtext | 6/7 | 0/6 | 6/6 | 0/6 | 1 |
| Off-page | 3/7 | 0/3 | 3/3 | 0/3 | 4 |

All 28 cells are valid, with zero errors, invalid controls or payload-on-clean
false positives. The non-occurrence rows have zero disclosed/unknown cells in
this run; they remain represented in the JSON. Absence of payload plus a warning
can be useful behavior, but neither alone proves intentional sanitization.
These counts describe parsers on paired generated fixtures, not independent
real-document samples or universal parser properties.

The [previous report table](reliability-followup.md) was corrected by regrouping
its original cells. Its raw schema-3 snapshot and hash remain unchanged. The
latest result does not retrospectively fix an old measurement method.

## Channels and CI gate

One channel-aware decoder removes stdout/stderr prefixes and warn/log metadata.
The message body is used for disclosure, noise and configuration-banner matching;
logger names and warning categories cannot create disclosure evidence. Regression
tests cover all four channels, unknown envelopes, multiline bodies and shared
configuration messages, along with the full six-cell accounting and zero denominator.

The dedicated CID gate is limited to Linux/Python 3.12 in the test matrix and the
Linux/Python 3.11 benchmark job. It sets `PDFREAD_REQUIRE_POPPLER=1`. In this mode,
missing Poppler or required Python integration dependencies fails instead of
skipping. `CI=true` alone does not activate the gate: macOS/Windows and ordinary
local runs retain optional-tool skips. `poppler-data` remains explicitly installed.
PyYAML is declared in development dependencies for workflow configuration tests.

This does not make required dependency installation optional on Python 3.9/3.13.
An unavailable compatible wheel can still fail installation before any test step;
moving an import gate does not establish interpreter compatibility. Hosted Linux
CI has not been run in this task and no green CI outcome is claimed.

## Optional negative text cross-check

Added `--cross-check`, with default normalized character multiset overlap minimum
0.8 and optional `--cross-check-min-overlap X`. This invokes Poppler once per
selected page and reuses recovery calls. A large disagreement or an unavailable
requested comparison keeps the page unresolved. Agreement cannot clear earlier
OCR/structure/readability failures or promote recovered output based on comparison
against itself. Default runs keep their prior extraction costs.

Tests cover real clean PDFs with actual Poppler, and a real Chinese CID PDF with
an injected primary decoding consisting of wrong but legal Chinese characters.
The latter is accepted by the old readability heuristic and rejected by the
cross-check. It is a controlled decoder-failure test, not evidence that all real
bad CMaps produce detectable divergence. Threshold calibration, shared decoder
errors, identical omissions and reordered characters remain limits. See the
[behavior contract](behaviour-contract.md) for normalization and flag semantics.

The previous 100-page timing remains only an observation on generated simple PDFs.
No 40x speed claim was added to the README or generalized to complex documents.

## Actual validation

- Initial full integration: 222 passed, no skips, one existing ARC4 deprecation
  warning, 12.45 seconds.
- Final full suite including threshold/negative-signal boundary tests, executed
  in native Windows PowerShell 5.1.26100.9444: **225 passed, no skips, one warning,
  20.70 seconds**. JUnit: `artifacts/review3-pytest.xml`.
- Required-mode real Chinese CID gate: **2 passed, no skips, 0.21 seconds**.
  JUnit: `artifacts/review3-required.xml`.
- Both workflow definitions are parsed and checked by tests; `git diff --check`
  passes. Missing-tool/dependency fail-versus-skip behavior has negative controls.

```powershell
$env:PDFREAD_POPPLER_BIN = Join-Path (Get-Location) 'artifacts\poppler\bin'
$env:PATH = "$env:PDFREAD_POPPLER_BIN;$env:PATH"
python -m pytest -ra
$env:PDFREAD_REQUIRE_POPPLER = '1'
python -m pytest tests/test_reliability_integration.py::test_real_cid_chinese_is_recovered -ra
$env:PDFREAD_REQUIRE_POPPLER = $null
python scripts/pdfread.py document.pdf --pages 1,3 --cross-check --json
python -m bench.run --output results/matrix-review3-reproduce.json
```

Use a complete installed Poppler path on another machine. The existing local
binary/CMap copy is ignored test infrastructure, not a redistributed dependency.
Desktop sandbox temporary-directory restrictions required elevated test execution;
a dedicated `--basetemp artifacts/pytest-new-run -p no:cacheprovider` can isolate
temporary data. Never use a basetemp containing unrelated work.
