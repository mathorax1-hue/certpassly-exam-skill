#!/usr/bin/env python3
"""Question rights check (P30).

Compare each question (stem plus options) against a list of known
public dump texts and score how similar they are. Above the
threshold in config/rights_check.yaml the item is flagged for the
owner. This is a flag only: it never deletes, never drops, and
never changes a key. Every question stays in the build, flagged
or not.

The dump list holds synthetic dump-like texts in tests, never real
dump text and never real exam content.

Similarity is the higher of word-set Jaccard and a sequence ratio
on the normalized text, so a near copy still scores high when a
few words are reordered or changed.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

WORD_RE = re.compile(r"[a-z0-9]+")


def normalize(text):
    """Lowercase words only, so case and punctuation do not matter."""
    return WORD_RE.findall(str(text or "").lower())


def similarity(left, right):
    """Similarity of two texts, from 0 to 1."""
    left_words = normalize(left)
    right_words = normalize(right)
    if not left_words or not right_words:
        return 0.0
    left_set = set(left_words)
    right_set = set(right_words)
    union = left_set | right_set
    jaccard = len(left_set & right_set) / len(union) if union else 0.0
    ratio = difflib.SequenceMatcher(
        None, " ".join(left_words), " ".join(right_words)).ratio()
    return max(jaccard, ratio)


def question_text(question):
    """Stem plus options, as one text."""
    parts = [str(question.get("stem") or "")]
    for option in question.get("options") or []:
        parts.append(str(option))
    return " ".join(parts)


def load_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def load_threshold(path):
    """Read similarity_threshold from config/rights_check.yaml.

    A small strict reader for the flat subset of YAML this config
    uses: one key per line, full-line comments, a plain number.
    Anything else fails loudly instead of being misread.
    """
    text = Path(path).read_text(encoding="utf-8")
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValueError(
                "config %s: no key on line %r" % (path, raw_line))
        key, _, value = line.partition(":")
        if key.strip() == "similarity_threshold":
            try:
                threshold = float(value.strip())
            except ValueError:
                raise ValueError(
                    "config %s: similarity_threshold must be a number"
                    % path)
            if not 0.0 <= threshold <= 1.0:
                raise ValueError(
                    "config %s: similarity_threshold must be 0 to 1"
                    % path)
            return threshold
    raise ValueError(
        "config %s: similarity_threshold missing" % path)


def check_questions(questions, dump_texts, threshold):
    """Score every question against every dump text.

    Returns a report. Flagged items keep in_build true: the flag
    never removes an item from the build.
    """
    flagged = []
    scored = []
    for question in questions:
        qid = str(question.get("id") or question.get("question_id") or "")
        text = question_text(question)
        best_score = 0.0
        best_index = -1
        for index, dump_text in enumerate(dump_texts):
            score = similarity(text, dump_text)
            if score > best_score:
                best_score = score
                best_index = index
        row = {"id": qid, "score": round(best_score, 4),
               "best_match_index": best_index,
               "flagged": best_score >= threshold,
               "in_build": True}
        scored.append(row)
        if row["flagged"]:
            flagged.append(row)
    return {
        "threshold": threshold,
        "checked": len(questions),
        "flagged_count": len(flagged),
        "flagged": flagged,
        "scored": scored,
        "deleted": 0,
        "dropped": 0,
        "keys_changed": 0,
        "action": "flag_only",
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--questions", required=True, type=Path,
                    help="JSON list of questions with id, stem, options")
    ap.add_argument("--dump-list", required=True, type=Path,
                    help="JSON list of known public dump texts")
    ap.add_argument("--out", required=True, type=Path,
                    help="report JSON to write")
    ap.add_argument("--config", type=Path, default=None,
                    help="config/rights_check.yaml (default: next to the skill)")
    args = ap.parse_args(argv)
    config_path = args.config
    if config_path is None:
        config_path = (Path(__file__).resolve().parent.parent
                       / "config" / "rights_check.yaml")
    try:
        threshold = load_threshold(config_path)
    except (OSError, ValueError) as exc:
        print("ERROR: cannot load config %s: %s" % (config_path, exc),
              file=sys.stderr)
        return 1
    questions = load_json(args.questions)
    if isinstance(questions, dict):
        questions = questions.get("questions") or []
    if not isinstance(questions, list):
        print("ERROR: questions file must hold a list", file=sys.stderr)
        return 1
    dump_list = load_json(args.dump_list)
    if isinstance(dump_list, dict):
        dump_list = dump_list.get("dumps") or dump_list.get("dump_texts") or []
    if not isinstance(dump_list, list):
        print("ERROR: dump list file must hold a list", file=sys.stderr)
        return 1
    report = check_questions(questions, [str(t) for t in dump_list],
                             threshold)
    args.out.write_text(json.dumps(report, indent=2) + "\n",
                        encoding="utf-8")
    print(json.dumps({"threshold": report["threshold"],
                      "checked": report["checked"],
                      "flagged_count": report["flagged_count"],
                      "flagged_ids": [row["id"] for row in report["flagged"]],
                      "deleted": 0, "dropped": 0, "keys_changed": 0},
                     indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
