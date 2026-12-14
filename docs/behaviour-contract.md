# PDF reading reliability contract

## Scope and result

Page specifications are one-indexed. `--pages 1,3` selects only pages 1 and 3,
preserving requested order and removing duplicates. Invalid, descending, empty or
out-of-bounds selections fail before extraction. Poppler receives a separate
`-f N -l N` invocation for each requested page; no bounding range is substituted.

Default output and `--per-page` share the same extraction and validation path.
Every selected page is inspected independently. A missing result, exception,
empty/whitespace/image-placeholder-only text, encoding flag or unusable text
triggers recovery for that page. Classification OCR flags remain conservative.
One page's successful recovery cannot clear another page's failure.
The normal primary extraction requests the selected clean pages once. If that
call raises, the selection is bisected until failing pages are isolated. Returned
records are matched by page number, not result order; missing or duplicate records
remain unresolved. The internal `try_poppler(path, page)` API requires exactly one
positive page number and never returns a concatenated multi-page success.

The verdict for a normal run is final:

| Route | Meaning | Exit |
| --- | --- | --- |
| TEXT | All selected pages supplied usable primary text | 0 |
| RECOVERED | All supplied usable text; at least one needed Poppler | 0 |
| MIXED | Some supplied text; remaining page numbers are listed | 2 |
| VISUAL | No selected page supplied usable text | 2 |

`pages_needing_visual_read` contains every unresolved selected page, including
genuinely blank pages: extraction alone cannot certify visual emptiness.
Errors do not imply missing ToUnicode maps without evidence. Diagnostics identify
missing Poppler, failed execution, unusable text and disabled fallback separately.

`--detect-only` returns the preliminary classification and exit 0, without text
validation. `--detect-only --json` emits one JSON object. In a normal `--json`
run the first stdout line is the final verdict JSON; diagnostics/content follow
as text, so the whole stream is not a single JSON document. `--max-chars` limits
content across pages, after checking the whole scope; it never hides unresolved
pages and reports truncation. Headers/diagnostics do not consume that limit.

## Text validity and limits

The readability ratio requires at least 0.85 letters, numbers, combining marks
or allowed punctuation among non-whitespace characters. Recovery for OCR
candidates additionally needs at least 40 word tokens or 40 CJK/kana/Hangul
characters. This supports unspaced Chinese prose. Clean extraction and recovery
for pages not flagged for OCR also accept short text containing at least two
letters or four decimal digits. Pure punctuation, private-use glyphs and
replacement characters do not establish readable content. Markdown decoration
and image placeholders are removed for the primary text check.

Short text additionally requires an independent PDFium structure check. Images,
shading, a Form at the traversal depth limit, an unavailable pypdfium2 dependency
or an unreadable structure prevent short output from resolving the page, even
when the classifier did not flag OCR. The check opens the document lazily once
and caches per-page decisions. Install `pypdfium2` to enable this short-page path;
it is included in the development dependencies. No library is downloaded by this
check. Short text-only covers remain supported. A short cover with a logo may
be conservatively retained for visual reading.

A readable title cannot establish that a scanned page's body was recovered;
short OCR candidates remain unresolved. Conversely, a tiny legitimate page can
remain unresolved. These hand-tuned heuristics cannot detect all plausible
mojibake, omitted figures, hidden text or partial extraction. Substantial text on
an OCR candidate is still only a heuristic, not a proof of completeness. Render
pages when content or layout matters. This tool does not perform OCR.

Only failing batches require repeated primary calls; Poppler recovery still runs
per page. Page-level Markdown may differ from
the former whole-document `process_pdf` rendering. Table numbers and column
order still require visual verification. No external paid service is required.
The structure check does not recognise vector-outlined text, prove that a text
layer covers every visible region, or validate semantic correctness of legal CJK
characters. Agreement between text parsers is not treated as completeness proof.

## Optional negative cross-check

`--cross-check` compares the primary extraction against Poppler on each selected
page. The primary request is still batched; Poppler is invoked separately per
selected page. A recovery subprocess result is reused for comparison, never
compared against itself. If primary evidence is absent, the check is unavailable.
Normal runs without this flag do not incur these additional subprocess calls.

Comparison removes common Markdown decoration/URLs, applies NFKC and casefold,
and counts letters, numbers and combining marks. Overlap is the shared character
occurrence count divided by the longer count. Whitespace, punctuation and ordering
are ignored. The hand-set default minimum is 0.8; `--cross-check-min-overlap X`
can set a minimum in (0, 1]. This threshold is not corpus-calibrated.

The verdict's `cross_check` object records per-page `overlap`, character counts,
minimum and status: `no_large_disagreement`, `disagreement` or `unavailable`.
Disagreement or an unavailable requested check retains the page and exit 2.
No-large-disagreement does not promote a page rejected by the existing OCR,
readability or structure checks. Two parsers can share omissions or wrong mappings;
this is a negative screening signal, not a text accuracy or completeness proof.
Layout-order differences are ignored, legitimate content differences can be flagged,
and reordered characters with the same counts can pass.

`--cross-check --no-fallback` still invokes Poppler for validation, but never uses
it to recover text. `--cross-check --detect-only` is rejected because no extraction
would be available. All selected pages are checked before output truncation.

## Audit messages

Benchmark raw parser messages are evidence that a message occurred, not proof
that the parser disclosed the tested behaviour. Configuration banners, cache
misses and generic errors cannot establish a hidden-text disclosure. See
[benchmark design](benchmark-design.md) for the versioned measurement contract.

## Regression verification

Run `python -m pytest -ra`. The suite uses generated, real PDF files for local
integration, including normal/blank pages, sparse selections, Chinese CID fonts
and short content. It also injects per-page exceptions and missing results which
cannot be generated portably across parser versions. Existing clean-twin and
missing-parser audit invariants remain enforced. Real Poppler tests explicitly
skip when unavailable; set `PDFREAD_POPPLER_BIN` to an installed Poppler bin
directory to exercise them. Generated samples are controlled integration inputs,
not evidence of prevalence in third-party PDF corpora.
