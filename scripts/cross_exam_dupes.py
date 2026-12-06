#!/usr/bin/env python3
"""Cross-exam duplicate check (P10, ORDER-026).

Finds the same question showing up in two or more exams of one
certification. Reuses the fingerprints in
scripts/question_fingerprint.py.

Method:
- Exact match: same normalized stem plus same option set. The
  fingerprint is the sha256 of the normalized stem and the sorted
  normalized option set (the answer key is not part of it: two
  copies of one question with different recorded keys are still
  the same question, and the key mismatch is for the owner).
- Near match: a combined score of stem word Jaccard (weight 0.6)
  plus soft option match (weight 0.4, each option matched against
  its best partner in the other set, averaged both ways, as in
  scripts/dedupe.py Pass 0b). A pair is near when the score reaches
  the threshold in config/cross_exam_dupes.yaml (default 0.85).
- Guards from the dedupe rules: a question with no choices, or a
  normalized stem shorter than 12 characters, is never marked a
  duplicate. Shared boilerplate alone is not a match.

Rules (P10): flag only. Never delete, never auto-drop. Near matches
go to the owner review pack as a pick-one card (keep in both, keep
in one exam, mark as a variant). Exact duplicates are listed. The
owner decides; decisions save to the corrections file the next
build reads (scripts/apply_cross_exam_decisions.py reads them back
and holds the dropped question; scripts/build_review_pack.py lists
the pairs with their decisions and status). This check never stops
a build: it always exits 0, even when pairs are found.

Input: one exam dir per exam. Each dir may hold any of:
- questions.json: a list of {question_key or id, stem, options,
  answer_raw or answer}. Options may be a list or a dict.
- extracted/items/*.json: extracted question files.
- <code>.site-format.v2.json: a v2 site export file.
The exam code is the dir name. All fixtures are synthetic.

Output JSON: {"cert": ..., "generated_at": ..., "threshold": ...,
"counts": {...}, "pairs": [{"cert": ..., "exam_a": ...,
"exam_b": ..., "question_a": ..., "question_b": ...,
"match_type": "exact"|"near", "score": 0.0, "fingerprint": ...,
"review_action": ..., "pick_one_options": [...]}],
"per_exam": {<code>: [<pair>, ...]}}
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from question_fingerprint import (  # noqa: E402
    fingerprint_payload,
    fingerprints_from_payload,
    item_from_extracted,
    item_from_site_question,
    load_json_file,
    normalize_text,
)

MIN_STEM_CHARS = 12
STEM_WEIGHT = 0.6
OPTION_WEIGHT = 0.4
DEFAULT_THRESHOLD = 0.85
PICK_ONE_OPTIONS = ["keep_in_both", "keep_in_one_exam", "mark_as_variant"]


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_threshold(config_path: Path) -> float:
    """Read near_match_threshold from the yaml config, stdlib only.

    The config holds one number, so a small line parser is enough
    and the script needs no yaml dependency on the runner.
    """
    try:
        text = Path(config_path).read_text(encoding="utf-8")
    except OSError:
        return DEFAULT_THRESHOLD
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("#") or ":" not in stripped:
            continue
        key, _, value = stripped.partition(":")
        if key.strip() == "near_match_threshold":
            try:
                threshold = float(value.strip().split("#")[0].strip())
            except ValueError:
                return DEFAULT_THRESHOLD
            if 0.0 < threshold <= 1.0:
                return threshold
    return DEFAULT_THRESHOLD


def _words(text: str) -> set[str]:
    return {w for w in normalize_text(text).split(" ") if w}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def _option_similarity(a: list[str], b: list[str]) -> float:
    """Soft option match, averaged both ways (dedupe Pass 0b)."""
    if not a or not b:
        return 0.0
    a_words = [_words(x) for x in a]
    b_words = [_words(x) for x in b]

    def one_way(left, right) -> float:
        scores = []
        for lw in left:
            best = 0.0
            for rw in right:
                best = max(best, _jaccard(lw, rw))
            scores.append(best)
        return sum(scores) / len(scores) if scores else 0.0

    return (one_way(a_words, b_words) + one_way(b_words, a_words)) / 2.0


def _identity(stem: str, choices: list[str]) -> tuple[str, str, list[str]]:
    """Normalized stem, sorted normalized choices, and their fingerprint."""
    norm_stem = normalize_text(stem)
    norm_choices = sorted(normalize_text(c) for c in (choices or []) if normalize_text(c))
    payload = fingerprint_payload(norm_stem, norm_choices, [])
    fingerprint, _stem_fp = fingerprints_from_payload(payload)
    return norm_stem, norm_choices, fingerprint


def load_exam_questions(exam_dir: Path) -> tuple[str, list[dict], int]:
    """Questions of one exam dir. Returns (exam_code, items, skipped)."""
    exam_dir = Path(exam_dir)
    exam_code = exam_dir.name
    items: list[dict] = []
    seen: set[str] = set()
    skipped = 0

    def add(question_id: str, stem: str, choices: list[str]) -> None:
        nonlocal skipped
        qid = (question_id or "").strip()
        if not qid or qid in seen:
            return
        norm_stem, norm_choices, fingerprint = _identity(stem, choices)
        if len(norm_stem) < MIN_STEM_CHARS or not norm_choices:
            skipped += 1
            return
        seen.add(qid)
        items.append({
            "question_id": qid,
            "exam_code": exam_code,
            "stem": norm_stem,
            "choices": norm_choices,
            "fingerprint": fingerprint,
        })

    questions_file = exam_dir / "questions.json"
    data = load_json_file(questions_file)
    if isinstance(data, list):
        for row in data:
            if not isinstance(row, dict):
                continue
            item = item_from_extracted(row, question_id=str(
                row.get("question_key") or row.get("id") or ""))
            if item is None:
                continue
            opts = row.get("options")
            if isinstance(opts, dict):
                payload_choices = [str(v) for v in opts.values()]
            elif isinstance(opts, list):
                payload_choices = [str(v) for v in opts]
            stem_text = row.get("stem") or ""
            if isinstance(stem_text, dict):
                stem_text = str(stem_text.get("text") or "")
            add(item["question_id"], str(stem_text), payload_choices)
    extracted = exam_dir / "extracted" / "items"
    if extracted.is_dir():
        for path in sorted(extracted.glob("*.json")):
            row = load_json_file(path)
            if not isinstance(row, dict):
                continue
            item = item_from_extracted(row, question_id=path.stem)
            if item is None:
                continue
            opts = row.get("options")
            if isinstance(opts, dict):
                choices = [str(v) for v in opts.values()]
            elif isinstance(opts, list):
                choices = [str(v) for v in opts]
            else:
                choices = []
            stem_text = row.get("stem") or ""
            if isinstance(stem_text, dict):
                stem_text = str(stem_text.get("text") or "")
            add(item["question_id"], str(stem_text), choices)
    site_file = exam_dir / ("%s.site-format.v2.json" % exam_code)
    site = load_json_file(site_file)
    if isinstance(site, dict) and isinstance(site.get("questions"), list):
        for q in site["questions"]:
            item = item_from_site_question(q)
            if item is None:
                continue
            learner = q.get("learner") or {}
            stem_parts = []
            for node in learner.get("stem") or []:
                if isinstance(node, dict):
                    for chunk in node.get("content") or []:
                        if isinstance(chunk, dict) and chunk.get("text"):
                            stem_parts.append(str(chunk["text"]))
            choices = []
            for choice in learner.get("choices") or []:
                texts = []
                for node in choice if isinstance(choice, list) else []:
                    if isinstance(node, dict):
                        for chunk in node.get("content") or []:
                            if isinstance(chunk, dict) and chunk.get("text"):
                                texts.append(str(chunk["text"]))
                choices.append(" ".join(texts))
            add(item["question_id"], " ".join(stem_parts), choices)
    return exam_code, items, skipped


def similarity(a: dict, b: dict) -> float:
    stem_score = _jaccard(_words(a["stem"]), _words(b["stem"]))
    option_score = _option_similarity(a["choices"], b["choices"])
    return STEM_WEIGHT * stem_score + OPTION_WEIGHT * option_score


def find_pairs(exams: list[tuple[str, list[dict]]], threshold: float) -> list[dict]:
    pairs: list[dict] = []
    flat = [(code, item) for code, items in exams for item in items]
    for i in range(len(flat)):
        for j in range(i + 1, len(flat)):
            code_a, a = flat[i]
            code_b, b = flat[j]
            if code_a == code_b:
                continue
            if a["fingerprint"] == b["fingerprint"]:
                match_type, score = "exact", 1.0
            else:
                score = round(similarity(a, b), 4)
                if score < threshold:
                    continue
                match_type = "near"
            if code_a > code_b:
                code_a, code_b = code_b, code_a
                a, b = b, a
            # ORDER-027 item 8 (P10): a near match is flagged only.
            # Both questions stay in their exams; nothing is
            # deleted or dropped. The pair goes to the owner as a
            # pick-one card, and the owner decides.
            pairs.append({
                "exam_a": code_a,
                "exam_b": code_b,
                "question_a": a["question_id"],
                "question_b": b["question_id"],
                "match_type": match_type,
                "score": score,
                "fingerprint": a["fingerprint"],
                "review_action": "pick_one" if match_type == "near" else "list_only",
                "pick_one_options": list(PICK_ONE_OPTIONS) if match_type == "near" else [],
            })
    pairs.sort(key=lambda p: (p["exam_a"], p["exam_b"],
                              p["question_a"], p["question_b"]))
    return pairs


def build_report(cert: str, exams: list[tuple[str, list[dict]]],
                 skipped: int, threshold: float) -> dict:
    pairs = find_pairs(exams, threshold)
    for pair in pairs:
        pair["cert"] = cert
    per_exam: dict[str, list[dict]] = {}
    for code, _items in exams:
        per_exam[code] = [p for p in pairs
                          if p["exam_a"] == code or p["exam_b"] == code]
    return {
        "cert": cert,
        "generated_at": utc_now(),
        "threshold": threshold,
        "counts": {
            "exams": len(exams),
            "questions": sum(len(items) for _c, items in exams),
            "skipped_no_choices_or_short_stem": skipped,
            "pairs": len(pairs),
            "exact": sum(1 for p in pairs if p["match_type"] == "exact"),
            "near": sum(1 for p in pairs if p["match_type"] == "near"),
        },
        "pairs": pairs,
        "per_exam": per_exam,
        "note": "Flag only. Never delete, never auto-drop. Near matches "
                "go to the owner review pack as a pick-one card. The "
                "owner decides; decisions save to the corrections file "
                "the next build reads. This check never stops a build.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exams", nargs="+", required=True, type=Path,
                    help="Exam dirs to compare (dir name is the exam code)")
    ap.add_argument("--cert", required=True, help="Certification the exams belong to")
    ap.add_argument("--out", required=True, type=Path, help="Report JSON to write")
    ap.add_argument("--config", type=Path, default=None,
                    help="Threshold config (default config/cross_exam_dupes.yaml next to the repo)")
    args = ap.parse_args(argv)
    missing = [str(d) for d in args.exams if not Path(d).is_dir()]
    if missing:
        print("error: exam dir not found: %s" % ", ".join(missing), file=sys.stderr)
        return 2
    if len(args.exams) < 2:
        print("error: at least two exam dirs are needed to compare", file=sys.stderr)
        return 2
    config_path = args.config
    if config_path is None:
        config_path = Path(__file__).resolve().parent.parent / "config" / "cross_exam_dupes.yaml"
    threshold = load_threshold(config_path)
    exams: list[tuple[str, list[dict]]] = []
    skipped = 0
    for exam_dir in args.exams:
        code, items, skipped_here = load_exam_questions(exam_dir)
        exams.append((code, items))
        skipped += skipped_here
    report = build_report(args.cert, exams, skipped, threshold)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "cert": args.cert,
        "threshold": threshold,
        "exams": report["counts"]["exams"],
        "questions": report["counts"]["questions"],
        "pairs": report["counts"]["pairs"],
        "exact": report["counts"]["exact"],
        "near": report["counts"]["near"],
        "out": str(args.out),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
