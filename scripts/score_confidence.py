#!/usr/bin/env python3
"""Confidence writer (FULL-PLAN section 4, build order step 2).

Reads questions-index.json plus the ensemble report (and the
fidelity and dedupe reports when given), computes a per-question
confidence score with scripts/ocr_ensemble.py, and writes a
confidence object per question (score, inputs, version) into
questions-index.json ONLY. It never writes the site file.

Hard check: the writer refuses to run when the target looks like a
site-format file (a top-level "exam" object carrying "exam_code"),
when the target path is the site file given with --site-file, or
when the target filename looks like a site file. A refused run
exits non-zero and writes nothing.

Hold bar: the bar lives in config/ensemble.json
(confidence.hold_bar). When the bar is above 0 and a question's
score is below it, the question is marked held with reason
low_confidence in the index. Bar 0 holds nothing.

Signals per question, in order of preference:
  1. --signals: a JSON file mapping question id to signals.
  2. --ensemble-report plus --items-dir: the ensemble report holds
     per-image votes (image sha256, tier1_agreement, tier2_margin,
     model_confidence); the items directory holds one file per
     question with its image sha256, so the writer can join the two.
  3. --fidelity-report: a JSON file mapping question id to
     "pass" or "fail".
  4. --dedupe-report: a JSON file mapping question id to "ok" or
     "held_duplicate".
Source (text_layer, ocr, musi_read) comes from the question's
"source", "key_source" or "key_tier" field when present, else from
--signals, else "ocr" when the question has an ensemble vote, else
"text_layer".

Usage:
  python scripts/score_confidence.py --index <questions-index.json> \
    --ensemble-report <ensemble-report.json> --items-dir <extracted/items> \
    --fidelity-report <fidelity.json> --dedupe-report <dedupe.json> \
    --config config/ensemble.json [--site-file <site.json>]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_ensemble as OE

VERSION = "0.2.32"
SITE_FILENAME_MARKERS = ("site-format",)
SITE_FILENAME_EXACT = ("site.json",)


def is_site_format(data) -> bool:
    """True when the data looks like a site-format file: a top-level
    "exam" object carrying "exam_code". The questions index has no
    "exam" key; it carries exam_code, counts and questions."""
    if not isinstance(data, dict):
        return False
    exam = data.get("exam")
    return isinstance(exam, dict) and bool(exam.get("exam_code"))


def looks_like_site_file(path: Path) -> bool:
    """True when the filename matches the real site-format name
    pattern: <EXAM>.site-format.v2.json, or exactly site.json.
    A substring match on "site" would refuse innocent names like
    website-index.json, so it is not used."""
    name = path.name.lower()
    if name in SITE_FILENAME_EXACT:
        return True
    return any(marker in name for marker in SITE_FILENAME_MARKERS)


def load_json(path: Path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def question_id(question: dict) -> str:
    return str(question.get("question_id") or question.get("id") or "")


def image_shas_from_items(items_dir: Path) -> dict[str, list[str]]:
    """Map question id to its image sha256 list, from extracted/items/."""
    mapping: dict[str, list[str]] = {}
    if items_dir is None or not items_dir.is_dir():
        return mapping
    for path in sorted(items_dir.glob("*.json")):
        item = load_json(path)
        if not isinstance(item, dict):
            continue
        qid = str(item.get("question_id") or item.get("id") or path.stem)
        shas = []
        for key in ("image_sha256", "image_sha256s", "images"):
            value = item.get(key)
            if isinstance(value, str) and value:
                shas.append(value)
            elif isinstance(value, list):
                for entry in value:
                    if isinstance(entry, str) and entry:
                        shas.append(entry)
                    elif isinstance(entry, dict):
                        sha = entry.get("sha256") or entry.get("image_sha256") or ""
                        if sha:
                            shas.append(str(sha))
        if shas:
            mapping[qid] = shas
    return mapping


def build_signals(index: dict, ensemble_report: dict | None, items_dir: Path | None,
                  signals_file: dict | None, fidelity: dict | None, dedupe: dict | None) -> dict[str, dict]:
    """Per-question signals, from the reports and the index."""
    questions = index.get("questions") or index.get("items") or []
    if isinstance(index, list):
        questions = index
    signals: dict[str, dict] = {}
    # Direct signals file first.
    if signals_file:
        for qid, value in signals_file.items():
            if isinstance(value, dict):
                signals[str(qid)] = dict(value)
    # Ensemble report joined through the items directory.
    votes_by_sha: dict[str, dict] = {}
    if ensemble_report:
        results = ensemble_report.get("results") or []
        for result in results:
            if isinstance(result, dict) and result.get("image_sha256"):
                votes_by_sha[str(result["image_sha256"])] = result
    if votes_by_sha and items_dir:
        mapping = image_shas_from_items(items_dir)
        for qid, shas in mapping.items():
            for sha in shas:
                vote = votes_by_sha.get(sha)
                if vote:
                    entry = signals.setdefault(str(qid), {})
                    entry.setdefault("tier1_agreement", vote.get("tier1_agreement"))
                    entry.setdefault("tier2_margin", vote.get("tier2_margin"))
                    entry.setdefault("model_confidence", vote.get("model_confidence"))
                    break
    # Fidelity and dedupe reports, keyed by question id.
    if fidelity:
        for qid, value in fidelity.items():
            entry = signals.setdefault(str(qid), {})
            entry.setdefault("fidelity_gate", value)
    if dedupe:
        for qid, value in dedupe.items():
            entry = signals.setdefault(str(qid), {})
            entry.setdefault("dedupe", value)
    # Source: from the question itself, else from signals, else
    # inferred (ocr when the question has an ensemble vote, else
    # text_layer).
    for question in questions:
        if not isinstance(question, dict):
            continue
        qid = question_id(question)
        if not qid:
            continue
        entry = signals.setdefault(qid, {})
        if "source" not in entry:
            source = question.get("source") or question.get("key_source") or question.get("key_tier")
            if source:
                entry["source"] = str(source)
            elif "tier1_agreement" in entry or "tier2_margin" in entry:
                entry["source"] = "ocr"
            else:
                entry["source"] = "text_layer"
    return signals


def score_index(index_path: Path, ensemble_report_path: Path | None, items_dir: Path | None,
                signals_path: Path | None, fidelity_path: Path | None, dedupe_path: Path | None,
                config_path: Path | None, site_file_path: Path | None) -> dict:
    index_path = Path(index_path)
    if looks_like_site_file(index_path):
        raise ValueError("refusing to write %s: the filename looks like a site file" % index_path)
    if site_file_path is not None and index_path.resolve() == Path(site_file_path).resolve():
        raise ValueError("refusing to write %s: it is the site file" % index_path)
    index = load_json(index_path)
    if index is None:
        raise ValueError("cannot read questions index: %s" % index_path)
    if is_site_format(index):
        raise ValueError("refusing to write %s: it is a site-format file (top-level exam.exam_code)" % index_path)
    config = OE.EnsembleConfig.from_file(config_path)
    confidence_config = config.confidence
    ensemble_report = load_json(ensemble_report_path) if ensemble_report_path else None
    signals_file = load_json(signals_path) if signals_path else None
    fidelity = load_json(fidelity_path) if fidelity_path else None
    dedupe = load_json(dedupe_path) if dedupe_path else None
    signals = build_signals(index, ensemble_report, items_dir, signals_file, fidelity, dedupe)
    questions = index.get("questions") or index.get("items") or []
    if isinstance(index, list):
        questions = index
    scored = 0
    held = 0
    for question in questions:
        if not isinstance(question, dict):
            continue
        qid = question_id(question)
        if not qid:
            continue
        result = OE.confidence_score(signals.get(qid) or {}, config=confidence_config)
        question["confidence"] = {
            "score": result["score"],
            "inputs": result["components"],
            "version": VERSION,
        }
        scored += 1
        bar = confidence_config.hold_bar
        if bar > 0 and result["score"] < bar and not question.get("held"):
            question["held"] = True
            question["hold_reason"] = "low_confidence"
            held += 1
    # Atomic write: temp file in the same folder, then os.replace,
    # so a crash never leaves a half-written index.
    tmp_path = index_path.with_name(index_path.name + ".tmp")
    tmp_path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp_path, index_path)
    return {
        "index": str(index_path),
        "scored": scored,
        "held_low_confidence": held,
        "hold_bar": confidence_config.hold_bar,
        "version": VERSION,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--index", required=True, type=Path, help="questions-index.json to write (never the site file)")
    ap.add_argument("--ensemble-report", type=Path, help="Ensemble run report (per-image votes)")
    ap.add_argument("--items-dir", type=Path, help="extracted/items/ directory, to join questions to images")
    ap.add_argument("--signals", type=Path, help="JSON mapping question id to signals")
    ap.add_argument("--fidelity-report", type=Path, help="JSON mapping question id to pass/fail")
    ap.add_argument("--dedupe-report", type=Path, help="JSON mapping question id to ok/held_duplicate")
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "ensemble.json")
    ap.add_argument("--site-file", type=Path, help="The site file path, for the hard check")
    args = ap.parse_args(argv)
    try:
        result = score_index(args.index, args.ensemble_report, args.items_dir, args.signals,
                             args.fidelity_report, args.dedupe_report, args.config, args.site_file)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
