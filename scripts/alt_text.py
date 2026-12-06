#!/usr/bin/env python3
"""P35 alt text for question images (ORDER-026 item 13, FULL-PLAN 22.9).

Each question image gets alt text written from the image itself plus
the question stem and options. The alt text describes what the image
shows and never states a fact that is not in the image or the
question. It never names or hints the answer. It is reviewed like any
other authored text (writing rules, P18 style check).

This script does not do vision itself. The image description comes
from a fixture description file next to the image, named
<image>.desc.json, holding {"description": "..."}. It may also hold a
"draft_alt_text" field: a draft to check instead of composing one.
Without a draft, the script composes the alt text from the
description plus the question stem.

Checks:
  P35-INVENTED   every content word in the alt text comes from the
                 image description or the question (stem plus
                 options), apart from a small framing word list.
  P35-ANSWER     the alt text never names the correct option, by
                 label ("Option B", "(B)") or by its full text.
  P18-SENTENCE, P18-TEMPLATE, P18-DASH, P18-EMOJI, P18-LENGTH
                 the P18 style rules from
                 scripts/check_explanation_style.py, applied to the
                 alt text as authored text.

Question fixture (JSON):
  {"question_id": "ACM-100-q001", "stem": "...",
   "options": [{"label": "A", "text": "..."}, {"label": "B", "text": "..."}],
   "key": "B"}

CLI: exit 0 when the alt text passes every check, 1 when the report
was written but a check failed, 2 on a real error (missing file, bad
JSON, no description file). A failure is a hold with a reason, never
a silent drop and never an auto-fix.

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
    from check_explanation_style import (
        BANNED, DASH_RE, EMOJI_RE, TEMPLATE_PHRASES,
        _sentences, _words,
        MAX_AVERAGE_WORDS, MAX_SENTENCE_WORDS, MAX_WRITER_WORDS,
    )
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
    TEMPLATE_PHRASES = (
        "is the best answer", "is the best option", "is the best choice",
        "is the right answer because it is the best",
        "is the right answer because it is correct",
        "as mentioned above", "as stated above", "in conclusion",
        "to sum up", "in summary",
    )
    DASH_RE = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
    EMOJI_RE = re.compile(
        "[\U0001F000-\U0001FAFF\U00002700-\U000027BF\U00002600-\U000026FF\U0000FE0F]"
    )
    MAX_SENTENCE_WORDS = 25
    MAX_AVERAGE_WORDS = 20
    MAX_WRITER_WORDS = 120

    def _words(text: str) -> list[str]:
        return re.findall(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)?", text)

    def _sentences(text: str) -> list[str]:
        return [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip())
                if p.strip()]

# Words that carry no fact: they may appear in alt text even when they
# are not in the description or the question.
STOPWORDS = frozenset("""
a an the and or of to in on for with by at from as is are was were be been
being it its this that these those which who what when where how why do does
did can could should would will shall may might must not no yes if then than
so such each every all any some more most other another one two three four
five first second third next then also only just very really about into over
under between through after before during without within per via
""".split())

# Framing words the composer adds around the description and the stem.
FRAMING = frozenset("""
diagram image figure chart table depicts shows show shown displays
illustration picture question asks ask below above option answer
""".split())


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _content_words(text: str) -> set[str]:
    return {w.lower() for w in _words(text)
            if w.lower() not in STOPWORDS and w.lower() not in FRAMING}


def _load_json(path: Path, what: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {what}: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"bad JSON in {what}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{what} must hold one JSON object")
    return data


def _option_texts(question: dict) -> list[dict]:
    options = question.get("options") or []
    if not isinstance(options, list):
        raise ValueError("question options must be a list")
    out = []
    for opt in options:
        if isinstance(opt, dict):
            out.append({"label": str(opt.get("label") or ""),
                        "text": str(opt.get("text") or "")})
    return out


def compose_alt_text(description: str, stem: str) -> str:
    """Compose alt text from the description plus the question stem."""
    text = description.strip()
    if stem.strip():
        text = f"{text} The question asks: {stem.strip()}"
    return text


def check_alt_text(alt_text: str, description: str, question: dict) -> dict:
    """Check alt text. Returns the verdict dict."""
    question_id = str(question.get("question_id") or "").strip() or "unknown"
    stem = str(question.get("stem") or "")
    options = _option_texts(question)
    key = str(question.get("key") or "").strip()
    failed: list[str] = []
    rules: list[str] = []

    # P35-INVENTED: every content word comes from the description or
    # the question (stem plus options).
    source_words = _content_words(description + " " + stem + " " +
                                  " ".join(o["text"] for o in options))
    invented = sorted(set(_content_words(alt_text)) - source_words)
    if invented:
        failed.append(
            "P35-INVENTED: words with no source in the image or the "
            "question: " + ", ".join(invented))
    else:
        rules.append("P35-INVENTED")

    # P35-ANSWER: never name the correct option, by label or by text.
    correct = [o for o in options if o["label"] == key]
    hint = ""
    if key and correct:
        lowered = _norm(alt_text)
        if re.search(rf"\boption\s+{re.escape(key.lower())}\b", lowered):
            hint = f"names correct option {key}"
        elif re.search(rf"\({re.escape(key.lower())}\)", lowered):
            hint = f"names correct option {key}"
        else:
            text = _norm(correct[0]["text"])
            if text and text in lowered:
                hint = f"names the correct option text: {text}"
    if hint:
        failed.append(f"P35-ANSWER: alt text hints the answer: {hint}")
    else:
        rules.append("P35-ANSWER")

    # P18 style rules, shared with check_explanation_style.py.
    sentences = _sentences(alt_text)
    sentence_words = [_words(s) for s in sentences]
    over = [(s, len(w)) for s, w in zip(sentences, sentence_words)
            if len(w) > MAX_SENTENCE_WORDS]
    sentence_bad = False
    for s, n in over:
        failed.append(
            f"P18-SENTENCE: sentence of {n} words exceeds "
            f"{MAX_SENTENCE_WORDS}: {s[:80]}")
        sentence_bad = True
    avg = (sum(len(w) for w in sentence_words) / len(sentence_words)
           if sentence_words else 0.0)
    if sentences and avg > MAX_AVERAGE_WORDS:
        failed.append(
            f"P18-SENTENCE: average sentence length {avg:.1f} "
            f"exceeds {MAX_AVERAGE_WORDS} words")
        sentence_bad = True
    if not sentences:
        failed.append("P18-SENTENCE: no sentences found")
        sentence_bad = True
    if not sentence_bad:
        rules.append("P18-SENTENCE")

    lowered = _norm(alt_text)
    found = [p for p in list(TEMPLATE_PHRASES) + list(BANNED)
             if p.lower() in lowered]
    if found:
        failed.append("P18-TEMPLATE: banned template phrase present: "
                      + ", ".join(sorted(set(found))))
    else:
        rules.append("P18-TEMPLATE")

    found_dash = sorted(set(DASH_RE.findall(alt_text)))
    if found_dash:
        failed.append(
            "P18-DASH: dash character present: "
            + ", ".join(f"U+{ord(c):04X}" for c in found_dash))
    else:
        rules.append("P18-DASH")

    found_emoji = sorted(set(EMOJI_RE.findall(alt_text)))
    if found_emoji:
        failed.append(
            "P18-EMOJI: emoji or dingbat present: "
            + ", ".join(f"U+{ord(c):04X}" for c in found_emoji))
    else:
        rules.append("P18-EMOJI")

    writer_words = len(_words(alt_text))
    if writer_words > MAX_WRITER_WORDS:
        failed.append(
            f"P18-LENGTH: alt text is {writer_words} words, "
            f"over {MAX_WRITER_WORDS}")
    else:
        rules.append("P18-LENGTH")

    return {
        "question_id": question_id,
        "passed": not failed,
        "failed_rules": sorted({f.split(":")[0] for f in failed}),
        "reasons": failed,
        "passed_rules": sorted(rules),
    }


def process(image_path: Path, question_path: Path) -> dict:
    """Build and check the alt text. Returns the output record."""
    question = _load_json(question_path, "question")
    desc_path = Path(str(image_path) + ".desc.json")
    if not desc_path.is_file():
        raise ValueError(
            f"no image description file: {desc_path} "
            "(this script does not do vision itself)")
    desc = _load_json(desc_path, "image description")
    description = str(desc.get("description") or "").strip()
    if not description:
        raise ValueError("image description file has no description")
    draft = str(desc.get("draft_alt_text") or "").strip()
    if draft:
        alt_text = draft
        source = "draft"
    else:
        alt_text = compose_alt_text(description, str(question.get("stem") or ""))
        source = "composed"
    verdict = check_alt_text(alt_text, description, question)
    return {
        "rule": "p35",
        "question_id": verdict["question_id"],
        "image": image_path.name,
        "alt_text": alt_text,
        "source": source,
        "passed": verdict["passed"],
        "failed_rules": verdict["failed_rules"],
        "reasons": verdict["reasons"],
        "passed_rules": verdict["passed_rules"],
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--image", type=Path, required=True,
                    help="question image file; description comes from "
                    "<image>.desc.json")
    ap.add_argument("--question", type=Path, required=True,
                    help="question JSON with stem, options and key")
    ap.add_argument("--out", type=Path, required=True,
                    help="where to write the alt text JSON")
    args = ap.parse_args(argv)
    if not args.image.is_file():
        print(f"ERROR: image not found: {args.image}", file=sys.stderr)
        return 2
    if not args.question.is_file():
        print(f"ERROR: question not found: {args.question}", file=sys.stderr)
        return 2
    try:
        record = process(args.image, args.question)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if record["passed"]:
        print(f"alt text passed ({args.image.name}): {record['alt_text']}")
        return 0
    print(f"alt text FAILED ({args.image.name}): "
          + ", ".join(record["failed_rules"]))
    for reason in record["reasons"]:
        print(f"  - {reason}")
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
