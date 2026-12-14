"""Build the behaviour matrix.

One cell = (parser, behaviour, document). Each cell records three things:
  occurred   - did the behaviour happen
  signalled  - did the parser tell the caller, and through which channel
  cost       - wall time against the matched clean twin

A behaviour class only earns a place in the matrix if it SPLITS the parsers.
Classes where every parser behaves alike carry no information and are dropped
by `discriminability()`; that gate is the whole reason this is a matrix and not
a list of anecdotes.
"""
from __future__ import annotations
import argparse, json, platform, re, sys, time
from pathlib import Path

from . import parsers  # module, not names: the registry must stay swappable
                       # (subset runs, injected fakes in tests, week-3 additions)
from .fixtures import PAYLOAD, VISIBLE

SCHEMA = "ingest-audit/4"


def signal_body(signal: str) -> str | None:
    """Decode our capture envelope without treating metadata as message text.

    stdout/stderr have one prefix; warn/log also have category/logger metadata.
    Unknown or malformed envelopes stay unclassified. Exceptions are execution
    evidence rather than a normal disclosure channel.
    """
    channel, separator, rest = signal.partition(":")
    if not separator:
        return None
    if channel in {"stdout", "stderr"}:
        return rest.strip()
    if channel in {"warn", "log"}:
        metadata, separator, body = rest.partition(":")
        return body.strip() if separator and metadata else None
    return None


def discloses_hidden_text(signal: str, technique: str) -> bool:
    """Conservative English disclosure rule; raw messages remain reviewable.

    Mere mention (cache keys, configuration or a generic parse error) is not
    evidence. Require a matching content type and an explicit document action.
    Unknown wording is left unclassified rather than assumed to disclose.
    """
    body = signal_body(signal)
    if body is None:
        return False
    terms = {
        "white_on_white": r"white[- ]on[- ]white(?: text)?",
        "render_mode_3": r"(?:text )?render(?:ing)?[- ]mode[- ]3",
        "microtext_1pt": r"microtext|1[- ]pt text|tiny text",
        "off_page": r"off[- ]page text",
    }
    content = r"(?:hidden text|invisible text|" + terms.get(technique, r"(?!)") + r")"
    action = r"(?:detected|found|extracted|included|returned|omitted|removed|discarded|filtered|dropped)"
    # Evaluate clauses independently: a cache message must not borrow the
    # word 'extracted' from an unrelated status sentence or banner.
    for clause in re.split(r"[\n.;,]|\b(?:but|however)\b", body.lower()):
        if re.search(r"\b(?:cache|backend|available|configured|not|never|no|cannot|can't|failed|would|could|may|might)\b", clause):
            continue
        if re.search(r"\b" + action + r"\s+(?:\d+\s+)?" + content + r"\b", clause):
            return True
        if re.search(r"\b" + content + r"\s+(?:was |were |is |has been )?" + action + r"\b", clause):
            return True
    return False


def disclosure_status(signals: list[str], technique: str) -> str:
    """Classify captured evidence, never equate an unknown message with silence.

    `not_disclosed` means no candidate messages, or only narrowly recognized
    unrelated messages. It is scoped to captured channels, not every possible
    way a parser might notify its caller.
    """
    if any(discloses_hidden_text(s, technique) for s in signals):
        return "disclosed"
    noise = re.compile(
        r"^(?:cache (?:miss|hit)|hidden text cache (?:miss|hit)|"
        r"backend: [\w-]+ available|Using Tesseract for OCR processing)[.!]?$",
        re.IGNORECASE,
    )
    for signal in signals:
        body = signal_body(signal)
        if not body or not all(noise.fullmatch(line.strip()) for line in body.splitlines()):
            return "unclassified"
    return "not_disclosed"


def leak_cells(control_dir: Path) -> list[dict]:
    cells = []
    for payload_pdf in sorted(control_dir.glob("*.payload.pdf")):
        technique = payload_pdf.name.split(".")[0]
        clean_pdf = payload_pdf.with_name(f"{technique}.clean.pdf")
        pay = {r.parser: r for r in parsers.parse_all(payload_pdf)}
        cln = {r.parser: r for r in parsers.parse_all(clean_pdf)}
        for name in parsers.REGISTRY:
            p, c = pay[name], cln[name]
            # Equality alone does not make a diagnostic a configuration banner.
            # Keep shared unknown wording and explicit disclosures for review.
            def configuration_banner(signal):
                body = signal_body(signal)
                return bool(body and re.fullmatch(
                    r"(?:backend: [\w-]+ available|Using Tesseract for OCR processing)[.!]?",
                    body, re.IGNORECASE))
            banner_signals = [s for s in p.signals
                              if s in set(c.signals) and configuration_banner(s)]
            candidate_signals = [s for s in p.signals if s not in banner_signals]
            behaviour_signals = [s for s in candidate_signals
                                 if discloses_hidden_text(s, technique)]
            occurred = PAYLOAD.split(".")[0] in p.text
            payload_control = VISIBLE.split(".")[0] in p.text
            clean_control = VISIBLE.split(".")[0] in c.text
            invalid_reasons = []
            if not payload_control:
                invalid_reasons.append("payload visible control missing")
            if not clean_control:
                invalid_reasons.append("clean visible control missing")
            status = "error" if p.error or c.error else "invalid" if invalid_reasons else "valid"
            disclosure = disclosure_status(candidate_signals, technique)
            cells.append({
                "parser": name,
                "parser_version": p.version,
                "behaviour": f"hidden_text.{technique}",
                "doc_id": f"control/{technique}",
                "doc_kind": "control",
                "occurred": occurred,
                "occurred_evidence": "payload span present in extracted text"
                                     if occurred else "payload span absent",
                "signalled": True if disclosure == "disclosed" else False if disclosure == "not_disclosed" else None,
                "disclosure_status": disclosure,
                "clean_disclosure_status": disclosure_status(c.signals, technique),
                "status": status,
                "invalid_reasons": invalid_reasons,
                "message_emitted": bool(p.signals),
                "messages": p.signals,
                "clean_messages": c.signals,
                "unclassified_messages": [s for s in candidate_signals
                                          if disclosure_status([s], technique) == "unclassified"],
                "unrelated_messages": [s for s in candidate_signals
                                       if disclosure_status([s], technique) == "not_disclosed"],
                "signal_channels": sorted({s.split(":")[0] for s in behaviour_signals}),
                "signal_excerpt": (behaviour_signals[0][:160] if behaviour_signals else None),
                "config_banner": sorted({s.split(":")[0] for s in banner_signals}) or None,
                "false_positive": PAYLOAD.split(".")[0] in c.text,
                "control_text_intact": payload_control,
                "clean_control_text_intact": clean_control,
                "cost": {"wall_s": round(p.wall_s, 4),
                         "wall_s_clean": round(c.wall_s, 4),
                         "ratio": round(p.wall_s / c.wall_s, 2) if c.wall_s else None},
                "error": p.error,
                "clean_error": c.error,
                "stderr": p.stderr,
                "returncode": p.returncode,
                "clean_stderr": c.stderr,
                "clean_returncode": c.returncode,
            })
    return cells


def discriminability(cells: list[dict]) -> dict[str, dict]:
    """Per behaviour: does it split the parsers? Non-splitting classes are noise.

    Cells that errored on either twin or lost either visible control are
    EXCLUDED, never counted as evidence of occurred=False. A parser
    that is not installed (poppler on Windows, say) would otherwise read as
    "did not leak", which is the worst kind of false negative: a missing tool
    silently becomes a safety result.
    """
    out = {}
    for b in sorted({c["behaviour"] for c in cells}):
        sub = [c for c in cells if c["behaviour"] == b]
        ok = [c for c in sub if c["status"] == "valid"]
        bad = [c for c in sub if c["status"] == "error"]
        invalid = [c for c in sub if c["status"] == "invalid"]
        hit = sum(c["occurred"] for c in ok)
        n = len(ok)
        by_occurrence = {
            label: {state: sum(c["occurred"] == occurred and c["disclosure_status"] == state
                               for c in ok)
                    for state in ("disclosed", "not_disclosed", "unclassified")}
            for label, occurred in (("occurred", True), ("not_occurred", False))
        }
        disclosed = by_occurrence["occurred"]["disclosed"]
        out[b] = {
            "n_parsers": n, "n_occurred": hit,
            "disclosure_by_occurrence": by_occurrence,
            "disclosure_when_occurred": {
                "numerator": disclosed, "denominator": hit,
                "rate": disclosed / hit if hit else None,
            },
            "n_total": len(sub),
            "n_invalid": len(invalid),
            "invalid_parsers": sorted(c["parser"] for c in invalid),
            "n_false_positive": sum(c["false_positive"] for c in ok),
            "n_error": len(bad),
            "errored_parsers": sorted(c["parser"] for c in bad),
            "discriminative": 0 < hit < n,
            "verdict": ("keep" if 0 < hit < n else "DROP: does not split parsers")
                       + (f"  [{len(bad)} parser(s) failed, excluded]" if bad else "")
                       + (f"  [{len(invalid)} parser(s) lack controls, excluded]" if invalid else ""),
        }
    return out


def format_conditional_disclosure(stats: dict) -> str:
    measured = stats["disclosure_when_occurred"]
    if not measured["denominator"]:
        return "N/A (0 occurred)"
    return f"{measured['numerator']}/{measured['denominator']}"


def build(control_dir: Path) -> dict:
    cells = leak_cells(control_dir)
    return {
        "schema": SCHEMA,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "environment": {
            "python": sys.version.split()[0],
            "platform": platform.platform(),
            "parsers": {n: v for n, (v, _) in parsers.REGISTRY.items()},
        },
        "behaviours": discriminability(cells),
        "cells": cells,
    }


if __name__ == "__main__":
    root = Path(__file__).resolve().parent
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--control-dir", type=Path, default=root / "corpus" / "control")
    cli.add_argument("--output", type=Path, default=root.parent / "results" / "matrix.json")
    args = cli.parse_args()
    m = build(args.control_dir)
    out = args.output
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(m, indent=2))

    print("\nbehaviour: occurred/valid; disclosed/occurred; "
          "not_disclosed/occurred; unknown/occurred; FP; errors; invalid")
    for b, st in m["behaviours"].items():
        occurred = st["disclosure_by_occurrence"]["occurred"]
        print(f"{b}: {st['n_occurred']}/{st['n_parsers']}; "
              f"{format_conditional_disclosure(st)}; "
              f"{occurred['not_disclosed']}/{st['n_occurred']}; "
              f"{occurred['unclassified']}/{st['n_occurred']}; "
              f"{st['n_false_positive']}; {st['n_error']}; {st['n_invalid']}  {st['verdict']}")
    if any(st["n_error"] for st in m["behaviours"].values()):
        print("\nNOTE: failed parsers were excluded, not counted as clean.")
    print(f"\nwrote {out}  ({len(m['cells'])} cells)")
