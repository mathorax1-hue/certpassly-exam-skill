#!/usr/bin/env python3
"""P39 explanation fact check (ORDER-026 item 13, FULL-PLAN 22.14).

Before release, a second pass checks every explanation against its
cited official source. This script reads each explanation and its
cited receipt (the official source quote) and checks that every fact
in the explanation is stated in the cited official source.

The check is deterministic and uses no AI and no guessing. Each
sentence of the explanation is split into key terms (words of four
or more letters, common filler words removed). A sentence passes
only when every key term appears in the receipt quote. A sentence
with a key term missing from the quote is a mismatch: the fact in
that sentence is not stated in the cited official source.

A mismatch holds the item with reason explanation_fact_mismatch
and sends it to the review queue. A match passes. This script never
changes an explanation by itself. A hold never stops other items:
every explanation in the input is checked and reported.

Input: --explanations <json> holds a list of records, each with
"question_id" and "text". --receipts <json> holds either a list of
records, each with "question_id" and "quote", or an object keyed by
question_id with a "quote" value. An explanation with no receipt
is held with reason explanation_receipt_missing.

Output: a JSON report with the checked count, the pass count, and
the held items with reasons. Exit 0 when every checked explanation
passes, 1 when the report was written but some items are held, 2
on a real error (missing input, bad JSON).

No question text, no answer keys, no real receipts and no secrets
in this script or its tests. Standard library only. No network.
No AI. Synthetic fixtures only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HOLD_MISMATCH = "explanation_fact_mismatch"
HOLD_NO_RECEIPT = "explanation_receipt_missing"

STOPWORDS = {
    "about", "above", "after", "again", "against", "because", "before",
    "being", "below", "between", "both", "during", "from", "into",
    "over", "such", "than", "that", "their", "them", "then", "there",
    "these", "they", "this", "those", "through", "under", "upon",
    "what", "when", "where", "which", "while", "will", "with", "within",
    "without", "your", "have", "been", "were", "also",
}

WORD_RE = re.compile(r"[a-z0-9]+")
SENTENCE_RE = re.compile(r"[^.!?]+[.!?]?")


def key_terms(sentence: str) -> list[str]:
    """Key terms of one sentence: words of four or more letters."""
    terms = []
    for word in WORD_RE.findall(sentence.lower()):
        if len(word) < 4:
            continue
        if word in STOPWORDS:
            continue
        if word not in terms:
            terms.append(word)
    return terms


def split_sentences(text: str) -> list[str]:
    """Split explanation text into sentences, dropping empty parts."""
    return [s.strip() for s in SENTENCE_RE.findall(text) if s.strip()]


def check_sentence(sentence: str, quote_words: set[str]) -> list[str]:
    """Return the key terms of one sentence missing from the quote."""
    return [t for t in key_terms(sentence) if t not in quote_words]


def check_explanation(question_id: str, text: str, quote: str | None) -> dict:
    """Check one explanation against its cited receipt quote."""
    if quote is None:
        return {
            "question_id": question_id,
            "passed": False,
            "reason": HOLD_NO_RECEIPT,
            "detail": "No receipt quote was cited for this explanation.",
            "mismatched_sentences": [],
        }
    quote_words = set(WORD_RE.findall(quote.lower()))
    mismatched = []
    for sentence in split_sentences(text):
        missing = check_sentence(sentence, quote_words)
        if missing:
            mismatched.append(
                {"sentence": sentence, "missing_terms": missing}
            )
    if mismatched:
        return {
            "question_id": question_id,
            "passed": False,
            "reason": HOLD_MISMATCH,
            "detail": (
                "One or more facts in the explanation are not stated "
                "in the cited official source."
            ),
            "mismatched_sentences": mismatched,
        }
    return {
        "question_id": question_id,
        "passed": True,
        "reason": "",
        "detail": "Every fact in the explanation is stated in the cited source.",
        "mismatched_sentences": [],
    }


def load_receipts(path: Path) -> dict[str, str]:
    """Load receipts as a question_id to quote map."""
    data = json.loads(path.read_text(encoding="utf-8"))
    receipts: dict[str, str] = {}
    if isinstance(data, dict):
        for question_id, entry in data.items():
            if isinstance(entry, dict):
                receipts[question_id] = entry.get("quote", "")
            else:
                receipts[question_id] = str(entry)
    elif isinstance(data, list):
        for entry in data:
            receipts[entry["question_id"]] = entry.get("quote", "")
    else:
        raise ValueError("Receipts file must hold a list or an object.")
    return receipts


def load_explanations(path: Path) -> list[dict]:
    """Load the explanation records to check."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return [data]
    if isinstance(data, list):
        return data
    raise ValueError("Explanations file must hold a list or one record.")


def check_all(explanations: list[dict], receipts: dict[str, str]) -> dict:
    """Check every explanation. A hold never stops the other items."""
    results = []
    held = []
    for record in explanations:
        question_id = record["question_id"]
        verdict = check_explanation(
            question_id, record["text"], receipts.get(question_id)
        )
        results.append(verdict)
        if not verdict["passed"]:
            held.append(
                {
                    "question_id": question_id,
                    "reason": verdict["reason"],
                    "detail": verdict["detail"],
                    "mismatched_sentences": verdict["mismatched_sentences"],
                }
            )
    return {
        "checked": len(results),
        "passed": sum(1 for r in results if r["passed"]),
        "held": len(held),
        "held_items": held,
        "results": results,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Check explanations against their cited official sources."
    )
    parser.add_argument("--explanations", required=True,
                        help="JSON file with explanation records.")
    parser.add_argument("--receipts", required=True,
                        help="JSON file with receipt quotes.")
    parser.add_argument("--out", required=True,
                        help="Path to write the JSON report.")
    args = parser.parse_args(argv)

    explanations_path = Path(args.explanations)
    receipts_path = Path(args.receipts)
    out_path = Path(args.out)
    if not explanations_path.is_file():
        print(f"Explanations file not found: {explanations_path}", file=sys.stderr)
        return 2
    if not receipts_path.is_file():
        print(f"Receipts file not found: {receipts_path}", file=sys.stderr)
        return 2
    try:
        explanations = load_explanations(explanations_path)
        receipts = load_receipts(receipts_path)
    except (ValueError, KeyError, TypeError) as exc:
        print(f"Bad input JSON: {exc}", file=sys.stderr)
        return 2

    report = check_all(explanations, receipts)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )
    print(
        f"Checked {report['checked']}, passed {report['passed']}, "
        f"held {report['held']}."
    )
    return 0 if report["held"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
