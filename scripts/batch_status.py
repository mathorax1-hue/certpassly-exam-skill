#!/usr/bin/env python3
"""Batch status JSON per run, plus a combined JSON (ORDER-026 P19).

Reads run folders and a batch summary JSON file (written by the
P7 batch summary script) and writes one per-run batch status
JSON plus a combined JSON, so Exam can render a status page.
Each file carries exam, vendor, cert, state, counts, held items
with reasons, last run sha and time.

Run folder metadata: a run dir names its exam in run.json,
status.json or manifest.json (first file found wins), with keys
exam (or exam_code), vendor, cert (or certification), state,
last_run_sha (or sha), last_run_time (or run_time), run_id.
A run dir with no exam metadata covers every exam in the
summary. A field that is missing is written as null or
"unknown", never guessed: vendor and cert default to "unknown",
last run sha and time default to null.

State: the metadata state when present, else "held" when the
exam exported nothing or validate_site did not pass, else
"ready" when validate_site is "pass". ORDER-027 t438u: held
items alone never mark the whole exam held; an exam with
exported questions and a passing validate step is ready, and
its held items are listed separately. Each entry also carries
nothing_exportable_yet (0 exported and at least one held) and
hold_scope ("question_only" when held items exist, else
"none"). Counts come from the summary: exported as written
there, held as the number of held items listed. A summary exam
no run dir covers still gets an entry, with vendor and cert
"unknown" and null run fields, so no exam is silently dropped.

Per-run output, <out-dir>/<run_id>.batch-status.json:
  {"batch_id": "...", "run_id": "...", "generated_at": "...",
   "exams": [{"exam": "ACM-100", "vendor": "Acme Cloud",
              "cert": "Acme Cloud Associate",
              "state": "held",
              "counts": {"exported": 107, "held": 3},
              "held_items": [{"id": "q001", "reason": "..."}],
              "last_run_sha": "...", "last_run_time": "..."}]}
The combined file, <out-dir>/combined.batch-status.json, has
the same shape with batch_id "combined" and one entry per exam:
when the same exam appears in more than one run, the entry from
the latest run (by last_run_time, else the last run seen) wins.
generated_at is the latest generated_at seen.

Usage:
  python scripts/batch_status.py --run-dirs <dir> [<dir> ...]
    --summary <batch summary json> --out-dir <dir>
Exit code 0 on success, 2 on a validation failure.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

METADATA_FILES = ("run.json", "status.json", "manifest.json")

# Public-output rule (ORDER-027 item 2): public output carries only
# codes and counts. A hold reason is reduced to its machine-readable
# code; everything after it stays in the private run reports only.
# The same rule is applied in run_three_phase.py, batch_summary.py
# and check_public_safety.py.
_QUOTED_RX = re.compile(r'"[^"]*"|\'[^\']*\'')
_BRACED_RX = re.compile(r"\{[^}]*\}|\[[^\]]*\]|\([^)]*\)")


def _public_reason(reason):
    """The public code for a hold reason, or "held"."""
    text = _QUOTED_RX.sub("", str(reason or ""))
    text = _BRACED_RX.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" ;:,.").strip()
    head = text.split(";", 1)[0].strip()
    head = head.split(":", 1)[0].strip()
    head = re.sub(r"\([^)]*\)", "", head).strip()
    tokens = head.split()
    if not tokens:
        return "held"
    first = tokens[0]
    if re.fullmatch(r"[a-z][a-z0-9_]*", first) and "_" in first:
        return first
    if len(tokens) == 1 and re.fullmatch(r"[a-z][a-z0-9_]*", first):
        return first
    low = head.lower()
    if "ocr" in low:
        return "ocr_low"
    if "out of scope" in low or "out_of_scope" in low:
        return "held_out_of_scope"
    if "domain" in low and "unmapp" in low:
        return "domain_unmapped"
    if "source pdf" in low or "pdf page" in low:
        return "held_source_pdf_page"
    if "source image" in low or "exhibit image" in low or "exhibit" in low:
        return "held_source_image"
    if "duplicate" in low:
        return "duplicate"
    if "answer" in low and "not found" in low:
        return "answer_not_found"
    return "held"


class ValidationError(ValueError):
    """A run folder or batch summary that fails the rules."""


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _first_text(data, keys):
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def load_run_metadata(run_dir):
    """The metadata dict for one run dir, or {}.

    The first of run.json, status.json, manifest.json that exists
    and holds an object wins. A file that is not valid JSON fails
    loudly: a bad run folder is a builder input fault, not an
    empty run.
    """
    run_dir = Path(run_dir)
    if not run_dir.is_dir():
        raise ValidationError(
            "run dir %s is not a directory" % run_dir)
    for name in METADATA_FILES:
        path = run_dir / name
        if not path.is_file():
            continue
        try:
            data = _load_json(path)
        except (OSError, ValueError) as exc:
            raise ValidationError(
                "run metadata %s is not valid JSON: %s" % (path, exc))
        if not isinstance(data, dict):
            raise ValidationError(
                "run metadata %s must be a JSON object" % path)
        return data
    return {}


def _held_items(summary_exam):
    """[{"id", "reason"}] for one summary exam, or [].

    A held entry may name its question with "id", "qid" or
    "question_key". An entry with no id is skipped: a held item
    with no id cannot be shown on a status page.
    """
    held = summary_exam.get("held")
    if not isinstance(held, list):
        return []
    out = []
    for entry in held:
        if not isinstance(entry, dict):
            continue
        qid = _first_text(entry, ("id", "qid", "question_key"))
        if not qid:
            continue
        out.append({"id": qid,
                    "reason": _public_reason(entry.get("reason"))})
    return out


def _exam_entry(exam_code, summary_exam, metadata):
    """One status entry for one exam in one run."""
    held_items = _held_items(summary_exam or {})
    exported = 0
    validate_site = None
    if isinstance(summary_exam, dict):
        raw_exported = summary_exam.get("exported")
        if isinstance(raw_exported, bool) \
                or not isinstance(raw_exported, int):
            raise ValidationError(
                "summary exam %s: exported must be an integer"
                % exam_code)
        exported = raw_exported
        validate_site = summary_exam.get("validate_site")
    state = _first_text(metadata, ("state",))
    if state is None:
        # ORDER-027 t438u: a hold applies only to that single
        # question, so held items alone never mark the whole exam
        # held. The exam is held only when nothing was exported
        # (0 exported, with or without held items) or when the
        # validate step did not pass. An exam with exported
        # questions and a passing validate step is ready, and its
        # held items are listed separately in held_items.
        if exported == 0:
            state = "held"
        elif validate_site == "pass":
            state = "ready"
        else:
            state = "held"
    nothing_exportable_yet = bool(exported == 0 and held_items)
    hold_scope = "question_only" if held_items else "none"
    return {
        "exam": exam_code,
        "vendor": _first_text(metadata, ("vendor",)) or "unknown",
        "cert": _first_text(metadata, ("cert", "certification"))
                or "unknown",
        "state": state,
        "counts": {"exported": exported, "held": len(held_items)},
        "nothing_exportable_yet": nothing_exportable_yet,
        "hold_scope": hold_scope,
        "held_items": held_items,
        "last_run_sha": _first_text(
            metadata, ("last_run_sha", "sha", "run_sha")),
        "last_run_time": _first_text(
            metadata, ("last_run_time", "run_time", "time")),
    }


def _summary_exams(summary):
    """{exam_code: summary exam} for a batch summary, or fail."""
    if not isinstance(summary, dict):
        raise ValidationError("batch summary must be a JSON object")
    if not isinstance(summary.get("batch_id"), str) \
            or not summary.get("batch_id"):
        raise ValidationError("batch summary needs a batch_id")
    exams = summary.get("exams")
    if not isinstance(exams, list):
        raise ValidationError("batch summary needs an exams list")
    out = {}
    for entry in exams:
        if not isinstance(entry, dict):
            raise ValidationError(
                "each summary exam must be an object")
        code = _first_text(entry, ("exam_code", "exam"))
        if not code:
            raise ValidationError(
                "each summary exam needs an exam_code")
        if code in out:
            raise ValidationError(
                "batch summary lists exam %s twice" % code)
        out[code] = entry
    return out


def build_statuses(run_dirs, summary):
    """(per-run docs, combined doc) for the given runs.

    Returns a list of (run_id, doc) pairs and the combined doc.
    Raises ValidationError on any bad input.
    """
    summary_exams = _summary_exams(summary)
    per_run = []
    covered = set()
    generated = summary.get("generated_at")
    for run_dir in run_dirs:
        metadata = load_run_metadata(run_dir)
        run_id = _first_text(metadata, ("run_id",)) \
            or Path(run_dir).name
        exam_codes = []
        raw_exams = metadata.get("exams")
        if isinstance(raw_exams, list):
            for entry in raw_exams:
                if isinstance(entry, dict):
                    code = _first_text(entry, ("exam_code", "exam"))
                elif isinstance(entry, str):
                    code = entry.strip()
                else:
                    code = None
                if code:
                    exam_codes.append(code)
        if not exam_codes:
            single = _first_text(metadata, ("exam_code", "exam"))
            if single:
                exam_codes = [single]
        if not exam_codes:
            exam_codes = sorted(summary_exams)
        entries = []
        for code in exam_codes:
            if code not in summary_exams:
                raise ValidationError(
                    "run %s names exam %s, which is not in the "
                    "batch summary" % (run_id, code))
            entries.append(_exam_entry(
                code, summary_exams[code], metadata))
            covered.add(code)
        per_run.append((run_id, {
            "batch_id": summary["batch_id"],
            "run_id": run_id,
            "generated_at": generated,
            "exams": entries,
        }))
    # A summary exam no run dir covered still gets an entry, so
    # no exam is silently dropped from the combined file.
    combined_entries = {}
    combined_order = []
    for _run_id, doc in per_run:
        for entry in doc["exams"]:
            code = entry["exam"]
            if code not in combined_entries:
                combined_order.append(code)
            old = combined_entries.get(code)
            if old is None:
                combined_entries[code] = entry
                continue
            new_time = entry.get("last_run_time") or ""
            old_time = old.get("last_run_time") or ""
            if new_time >= old_time:
                combined_entries[code] = entry
    for code in sorted(summary_exams):
        if code in covered:
            continue
        combined_entries[code] = _exam_entry(
            code, summary_exams[code], {})
        combined_order.append(code)
    combined = {
        "batch_id": "combined",
        "run_id": "combined",
        "generated_at": generated,
        "exams": [combined_entries[code] for code in combined_order],
    }
    return per_run, combined


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Write a per-run batch status JSON plus a "
                    "combined JSON from run folders and a batch "
                    "summary. Exit 0 on success, 2 on a validation "
                    "failure.")
    ap.add_argument("--run-dirs", nargs="+", required=True,
                    help="Run folders, one per run")
    ap.add_argument("--summary", required=True,
                    help="Batch summary JSON file (P7 schema)")
    ap.add_argument("--out-dir", required=True,
                    help="Output directory for the status JSON files")
    args = ap.parse_args(argv)
    try:
        summary = _load_json(args.summary)
        per_run, combined = build_statuses(args.run_dirs, summary)
    except ValidationError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for run_id, doc in per_run:
        path = out_dir / ("%s.batch-status.json" % run_id)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(doc, fh, indent=2, ensure_ascii=False)
            fh.write("\n")
        written.append(str(path))
    combined_path = out_dir / "combined.batch-status.json"
    with open(combined_path, "w", encoding="utf-8") as fh:
        json.dump(combined, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    written.append(str(combined_path))
    print(json.dumps({
        "runs": len(per_run),
        "exams": len(combined["exams"]),
        "out": written}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
