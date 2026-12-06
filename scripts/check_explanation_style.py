#!/usr/bin/env python3
"""P18 explanation style check (ORDER-025 item 3, FULL-PLAN 21.8).

Every explanation follows the CertPassly writing guideline (FULL-PLAN
sections 7 and 17) and the owner writing brief: expert content, simple
professional English, short sentences with one meaning each, first
person and confident, no templated content, every fact grounded in
official sources with a receipt id, why the right answer is right and
why each wrong option is wrong, never inventing a fact. There is no
budget limit on explanation writing; this script checks style only and
never caps how many explanations are written.

Checks, one per explanation record (a JSON file with a "body" field
holding the explanation prose plus its official quote, a "receipt_id",
and an "explanation" object naming the correct and wrong options):

  P18-SENTENCE  Each sentence in the body, official quotes excluded,
                is 25 words or fewer, and the average is 20 or fewer
                (WR-MC-1 applied to the explanation).
  P18-TEMPLATE  No banned template phrase and no WR-MC-5 banned
                string. A template phrase is a generic reason that
                says nothing about this question ("is the best
                answer", "in conclusion").
  P18-DASH      No typographic dash (em, en, figure, horizontal bar,
                minus sign). A plain ASCII hyphen is allowed (WR-MC-3).
  P18-EMOJI     No emoji or dingbat (WR-MC-4).
  P18-RECEIPT   A receipt id is present (receipt_id, or the first
                additional_receipts entry). An explanation with no
                receipt is not grounded in an official source.
  P18-COVERAGE  The body names the correct option and each wrong
                option, by label ("Option B") or by its text, so the
                explanation covers why the right answer is right and
                why each wrong option is wrong.
  P18-QUOTE     At least one official quote in double quotes is in
                the body (WR-MC-10).
  P18-LENGTH    Writer prose, official quotes excluded, is 120 words
                or fewer (WR-MC-10).

Input: one or more --explanations-dir (each *.json file with a "body"
string and a "question_key" is an explanation record; other files are
skipped, not failed) or a single --input JSON file holding one record
or a list of records. Output: a JSON report with the per-record
verdicts. Exit 0 when every checked explanation passes, 1 when the
report was written but some failed, 2 on a real error (missing input,
bad JSON). Under owner rule t436u (skill 0.2.78) a failure is a
flag with a reason, never a hold: the question and key are
verified, only the explanation prose needs a rewrite, so the item
ships flagged for the writer (flag explanation_style_failed).
The runner lists each failed item as flagged, not held, and the
report carries that outcome on every failed item. A failure is
never a silent drop and never an auto-fix.

No question text, no answer keys, no real receipts and no secrets in
this script or its tests. Standard library only. No network. No AI.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
try:
    from check_writing_rules import BANNED, DASH_RE, EMOJI_RE, _sentences, _strip_quoted, _words
except Exception:  # pragma: no cover - the sibling script is in the repo
    BANNED = (
        "innovior", "free update", "free updates", "guaranteed pass",
        "100% pass", "pass guarantee", "real exam questions",
        "actual exam questions", "exact exam questions", "braindump",
        "brain dump", "unlock your potential", "world-class",
        "carefully crafted", "comprehensive suite", "one-stop shop",
        "in today's fast-paced", "delve", "nestled", "tapestry",
        "it's important to note", "furthermore", "moreover",
    )
    DASH_RE = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
    EMOJI_RE = re.compile(
        "[\U0001F000-\U0001FAFF\U00002700-\U000027BF\U00002600-\U000026FF\U0000FE0F]"
    )

    def _words(text: str) -> list[str]:
        return re.findall(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)?", text)

    def _strip_quoted(text: str) -> str:
        return re.sub(r'"[^"]*"', " ", text)

    def _sentences(text: str) -> list[str]:
        return [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip())
                if p.strip()]

# P18 template phrases: generic reasons that say nothing about this
# question, and generic openers or closers. A real explanation names
# the deciding fact for this question instead.
TEMPLATE_PHRASES = (
    "is the best answer",
    "is the best option",
    "is the best choice",
    "is correct because it is the best",
    "is the right answer because it is the best",
    "is the right answer because it is correct",
    "as mentioned above",
    "as stated above",
    "in conclusion",
    "to sum up",
    "in summary",
)

MAX_SENTENCE_WORDS = 25
MAX_AVERAGE_WORDS = 20
MAX_WRITER_WORDS = 120


def _norm_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def _option_named(body: str, label: str, text: str) -> bool:
    """True when the body names one option by label or by its text."""
    if label and re.search(rf"\boption\s+{re.escape(label)}\b", body, re.I):
        return True
    if text and _norm_ws(text) in _norm_ws(body):
        return True
    return False


def _receipt_id(record: dict) -> str:
    rid = str(record.get("receipt_id") or "").strip()
    if rid:
        return rid
    extra = record.get("additional_receipts") or []
    if isinstance(extra, list):
        for entry in extra:
            if isinstance(entry, dict):
                rid = str(entry.get("receipt_id") or "").strip()
                if rid:
                    return rid
    return ""


def _option_list(record: dict) -> tuple[list[dict], list[dict]]:
    """(correct options, wrong options) from the record, any shape."""
    expl = record.get("explanation") or {}
    correct: list[dict] = []
    wrong: list[dict] = []
    if isinstance(expl, dict):
        for key in ("correct_options",):
            for opt in expl.get(key) or []:
                if isinstance(opt, dict):
                    correct.append(opt)
        single = expl.get("correct_option")
        if isinstance(single, dict) and single not in correct:
            correct.append(single)
        for opt in expl.get("wrong_options") or []:
            if isinstance(opt, dict):
                wrong.append(opt)
    if not correct and not wrong:
        # Fall back to the per-option rationales: their keys are the
        # option labels the record covers. A rationale with no body
        # mention is still a coverage miss.
        rationales = record.get("rationales") or {}
        if isinstance(rationales, dict) and rationales:
            for label in sorted(rationales):
                wrong.append({"label": str(label), "text": ""})
    return correct, wrong


def check_record(record: dict) -> dict:
    """Style-check one explanation record. Returns the verdict."""
    key = str(record.get("question_key") or "").strip() or "unknown"
    body = str(record.get("body") or "")
    failed: list[str] = []
    rules: list[str] = []

    # P18-SENTENCE: sentence length, official quotes excluded.
    prose = _strip_quoted(body)
    sentences = _sentences(prose)
    sentence_words = [_words(s) for s in sentences]
    over = [(s, len(w)) for s, w in zip(sentences, sentence_words)
            if len(w) > MAX_SENTENCE_WORDS]
    for s, n in over:
        failed.append(
            f"P18-SENTENCE: sentence of {n} words exceeds "
            f"{MAX_SENTENCE_WORDS}: {s[:80]}")
    avg = (sum(len(w) for w in sentence_words) / len(sentence_words)
           if sentence_words else 0.0)
    if sentences and avg > MAX_AVERAGE_WORDS:
        failed.append(
            f"P18-SENTENCE: average sentence length {avg:.1f} "
            f"exceeds {MAX_AVERAGE_WORDS} words")
    if not sentences:
        failed.append("P18-SENTENCE: no sentences found")
    if not any(f.startswith("P18-SENTENCE") for f in failed):
        rules.append("P18-SENTENCE")

    # P18-TEMPLATE: banned template phrases and WR-MC-5 banned strings.
    lowered = _norm_ws(body)
    template_found: list[str] = []
    for phrase in TEMPLATE_PHRASES:
        if phrase in lowered:
            template_found.append(phrase)
    for phrase in BANNED:
        if phrase.lower() in lowered:
            template_found.append(phrase)
    if template_found:
        failed.append(
            "P18-TEMPLATE: banned template phrase present: "
            + ", ".join(sorted(set(template_found))))
    else:
        rules.append("P18-TEMPLATE")

    # P18-DASH: no typographic dash. A plain ASCII hyphen is allowed.
    found_dash = sorted(set(DASH_RE.findall(body)))
    if found_dash:
        failed.append(
            "P18-DASH: dash character present: "
            + ", ".join(f"U+{ord(c):04X}" for c in found_dash))
    else:
        rules.append("P18-DASH")

    # P18-EMOJI: no emoji or dingbat.
    found_emoji = sorted(set(EMOJI_RE.findall(body)))
    if found_emoji:
        failed.append(
            "P18-EMOJI: emoji or dingbat present: "
            + ", ".join(f"U+{ord(c):04X}" for c in found_emoji))
    else:
        rules.append("P18-EMOJI")

    # P18-RECEIPT: a receipt id grounds the explanation.
    if not _receipt_id(record):
        failed.append("P18-RECEIPT: no receipt id on the explanation")
    else:
        rules.append("P18-RECEIPT")

    # P18-COVERAGE: the body names the correct option and each wrong one.
    correct, wrong = _option_list(record)
    if not correct and not wrong:
        failed.append(
            "P18-COVERAGE: no correct or wrong option data to check "
            "coverage against")
    else:
        missing: list[str] = []
        for opt in correct:
            label = str(opt.get("label") or "")
            text = str(opt.get("text") or "")
            if not _option_named(body, label, text):
                missing.append(f"correct option {label or text}")
        for opt in wrong:
            label = str(opt.get("label") or "")
            text = str(opt.get("text") or "")
            if not _option_named(body, label, text):
                missing.append(f"wrong option {label or text}")
        if missing:
            failed.append(
                "P18-COVERAGE: option not named in the explanation: "
                + ", ".join(missing))
        else:
            rules.append("P18-COVERAGE")

    # P18-QUOTE: an official quote in double quotes is in the body.
    if not re.findall(r'"[^"]+"', body):
        failed.append(
            "P18-QUOTE: no official quote in quotation marks")
    else:
        rules.append("P18-QUOTE")

    # P18-LENGTH: writer prose, quotes excluded, is 120 words or fewer.
    writer_words = len(_words(prose))
    if writer_words > MAX_WRITER_WORDS:
        failed.append(
            f"P18-LENGTH: writer prose is {writer_words} words, "
            f"over {MAX_WRITER_WORDS}")
    else:
        rules.append("P18-LENGTH")

    return {
        "question_key": key,
        "passed": not failed,
        "failed_rules": sorted({f.split(":")[0] for f in failed}),
        "reasons": failed,
        "passed_rules": sorted(rules),
    }


def load_records(dirs: list[Path], input_file: Path | None) -> tuple[list[dict], list[str]]:
    """Load explanation records. Returns (records, skipped file names)."""
    records: list[dict] = []
    skipped: list[str] = []
    if input_file is not None:
        data = json.loads(input_file.read_text(encoding="utf-8"))
        items = data if isinstance(data, list) else [data]
        for item in items:
            if isinstance(item, dict) and isinstance(item.get("body"), str):
                records.append(item)
            else:
                skipped.append(str(input_file))
        return records, skipped
    for d in dirs:
        if not d.is_dir():
            skipped.append(f"{d} (not a directory)")
            continue
        for path in sorted(d.glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                skipped.append(f"{path.name} (unreadable JSON)")
                continue
            if isinstance(data, dict) and isinstance(data.get("body"), str):
                records.append(data)
            else:
                skipped.append(f"{path.name} (not an explanation record)")
    return records, skipped


def check(records: list[dict], exam: str = "") -> dict:
    """Style-check a list of explanation records. Returns the report."""
    checked = [check_record(r) for r in records]
    failed_items = [c for c in checked if not c["passed"]]
    return {
        "rule": "p18",
        "exam": exam,
        # t436u: a style failure is a flag, not a hold. The
        # question and key are verified; only the explanation
        # prose needs a rewrite.
        "t436u_outcome": "ready_with_flag",
        "checked_count": len(checked),
        "passed_count": len(checked) - len(failed_items),
        "failed_count": len(failed_items),
        "passed": sorted(c["question_key"] for c in checked if c["passed"]),
        "failed": [
            {"question_key": c["question_key"],
             "failed_rules": c["failed_rules"],
             "reasons": c["reasons"],
             "flag": "explanation_style_failed",
             "t436u_outcome": "ready_with_flag"}
            for c in failed_items
        ],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--explanations-dir", action="append", type=Path,
                    default=[], help="dir of explanation record JSON files; "
                    "repeatable")
    ap.add_argument("--input", type=Path, default=None,
                    help="a JSON file holding one explanation record or a "
                    "list of them")
    ap.add_argument("--output", type=Path, default=None,
                    help="where to write the JSON report")
    ap.add_argument("--exam", default="",
                    help="exam code for the report")
    args = ap.parse_args(argv)
    if not args.explanations_dir and args.input is None:
        print("ERROR: give --explanations-dir or --input",
              file=sys.stderr)
        return 2
    if args.input is not None and not args.input.is_file():
        print(f"ERROR: input not found: {args.input}", file=sys.stderr)
        return 2
    try:
        records, skipped = load_records(args.explanations_dir, args.input)
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read input: {exc}", file=sys.stderr)
        return 2
    report = check(records, args.exam)
    report["skipped"] = skipped
    # ORDER-027 item 2: print rule codes only, never the reasons.
    # A reason embeds explanation sentence fragments and option
    # text (P18-SENTENCE, P18-COVERAGE), which is exam text. The
    # full reasons stay in the report file (private side).
    for item in report["failed"]:
        print(f"{item['question_key']}: FAIL "
              f"({', '.join(item['failed_rules'])})")
    print(f"status: {'passed' if report['failed_count'] == 0 else 'failed'} "
          f"({report['passed_count']} of {report['checked_count']} "
          f"explanations passed; {len(skipped)} files skipped)")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    return 0 if report["failed_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
