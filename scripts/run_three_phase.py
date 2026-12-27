#!/usr/bin/env python3
"""Run the three-phase CertPassly path in a private workspace.

Phase 1: pinned upstream technical stages (no AI, no web).
Phase 2: research worklist, plus official-source capture only when a URL is already known and --capture-official is set.
Phase 3: saved-receipt verification (only when --receipts-dir is given,
or when the committed receipts dir exists under --raw-dir, ORDER-014 G3),
domain mapping from reviewed rows only (official list at
<workspace>/domains.json, reviewed rows at
<workspace>/review/domain-mapping.json when they exist), content gate,
required local site importer gate before promotion, optional promotion.
ORDER-025 t377u: a single bad receipt never fails the run; only
the items and facts that depend on it are flagged ready with a
flag (receipt_unverified / fact_receipt_unverified) under owner
rule t436u (skill 0.2.78) and listed in the run report. ORDER-025
t416u/t418u: after the authored-fields merge, the answer-keys record
is applied, so an uncertain or missing key ships to ready with the
researched key and only a source failure is held. ORDER-025 P18:
after the answer-keys step, the explanations are style-checked
(check_explanation_style.py); under t436u a style failure flags
the item with its reasons (explanation_style_failed), never holds
it, never silently dropped and never auto-fixed. ORDER-027 t436u:
after the style step the runner writes the ready-flags sidecar
(write_ready_flags.py) from the export, receipt, style and
answer-keys reports, marks reviewer_needed on the flagged items
in the site file, and passes the sidecar to the publish-ready
check; after the publish-ready check it merges the publish-ready
flags into the same sidecar. The public summary lists flagged
items separately from held items, with their flag, reason and
confidence. ORDER-025
P12: after the Template v1 build, the import gate runs the site
template validate (G43) and the V2 dry-run import against a
throwaway sandbox copy; a failure holds the exam with its reasons,
and a sandbox that cannot be reached is recorded as not run, never
as passed.
ORDER-027 t438u: a hold applies only to that single question. It
never holds or fails the whole exam, the vendor, the certification,
or any other phase. A held question is excluded from the site file
and recorded with its reason; every other question and every other
phase keeps building and shipping. When all questions are held, the
run ends ok with nothing exportable yet, the pages and the research
still built, and the public summary says so (hold_scope,
nothing_exportable_yet, held_reason_counts, phases_built).
ORDER-028 item C: child-script stdout is private by default. The
runner routes every child command through run_cmd or
_run_captured, and child stdout goes to a private log (the
--private-log file when one is given, else a default private log
under the run workspace), never to the runner stdout. Only the
explicit --allow-child-stdout-public flag lets child stdout reach
the public log, and the run records that choice in the public
summary as child_stdout_public.
ORDER-021 X4: after the content gate, the Template v1 (Lane A)
build with the topics sidecar merge runs inside the pipeline and
stores its file and left-out list under the run dir.
Then the ORDER-009 verification wiring, after the import gate and
before promotion: publish-readiness (check_publish_ready.py, with
facts built only from this run's own reports), review answers
(apply_review_answers.py, only when answers.json exists in the
review dir), and the spot-check sample (spot_check_sample.py, with
empty result fields only). A draft import is not publish readiness:
the runner records the publish-ready verdict instead of claiming it.

Prints a public-safe counts summary only. Held reasons and question text stay
in the raw-exam reports, not in the printed summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent
sys.path.insert(0, str(HERE))

try:
    import ship_flagged as _ship_flagged
except ImportError:
    _ship_flagged = None

try:
    from check_package_integrity import check_package as _check_package
except ImportError:
    _check_package = None

try:
    from check_reconciliation import check_reconciliation
    from check_reconciliation import hold_reason_rollup
except ImportError:
    check_reconciliation = None
    hold_reason_rollup = None

# t114 CX-01: the exact ID join lives in scripts/exact_id_join.py
# (the verifier branch owns it; this branch copies it unchanged).
# The guarded import fails closed: when the module is missing,
# bare ids quarantine instead of resolving by prefix.
try:
    from exact_id_join import resolve_ids as _resolve_ids
except ImportError:
    _resolve_ids = None

PRIVATE_LOG: Path | None = None
# ORDER-028 item C: child-script stdout is private by default.
# CHILD_STDOUT_PUBLIC is True only when the runner was started
# with --allow-child-stdout-public. That opt-out is recorded in
# the public summary, so a public run that let child stdout onto
# the public log is visible.
CHILD_STDOUT_PUBLIC: bool = False
# File name of the default private log, under the run workspace.
DEFAULT_PRIVATE_LOG_NAME = "private-child-output.log"
# The last child command started (set by run_cmd). When a step
# fails, the summary records it, so the failure is visible in the
# public-safe summary instead of only in the private log.
_LAST_CMD: str = ""


def _default_private_log(ws: Path, exam: str) -> Path:
    """Default private log for child-script stdout.

    ORDER-028 item C: the runner always routes child stdout to a
    private log, whether or not --private-log is passed. The
    default lives under the run workspace phase reports, next to
    the public summary, and never reaches the public log.
    """
    return ws / "out" / exam / "phase-reports" / DEFAULT_PRIVATE_LOG_NAME


def _resolve_private_log(args_private_log, env_log, allow_public,
                         ws: Path, exam: str) -> tuple[Path | None, str | None]:
    """(private log path, mode) for this run.

    An explicit --private-log file or CERTPASSLY_PRIVATE_LOG
    wins (mode "explicit"). Otherwise the default private log
    under the run workspace is used (mode "default"). Only the
    explicit --allow-child-stdout-public opt-out leaves child
    stdout off the private log (path None, mode None).
    """
    if args_private_log:
        return Path(args_private_log).resolve(), "explicit"
    if env_log:
        return Path(env_log).resolve(), "explicit"
    if allow_public:
        return None, None
    return _default_private_log(ws, exam), "default"


def run_cmd(cmd: list[str], cwd: Path | None = None, allowed: tuple[int, ...] = (0,)) -> int:
    """Run a child command, routing its stdout away from the public log.

    ORDER-028 item C: child stdout goes to the private log when
    one is set. When no private log is set, child stdout is
    dropped (DEVNULL) unless the explicit
    --allow-child-stdout-public opt-out was given, in which case
    it inherits the runner stdout. There is no path where a child
    script prints exam text onto the public log by accident.
    """
    global _LAST_CMD
    _LAST_CMD = " ".join(str(c) for c in cmd)
    if PRIVATE_LOG is not None:
        PRIVATE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with PRIVATE_LOG.open("a", encoding="utf-8") as fh:
            fh.write("$ %s\n" % " ".join(str(c) for c in cmd))
            fh.flush()
            result = subprocess.run(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, check=False)
    elif CHILD_STDOUT_PUBLIC:
        result = subprocess.run(cmd, cwd=cwd, check=False)
    else:
        result = subprocess.run(cmd, cwd=cwd, stdout=subprocess.DEVNULL,
                                stderr=subprocess.STDOUT, check=False)
    if result.returncode not in allowed:
        print("run_three_phase_failed exit=%s" % result.returncode)
        raise SystemExit(result.returncode)
    return result.returncode


def run(cmd: list[str], cwd: Path | None = None) -> None:
    run_cmd(cmd, cwd=cwd, allowed=(0,))


def _pipeline_validate_failed(ws: Path, exam: str) -> bool:
    """Prove the pinned native p022 validation-only exit contract.

    A pre-p022 report, a passing schema report, or a report with
    any additional failed stage is not evidence for a nonzero exit.
    """
    data = _read_json_file(ws / "out" / exam / "validate-site.json", {})
    if not isinstance(data, dict):
        return False
    failures = data.get("failures")
    return (data.get("exam") == exam
            and data.get("pass") is False
            and data.get("import_ready") is False
            and data.get("validate_site_only_failure") is True
            and data.get("failed_stages") == ["validate_site"]
            and type(data.get("questions")) is int and data["questions"] >= 0
            and isinstance(data.get("held"), list)
            and isinstance(failures, list) and bool(failures)
            and all(isinstance(f, str) and f.strip() for f in failures))


def _pipeline_clean_validation(ws: Path, exam: str) -> bool:
    """Require a fresh schema-positive report; clean native runs omit p022 markers."""
    data = _read_json_file(ws / "out" / exam / "validate-site.json", {})
    return (isinstance(data, dict) and data.get("exam") == exam
            and data.get("pass") is True and data.get("failures") == []
            and type(data.get("questions")) is int and data["questions"] >= 0
            and isinstance(data.get("held"), list)
            and "import_ready" in data and data["import_ready"] is None
            and data.get("failed_stages", []) == []
            and data.get("validate_site_only_failure", False) is False
            and (data["questions"] > 0
                 or (bool(data["held"])
                     and all(isinstance(row, dict) and isinstance(row.get("id"), str)
                             and row["id"].strip() and isinstance(row.get("reason"), str)
                             and row["reason"].strip() for row in data["held"])
                     and _pipeline_has_held_empty_site(ws, exam))))


def _run_pipeline_export(cmd, ws: Path, exam: str, native_package_caller=None) -> bool:
    """Run one native export/revalidation; return whether validation alone failed."""
    # The native runner also tries to clear stale evidence. Do not rely
    # on that best-effort deletion to classify a failing child. The lab
    # caller snapshots earlier holds before invoking this helper.
    out = ws / "out" / exam
    for name in ("validate-site.json", "validate-site-errors.json"):
        (out / name).unlink(missing_ok=True)
    if native_package_caller is None:
        rc = run_cmd(cmd, cwd=ws, allowed=(0, 1))
    else:
        # File/command identities are checked in the private trusted caller.
        global _LAST_CMD
        _LAST_CMD = "run_pipeline.py"
        rc = native_package_caller.run_native(cmd, ws, exam)
    if rc == 0:
        if _pipeline_clean_validation(ws, exam):
            return False
        # Do not reinterpret contradictory success as a native exit 1.
        print("run_three_phase_failed exit=1")
        raise SystemExit(1)
    if rc == 1 and _pipeline_validate_failed(ws, exam):
        return True
    print("run_three_phase_failed exit=%s" % rc)
    raise SystemExit(rc)


def site_file(workspace: Path, exam: str) -> Path:
    out = workspace / "out" / exam
    for cand in (out / f"{exam}.site-format.v2.json", out / "export" / f"{exam}.site-format.v2.json"):
        if cand.is_file():
            return cand
    # ORDER-027 t438u: a hold applies only to that single question.
    # When the export finished (technical_report.json exists) but
    # wrote no site file, the exam has nothing exportable yet: the
    # run must continue through every later phase instead of
    # failing here. Return the expected path so the later steps
    # can tell a missing site file from a present one. When the
    # export did not finish, the missing site file is a builder
    # fault, so fail loudly as before.
    if (out / "export" / "technical_report.json").is_file():
        return out / f"{exam}.site-format.v2.json"
    raise SystemExit(f"ERROR: site v2 file not found under {out}")


def _site_question_count(site: Path) -> int:
    """Exported questions in a site file, or 0 when it is absent."""
    try:
        doc = json.loads(Path(site).read_text(encoding="utf-8"))
    except Exception:
        return 0
    if isinstance(doc, dict) and isinstance(doc.get("questions"), list):
        return len(doc["questions"])
    return 0


def _nothing_exportable_yet(ws: Path, exam: str) -> bool:
    """True when every detected question is held and none exported.

    ORDER-027 t438u (with item 4): the site file holds 0 questions
    and at least one held item is recorded, in cannot-convert.json
    (export holds) or in validate-site.json (validate holds). A run
    with 0 questions and 0 holds is not this case: nothing was
    detected at all, which is a source or builder problem, not a
    hold, and the run must still fail loudly.
    """
    out = ws / "out" / exam
    if _site_question_count(out / f"{exam}.site-format.v2.json") > 0:
        return False
    if _site_question_count(
            out / "export" / f"{exam}.site-format.v2.json") > 0:
        return False
    cannot = _read_json_file(out / "export" / "cannot-convert.json", None)
    held = 0
    if isinstance(cannot, list):
        held += len(cannot)
    validate = _read_json_file(out / "validate-site.json", {})
    if isinstance(validate, dict):
        held += len(validate.get("held") or [])
    return held > 0


def _pages_built(ws: Path, exam: str) -> dict:
    """Which draft pages exist after the pipeline pages stage.

    ORDER-027 t438u: the vendor, certification and exam pages are
    built from the research JSON, not from the questions, so a held
    question never stops them. This only reports what is on disk:
    exam pages under out/<exam>/pages, vendor pages under
    out/vendors and certification pages under out/certifications.
    """
    out = ws / "out" / exam
    exam_pages = (out / "pages" / "exam-hub.json").is_file()
    vendor_pages = any((ws / "out" / "vendors").glob("*/vendor.json"))
    cert_pages = any(
        (ws / "out" / "certifications").glob("*/certification.json"))
    return {"exam_pages": exam_pages,
            "vendor_pages": vendor_pages,
            "certification_pages": cert_pages}


def export_dir(workspace: Path, exam: str) -> Path:
    out = workspace / "out" / exam
    if (out / "export").is_dir():
        return out / "export"
    return out


def _site_rich_text(text):
    """One-paragraph rich_text for a plain stem.

    The bank stem is plain text; the site schema wants rich_text.
    The "<" escape is the p069 rule: a "<" in a stem must not
    become HTML. A lab-task stem has no options, so one paragraph
    is the whole learner content.
    """
    return [{"type": "paragraph",
             "content": [{"text": str(text or "").replace("<", "&lt;")}]}]


def _emit_ship_flagged_lab_tasks(site_path, cannot_path, questions_path,
                                 fidelity_path=None):
    """Emit verifiable lab tasks held as cannot_convert into the site file.

    t44u bug 5 (ORDER-029 item 3 follow-up, backlog item 16):
    ship_flagged.decide() flags a verifiable lab task to ship as
    type lab_task, and write_ready_flags.py writes the flag into
    the sidecar, but nothing ever wrote the question into the
    site file, so CKA exported 0 with 25 flagged items (run
    47709112304). This step runs after the pipeline export and
    before the domain mapper: for each cannot_convert item it
    calls decide() with the same inputs the sidecar writer uses
    (bank stem and type, fidelity OCR agreement, and the cannot
    reason, which is the fidelity gate reason). A ship decision
    for type lab_task appends a lab_task question to the site
    file (answer_not_found, reviewer_needed true, scoring
    excluded true, no machine key: the task is reviewer graded)
    and removes the item from cannot-convert.json. Any other
    decision leaves the item held. The exam-block question_count
    is reset to the actual question count.

    t52u P1-5: the emitted lab keeps its reviewer flag through
    the full path. Its fidelity row is updated to status
    exported with the lab_task_reviewer_graded flag (and dropped
    from the fidelity held list when one is present), so the
    sidecar fidelity loop carries the flag and the research
    worklist no longer lists the item as held: an emitted lab
    cannot appear as exported and held at the same time.

    The site file may be empty (the CKA run: a full exam block
    with questions []), which emits normally. When the site file
    is missing entirely the emission is skipped and the labs
    stay held: no site document is invented, and the skip is
    printed so the log shows it. Returns the list of emitted
    question keys, in cannot-convert order.
    """
    if _ship_flagged is None:
        print("run_three_phase: ship_flagged unavailable; "
              "lab-task emission skipped", file=sys.stderr)
        return []
    site_path = Path(site_path)
    cannot_path = Path(cannot_path)
    questions_path = Path(questions_path)
    if not site_path.is_file():
        print("run_three_phase: site file missing (%s); "
              "lab-task emission skipped, labs stay held"
              % site_path, file=sys.stderr)
        return []
    if not cannot_path.is_file():
        return []
    try:
        site = json.loads(site_path.read_text(encoding="utf-8")) or {}
        cannot = json.loads(cannot_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(site, dict) or not isinstance(cannot, list):
        return []
    questions = site.get("questions")
    if not isinstance(questions, list):
        questions = []
        site["questions"] = questions
    bank = {}
    if questions_path.is_file():
        try:
            qdoc = json.loads(questions_path.read_text(encoding="utf-8")) or {}
        except (OSError, ValueError):
            qdoc = {}
        if isinstance(qdoc, dict):
            for rec in qdoc.get("questions") or []:
                if not isinstance(rec, dict):
                    continue
                k = str(rec.get("question_key") or "").strip()
                if not k:
                    continue
                bank[k] = rec
                bare = k.rsplit("-", 1)[-1]
                if bare and bare not in bank:
                    bank[bare] = rec
    seen = {str((q or {}).get("question_key") or "") for q in questions}
    emitted = []
    kept = []
    for item in cannot:
        if not isinstance(item, dict):
            kept.append(item)
            continue
        key = str(item.get("question_key") or "").strip()
        if not key:
            kept.append(item)
            continue
        rec = bank.get(key) or {}
        fid = item.get("fidelity") or {}
        if not isinstance(fid, dict):
            fid = {}
        ocr_conf = item.get("ocr_confidence")
        if ocr_conf is None:
            ocr_conf = fid.get("ocr_overall_confidence")
        decision = _ship_flagged.decide({
            "question_key": key,
            "question_type": str(rec.get("question_type") or ""),
            "hold_reason": str(item.get("reason") or ""),
            "stem": str(rec.get("stem") or ""),
            "ocr_confidence": ocr_conf,
            "ocr_agree": bool(fid.get("ocr_agree")),
            "text_layer_agree": False,
        })
        if (decision.get("decision") != "ship"
                or decision.get("ship_type") != _ship_flagged.LAB_TASK_TYPE):
            kept.append(item)
            continue
        stem = str(rec.get("stem") or "").strip()
        if not stem or key in seen:
            kept.append(item)
            continue
        questions.append({
            "question_key": key, "version": 1, "type": "lab_task",
            "domain": "Unassigned",
            "learner": {"stem": _site_rich_text(stem)},
            "answer": {"answer_key": [], "status": "answer_not_found",
                       "reviewer_needed": True, "scoring_excluded": True},
        })
        seen.add(key)
        emitted.append(key)
    if not emitted:
        return []
    exam_block = site.get("exam")
    if isinstance(exam_block, dict):
        exam_block["question_count"] = len(questions)
    site_path.write_text(json.dumps(site, indent=2, ensure_ascii=False) + "\n",
                         encoding="utf-8")
    cannot_path.write_text(json.dumps(kept, indent=2, ensure_ascii=False) + "\n",
                           encoding="utf-8")
    # t52u P1-5: the emitted labs leave the held records. Their
    # fidelity rows become exported with the reviewer flag, so the
    # sidecar fidelity loop carries the flag and the research
    # worklist (which reads held rows from fidelity.json) no
    # longer lists them as held.
    if fidelity_path is not None:
        fidelity_path = Path(fidelity_path)
        if fidelity_path.is_file():
            try:
                fidelity = json.loads(
                    fidelity_path.read_text(encoding="utf-8")) or {}
            except (OSError, ValueError):
                fidelity = {}
            if isinstance(fidelity, dict):
                emitted_set = set(emitted)
                changed = False
                for row in fidelity.get("items") or []:
                    if not isinstance(row, dict):
                        continue
                    if str(row.get("question_key") or "").strip() \
                            not in emitted_set:
                        continue
                    row["status"] = "exported"
                    row["exported"] = True
                    flags = [str(f) for f in (row.get("flags") or [])
                             if str(f).strip()]
                    if _ship_flagged.LAB_TASK_FLAG not in flags:
                        flags.append(_ship_flagged.LAB_TASK_FLAG)
                    row["flags"] = flags
                    changed = True
                held_list = fidelity.get("held")
                if isinstance(held_list, list):
                    kept_held = [h for h in held_list
                                 if str((h or {}).get("question_key") or "")
                                 .strip() not in emitted_set]
                    if len(kept_held) != len(held_list):
                        fidelity["held"] = kept_held
                        changed = True
                if changed:
                    # t60u P1-5: the top-level exported and held
                    # totals must match the rows after emission.
                    # They are counts (ints) in the real fidelity
                    # files (CKA run 47709112304: exported 0,
                    # held 73, items 73 rows); a list-shaped held
                    # field is already updated above and is left
                    # alone.
                    items = fidelity.get("items")
                    if isinstance(items, list):
                        if isinstance(fidelity.get("exported"), int):
                            fidelity["exported"] = sum(
                                1 for r in items
                                if isinstance(r, dict)
                                and str(r.get("status")) == "exported")
                        if isinstance(fidelity.get("held"), int):
                            fidelity["held"] = sum(
                                1 for r in items
                                if isinstance(r, dict)
                                and str(r.get("status")) == "held")
                    fidelity_path.write_text(
                        json.dumps(fidelity, indent=2, ensure_ascii=False)
                        + "\n", encoding="utf-8")
    return emitted



def _merge_earlier_validate_holds(out_dir, saved_report_held,
                                  saved_held_file):
    """Merge earlier validate_site holds back into the final report.

    t52u item 3: when the emission reruns validate_site, the
    re-run deletes the stale validate-site files at start and
    rewrites them for the amended file, so holds on questions
    already removed from the file (the earlier validation holds)
    would vanish from the final report. They stay held: the
    saved entries are merged back verbatim (including any
    'detail' list a hold carries, the public-safe reason code
    for the hold), keyed by id, with the re-run's entries kept
    when an id appears in both. The re-run's pass, failures and
    validate_site_only_failure are untouched. A stale failure
    record from an older revalidation is removed on this path.
    Returns the merged held list.

    t69u B06: when the re-run wrote no report (or an unreadable
    one), the earlier holds must not vanish with the stale
    files. Their ids and reason details go into a durable
    failure record (validate-site-revalidation-failure.json),
    the held file is restored from the saved entries, and the
    report is reconstructed as failed (pass False, never a
    validate_site-only failure) so the amended export is never
    treated as validated. Returns the saved report holds.
    """
    out_dir = Path(out_dir)
    report_path = out_dir / "validate-site.json"
    held_path = out_dir / "validate-site-held.json"
    failure_path = out_dir / "validate-site-revalidation-failure.json"

    if not report_path.is_file():
        return _preserve_no_report_holds(
            out_dir, saved_report_held, saved_held_file)
    try:
        report = json.loads(report_path.read_text(encoding="utf-8")) or {}
    except (OSError, ValueError):
        return _preserve_no_report_holds(
            out_dir, saved_report_held, saved_held_file)
    if not isinstance(report, dict):
        return _preserve_no_report_holds(
            out_dir, saved_report_held, saved_held_file)
    if saved_report_held is None or saved_held_file is None:
        # t183: the first-pass holds were never saved, so nobody
        # can prove an earlier hold survived the re-run. Fail
        # closed: keep the new holds, mark the report failed and
        # leave a durable failure record.
        new_held = report.get("held") or []
        if not isinstance(new_held, list):
            new_held = []
        kept = [dict(e) for e in new_held
                if isinstance(e, dict)
                and str(e.get("id") or "").strip()]
        failure_path.write_text(
            json.dumps({
                "status": "first_pass_holds_missing",
                "note": ("The first-pass validate_site holds were "
                         "not saved before the re-run, so earlier "
                         "holds cannot be proven preserved. The "
                         "amended export is not validated."),
                "saved_report_held": kept,
                "saved_held_file": kept,
            }, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
        report["pass"] = False
        report["validate_site_only_failure"] = False
        report["held"] = kept
        report_path.write_text(
            json.dumps(report, indent=2, ensure_ascii=False) + "\n",
            encoding="utf-8")
        return kept
    if failure_path.is_file():
        failure_path.unlink()
    new_held = report.get("held") or []
    if not isinstance(new_held, list):
        new_held = []
    merged = {}
    for entry in new_held:
        if isinstance(entry, dict) and str(entry.get("id") or "").strip():
            merged[str(entry["id"])] = dict(entry)
    for entry in saved_report_held or []:
        if isinstance(entry, dict) and str(entry.get("id") or "").strip():
            merged.setdefault(str(entry["id"]), dict(entry))
    report["held"] = [merged[k] for k in sorted(merged)]
    report_path.write_text(
        json.dumps(report, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8")
    file_held = []
    if held_path.is_file():
        try:
            file_held = json.loads(held_path.read_text(encoding="utf-8")) or []
        except (OSError, ValueError):
            file_held = []
    if not isinstance(file_held, list):
        file_held = []
    by_id = {}
    for entry in file_held:
        if isinstance(entry, dict) and str(entry.get("id") or "").strip():
            by_id[str(entry["id"])] = dict(entry)
    for entry in saved_held_file or []:
        if isinstance(entry, dict) and str(entry.get("id") or "").strip():
            by_id.setdefault(str(entry["id"]), dict(entry))
    held_path.write_text(
        json.dumps([by_id[k] for k in sorted(by_id)], indent=2,
                   ensure_ascii=False) + "\n", encoding="utf-8")
    return report["held"]


def _read_first_pass_holds(report_path, held_path):
    """Saved first-pass validate_site holds, or (None, None).

    t183: a missing, unreadable or wrong-shape first-pass report
    or held file is missing data, not an empty hold list. The
    caller passes None on, and the merge then fails closed
    instead of letting an earlier hold vanish silently.
    """
    try:
        report = json.loads(
            Path(report_path).read_text(encoding="utf-8"))
        held_file = json.loads(
            Path(held_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, None
    if not isinstance(report, dict) or not isinstance(held_file, list):
        return None, None
    saved_report = report.get("held")
    if not isinstance(saved_report, list):
        return None, None
    return saved_report, held_file


def _preserve_no_report_holds(out_dir, saved_report_held,
                              saved_held_file):
    """Durable record for a revalidation that wrote no report.

    t69u B06: the re-run deleted the stale validate-site files
    and then produced nothing, so the earlier holds would be
    lost and the amended export would look unvalidated-but-fine.
    Write the failure record with the saved ids and reason
    details, restore the held file, and reconstruct the report
    as failed so no later step treats the amended export as
    validated. Returns the saved report holds.
    """
    out_dir = Path(out_dir)
    report_path = out_dir / "validate-site.json"
    held_path = out_dir / "validate-site-held.json"
    failure_path = out_dir / "validate-site-revalidation-failure.json"
    saved_report = [dict(e) for e in (saved_report_held or [])
                    if isinstance(e, dict)
                    and str(e.get("id") or "").strip()]
    saved_file = [dict(e) for e in (saved_held_file or [])
                  if isinstance(e, dict)
                  and str(e.get("id") or "").strip()]
    failure_path.write_text(
        json.dumps({
            "status": "revalidation_no_report",
            "note": ("The revalidation wrote no validate-site.json, "
                     "so the amended export was never validated. "
                     "The earlier holds below are preserved verbatim."),
            "saved_report_held": saved_report,
            "saved_held_file": saved_file,
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    held_path.write_text(
        json.dumps(sorted(saved_file, key=lambda e: str(e.get("id"))),
                   indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    report_path.write_text(
        json.dumps({
            "exam": out_dir.name,
            "pass": False,
            "validate_site_only_failure": False,
            "failures": ["revalidation produced no validate-site.json"],
            "held": saved_report,
            "reconstructed_from_earlier_validation": True,
            "note": ("Reconstructed from the earlier validation "
                     "because the revalidation wrote no report; "
                     "the amended export was never validated."),
        }, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return saved_report


def _run_captured(cmd: list[str]) -> tuple[int, str, str]:
    """Run a child command and capture its output as text.

    Used for steps whose printed JSON the runner records in the
    summary (review answers). The child output also goes to the
    private log when one is set.
    """
    global _LAST_CMD
    _LAST_CMD = " ".join(str(c) for c in cmd)
    result = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if PRIVATE_LOG is not None:
        PRIVATE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with PRIVATE_LOG.open("a", encoding="utf-8") as fh:
            fh.write("$ %s\n" % " ".join(str(c) for c in cmd))
            fh.write(result.stdout)
            fh.write(result.stderr)
    return result.returncode, result.stdout, result.stderr


def _find_review_answers_in(review_root: Path):
    """Find answers.json under one review root, or (None, None)."""
    review_root = Path(review_root)
    flat = review_root / "answers.json"
    if flat.is_file():
        return review_root, flat
    if not review_root.is_dir():
        return None, None
    candidates = sorted(
        (p for p in review_root.glob("*/answers.json") if p.is_file()),
        key=lambda p: p.stat().st_mtime, reverse=True)
    if not candidates:
        return None, None
    answers = candidates[0]
    return answers.parent, answers


def _find_review_answers(review_root: Path, fallback_root: Path | None = None):
    """Find the review pack answers file, if one exists.

    The review pack lives at <review root>/<run>/answers.json
    (written by Exam from the owner's chat clicks). A flat
    <review root>/answers.json is accepted too. When several pack
    dirs have answers, the most recently changed one wins.
    ORDER-014 G2: the prepared workspace review dir
    (<workspace>/review, where prepare_exam_workspace.py copies
    committed review files) is checked as a fallback, because the
    pipeline never copies it into <workspace>/out/<exam>/review.
    The primary root wins when both hold answers.
    Returns (pack_dir, answers_path) or (None, None).
    """
    for root in (review_root, fallback_root):
        if root is None:
            continue
        found = _find_review_answers_in(root)
        if found != (None, None):
            return found
    return None, None


def _exam_root_from_raw_dir(raw_dir, exam):
    """The exam folder for a --raw-dir in either shape.

    The public runner passes --raw-dir as raw/exams/<CODE>, so
    the raw dir already IS the exam folder. A local run may pass
    the repo root instead, with exams/<CODE> under it. Returns
    None when neither shape holds.
    """
    if raw_dir is None:
        return None
    raw_dir = Path(raw_dir)
    if raw_dir.name == exam:
        return raw_dir
    cand = raw_dir / "exams" / exam
    if cand.is_dir():
        return cand
    return None


def _has_prior_import(raw_dir, exam) -> bool:
    """True when an earlier run folder already imported questions.

    The runner's own evidence of a past import is a
    phase-reports/import-gate.json with created_count above 0 in
    any run folder under the exam folder. When no such record
    exists, the run is a first import: nothing is unchanged yet.
    A hand import through the site leaves no such record, so the
    next run still reads as a first import until Exam passes
    --baseline-dir for the imported run. That is the safe
    direction: everything goes to review again, not nothing.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    runs = root / "runs" if root is not None else None
    if runs is None or not runs.is_dir():
        return False
    for run_folder in sorted(runs.iterdir()):
        if not run_folder.is_dir():
            continue
        gate = run_folder / "phase-reports" / "import-gate.json"
        if not gate.is_file():
            continue
        try:
            data = json.loads(gate.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(data, dict) and (data.get("created_count") or 0) > 0:
            return True
    return False


def _find_source_pdf(workspace: Path, exam: str, raw_dir) -> Path | None:
    """The run source PDF, for the spot-check page renders.

    ORDER-021 X2: the prepare step copies the exam PDF into
    <workspace>/owner-files/<exam>/, so that copy is tried first;
    the raw exam folder source/ dir is the fallback. Returns the
    first PDF found, or None when neither dir holds one. A missing
    PDF is not an error here: the spot-check still builds from
    the split and media dir, with not_available pages.
    """
    owner = workspace / "owner-files" / exam
    if owner.is_dir():
        pdfs = sorted(p for p in owner.glob("*.pdf") if p.is_file())
        if pdfs:
            return pdfs[0]
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is not None:
        source = root / "source"
        if source.is_dir():
            pdfs = sorted(p for p in source.glob("*.pdf") if p.is_file())
            if pdfs:
                return pdfs[0]
    return None


def _resolve_corrections_path(raw_dir, exam, workspace):
    """Where apply_review_answers writes owner-corrections.json.

    ORDER-014 G1: the old path <raw-dir>/exams/<exam>/review/
    owner-corrections.json cannot exist when --raw-dir already is
    the exam folder (raw/exams/<CODE> on Actions). Prefer the
    path that exists on disk; when neither exists yet, the raw
    dir name decides: a raw dir named for the exam takes
    <raw-dir>/review/owner-corrections.json, any other parent
    keeps the old form. Without --raw-dir the workspace review
    dir is used, as before. An explicit --corrections flag is
    never overridden by this helper.
    """
    if raw_dir is None:
        return workspace / "out" / exam / "review" / "owner-corrections.json"
    raw_dir = Path(raw_dir)
    exam_form = raw_dir / "review" / "owner-corrections.json"
    old_form = raw_dir / "exams" / exam / "review" / "owner-corrections.json"
    if exam_form.is_file():
        return exam_form
    if old_form.is_file():
        return old_form
    if raw_dir.name == exam:
        return exam_form
    return old_form


def _read_official_hosts(path):
    """Host list from exams/<CODE>/research/official-hosts.json.

    Shape: {"exam": "<CODE>", "official_hosts": ["host", ...]}.
    The "official_hosts" key matches the dossier schema in
    docs/TOOL-HUB.md. Returns the host list, or [] when the file
    is missing, malformed, or holds no host strings.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return []
    if not isinstance(data, dict):
        return []
    hosts = data.get("official_hosts")
    if not isinstance(hosts, list):
        return []
    return [h for h in hosts if isinstance(h, str) and h.strip()]


def _default_receipts(raw_dir, exam, receipts_dir, allow_hosts):
    """ORDER-014 G3 defaults for saved-receipt verification.

    When a flag is absent and the committed files exist, default
    to exams/<CODE>/review/receipts/ and the host list in
    exams/<CODE>/research/official-hosts.json, resolved from
    --raw-dir in either shape. The receipts dir is defaulted
    only when a host list is available too (explicit
    --allow-host or the hosts file), so a run with receipts but
    no hosts keeps today's behavior instead of failing on the
    missing-host error. When the files are absent, both stay as
    given. Returns (receipts_dir, allow_hosts).
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return receipts_dir, allow_hosts
    if not allow_hosts:
        allow_hosts = _read_official_hosts(
            root / "research" / "official-hosts.json")
    if receipts_dir is None and allow_hosts:
        cand = root / "review" / "receipts"
        if cand.is_dir() and any(cand.glob("*.source.json")):
            receipts_dir = cand
    return receipts_dir, allow_hosts


def _default_research(raw_dir, exam, research):
    """ORDER-014 G3 default for the research facts file.

    When --research is absent and exams/<CODE>/research/facts.json
    exists under --raw-dir, use it. The worklist and the content
    gate read the same file, so the facts the run reports are the
    facts the content gate checks. When the file is absent, the
    flag stays as given.
    """
    if research is not None:
        return research
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return research
    cand = root / "research" / "facts.json"
    if cand.is_file():
        return cand
    return research


def _find_answer_keys_path(ws: Path, raw_dir, exam: str):
    """The answer-keys record for one exam (t416u/t418u), or None.

    The record lives at exams/<CODE>/review/answer-keys-<CODE>.json;
    the pilot's record is answer-keys-t416u.json. The workspace
    review dir (copied by prepare_exam_workspace.py) is checked
    first, then the raw dir's review dir.
    """
    names = ["answer-keys-%s.json" % exam, "answer-keys-t416u.json"]
    dirs = [ws / "review"]
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is not None:
        dirs.append(root / "review")
    for d in dirs:
        for name in names:
            cand = d / name
            if cand.is_file():
                return cand
    return None


def _find_researched_keys_path(ws: Path, raw_dir, exam: str):
    """The researched-keys overlay for one exam (t435u), or None.

    The overlay lives at docs/musi/researched-keys/<CODE>.json in
    raw-exam (the canonical location; pushes to raw-exam may only
    add files under docs/), or at exams/<CODE>/review/
    researched-keys.json. The workspace review dir (copied by
    prepare_exam_workspace.py) is checked first, then the exam
    folder's review dir, then the repo docs dir.
    """
    cands = [ws / "review" / "researched-keys.json"]
    exam_dir = _exam_root_from_raw_dir(raw_dir, exam)
    if exam_dir is not None:
        cands.append(exam_dir / "review" / "researched-keys.json")
        repo = exam_dir.parent.parent
        cands.append(repo / "docs" / "musi" / "researched-keys"
                     / ("%s.json" % exam))
    for cand in cands:
        if cand.is_file():
            return cand
    return None


def _find_aliases_path(ws: Path, raw_dir, exam: str):
    """The alias table for one exam (t114 CX-01), or None.

    The table maps a bare id to one full id, for example
    {"q029": "2V0-21.23-q029"}. It lives at aliases.json in the
    run dir (written by the runner from the versioned alias
    table), or at review/aliases.json in the workspace or the
    raw exam folder. Checked in the same order as the
    researched-keys overlay.
    """
    cands = [ws / "aliases.json", ws / "review" / "aliases.json"]
    exam_dir = _exam_root_from_raw_dir(raw_dir, exam)
    if exam_dir is not None:
        cands.append(exam_dir / "review" / "aliases.json")
    for cand in cands:
        if cand.is_file():
            return cand
    return None


def _load_repair_overlay(path):
    """The reviewed repair decisions file, or (None, error).

    t114 MM-15: the explicit reviewed repair input. Shape only
    (the digest match happens in the vendor patch, against the
    extracted source item): version 1, a decisions list, each
    entry with an id (the original stable id), a source_digest
    (the sha256 of the extracted source item file), option
    bindings (option letters to option texts), and a decision
    in approved/pending/rejected. No duplicate ids. A malformed
    file fails loudly before export; it is never guessed.
    Returns (doc, None) on success, (None, error) otherwise.
    """
    if path is None:
        return None, None
    path = Path(path)
    if not path.is_file():
        return None, "repair overlay %s is missing" % path
    try:
        doc = json.loads(path.read_text(encoding="utf-8"))
    except Exception as exc:
        return None, "repair overlay %s is not valid JSON: %s" % (path, exc)
    if not isinstance(doc, dict):
        return None, "repair overlay %s is not a JSON object" % path
    if doc.get("version") != 1:
        return None, ("repair overlay %s has version %r, want 1"
                      % (path, doc.get("version")))
    decisions = doc.get("decisions")
    if not isinstance(decisions, list):
        return None, ("repair overlay %s has no decisions list" % path)
    seen: set[str] = set()
    for pos, entry in enumerate(decisions):
        where = "repair overlay decision %d" % pos
        if not isinstance(entry, dict):
            return None, "%s is not an object" % where
        qid = str(entry.get("id") or "").strip()
        if not qid:
            return None, "%s has no id" % where
        if qid in seen:
            return None, "%s repeats id %s" % (where, qid)
        seen.add(qid)
        digest = str(entry.get("source_digest") or "").strip()
        if len(digest) != 64 or any(
                c not in "0123456789abcdef" for c in digest.lower()):
            return None, ("%s for %s has no sha256 source_digest"
                          % (where, qid))
        bindings = entry.get("option_bindings")
        if not isinstance(bindings, dict) or not bindings:
            return None, ("%s for %s has no option_bindings"
                          % (where, qid))
        for letter, text in bindings.items():
            if not isinstance(letter, str) or len(letter) != 1 \
                    or letter not in "ABCDEFGH":
                return None, ("%s for %s names bad option %r"
                              % (where, qid, letter))
            if not isinstance(text, str) or not text.strip():
                return None, ("%s for %s has an empty binding for %s"
                              % (where, qid, letter))
        if entry.get("decision") not in (
                "approved", "pending", "rejected"):
            return None, ("%s for %s has no approved, pending or "
                          "rejected decision" % (where, qid))
    return doc, None


def _read_receipt_holds(path: Path) -> list[dict]:
    """Flagged entries for the receipt holds in one
    receipt-holds.json file (t377u under t436u). Items first,
    then facts, each once. Empty when the file is missing or
    unreadable. Under owner rule t436u a dependent item that is
    verified by another check goes to ready-exams flagged, not
    held: each entry carries its flag (the reason head), the
    reason string unchanged ("receipt_unverified: <receipt_id>"
    and "fact_receipt_unverified: <receipt_id>"), and the C4
    fallback confidence of 50 (verified by another check). The
    name stays _read_receipt_holds because the file it reads is
    receipt-holds.json; the entries it returns are flags.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    out: list[dict] = []
    for it in data.get("held_items") or []:
        if not isinstance(it, dict):
            continue
        reason = str(it.get("reason") or "")
        out.append({"id": str(it.get("question_key") or ""),
                    "flag": "receipt_unverified",
                    "reason": reason,
                    "stage": "receipt_verification",
                    "fix_hint": "fix or replace the receipt, then rerun",
                    "confidence_pct": 50,
                    "confidence_source": "fallback"})
    for fc in data.get("held_facts") or []:
        if not isinstance(fc, dict):
            continue
        reason = str(fc.get("reason") or "")
        out.append({"id": str(fc.get("fact_id") or ""),
                    "flag": "fact_receipt_unverified",
                    "reason": reason,
                    "stage": "receipt_verification",
                    "fix_hint": "fix or replace the receipt, then rerun",
                    "confidence_pct": 50,
                    "confidence_source": "fallback"})
    return out


def _read_style_holds(path: Path) -> list[dict]:
    """Flagged entries for the P18 style failures in one
    explanation-style.json file. Each failed explanation flags
    its item with reason explanation_style_failed and the failed
    rules. Empty when the file is missing or unreadable. Under
    owner rule t436u a style failure is a flag, not a hold: the
    question and key are verified and only the explanation prose
    needs a rewrite. The confidence is the C4 fallback of 50
    (verified by another check). The name stays
    _read_style_holds because the file it reads is the style
    report; the entries it returns are flags.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    out: list[dict] = []
    for item in data.get("failed") or []:
        if not isinstance(item, dict):
            continue
        qid = str(item.get("question_key") or "")
        if not qid:
            continue
        rules = ", ".join(str(r) for r in (item.get("failed_rules") or []))
        out.append({"id": qid,
                    "flag": "explanation_style_failed",
                    "reason": "explanation_style_failed: " + rules,
                    "stage": "explanation_style",
                    "fix_hint": "rewrite the explanation to the P18 style, then rerun",
                    "confidence_pct": 50,
                    "confidence_source": "fallback"})
    return out


def _default_authoring(raw_dir, exam):
    """ORDER-014 G3 defaults for the authored-fields merge.

    Returns (explanations_dir, pages) where explanations_dir is
    exams/<CODE>/authoring/explanations/ when it holds explanation
    records, else None, and pages is the sorted list of
    exams/<CODE>/authoring/pages/*.json when that dir exists, else
    []. When the files are absent, both stay empty, so a run with
    no authoring files keeps today's behavior.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None, []
    explanations_dir = None
    cand = root / "authoring" / "explanations"
    if cand.is_dir() and any(cand.glob("*.json")):
        explanations_dir = cand
    pages = []
    pages_dir = root / "authoring" / "pages"
    if pages_dir.is_dir():
        pages = sorted(pages_dir.glob("*.json"))
    return explanations_dir, pages


def _default_template_v1_references(raw_dir, exam):
    """ORDER-021 X4 default for the Template v1 references file.

    When --template-references is absent and
    exams/<CODE>/research/references-verified.json exists under
    --raw-dir, use it. The topics sidecar is discovered by the
    builder next to that file. When the file is absent, returns
    None and the Template v1 step is skipped.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None
    cand = root / "research" / "references-verified.json"
    if cand.is_file():
        return cand
    return None


def _read_facts_texts(path):
    """{fact id: text} from a research facts file, or {}.

    A missing or unparsable file reads as no facts. The caller
    falls back to the exam code, and the content gate owns the
    missing-facts block.
    """
    if not path:
        return {}
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    texts = {}
    if isinstance(data, dict):
        for item in data.get("facts") or []:
            if isinstance(item, dict) and item.get("id"):
                texts[str(item["id"])] = str(item.get("text") or "")
    return texts


def _default_facts_path(raw_dir, exam):
    """Research facts file under --raw-dir, when it exists."""
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None
    cand = root / "research" / "facts.json"
    return cand if cand.is_file() else None


def _exam_in_links(links, exam):
    """True when the exam-links catalog lists this exam code."""
    if not links:
        return False
    try:
        import csv
        with Path(links).open(newline="", encoding="utf-8") as fh:
            for cand in csv.DictReader(fh):
                if (cand.get("exam_code") or cand.get("code")) == exam:
                    return True
    except (OSError, ValueError):
        return False
    return False


def _catalog_vendor_slug(workspace, raw_dir, exam):
    """Vendor slug from workspace catalog.csv, else the manifest."""
    if workspace is not None:
        try:
            import csv
            catalog = Path(workspace) / "catalog.csv"
            if catalog.is_file():
                with catalog.open(newline="", encoding="utf-8") as fh:
                    for row in csv.DictReader(fh):
                        slug = str(row.get("vendor_slug") or "").strip()
                        if slug:
                            return slug
        except (OSError, ValueError):
            pass
    if raw_dir is not None:
        root = _exam_root_from_raw_dir(raw_dir, exam)
        if root is not None:
            manifest = root / "manifest.json"
            try:
                data = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            if isinstance(data, dict):
                slug = str(data.get("vendor_slug") or "").strip()
                if slug:
                    return slug
    return None


def _exam_slug(code):
    """Exam slug: the code lowercased, every non-alphanumeric run
    turned into one hyphen (2V0-21.23 becomes 2v0-21-23). This is
    a mechanical transform of the code, not a guessed name."""
    out = []
    last_hyphen = True
    for ch in str(code or "").lower():
        if ch.isalnum():
            out.append(ch)
            last_hyphen = False
        elif not last_hyphen:
            out.append("-")
            last_hyphen = True
    return "".join(out).strip("-")


def _template_metadata(site, exam, vendor, certification, version,
                       raw_dir=None, workspace=None, skill_root=None,
                       facts_path=None, vendor_slug=None,
                       catalog_exam=True):
    """Vendor, certification, exam name and version for Template v1.

    ORDER-022 Z2: the values come from the config map and the
    research facts file, never from the site file exam block.
    Resolution order:
    - vendor_slug: the explicit --template-vendor-slug flag, else
      workspace catalog.csv vendor_slug, else the manifest
      vendor_slug.
    - vendor: the explicit --template-vendor flag (a manual local
      override, logged when used), else the display name from the
      config map by that slug.
    - certification: the explicit --template-certification flag,
      else facts.json fact-related_certification, else the exam
      code.
    - exam name: facts.json fact-official_name, else the exam code.
    - exam slug: the exam code lowercased with every
      non-alphanumeric run turned into one hyphen.
    - version: the explicit --template-version flag, else the
      guide date from facts.json
      fact-skills_measured_or_version_date as both version_code
      and effective_date, else "1".
    Returns a dict with vendor, vendor_slug, certification,
    exam_name, exam_slug, version, version_code, effective_date
    and held_reason. When the run is a catalog exam and the slug
    has no map entry, held_reason reads
    vendor_display_name_missing and vendor reads "". The site
    file exam block is never read for a catalog exam. For a run
    with no exam-links catalog at all (synthetic and local
    fixture runs, which have no official source to consult) the
    old site-file values are kept as a legacy fallback, so those
    runs keep working without a catalog. The pipeline always
    passes --exam-links in production, so every real run takes
    the strict path. The vendor-patch guard (removing the
    'Vendor' placeholder fallback in the vendor exam_header)
    is done in 0.2.70 as vendor patch p062 (ORDER-023 A5),
    agreed by Exam: a missing name now holds with
    vendor_display_name_missing and never writes 'Vendor'.
    """
    import re
    if skill_root is None:
        skill_root = SKILL_ROOT
    loader_path = Path(skill_root) / "scripts" / "vendor_display_names.py"
    display_name = None
    mapping = {}
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "vendor_display_names", loader_path)
        loader = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(loader)
        mapping = loader.load_map(skill_root)
    except (OSError, ValueError) as exc:
        # No exception detail is printed: it can name a path.
        print("run_three_phase: vendor map unreadable")
        mapping = {}
        loader = None
    slug = vendor_slug or _catalog_vendor_slug(workspace, raw_dir, exam)
    if facts_path is None and raw_dir is not None:
        default_facts = _default_facts_path(raw_dir, exam)
        facts_path = default_facts
    facts = _read_facts_texts(facts_path)
    held_reason = None
    manual_override = []
    if vendor:
        manual_override.append("vendor")
    else:
        if loader is not None and slug:
            vendor = loader.display_name_for(slug, mapping)
        if not vendor and catalog_exam:
            held_reason = "vendor_display_name_missing"
            vendor = ""
    if not certification:
        certification = facts.get("fact-related_certification") or ""
    else:
        manual_override.append("certification")
    if not certification and catalog_exam:
        certification = exam
    exam_name = facts.get("fact-official_name") or ""
    if not exam_name and catalog_exam:
        exam_name = exam
    version_code = None
    effective_date = None
    if not version:
        date_text = facts.get("fact-skills_measured_or_version_date") or ""
        match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", date_text)
        if match:
            month, day, year = (int(match.group(1)),
                                int(match.group(2)), int(match.group(3)))
            if 1 <= month <= 12 and 1 <= day <= 31:
                effective_date = "%04d-%02d-%02d" % (year, month, day)
                version_code = effective_date
                version = effective_date
    else:
        manual_override.append("version")
    if not version:
        version = "1"
    if manual_override:
        print("run_three_phase: manual Template v1 override: %s"
              % ", ".join(manual_override))
    if not catalog_exam:
        # Legacy fallback for runs with no exam-links catalog
        # (synthetic and local fixture runs only). The site file
        # values are used only here, never for a catalog exam.
        data = _read_json_file(site, {})
        block = data.get("exam") if isinstance(data, dict) else {}
        if not isinstance(block, dict):
            block = {}
        if not vendor:
            vendor = str(block.get("vendor") or exam)
        if not certification:
            certification = str(block.get("certification") or exam)
        if not exam_name:
            exam_name = str(block.get("name") or exam)
    return {
        "vendor": vendor or "",
        "vendor_slug": slug or "",
        "certification": certification or "",
        "exam_name": exam_name or "",
        "exam_slug": _exam_slug(exam),
        "version": version,
        "version_code": version_code,
        "effective_date": effective_date,
        "held_reason": held_reason,
    }

def _template_vendor_slug(raw_dir, exam, explicit):
    """Catalog vendor_slug for the Template v1 header (Z1/Z2).

    Explicit --template-vendor-slug wins, else the exam
    manifest vendor_slug under --raw-dir. Never the site file:
    the v2 exam block has no slug field and its vendor string
    is the wrong source for the header.
    """
    if explicit:
        return explicit
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is not None:
        manifest = _read_json_file(root / "manifest.json", {})
        slug = manifest.get("vendor_slug")
        if isinstance(slug, str) and slug.strip():
            return slug.strip()
    return None


def _find_official_domains_file(ws, raw_dir, exam):
    """The official domain list for the mapper, first one that exists.

    ORDER-029 item 6: the mapper was called with only
    <workspace>/domains.json, the copy prepare_exam_workspace.py
    makes from docs/musi/domains/<exam>.json. That copy exists
    only when the docs file exists, and it exists for the pilot
    only, so every other exam errored with "domains.json not
    found" and mapped nothing. The list also lives in two other
    official places, checked in order: the docs file itself
    under the raw-exam repo root, and the research domains file
    exams/<CODE>/research/domains.json written by
    research_exam_domains.py. Returns None when no list exists
    anywhere; the caller then passes <workspace>/domains.json
    and the mapper, in --flag-unmapped mode, flags every
    question domain_unmapped and records the missing list.
    """
    ws = Path(ws)
    cand = ws / "domains.json"
    if cand.is_file():
        return cand
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is not None:
        repo_cand = (root.parent.parent / "docs" / "musi" / "domains"
                     / (exam + ".json"))
        if repo_cand.is_file():
            return repo_cand
        research_cand = root / "research" / "domains.json"
        if research_cand.is_file():
            return research_cand
    return None


def _default_template_v1_domains(raw_dir, exam):
    """Domains file for the Template v1 build, when present.

    docs/musi/domains/<CODE>.json under the repo root carries
    the guide section numbers (D1 is 1) and, when non-null,
    official weights. The file lives under docs/ in raw-exam,
    never under exams/, so the repo root is the exam folder's
    parent's parent in both --raw-dir shapes (the same root
    prepare_exam_workspace.py uses). Absent means no guide
    numbers and no weights from that file; the builder numbers
    sections by first-seen order and blocks on missing weights
    unless a --template-weights file supplies them.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None
    repo_root = root.parent.parent
    cand = repo_root / "docs" / "musi" / "domains" / (exam + ".json")
    if cand.is_file():
        return cand
    return None


def _default_template_v1_research_domains(raw_dir, exam):
    """Research domains file for P21 derived weights, when present.

    research/domains.json under the exam folder is the research
    file ORDER-023 addendum A2 defines: every section and
    objective of the official exam guide with its source URL,
    page and receipt id, and a null weight when the guide states
    no percentages. Absent means no official guide was captured
    in research, so the derive step cannot run and the Template
    v1 build is held with no_official_exam_guide (P11) unless a
    --template-weights file supplies weights.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None
    cand = root / "research" / "domains.json"
    if cand.is_file():
        return cand
    return None


def _default_template_v1_domain_map(workspace, exam):
    """Reviewed domain map written by this run, when present."""
    cand = Path(workspace) / "out" / exam / "phase-reports" \
        / "domain-mapping.json"
    if cand.is_file():
        return cand
    return None


def _default_template_v1_receipts_dir(raw_dir, exam):
    """Saved receipts dir for reference titles, when present."""
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return None
    cand = root / "review" / "receipts"
    if cand.is_dir() and any(cand.glob("*.source.json")):
        return cand
    return None



def _ready_flags_sidecar_path(ws: Path, exam: str) -> Path:
    """The ready-flags sidecar path in the workspace.

    The task path is exams/<CODE>/review/ready-flags-<CODE>.json;
    in a run workspace that is <ws>/out/<exam>/review/ready-flags-
    <exam>.json, the workspace analog of the raw-exam review dir.
    """
    return ws / "out" / exam / "review" / ("ready-flags-%s.json" % exam)


def _run_ready_flags_writer(args, ws: Path, exam: str, reports: Path,
                            site: Path, merge: bool = False) -> Path | None:
    """Write (or merge) the ready-flags sidecar for this run.

    Stage 1 (before the import gate) builds the sidecar from the
    export, receipt, style and answer-keys reports and marks
    reviewer_needed on the flagged items in the site file, so the
    import gate hashes the marked file. Stage 2 (after the
    publish-ready check) merges the publish-ready flags in, but
    never touches the site file: the import gate already hashed
    it, so a later site edit would break promotion. ORDER-028
    item B: stage 1 also reads the domain-mapping report, so the
    mapper flags from --flag-unmapped survive the rebuild
    instead of being wiped with the old sidecar. Never fails
    the run: a writer failure is printed and the run continues
    without a sidecar, so the gates keep today's behavior.
    Returns the sidecar path when it exists, else None.
    """
    sidecar = _ready_flags_sidecar_path(ws, exam)
    cmd = [args.python, str(HERE / "write_ready_flags.py"),
           "--exam", exam, "--site-file", str(site),
           "--output", str(sidecar)]
    cannot = ws / "out" / exam / "export" / "cannot-convert.json"
    if cannot.is_file():
        cmd.extend(["--cannot-convert", str(cannot)])
    # ORDER-029 items 3 and 4: questions.json (the vendor
    # technical bank) carries the stem and the bank type for
    # held items, which the ship-flagged decision needs.
    questions = ws / "out" / exam / "questions.json"
    if questions.is_file():
        cmd.extend(["--questions", str(questions)])
    # ORDER-029 item 7: an exported fidelity row that carries a
    # flag ships with that flag in the sidecar too.
    fidelity = ws / "out" / exam / "export" / "fidelity.json"
    if fidelity.is_file():
        cmd.extend(["--fidelity", str(fidelity)])
    # ORDER-029 item 13 (t435u): the researched-keys overlay, so
    # an answer_count_mismatch item ships with its researched
    # answer, confidence and citation when one exists. raw_dir
    # may be absent (a run without a raw dir), so getattr, not
    # a direct attribute, and no overlay is passed then.
    researched_keys = _find_researched_keys_path(
        ws, getattr(args, "raw_dir", None), exam)
    if researched_keys is not None:
        cmd.extend(["--researched-keys", str(researched_keys)])
    domain_mapping = reports / "domain-mapping.json"
    if domain_mapping.is_file():
        cmd.extend(["--domain-mapping", str(domain_mapping)])
    receipt_holds = reports / "receipt-holds.json"
    if receipt_holds.is_file():
        cmd.extend(["--receipt-holds", str(receipt_holds)])
    style_report = reports / "explanation-style.json"
    if style_report.is_file():
        cmd.extend(["--style-report", str(style_report)])
    applied = reports / "answer-keys-applied.json"
    if applied.is_file():
        cmd.extend(["--answer-keys-applied", str(applied)])
    publish_report = reports / "publish-ready.json"
    if merge and publish_report.is_file():
        cmd.extend(["--publish-ready", str(publish_report)])
    if merge:
        cmd.append("--merge")
    if not merge:
        # Stage 1 always rebuilds from the current reports and
        # marks the site file; stage 2 merges and never touches
        # the site file (the import gate already hashed it).
        cmd.append("--mark-site")
    try:
        rc = run_cmd(cmd, allowed=(0, 1, 2))
    except SystemExit:
        print("run_three_phase: ready-flags writer failed; "
              "the run continues without a sidecar")
        return sidecar if sidecar.is_file() else None
    except OSError as exc:
        print("run_three_phase: ready-flags writer skipped: %s" % exc)
        return sidecar if sidecar.is_file() else None
    if rc != 0:
        print("run_three_phase: ready-flags writer exit %d; "
              "the run continues" % rc)
    return sidecar if sidecar.is_file() else None


def _publish_ready_flags(sidecar: Path | None) -> list[str]:
    """--ready-flags flag for check_publish_ready.py.

    When the sidecar exists, the checker reads it and turns a
    named reason into a t436u flag instead of a hold. When it
    does not exist, the flag is omitted and the check keeps
    today's behavior.
    """
    if sidecar is None:
        return []
    path = Path(sidecar)
    return ["--ready-flags", str(path)] if path.is_file() else []


def _publish_ready_sidecars(raw_dir, exam):
    """Extra flags for check_publish_ready.py from committed sidecars.

    When exams/<CODE>/research/references-verified.json exists under
    --raw-dir, pass it as --references so the publish-ready check
    counts verified references instead of reporting every item
    no_references. When the topics sidecar topics-<CODE>.json sits
    next to it, pass it as --topics. Both flags are omitted when
    the files are absent, so a run without sidecars keeps today's
    behavior. Returns a list of extra command line flags.

    ORDER-021 fold: a sidecar file that exists but is not valid
    JSON is skipped, not passed. The checker treats an explicitly
    passed sidecar as required and exits 1 on invalid JSON, so
    passing a corrupt file would fail the whole run at the
    publish-ready step, while the same corrupt file only fails
    the Template v1 build (which is reported, not fatal). A
    corrupt committed sidecar is a data problem, not a builder
    fault, so it must not stop the build (owner rule, ORDER-020
    addendum A1). Skipping it is visible: the checker then
    reports no_references (or no_topic) for the items, and the
    Template v1 step records its own failure in the summary.
    A warning is printed so the run log names the skipped file.
    """
    root = _exam_root_from_raw_dir(raw_dir, exam)
    if root is None:
        return []
    flags = []
    references = root / "research" / "references-verified.json"
    if references.is_file():
        if _is_valid_json_file(references):
            flags.extend(["--references", str(references)])
        else:
            print("run_three_phase: references sidecar %s is not "
                  "valid JSON; skipped for publish-ready"
                  % references)
    topics = root / "research" / ("topics-%s.json" % exam)
    if topics.is_file():
        if _is_valid_json_file(topics):
            flags.extend(["--topics", str(topics)])
        else:
            print("run_three_phase: topics sidecar %s is not valid "
                  "JSON; skipped for publish-ready" % topics)
    return flags


def _publish_ready_domain_map(domain_report):
    """--domain-map flag for check_publish_ready.py.

    When the reviewed domain-mapping report exists, pass its
    path so the publish-ready check reads the mapped domain
    (ORDER-022 Y2/Z5). When it does not exist, the flag is
    omitted and the run goes on; the checker then reports
    topics from the site file and sidecar only.
    """
    path = Path(domain_report)
    return ["--domain-map", str(path)] if path.is_file() else []


def _publish_ready_explanations_dir(explanations_dir):
    """--explanations-dir flag for check_publish_ready.py.

    When the authoring explanations dir exists, pass it so the
    publish-ready check runs the topic_mismatch gate (ORDER-023
    A8): every explanation record topic must equal the mapped
    domain. When it does not exist, the flag is omitted and the
    gate stays off; the checker then reports topics without
    comparing record topics.
    """
    if explanations_dir is None:
        return []
    path = Path(explanations_dir)
    return ["--explanations-dir", str(path)] if path.is_dir() else []


def _is_valid_json_file(path):
    """True when path exists and parses as JSON, else False."""
    try:
        with open(path, encoding="utf-8") as fh:
            json.load(fh)
    except (OSError, ValueError):
        return False
    return True


def _build_publish_facts(site: Path, domain_report: Path) -> dict:
    """Facts for check_publish_ready.py, built only from this run.

    Only values this run already measured are filled in: the exam
    code from the site file, the mapped domain names from the
    domain-mapping report, and per-question topics from the site
    file. Everything else (exam existence, duration, official
    counts, exam_v2, practice mode, site defects, reviewer,
    rubrics) stays absent, so the publish-ready check reports
    those as not ready instead of the runner inventing them.
    """
    facts: dict = {"exam_code": ""}
    try:
        doc = json.loads(Path(site).read_text(encoding="utf-8"))
    except Exception:
        return facts
    if isinstance(doc, dict):
        facts["exam_code"] = str((doc.get("exam") or {}).get("exam_code") or "")
        topics = {}
        for q in doc.get("questions") or []:
            if isinstance(q, dict) and q.get("topic"):
                topics[str(q.get("question_key") or "")] = q.get("topic")
        if topics:
            facts["topics"] = topics
    domains = _read_json_file(domain_report, {})
    names = sorted({row.get("domain") for row in domains.get("mapped") or []
                    if isinstance(row, dict) and row.get("domain")})
    if names:
        facts["domains"] = names
    return facts


def _read_json_file(path, default):
    """Read a JSON file, returning default when it is missing or bad."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _read_json_strict(path):
    """Read a JSON file strictly: (doc, error).

    error is None on success, else a short reason string naming
    the problem ("missing file", "not valid JSON"). Unlike
    _read_json_file, a missing file, bad JSON or an unreadable
    file is reported, never silently defaulted: reconciliation
    evidence must be explicit, not assumed. The caller decides
    whether the error is a failure or a skip.
    """
    try:
        text = Path(path).read_text(encoding="utf-8")
    except OSError:
        return None, "missing file"
    try:
        return json.loads(text), None
    except ValueError:
        return None, "not valid JSON"


def _reason_head(reason):
    """The machine-readable head of a hold reason (before the first ';')."""
    return str(reason or "").split(";", 1)[0].strip()


_FIX_HINTS = {
    "held_out_of_scope": "Exam ruling: out of scope; stays held, never public",
    "held_source_pdf_page": "Repair or re-extract the source PDF page, then rebuild",
    "held_source_image": "Restore the exhibit image in the run media, then rebuild",
    "held_validate_site": "Fix the validation failure for that question, then rebuild",
    "no_type_rule_matched": "Review the extracted layout for a supported question type; keep held if uncertain",
    "multiple_select_empty_key": "Keep held until the source supports all required selections",
    "cloze_lettered_options_conflict": "Review the conflicting fill-in and choice layout; keep held if uncertain",
    "type_rule_conflict_unmapped_answer": "Review the question type and source answer choices; keep held if uncertain",
    "ordering_steps_missing": "Verify all ordering steps in the source; keep held if any are missing",
    "domain_unmapped": "Add a reviewed domain row naming an official domain",
    "reviewer_graded": "A human reviewer must build and grade this item",
}


def _fix_hint_for(reason):
    """A short fix hint for a hold reason, by its machine-readable head."""
    head = _reason_head(reason)
    if head in _FIX_HINTS:
        return _FIX_HINTS[head]
    if head.startswith("duplicate_of"):
        return "Duplicate; kept held, no fix needed"
    return "See the run report for the hold detail"


# Public-output rule (ORDER-027 item 2): public output carries only
# codes and counts. A hold reason is reduced to its machine-readable
# code; everything after it (OCR words, missing words, stem text,
# option text, media file names, citations) stays in the private
# run reports only. The same rule is applied in batch_summary.py,
# batch_status.py and check_public_safety.py.
_QUOTED_RX = re.compile(r'"[^"]*"|\'[^\']*\'')
_BRACED_RX = re.compile(r"\{[^}]*\}|\[[^\]]*\]|\([^)]*\)")


def _strip_quoted(text):
    """Drop quoted, braced and bracketed spans from a message.

    Quoted spans are where exam text hides: option text in
    single quotes, an answer entry repr in braces, a word list
    in brackets. What is left is the templated message only.
    """
    out = _QUOTED_RX.sub("", str(text or ""))
    out = _BRACED_RX.sub("", out)
    return re.sub(r"\s+", " ", out).strip(" ;:,.").strip()


def _public_reason(reason):
    """The public code for a hold reason, or "held".

    A reason shaped "code; detail" or "code: detail" gives the
    code. A sentence-shaped reason (for example the OCR reason
    "OCR words below 90: sample (50.0)") gives a known code by
    keyword, never the sentence itself. Anything else is "held":
    the count still shows, and the full reason stays private.
    """
    text = _strip_quoted(reason)
    original = str(reason or "").strip()
    producer_clauses = [part.strip().casefold()
                        for part in original.split(";")]
    # Fidelity can add other diagnostics after these two decisive
    # producer clauses. They do not make an undetected owner key
    # representable. Publish only the code, never the extra detail.
    if producer_clauses[:2] == [
        "key must be a single index", "no text key and no pixel marks"
    ]:
        return "answer_key_not_detected"
    # Match the exporter's exact missing-key diagnosis before
    # stripping detail. A conflicting or malformed key is not this case.
    if text.strip().casefold() == (
        "key must be a single index; no text key and no pixel marks"
    ):
        return "answer_key_not_detected"
    # A marked key with no matching visible answer option is a
    # different hold. Recognize only the exporter's templated clauses;
    # never emit the letter, option text, or trailing OCR excerpt.
    clauses = [part.strip() for part in text.casefold().split(";")]
    if (len(clauses) >= 2 and clauses[0] == "key must be a single index"
            and re.fullmatch(r"answer letter [a-z] has no matching option",
                             clauses[1])):
        return "answer_option_not_found"
    # Match both fixed p064 producer clauses; do not classify free-form text.
    # Any trailing fidelity detail stays private. The question remains held.
    if producer_clauses[:2] == [
        "cannot_convert: no type rule matched the stem, options or layout",
        "type was not guessed",
    ]:
        return "no_type_rule_matched"
    # Fixed producer facts only; later fidelity text may contain source material.
    if producer_clauses[:2] == [
        "text cloze item also has lettered options",
        "no type rule matched",
    ]:
        return "cloze_lettered_options_conflict"
    if producer_clauses[:2] == [
        "type rules not unique: true_false, multiple_select",
        "answer letters do not map to existing choice ids",
    ]:
        return "type_rule_conflict_unmapped_answer"
    # Fidelity found text in the draft that it could not trace to the source.
    # Preserve only the reason code; the extracted words remain private.
    first_clause = original.split(";", 1)[0].strip()
    # A quoted-only first clause is private payload, not a diagnostic.
    # Do not let stripping it shift unknown suffix text into the code slot.
    if first_clause and not _strip_quoted(first_clause):
        return "held"
    # The case-study producer percent-reprs the title. Accept a quoted
    # title only in its exact conflict template and never emit it.
    case_title = r"""(?:'(?:[^'\\\r\n]|\\.)*'|"(?:[^"\\\r\n]|\\.)*")"""
    if re.match(
        rf"case study: case study {case_title} text differs from the copy in "
        r"q[0-9]{3,}(?:o[0-9]+)?(?:\s*;|$)",
        original, re.IGNORECASE,
    ):
        return "case_study_context_conflict"
    if re.fullmatch(r"extra words: \S.*", first_clause, re.IGNORECASE):
        return "fidelity_extra_words"
    if re.fullmatch(r"missing words: \S.*", first_clause, re.IGNORECASE):
        return "fidelity_missing_words"
    # These are fixed first clauses from the technical export producer.
    # Do not classify a quoted question, a near-match, or trailing prose.
    hold_clauses = {
        "answer key is not certain": "answer_key_uncertain",
        "multiple_select key is empty": "multiple_select_empty_key",
        "ordering needs at least two lettered steps": "ordering_steps_missing",
        ("ordering answer does not use every step exactly once "
         "(the site ordering type has no unused steps)"): "ordering_answer_not_permutation",
        "drop-down marker is present but blanks were not read reliably": "dropdown_blanks_unreadable",
        "drag drop marker is present but pairs were not read reliably": "drag_drop_pairs_unreadable",
        "yes/no marker is present but matrix rows were not read reliably": "yes_no_rows_unreadable",
        "hotspot marker is present but regions were not read reliably": "hotspot_regions_unreadable",
        "case study: case study block has no identifiable question sentence": "case_study_context_unresolved",
    }
    if first_clause.casefold() in hold_clauses:
        return hold_clauses[first_clause.casefold()]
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
    if "reviewer-graded" in low and "never auto-built" in low:
        return "reviewer_graded"
    return "held"


def _public_message(text):
    """The public form of a templated message (review rejections).

    Quoted and braced spans are dropped, so an answer entry repr
    or a quoted key never reaches public output. A message that
    is only a qid and generic words survives unchanged, for
    example "no item for qid q001". Anything left empty is "held".
    """
    out = _strip_quoted(text)
    return out or "held"


_SAFE_FIX_HINTS = frozenset([
    "See the run report for the hold detail",
    "Duplicate; kept held, no fix needed",
    "fix the import failure, then rerun",
    "fix or replace the receipt, then rerun",
    "rewrite the explanation to the P18 style, then rerun",
    "Add an entry for this slug to config/vendor_display_names.json "
    "with the official brand spelling from the vendor official site.",
])


def _public_fix_hint(reason, hint=None):
    """A public fix hint: a known generic hint, or the map value.

    A caller hint is kept only when it is one of the known
    generic hints. A hint naming a media file (for example
    "Restore the exhibit image p-3.jpg ...") is replaced by the
    generic map hint, because the file name is exam media.
    """
    if hint and str(hint) in _SAFE_FIX_HINTS:
        return str(hint)
    return _fix_hint_for(_public_reason(reason))


def _public_step_name(step):
    """The public name of a failed step: a script name or a label.

    A full command line ("python scripts/check_content_gate.py
    --site-file ...") becomes its script name only, so workspace
    paths never reach public output. A label with no script
    ("receipt verification (see ...)") keeps its words before
    any parenthetical.
    """
    text = str(step or "").strip()
    if not text:
        return ""
    for token in text.split():
        if token.endswith(".py"):
            return Path(token).name
    label = text.split("(", 1)[0].strip()
    if label and re.fullmatch(r"[A-Za-z][A-Za-z0-9_ ]*", label):
        return label
    return "failed_step"
# ORDER-027 item 4: the status for a run that exported nothing.
# An all-held exam is a successful run with nothing exportable yet,
# not a failed run. The status string is the same in the run summary,
# the status file and the batch summary, so the three places agree.
NOTHING_EXPORTABLE_YET = "nothing_exportable_yet"

# t134 reporting definitions, defined once here and used by every
# summary count: flagged_shipped is the flagged questions present
# in the final site file; flagged_total is every distinct flagged
# question the run recorded, shipped plus held. flagged_count is
# kept as the shipped count for stored-summary readers.
FLAGGED_SHIPPED_DEFINITION = (
    "flagged questions present in the final site file")
FLAGGED_TOTAL_DEFINITION = (
    "distinct flagged questions recorded, shipped plus held")


def _intake_reconciliation(dispatched, exported_ids, held_items,
                           duplicate_items, dispatched_ids=None):
    """t134 intake gate: dispatched = accounted, or fail loudly.

    Accounted is exported plus held with a reason plus removed
    duplicates with a retained link. A held item without a reason,
    a duplicate identity, an overlap, or any unaccounted remainder
    fails with the IDs or counts named. Source-material failures
    are held items with reasons and never fail this gate by
    themselves; only unaccounted items do. When dispatched is not
    recorded (None) the gate is not_applicable, never a pass.
    """
    exported = [str(i) for i in (exported_ids or []) if str(i)]
    held = [e for e in (held_items or []) if isinstance(e, dict)]
    held_ids = [str(e.get("id") or "") for e in held if e.get("id")]
    dups = [e for e in (duplicate_items or []) if isinstance(e, dict)]
    dup_ids = [str(e.get("id") or e.get("removed_id") or "")
               for e in dups if e.get("id") or e.get("removed_id")]
    failures = []
    for label, ids in (("exported", exported), ("held", held_ids),
                       ("duplicate", dup_ids)):
        seen = set()
        for qid in ids:
            if qid in seen:
                failures.append(
                    "duplicate identity in %s: %s" % (label, qid))
            seen.add(qid)
    overlap = sorted((set(exported) & set(held_ids))
                     | (set(exported) & set(dup_ids))
                     | (set(held_ids) & set(dup_ids)))
    if overlap:
        failures.append("questions counted in more than one "
                        "category: %s" % ", ".join(overlap))
    for entry in held:
        if not str(entry.get("reason") or "").strip():
            failures.append("held question %s has no reason"
                            % entry.get("id"))
    for entry in dups:
        rid = entry.get("id") or entry.get("removed_id")
        if not str(entry.get("reason") or "").strip():
            failures.append("duplicate %s has no reason" % rid)
        if not str(entry.get("kept_id") or entry.get("retained_id")
                   or entry.get("duplicate_of") or "").strip():
            failures.append(
                "duplicate %s names no retained record" % rid)
    accounted_ids = set(exported) | set(held_ids) | set(dup_ids)
    accounted = len(accounted_ids)
    unaccounted_ids = []
    if dispatched_ids:
        unaccounted_ids = sorted(
            set(str(i) for i in dispatched_ids) - accounted_ids)
        if unaccounted_ids:
            failures.append("unaccounted dispatched items: %s"
                            % ", ".join(unaccounted_ids))
    if dispatched is None:
        return {"status": "not_applicable", "dispatched": None,
                "accounted": accounted,
                "exported": len(set(exported)),
                "held": len(set(held_ids)),
                "duplicates": len(set(dup_ids)),
                "unaccounted_count": None,
                "unaccounted_ids": unaccounted_ids,
                "failures": failures}
    unaccounted = int(dispatched) - accounted
    if unaccounted > 0 and not unaccounted_ids:
        failures.append(
            "unaccounted dispatched items: %d of %d dispatched "
            "have no disposition" % (unaccounted, int(dispatched)))
    if unaccounted < 0:
        failures.append(
            "accounted items exceed dispatched by %d"
            % (-unaccounted))
    return {"status": "fail" if failures else "pass",
            "dispatched": int(dispatched), "accounted": accounted,
            "exported": len(set(exported)),
            "held": len(set(held_ids)),
            "duplicates": len(set(dup_ids)),
            "unaccounted_count": max(unaccounted, 0),
            "unaccounted_ids": unaccounted_ids,
            "failures": failures}


def _resolve_run_status(pipeline_exit, validate_pass,
                        exported_count, held_count, script_fault):
    """t134 honest status: a validated export exits 0.

    Source-material holds never make the exit nonzero when the
    export validates. A script fault, or an export that does not
    validate with questions exported, still fails loudly.
    """
    if script_fault:
        return "failed", int(pipeline_exit or 1)
    if validate_pass:
        if exported_count:
            return "ok", 0
        return NOTHING_EXPORTABLE_YET, 0
    if pipeline_exit and exported_count:
        return "failed", int(pipeline_exit)
    if not exported_count and held_count:
        return NOTHING_EXPORTABLE_YET, 0
    return ("ok", 0) if not pipeline_exit else (
        "failed", int(pipeline_exit))


def _pipeline_has_held_empty_site(ws: Path, exam: str) -> bool:
    site = ws / "out" / exam / f"{exam}.site-format.v2.json"
    doc = _read_json_file(site, {})
    return (isinstance(doc, dict) and doc.get("questions") == []
            and isinstance(doc.get("exam"), dict) and doc["exam"].get("exam_code") == exam
            and _nothing_exportable_yet(ws, exam))


def _pipeline_empty_validation_only(ws: Path, exam: str) -> bool:
    """The only allowed nonzero-to-all-held conversion is a proven empty export.

    Native wrapper failures are coarse; its private Python validator
    detail must prove that only the empty list/count was rejected.
    Unknown detail and any additional check failure stay failed.
    """
    if not _pipeline_validate_failed(ws, exam) or not _pipeline_has_held_empty_site(ws, exam):
        return False
    out = ws / "out" / exam
    site = out / f"{exam}.site-format.v2.json"
    report = _read_json_file(out / "validate-site.json", {})
    if report.get("questions") != 0 or report.get("failures") != [
            "validate_question_v2.py exit 1"]:
        return False
    detail = _read_json_file(out / "validate-site-errors.json", {})
    files = detail.get("files") if isinstance(detail, dict) else None
    if (not isinstance(files, list) or len(files) != 1
            or not isinstance(files[0], dict)
            or files[0].get("file") != str(site)
            or type(files[0].get("questions")) is not int
            or files[0]["questions"] != 0):
        return False
    errors = files[0].get("errors")
    empty_list = ("questions must contain at least one question",
                  "[main schema] $.questions: [] should be non-empty",
                  "[main schema] $.questions: [] is too short")
    empty_count = "[main schema] $.exam.question_count: 0 is less than the minimum of 1"
    return (isinstance(errors, list)
            and any(e in empty_list for e in errors)
            and all(e in (*empty_list, empty_count) for e in errors))


def _write_run_diagnostics(reports, exam, stage, exit_code,
                           error_type="", error_message="",
                           run_id="", raw_commit=""):
    """t134: write the failure cause into the stored run files.

    phase-reports/run-diagnostics.json carries the failed stage,
    exit code, sanitized cause, counts so far, last completed
    stage and input pins. No secrets and no question text: the
    message loses quoted spans and paths through _public_message.
    """
    reports = Path(reports)
    run_dir = reports.parent
    split = _read_json_file(run_dir / "extracted" / "split.json", {})
    if isinstance(split, list):
        split_items = len(split)
    elif isinstance(split, dict) and isinstance(
            split.get("items"), list):
        split_items = len(split["items"])
    elif isinstance(split, dict):
        split_items = len(split)
    else:
        split_items = 0
    cannot = _read_json_file(
        run_dir / "export" / "cannot-convert.json", None)
    site_count = 0
    for cand in (run_dir / (exam + ".site-format.v2.json"),
                 run_dir / "export"
                 / (exam + ".site-format.v2.json")):
        if cand.is_file():
            site_count = _site_question_count(cand)
            break
    stages = [
        ("split", (run_dir / "extracted" / "split.json").is_file()),
        ("dedupe", (run_dir / "dedupe.json").is_file()
         or (reports / "dedupe-report.json").is_file()),
        ("export", (run_dir / "export"
                    / "technical_report.json").is_file()
         or site_count > 0),
        ("validate_site",
         (run_dir / "validate-site.json").is_file()),
        ("package", (run_dir / "package.json").is_file()),
    ]
    last_completed = ""
    for name, done in stages:
        if done:
            last_completed = name
    record = {
        "exam_code": exam,
        "stage": _public_step_name(stage),
        "exit_code": int(exit_code),
        "error_type": str(error_type or ""),
        "error_message": _public_message(error_message),
        "counts": {"split_items": split_items,
                   "site_questions": site_count,
                   "held": len(cannot) if isinstance(
                       cannot, list) else 0},
        "last_completed_stage": last_completed,
        "run_id": str(run_id or ""),
        "raw_commit": str(raw_commit or ""),
    }
    reports.mkdir(parents=True, exist_ok=True)
    path = reports / "run-diagnostics.json"
    path.write_text(json.dumps(record, indent=2) + "\n",
                    encoding="utf-8")
    return path


def _receipt_hold_reason(entry, exam, indexed_held, site_ids):
    """Keep a held duplicate candidate with a typed reason and exact related ID.

    This is never a removal or permission to change the site or index.
    Do not normalize uncertain, foreign or missing-target diagnostics.
    """
    reason = str(entry.get("reason") or "")
    stage = str(entry.get("stage") or "")
    result = {"reason": reason, "stage": stage}
    qid = str(entry.get("id") or "")
    match = re.fullmatch(r"duplicate_of (" + re.escape(exam) + r"-q[0-9]{3,}(?:o[0-9]+)?)", reason)
    if (stage == "export" and qid in indexed_held and match
            and match[1] != qid and match[1] in site_ids):
        result.update(reason="duplicate_candidate_held", related_id=match[1])
    return result


def _hold_reason_counts(held_items):
    """{hold reason code: count} for held items, codes only.

    The head of each reason (before the first ";") is the
    machine-readable code; no question text or stem text is used,
    so the counts are safe for public output.
    """
    counts: dict[str, int] = {}
    for entry in held_items or []:
        reason = entry.get("reason") if isinstance(entry, dict) else ""
        head = _reason_head(reason) or "held"
        counts[head] = counts.get(head, 0) + 1
    return dict(sorted(counts.items()))


def _exported_count(ws: Path, exam: str):
    """Questions in the site file, or None when it cannot be read."""
    for cand in (ws / "out" / exam / (exam + ".site-format.v2.json"),
                 ws / "out" / exam / "export"
                 / (exam + ".site-format.v2.json")):
        if cand.is_file():
            data = _read_json_file(cand, {})
            questions = data.get("questions") if isinstance(data, dict) else None
            return len(questions) if isinstance(questions, list) else None
    return None


def _nothing_yet_status(exam: str, exported, held_items):
    """The status dict for a run with nothing exportable yet."""
    return {
        "exam_code": exam,
        "status": NOTHING_EXPORTABLE_YET,
        "state": NOTHING_EXPORTABLE_YET,
        "exported": exported,
        "held_count": len(held_items or []),
        "hold_reason_counts": _hold_reason_counts(held_items),
        "message": "nothing exportable yet",
    }


def _write_status_file(reports: Path, exam: str, status: dict) -> None:
    """Write the run status file next to the phase reports.

    The file lives at out/<exam>/status.json, the run folder, so
    the batch summary and the batch status reader find it with
    the stored run files. A write failure never fails the run.
    """
    try:
        target = Path(reports).parent / "status.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(status, indent=2) + "\n",
                          encoding="utf-8")
    except Exception as exc:
        print("run_three_phase: status file not written: %s" % exc)


def _collect_held_items(cannot, work, validate_held):
    """Every held item in one place: [{id, reason, stage, fix_hint}].

    ORDER-020 W0: the export holds come from cannot-convert.json (or
    the worklist when it is absent, as before), and the gate holds
    come from validate-site.json ("held"). One entry per question,
    sorted by id; an item held twice keeps its export entry. Also
    returns (held_unmapped, held_out_of_scope): a held_out_of_scope
    item is not domain_unmapped, so it never flips domain_mapping.
    """
    items: list[dict] = []
    seen: set[str] = set()

    def add(qid, reason, stage, fix_hint=None, detail=None):
        qid = str(qid or "").strip()
        if not qid or qid in seen:
            return
        seen.add(qid)
        # Public output carries the reason code only; the full
        # reason stays in the private run reports. A validator
        # hold may also carry a 'detail' list (t52u item 3): the
        # public-safe reason code for the hold ("<key>:
        # <reason_code> at <json_path>", no question text), which
        # is kept verbatim so a hold never says only the generic
        # held_validate_site code.
        entry = {"id": qid, "reason": _public_reason(reason),
                 "stage": stage,
                 "fix_hint": _public_fix_hint(reason, fix_hint)}
        if isinstance(detail, list):
            clean = [str(d) for d in detail if str(d).strip()]
            if clean:
                entry["detail"] = clean
        items.append(entry)

    if isinstance(cannot, list):
        for item in cannot:
            if isinstance(item, dict):
                add(item.get("question_key"), item.get("reason"), "export")
    else:
        # No cannot-convert.json (an early failure before export):
        # fall back to the worklist, with the same head match.
        for item in work.get("held") or []:
            if not isinstance(item, dict):
                continue
            reasons = item.get("reasons") or []
            if isinstance(reasons, str):
                reasons = [reasons]
            reason = "; ".join(str(r) for r in reasons if isinstance(r, str))
            if not reason:
                reason = str(item.get("reason") or "")
            add(item.get("question_key") or item.get("id"), reason, "export")
    for held in validate_held or []:
        if isinstance(held, dict):
            add(held.get("id"), held.get("reason"),
                held.get("stage") or "validate_site",
                held.get("fix_hint"), held.get("detail"))
    items.sort(key=lambda entry: entry["id"])
    unmapped = sum(1 for e in items
                   if _reason_head(e["reason"]) == "domain_unmapped")
    out_of_scope = sum(1 for e in items
                       if _reason_head(e["reason"]) == "held_out_of_scope")
    return items, unmapped, out_of_scope


def _sanitize_review_answers(value):
    """The public form of the review-answers result: counts and qids.

    Accepted entries become qid strings only (their clears and
    queue fields stay private). Rejected messages keep their
    templated wording with quoted spans dropped, so an answer
    entry repr never reaches public output. Paths are dropped.
    """
    if not isinstance(value, dict):
        return value
    accepted = []
    for entry in value.get("accepted") or []:
        if isinstance(entry, dict):
            qid = str(entry.get("qid") or "").strip()
        else:
            qid = str(entry or "").strip()
        if qid:
            accepted.append(qid)
    rejected = [_public_message(r) for r in (value.get("rejected") or [])]
    out = {"status": value.get("status"),
           "accepted_count": value.get("accepted_count", len(accepted)),
           "accepted": accepted,
           "rejected_count": value.get("rejected_count", len(rejected)),
           "rejected": rejected}
    return out


def _sanitize_template_v1(value):
    """The public form of the Template v1 result: codes and counts.

    The reason is reduced to its code, weight sources keep only
    code-shaped values, and output paths are dropped (they are
    workspace paths, not codes or counts).
    """
    if not isinstance(value, dict):
        return value
    sources = []
    for entry in value.get("weight_sources") or []:
        text = str(entry or "").strip()
        if re.fullmatch(r"[a-z][a-z0-9_]*", text):
            sources.append(text)
    return {"status": value.get("status"),
            "reason": _public_reason(value.get("reason")),
            "included_count": value.get("included_count"),
            "left_out_count": value.get("left_out_count"),
            "output": None,
            "left_out": None,
            "weights_file": None,
            "weight_sources": sources}


def _sanitize_spot_check(value):
    """The public form of the spot-check result: codes and counts."""
    if not isinstance(value, dict):
        return value
    return {k: value.get(k) for k in (
        "status", "run_id", "exported", "sample_size",
        "records_fingerprint", "seed_source", "reason")}


def _write_reconciliation_manifest(reports, manifest):
    """Write reports/reconciliation.json, the per-run evidence manifest."""
    try:
        Path(reports).mkdir(parents=True, exist_ok=True)
        (Path(reports) / "reconciliation.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    except Exception as exc:
        print("run_three_phase: reconciliation manifest not written: %s"
              % exc, file=sys.stderr)


def _reconcile_final_artifacts(ws, exam, reports, summary, run_status,
                               require_index, require_evidence=False):
    """Reconcile the final artifacts of one run; write the evidence manifest.

    Gathers the final artifact sets from the run directory, calls
    check_reconciliation(), and writes reports/reconciliation.json,
    the per-run evidence manifest (the final disposition record).
    Returns (failures, manifest). failures is a list of strings;
    empty means the run reconciles.

    The incoming set comes from the vendor technical bank
    (questions.json: its questions plus its cannot_convert) unioned
    with the dedupe report keys. The index is a disposition, not a
    source, so it is never used for incoming. The site file gives
    the shipped rows in file order and its exam.question_count
    header. The dedupe report gives the removed duplicates (exact
    and near pairs only). The summary gives the held and flagged
    lists and the hold reasons.

    Only runs when the run otherwise succeeded (run_status "ok" or
    "nothing exportable yet"). When the run already failed, the
    manifest records status "skipped" and failures is empty, so a
    real failure is not buried under new noise.

    t114 MM-08: for a promotion candidate (require_evidence True,
    a run with --promote) missing required bank or dedupe
    evidence is a BLOCKING failure, not a skip with an empty
    failure list: a missing dedupe-report.json or a missing
    questions.json bank fails the run. A run that never
    promotes keeps the old skip (missing dedupe) and note
    (missing bank, incoming from dedupe keys only), because
    the end-to-end fixtures run the vendor stub without those
    files and their runs must still pass. A missing or stub
    questions-index.json, a malformed site header, a non-JSON
    evidence file, a repeated ID, or an exported/held
    disposition overlap each fail the run as before.
    Malformed IDs, duplicate rows and disposition overlaps are
    validated on occurrence counts BEFORE set math, so a
    repeated ID is a failure, never a silent collapse. A run
    with no --raw-dir keeps the skip for a missing or stub
    index, and such a diagnostic-only run never promotes: the
    caller must gate promotion on status "pass".
    """
    ws = Path(ws)
    reports = Path(reports)
    run_dir = ws / "out" / exam
    manifest = {
        "exam_code": exam,
        "run_status": run_status,
        "status": "pass",
        "failures": [],
        "counts": {},
        "incoming": [],
        "exported": [],
        "held": [],
        "duplicates": [],
        "site_question_ids": [],
        "summary_held": [],
        "summary_flagged": [],
        "flagged_excluded": [],
        "held_reasons": {},
        "header": {},
        "sources": {
            "incoming": "questions.json (bank) + dedupe-report.json",
            "exported": "questions-index.json",
            "held": "questions-index.json",
            "duplicates": "dedupe-report.json",
            "site_question_ids": "site file",
            "summary_held": "public-summary.json held_items",
            "summary_flagged": "public-summary.json flagged_items",
        },
    }
    if run_status not in ("ok", NOTHING_EXPORTABLE_YET):
        manifest["status"] = "skipped"
        manifest["note"] = "run already failed; reconciliation skipped"
        _write_reconciliation_manifest(reports, manifest)
        return [], manifest
    failures = []
    # Site file: the ground truth for shipped questions, in file
    # order, duplicates kept so a duplicated question fails.
    site = None
    for cand in (run_dir / (exam + ".site-format.v2.json"),
                 run_dir / "export" / (exam + ".site-format.v2.json")):
        if cand.is_file():
            site = cand
            break
    site_rows = []
    header_count = None
    site_usable = True
    if site is None:
        failures.append("site file missing for %s" % exam)
        site_usable = False
    else:
        site_doc, site_error = _read_json_strict(site)
        if site_error is not None:
            failures.append("site file %s is %s"
                            % (site.name, site_error))
            site_usable = False
        elif not isinstance(site_doc, dict):
            failures.append("site file %s is not a JSON object"
                            % site.name)
            site_usable = False
        else:
            rows = site_doc.get("questions")
            if not isinstance(rows, list):
                failures.append("site file %s has no questions list"
                                % site.name)
                site_usable = False
            else:
                site_rows = rows
                exam_block = site_doc.get("exam")
                if isinstance(exam_block, dict):
                    header_count = exam_block.get("question_count")
    site_ids = []
    for pos, row in enumerate(site_rows):
        if not isinstance(row, dict):
            failures.append("site row %d is not an object" % pos)
            continue
        qid = str(row.get("question_key") or "").strip()
        if not qid:
            failures.append("site row %d has no question_key" % pos)
            continue
        site_ids.append(qid)
    if site_usable:
        # t114 MM-08: the header is required evidence, not an
        # optional hint. A missing or non-integer count fails;
        # a count that disagrees with the rows fails as before.
        if not isinstance(header_count, int) \
                or isinstance(header_count, bool):
            failures.append(
                "site header question_count is missing or not an "
                "integer (%r)" % (header_count,))
        elif header_count != len(site_rows):
            failures.append(
                "site header question_count %d does not match %d site rows"
                % (header_count, len(site_rows)))
    # Occurrence counts before set conversion: a repeated site
    # ID is a failure, not a silent collapse into the set.
    site_counts = Counter(site_ids)
    repeated_site = sorted(q for q, n in site_counts.items() if n > 1)
    if repeated_site:
        failures.append(
            "site file repeats questions: %s" % ", ".join(repeated_site))
    manifest["header"] = {
        "site_question_count": header_count,
        "site_rows": len(site_rows),
    }
    # Index: exported and held rows for this run. Retired rows
    # belong to an earlier run and are not part of this run's
    # disposition, so they are left out. An index that carries
    # no disposition rows (no question_id and export_status) is
    # a stub, not a disposition: reconciliation cannot run on
    # it, so the manifest records status "skipped" with the
    # reason instead of failing on empty sets.
    index_path = run_dir / "questions-index.json"
    index_exported: set[str] = set()
    index_held: set[str] = set()
    index_missing_required = False
    index_usable_rows = 0
    if not index_path.is_file():
        if require_index:
            failures.append("questions-index.json missing for %s" % exam)
            index_missing_required = True
        else:
            manifest["status"] = "skipped"
            manifest["note"] = ("no questions-index.json; "
                                "run had no --raw-dir")
            _write_reconciliation_manifest(reports, manifest)
            return [], manifest
    else:
        # t114 MM-08: the index is required evidence for a
        # promotion candidate, so a stub or malformed index is a
        # BLOCKING failure, not a skip with an empty failure
        # list. Only a run with no --raw-dir (require_index
        # False) keeps the skip for a stub, and such a run never
        # promotes. An index file that exists but cannot be read
        # fails closed for every run.
        index_doc, index_error = _read_json_strict(index_path)
        index_shape_bad = False
        if index_error is not None:
            failures.append(
                "questions-index.json is %s" % index_error)
            index_missing_required = True
        elif not isinstance(index_doc, dict):
            failures.append(
                "questions-index.json is not a JSON object")
            index_missing_required = True
        else:
            rows = index_doc.get("questions")
            if rows is None:
                rows = []
            elif not isinstance(rows, list):
                failures.append(
                    "questions-index.json has no questions list")
                index_missing_required = True
                index_shape_bad = True
                rows = []
            index_row_failures: list[str] = []
            index_counts: Counter = Counter()
            exported_rows: list[str] = []
            held_rows: list[str] = []
            for pos, row in enumerate(rows):
                if not isinstance(row, dict):
                    index_row_failures.append(
                        "index row %d is not an object" % pos)
                    continue
                if row.get("status") == "retired":
                    continue
                qid = str(row.get("question_id") or "").strip()
                if not qid:
                    index_row_failures.append(
                        "index row %d has no question_id" % pos)
                    continue
                status = row.get("export_status")
                if status == "exported":
                    exported_rows.append(qid)
                    index_usable_rows += 1
                elif status == "held":
                    held_rows.append(qid)
                    index_usable_rows += 1
                else:
                    index_row_failures.append(
                        "index row %s has no usable export_status (%r)"
                        % (qid, status))
                index_counts[qid] += 1
            if index_shape_bad:
                pass  # shape failure already recorded above
            elif index_usable_rows == 0:
                if require_index:
                    failures.extend(index_row_failures)
                    if not index_row_failures:
                        failures.append(
                            "questions-index.json carries no "
                            "disposition rows")
                    index_missing_required = True
                else:
                    manifest["status"] = "skipped"
                    manifest["note"] = ("questions-index.json carries no "
                                        "disposition rows")
                    _write_reconciliation_manifest(reports, manifest)
                    return [], manifest
            else:
                failures.extend(index_row_failures)
                # Occurrence counts before set conversion: a
                # repeated index ID is a failure, and an ID
                # counted as both exported and held is a
                # disposition overlap, not a set that silently
                # picks one side.
                repeated_index = sorted(
                    q for q, n in index_counts.items() if n > 1)
                if repeated_index:
                    failures.append(
                        "questions-index.json repeats rows: %s"
                        % ", ".join(repeated_index))
                overlap = sorted(set(exported_rows) & set(held_rows))
                if overlap:
                    failures.append(
                        "questions-index.json counts questions as both "
                        "exported and held: %s" % ", ".join(overlap))
                index_exported = set(exported_rows)
                index_held = set(held_rows)
    # Dedupe report: the removed duplicates, exact and near pairs
    # only. Stem collisions are not held, so they stay out. The
    # report is written by the vendor pipeline, so a successful
    # real run always has one. When it is absent, the duplicates
    # set and part of the incoming set are unknown, so
    # reconciliation cannot run: the manifest records status
    # "skipped" with the reason instead of failing on empty sets.
    dedupe_path = reports / "dedupe-report.json"
    duplicates = []
    dedupe_counts = {}
    dedupe_keys: set[str] = set()
    dedupe_kept_keys: list[str] = []
    removed_aliases: dict[str, str] = {}
    retained_aliases: dict[str, str] = {}
    indexed_duplicate_holds: dict[str, str] = {}
    dedupe_missing_required = False
    if not dedupe_path.is_file():
        # t114 MM-08: a missing dedupe report is a BLOCKING
        # failure for a promotion candidate (the duplicates set
        # and part of the incoming set are unknown), not a skip
        # with an empty failure list. A run that never promotes
        # keeps the skip, and never promotes.
        if require_evidence:
            failures.append(
                "dedupe-report.json missing for %s" % exam)
            dedupe_missing_required = True
        else:
            manifest["status"] = "skipped"
            manifest["note"] = ("no dedupe-report.json; reconciliation "
                                "needs the dedupe record")
            _write_reconciliation_manifest(reports, manifest)
            return [], manifest
    else:
        dedupe_doc, dedupe_error = _read_json_strict(dedupe_path)
        if dedupe_error is not None:
            failures.append(
                "dedupe-report.json is %s" % dedupe_error)
            dedupe_missing_required = True
        elif not isinstance(dedupe_doc, dict):
            failures.append(
                "dedupe-report.json is not a JSON object")
            dedupe_missing_required = True
        else:
            counts = dedupe_doc.get("counts")
            if counts is None:
                counts = {}
            elif not isinstance(counts, dict):
                failures.append(
                    "dedupe-report.json counts is not an object")
                counts = {}
            dedupe_counts = counts
            pairs = dedupe_doc.get("duplicates")
            if pairs is None:
                pairs = []
            elif not isinstance(pairs, list):
                failures.append(
                    "dedupe-report.json duplicates is not a list")
                pairs = []
            removed_counts: Counter = Counter()
            for pos, pair in enumerate(pairs):
                if not isinstance(pair, dict):
                    failures.append(
                        "dedupe pair %d is not an object" % pos)
                    continue
                held_id = str(pair.get("held") or "").strip()
                kept_id = str(pair.get("kept") or "").strip()
                if not held_id or not kept_id:
                    failures.append(
                        "dedupe pair %d names no held/kept id" % pos)
                    continue
                # The dedupe producer uses splitter keys. Qualify an
                # edge only against the exact same-exam index. A held
                # target requires a held source too; never drop it.
                qualified_kept = f"{exam}-{kept_id}"
                qualified_held = f"{exam}-{held_id}"
                indexed_hold = qualified_held in index_held or held_id in index_held
                if (re.fullmatch(r"q[0-9]{3,}(?:o[0-9]+)?", kept_id)
                        and kept_id not in index_exported
                        and kept_id not in index_held
                        and (qualified_kept in index_exported
                             or (indexed_hold and qualified_kept in index_held))):
                    retained_aliases[kept_id] = qualified_kept
                    kept_id = qualified_kept
                if ((kept_id in index_exported or (indexed_hold and kept_id in index_held))
                        and kept_id.startswith(f"{exam}-")
                        and re.fullmatch(r"q[0-9]{3,}(?:o[0-9]+)?", held_id)
                        and held_id not in index_exported
                        and held_id not in index_held):
                    removed_aliases[held_id] = qualified_held
                    held_id = qualified_held
                duplicates.append({
                    "removed_id": held_id,
                    "kept_id": kept_id,
                    "reason": "duplicate_of " + kept_id,
                })
                removed_counts[held_id] += 1
            repeated_removed = sorted(
                q for q, n in removed_counts.items() if n > 1)
            if repeated_removed:
                failures.append(
                    "dedupe-report.json repeats removed ids: %s"
                    % ", ".join(repeated_removed))
            for key in ("kept_keys", "held_keys"):
                values = dedupe_doc.get(key)
                if values is None:
                    continue
                if not isinstance(values, list):
                    failures.append(
                        "dedupe-report.json %s is not a list" % key)
                    continue
                for k in values:
                    if not isinstance(k, str) or not k.strip():
                        failures.append(
                            "dedupe-report.json %s holds a non-string "
                            "key" % key)
                        continue
                    if key == "kept_keys":
                        dedupe_kept_keys.append(k.strip())
                    else:
                        dedupe_keys.add(removed_aliases.get(k.strip(), k.strip()))
            # Cross-check: extracted/dedupe-held.json carries the
            # same pairs in another shape. A disagreement fails.
            held_path = run_dir / "extracted" / "dedupe-held.json"
            if held_path.is_file():
                held_doc, held_error = _read_json_strict(held_path)
                if held_error is not None:
                    failures.append(
                        "dedupe-held.json is %s" % held_error)
                elif isinstance(held_doc, dict):
                    held_rows = held_doc.get("held") or []
                    if not isinstance(held_rows, list):
                        failures.append(
                            "dedupe-held.json held is not a list")
                    else:
                        held_pairs = set()
                        for row in held_rows:
                            if not isinstance(row, dict):
                                failures.append(
                                    "dedupe-held.json row is not an object")
                                continue
                            a = str(row.get("question_key") or "").strip()
                            b = str(row.get("duplicate_of") or "").strip()
                            if a and b:
                                held_pairs.add((removed_aliases.get(a, a),
                                                retained_aliases.get(b, b)))
                        report_pairs = {(d["removed_id"], d["kept_id"])
                                        for d in duplicates}
                        if held_pairs != report_pairs:
                            failures.append(
                                "dedupe-held.json pairs %s do not match "
                                "dedupe-report.json pairs %s"
                                % (sorted(held_pairs - report_pairs),
                                   sorted(report_pairs - held_pairs)))
    # Bank: the incoming set. The bank "questions" hold the
    # detected records and "cannot_convert" the held ones, so
    # their union is every split record. The dedupe keys cover
    # the same split input and fill any gap the bank leaves.
    bank_path = run_dir / "questions.json"
    incoming: set[str] = set()
    bank_total = None
    bank_missing = False
    if bank_path.is_file():
        bank, bank_error = _read_json_strict(bank_path)
        if bank_error is not None:
            # t114 MM-08: a bank file that exists but cannot be
            # read fails closed for a promotion candidate; a
            # run with no --raw-dir keeps the old note.
            if require_index:
                failures.append(
                    "questions.json is %s" % bank_error)
            bank_missing = True
        elif not isinstance(bank, dict):
            if require_index:
                failures.append(
                    "questions.json is not a JSON object")
            bank_missing = True
        else:
            # Occurrence counts before set conversion: a
            # repeated bank ID is a failure, not a silent
            # collapse into the incoming set.
            bank_counts: Counter = Counter()
            disposition_views: dict[str, list[dict]] = {}
            removed_targets = {d["removed_id"]: d["kept_id"] for d in duplicates}
            for key in ("questions", "cannot_convert"):
                rows = bank.get(key)
                if rows is None:
                    continue
                if not isinstance(rows, list):
                    failures.append(
                        "questions.json %s is not a list" % key)
                    continue
                for pos, row in enumerate(rows):
                    if not isinstance(row, dict):
                        failures.append(
                            "questions.json %s row %d is not an object"
                            % (key, pos))
                        continue
                    qid = str(row.get("question_key") or "").strip()
                    if not qid:
                        if require_index:
                            failures.append(
                                "questions.json %s row %d has no "
                                "question_key" % (key, pos))
                        continue
                    # cannot_convert may retain the producer's short
                    # duplicate ID. Require its explicit target to
                    # match the already verified dedupe edge.
                    if key == "cannot_convert":
                        reason = str(row.get("reason") or "").strip().split()
                        target = reason[1] if len(reason) == 2 and reason[0] == "duplicate_of" else ""
                        canonical = removed_aliases.get(qid, qid)
                        kept = retained_aliases.get(target, target)
                        if kept and kept == removed_targets.get(canonical):
                            qid = canonical
                            if (qid != kept and qid in index_held
                                    and (kept in index_exported or kept in index_held)):
                                indexed_duplicate_holds[qid] = kept
                    incoming.add(qid)
                    bank_counts[qid] += 1
                    disposition_views.setdefault(qid, []).append({
                        "array": key, "held": row.get("held") is True,
                        "reason": bool(str(row.get("reason") or "").strip()),
                    })
            repeated_bank = sorted(
                q for q, n in bank_counts.items() if n > 1 and not (
                    n == 2 and q in index_held and q not in index_exported
                    and disposition_views[q][0]["array"] == "questions"
                    and disposition_views[q][0]["held"]
                    and disposition_views[q][1]["array"] == "cannot_convert"
                    and disposition_views[q][1]["reason"]))
            if repeated_bank:
                failures.append(
                    "questions.json repeats records: %s"
                    % ", ".join(repeated_bank))
            counts = bank.get("counts")
            if counts is None:
                counts = {}
            elif not isinstance(counts, dict):
                failures.append(
                    "questions.json counts is not an object")
                counts = {}
            bank_total = counts.get("total")
            if bank_total is not None and (
                    not isinstance(bank_total, int)
                    or isinstance(bank_total, bool)):
                failures.append(
                    "questions.json counts.total is not an integer "
                    "(%r)" % (bank_total,))
                bank_total = None
    else:
        bank_missing = True
        # t114 MM-08: a missing bank is a BLOCKING failure for
        # a promotion candidate only; a run that never promotes
        # keeps the old note, with incoming from dedupe keys.
        if require_evidence:
            failures.append(
                "questions.json missing for %s" % exam)
    # Extractor kept IDs can be local (q001) while the technical bank
    # uses the exam-qualified spelling. The bank must prove the exact
    # same-exam target; never infer a suffix match or rewrite removals.
    removed_evidence = dedupe_keys | {d["removed_id"] for d in duplicates}
    kept_counts: Counter = Counter()
    aliases = {}
    for qid in dedupe_kept_keys:
        qualified = f"{exam}-{qid}"
        if (qid not in incoming and re.fullmatch(r"q[0-9]+(?:o[0-9]+)?", qid)
                and qualified in incoming and qid not in removed_evidence
                and qualified not in removed_evidence):
            aliases[qid] = qualified
            qid = qualified
        kept_counts[qid] += 1
    repeated_kept = sorted(q for q, n in kept_counts.items() if n > 1)
    if repeated_kept:
        failures.append("dedupe-report.json repeats kept ids: %s"
                        % ", ".join(repeated_kept))
    if aliases:
        manifest["dedupe_kept_aliases"] = aliases
    incoming |= dedupe_keys | set(kept_counts)
    if indexed_duplicate_holds:
        # The producer edge has already been cross-checked. When the
        # final index and bank corroborate a hold, retain the evidence
        # without counting that same source as a removed duplicate.
        manifest["indexed_duplicate_holds"] = indexed_duplicate_holds
        duplicates = [d for d in duplicates
                      if indexed_duplicate_holds.get(d["removed_id"]) != d["kept_id"]]
    if bank_total is not None:
        if len(incoming) != bank_total:
            failures.append(
                "incoming records %d do not match bank total %d"
                % (len(incoming), bank_total))
        questions_in = dedupe_counts.get("questions_in")
        if isinstance(questions_in, int) \
                and questions_in != bank_total:
            failures.append(
                "dedupe questions_in %d does not match bank total %d"
                % (questions_in, bank_total))
    if bank_missing:
        manifest["note"] = ("questions.json missing; incoming from "
                            "dedupe report keys only")
    # t114 M2-15: pre-split source-record accounting. The split
    # report records what the extractor detected (question
    # starts, answer markers) against what it emitted (items).
    # When starts differ from emitted items, records vanished
    # without an occurrence identity (the vendor split_items
    # assigns by source number and overwrites a repeated key,
    # so two starts with the same number emit one item, last
    # occurrence wins, silently). That is a failure naming the
    # counts, not a silent loss. AZ-305 run 48506621117: 369
    # starts, 369 answers, 339 items (30 lost). DP-300 in
    # deferred batch 2: 373 starts, 77 emitted. When the split
    # report is absent, intake accounting is recorded as
    # unavailable without failing.
    split_path = run_dir / "extracted" / "split_report.json"
    intake: dict = {"available": False}
    if split_path.is_file():
        split_doc, split_error = _read_json_strict(split_path)
        if split_error is not None:
            failures.append(
                "split_report.json is %s" % split_error)
        elif not isinstance(split_doc, dict):
            failures.append(
                "split_report.json is not a JSON object")
        else:
            starts = split_doc.get("question_starts_found")
            answers = split_doc.get("answer_markers_found")
            emitted = split_doc.get("items")
            intake = {
                "available": True,
                "starts": starts if isinstance(starts, int) else None,
                "answers": answers if isinstance(answers, int) else None,
                "emitted": emitted if isinstance(emitted, int) else None,
                "split_mode": split_doc.get("split_mode"),
                "index_rows": len(index_exported) + len(index_held),
                "distinct_incoming": len(incoming),
                "bank_total": bank_total,
                "dedupe_questions_in":
                    dedupe_counts.get("questions_in"),
            }
            if isinstance(starts, int) and isinstance(emitted, int) \
                    and starts != emitted:
                failures.append(
                    "split detected %d question starts but emitted "
                    "%d items; %d records lost without an occurrence "
                    "identity (repeated source numbers overwrite in "
                    "split_items)" % (starts, emitted,
                                      starts - emitted))
    else:
        intake.update({
            "index_rows": len(index_exported) + len(index_held),
            "distinct_incoming": len(incoming),
            "bank_total": bank_total,
            "dedupe_questions_in": dedupe_counts.get("questions_in"),
        })
    manifest["intake"] = intake
    # Summary: the held and flagged lists and the hold reasons.
    # Two flagged classes are not site questions by design and
    # would fail the helper's flagged check falsely: facts
    # (fact_receipt_unverified) and verified out-of-scope items
    # (out_of_scope). A fact is not a question, so it is left out
    # entirely. An out-of-scope item is an index-held row the
    # summary reports as flagged, not held, so it joins the
    # helper's held set with its flag reason and stage; the
    # helper then sees it as accounted for, in the flagged list.
    # Both classes are recorded in the manifest, so the treatment
    # is visible, not silent.
    held_items = summary.get("held_items")
    flagged_items = summary.get("flagged_items")
    if held_items is None:
        held_items = []
    elif not isinstance(held_items, list):
        failures.append("summary held_items is not a list")
        held_items = []
    if flagged_items is None:
        flagged_items = []
    elif not isinstance(flagged_items, list):
        failures.append("summary flagged_items is not a list")
        flagged_items = []
    # t114 MM-08: malformed summary entries are failures, not
    # silently dropped rows. A held or flagged row without an
    # ID cannot be reconciled against the index.
    for pos, e in enumerate(held_items):
        if not isinstance(e, dict):
            failures.append("summary held item %d is not an object" % pos)
        elif not str(e.get("id") or "").strip():
            failures.append("summary held item %d has no id" % pos)
    for pos, e in enumerate(flagged_items):
        if not isinstance(e, dict):
            failures.append(
                "summary flagged item %d is not an object" % pos)
        elif not str(e.get("id") or "").strip():
            failures.append("summary flagged item %d has no id" % pos)
    summary_held = [str(e.get("id") or "").strip()
                    for e in held_items if isinstance(e, dict)]
    summary_held = [q for q in summary_held if q]
    flagged_excluded = []
    summary_flagged = []
    held_reasons = {}
    for e in held_items:
        if isinstance(e, dict) and str(e.get("id") or "").strip():
            held_reasons[str(e["id"])] = _receipt_hold_reason(
                e, exam, index_held, site_ids)
    for e in flagged_items:
        if not isinstance(e, dict):
            continue
        qid = str(e.get("id") or "").strip()
        if not qid:
            continue
        flags = [str(f) for f in (e.get("flags") or [])]
        if "fact_receipt_unverified" in flags:
            flagged_excluded.append({
                "id": qid,
                "flag": str(e.get("flag") or ""),
                "reason": "a fact, not a site question",
            })
            continue
        if "out_of_scope" in flags:
            flagged_excluded.append({
                "id": qid,
                "flag": str(e.get("flag") or ""),
                "reason": "index-held row reported as flagged",
            })
            if qid not in summary_held:
                summary_held.append(qid)
            held_reasons.setdefault(qid, {
                "reason": str(e.get("reason") or ""),
                "stage": str(e.get("stage") or ""),
            })
            continue
        summary_flagged.append(qid)
    # The helper only runs when the core inputs are usable. A
    # missing site file or a missing required index already
    # failed loudly above; running the helper on empty sets
    # would only repeat those failures with wrong IDs named.
    if site_usable and not index_missing_required:
        if check_reconciliation is None:
            failures.append("reconciliation helper unavailable")
        else:
            failures.extend(check_reconciliation(
                incoming, index_exported, index_held, duplicates,
                site_ids, summary_held, summary_flagged, held_reasons))
    manifest["status"] = "fail" if failures else "pass"
    manifest["failures"] = failures
    manifest["counts"] = {
        "incoming": len(incoming),
        "exported": len(index_exported),
        "held": len(index_held),
        "duplicates": len(duplicates),
        "site_rows": len(site_rows),
        "site_header": header_count,
        "summary_held": len(summary_held),
        "summary_flagged": len(summary_flagged),
        "flagged_excluded": len(flagged_excluded),
        "bank_total": bank_total,
        "dedupe_questions_in": dedupe_counts.get("questions_in"),
    }
    manifest["incoming"] = sorted(incoming)
    manifest["exported"] = sorted(index_exported)
    manifest["held"] = sorted(index_held)
    manifest["duplicates"] = duplicates
    manifest["site_question_ids"] = site_ids
    manifest["summary_held"] = sorted(summary_held)
    manifest["summary_flagged"] = sorted(summary_flagged)
    manifest["flagged_excluded"] = flagged_excluded
    manifest["held_reasons"] = held_reasons
    # t114 M2-13: the hold-reason rollup, fed by this function
    # (the exam is the run scope). One record per summary held
    # item and one per removed duplicate, so a hold reported
    # under both a generic and a specific label is counted once
    # with the specific reason as its primary category.
    if hold_reason_rollup is not None:
        _records = [{
            "run_id": exam,
            "question_id": str(e.get("id")),
            "reason": str(e.get("reason") or ""),
            "stage": str(e.get("stage") or ""),
            "provenance": "public-summary",
        } for e in held_items
            if isinstance(e, dict) and str(e.get("id") or "").strip()]
        _records.extend([{
            "run_id": exam,
            "question_id": str(d.get("removed_id")),
            "reason": str(d.get("reason") or ""),
            "stage": "export",
            "provenance": "dedupe-report",
        } for d in duplicates
            if isinstance(d, dict)
            and str(d.get("removed_id") or "").strip()])
        manifest["hold_reason_rollup"] = hold_reason_rollup(_records)
    _write_reconciliation_manifest(reports, manifest)
    return failures, manifest


def _rewrite_summary_with_reconciliation(reports, exam, manifest,
                                         run_status, run_exit_code,
                                         run_failed_step):
    """Attach the reconciliation manifest to the written public summary.

    The summary file was already written by _write_public_summary
    (the pre-reconciliation draft). This loads it, attaches the
    manifest, and when the reconciliation failed flips the run
    status so the run never reports success with a failed
    reconciliation. A stale nothing-yet status file from the draft
    write is removed on the flip, because a failed run has no
    nothing-yet status. Prints one short line so the log shows
    the reconciliation result.
    """
    path = Path(reports) / "public-summary.json"
    try:
        summary = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        print("run_three_phase: reconciliation manifest written but "
              "public-summary.json could not be re-read",
              file=sys.stderr)
        return
    if not isinstance(summary, dict):
        return
    summary["reconciliation"] = manifest
    # t114 MM-08: flip on a failed reconciliation, or when the
    # caller already failed the run (a skipped reconciliation
    # with a real promotion request fails the run in _finish_run).
    if manifest.get("status") == "fail" or run_status == "failed":
        summary["run_status"] = run_status
        summary["run_exit_code"] = run_exit_code
        summary["run_failed_step"] = run_failed_step
        # t114 MM-08: force readiness and promotion false. A
        # failed reconciliation must never report the run as
        # publish ready or promoted, even if an earlier step
        # computed a ready verdict or a stale promotion.json
        # sits in the reports dir from a previous run.
        summary["publish_ready"] = False
        summary["practice_ready"] = False
        summary["promotion"] = None
        summary["promotion_blocker_count"] = 0
        summary["promotion_blockers"] = []
        phases = summary.get("phases_built")
        if isinstance(phases, dict):
            phases["promotion"] = False
        stale_promo = Path(reports) / "promotion.json"
        try:
            stale_promo.unlink()
        except OSError:
            pass
        status_path = Path(reports).parent / "status.json"
        try:
            status_path.unlink()
        except OSError:
            pass
    path.write_text(json.dumps(summary, indent=2) + "\n",
                    encoding="utf-8")
    print("run_three_phase: reconciliation %s: %d failure(s)"
          % (manifest.get("status"),
             len(manifest.get("failures") or [])))


def _write_public_summary(reports, exam, change_counts, run_status,
                          run_exit_code, run_failed_step,
                          publish_ready=None, review_answers=None,
                          spot_check=None, template_v1=None,
                          extra_held=None, extra_flagged=None,
                          ready_flags=None, aliases=None,
                          child_stdout_public=False,
                          private_log_mode=None):
    """Write phase-reports/public-summary.json from whatever reports
    exist. This runs even when a step failed (0.2.36 item 2), so the
    Public-safe summary step always has a file to read. Missing
    reports read as empty; the run_status says whether the run
    finished or failed, and run_failed_step names the failed step
    (a script name or a short label, never a command line or a
    path). Public output carries only codes and counts: every held
    reason is reduced to its code, every rejected message loses
    its quoted spans, and paths are dropped. The full reasons
    stay in the private run reports.
    publish_ready, review_answers and spot_check are the ORDER-009
    verification results, passed in by the caller (they are not
    read back from files, so a stale report from an earlier run
    cannot leak into this summary). template_v1 is the ORDER-021
    X4 Template v1 build result, passed in the same way.
    Under t436u the summary lists flagged items separately from
    held_items, with their flag, reason and confidence_pct:
    extra_flagged carries the receipt and style flags, and
    ready_flags is the ready-flags sidecar (a dict with an
    "items" list, or a {question_key: entry} mapping): a held
    item the sidecar names moves from held_items to
    flagged_items. Without a sidecar, the summary is exactly
    as before (flagged_items empty).
    aliases is the versioned alias table (bare id to one full
    id, for example {"q029": "2V0-21.23-q029"}): t114 CX-01
    resolves a bare legacy id only through one explicit alias
    naming a single candidate in the full trusted universe
    (shipped plus held plus removed duplicates), using
    scripts/exact_id_join.py resolve_ids. A bare id with two
    candidates is quarantined even when only one is shipped,
    and a bare id with no alias is quarantined too. When
    aliases is None the table is read from aliases.json in the
    run dir or its review dir.
    """
    reports = Path(reports)
    worklist = reports / "research-worklist.json"
    content = reports / "content-gate.json"
    promote_out = reports / "promotion.json"
    import_report = reports / "import-gate.json"
    domain_report = reports / "domain-mapping.json"
    receipts_report = reports / "receipt-verification.json"
    dedupe_report = reports / "dedupe-report.json"
    work = _read_json_file(worklist, {})
    content_data = _read_json_file(content, {})
    promo = _read_json_file(promote_out, {})
    imported = _read_json_file(import_report, {})
    domain_data = _read_json_file(domain_report, {})
    receipts_data = _read_json_file(receipts_report, {})
    dedupe_counts = _read_json_file(dedupe_report, {}).get("counts") or {}
    # t114 CX-01: the versioned alias table (bare id to one full
    # id). The caller may pass it; otherwise read aliases.json
    # from the run dir or its review dir. A missing or malformed
    # table is an empty table, so bare ids quarantine.
    if aliases is None:
        aliases = {}
        for _cand in (reports.parent / "aliases.json",
                      reports.parent / "review" / "aliases.json"):
            if _cand.is_file():
                _doc = _read_json_file(_cand, {})
                if isinstance(_doc, dict):
                    aliases = {str(k): str(v)
                               for k, v in _doc.items()
                               if str(k) and str(v)}
                break
    if not isinstance(aliases, dict):
        aliases = {}
    aliases = {str(k): str(v) for k, v in aliases.items()
               if str(k) and str(v)}
    # ORDER-027 item 5: the splitter mismatch report, codes and counts
    # only (the extractor writes extracted/split_report.json). Missing
    # on runs that predate the report, or when extraction never ran.
    split_report = _read_json_file(
        reports.parent / "extracted" / "split_report.json", {})
    blockers = promo.get("blockers") or []
    # The domain mapper only sees questions that reached the site file,
    # so on a run that exported nothing it reports "error" with 0
    # questions (0.2.81 p079: a 0-question run must not report
    # "mapped") even when items are held domain_unmapped in
    # cannot-convert.json. The worklist carries those holds, so the
    # summary counts them too: the mapper count covers site-file
    # questions with no domain, the held count covers held items, and
    # the two sets never overlap (a held item is not in the site file).
    # An "error" mapper status on a non-empty question set (an invalid
    # reviewed row) is kept as is; on a 0-question set the held
    # domain_unmapped items are the real signal, so they still flip
    # the summary to "domain_unmapped" (see below).
    # ORDER-016 S1 reopened: the domain hold count must come from the
    # real holds in export/cannot-convert.json. The real hold reasons
    # are composite strings ("domain_unmapped; <type detail>"), so an
    # exact match on "domain_unmapped" counts 0 on the runner (Run B
    # 47494569939: the 0.2.61 fix counted 0 of 101). Match the reason
    # head before the first ";" instead.
    # ORDER-020 W0/W3: every held item is listed once in held_items
    # (export holds plus validate-site gate holds). A held_out_of_scope
    # item is not domain_unmapped, so it is counted apart and never
    # flips domain_mapping.
    cannot = _read_json_file(reports.parent / "export" / "cannot-convert.json", None)
    # The validate stage writes out/<exam>/validate-site.json (not
    # phase-reports/): read it from reports.parent, the run dir.
    validate_data = _read_json_file(reports.parent / "validate-site.json", {})
    held_items, _held_unmapped, _held_out_of_scope = _collect_held_items(
        cannot, work, validate_data.get("held") or [])
    # ORDER-022 Z2: exam-level holds recorded by the caller (the
    # vendor display-name hold from prepare) join the same list.
    # Public output carries the reason code and a generic hint only.
    for entry in extra_held or []:
        if not isinstance(entry, dict):
            continue
        qid = str(entry.get("id") or "").strip()
        if not qid or any(e.get("id") == qid for e in held_items):
            continue
        held_items.append({"id": qid,
                           "reason": _public_reason(entry.get("reason")),
                           "stage": str(entry.get("stage") or ""),
                           "fix_hint": _public_fix_hint(
                               entry.get("reason"), entry.get("fix_hint"))})
    held_items.sort(key=lambda entry: entry["id"])
    # p078: keep the pre-sidecar held items. The sidecar moves
    # some held items to flagged_items, but a flagged item that
    # is not in the final site file moves back to held below.
    # Restoring the original held entry keeps its reason (for
    # example held_out_of_scope), which the flagged entry does
    # not carry: the flagged reason is the sidecar flag_reason,
    # a different string from the held reason.
    held_by_id = {str(e.get("id")): dict(e) for e in held_items
                  if isinstance(e, dict) and e.get("id")}
    # t436u: a held item the ready-flags sidecar names moves to
    # flagged_items, with its flag, reason and confidence. The
    # sidecar is the authority: it names the flag the item ships
    # with. Receipt and style flags (extra_flagged) join the same
    # list. A flagged item is never also a held item.
    flagged_items: list[dict] = []
    flagged_by_key: dict = {}
    if ready_flags is not None:
        sidecar = ready_flags
        if isinstance(sidecar, (str, Path)):
            sidecar = _read_json_file(sidecar, {})
        if isinstance(sidecar, dict):
            if isinstance(sidecar.get("items"), list):
                for entry in sidecar["items"]:
                    if isinstance(entry, dict) \
                            and entry.get("question_key"):
                        flagged_by_key[str(entry["question_key"])] = entry
            else:
                for key, entry in sidecar.items():
                    if isinstance(entry, dict):
                        flagged_by_key[str(key)] = entry
        remaining = []
        for entry in held_items:
            flag_entry = flagged_by_key.get(entry.get("id") or "")
            if flag_entry is None:
                remaining.append(entry)
                continue
            flags = list(flag_entry.get("flags") or [])
            flagged_items.append({
                "id": entry["id"],
                "flags": flags,
                "flag": flags[0] if flags else "",
                "reason": str(flag_entry.get("flag_reason")
                              or entry.get("reason") or ""),
                "confidence_pct": flag_entry.get("confidence_pct"),
                "confidence_source":
                    flag_entry.get("confidence_source"),
                "stage": entry.get("stage") or "",
                "fix_hint": entry.get("fix_hint") or "",
            })
        held_items = remaining
    for entry in extra_flagged or []:
        if not isinstance(entry, dict):
            continue
        qid = str(entry.get("id") or "").strip()
        if not qid or any(e.get("id") == qid for e in flagged_items):
            continue
        flags = [str(entry.get("flag") or "")]
        flags = [f for f in flags if f]
        flagged_items.append({
            "id": qid,
            "flags": flags,
            "flag": flags[0] if flags else "",
            # ORDER-027 item 2: the public summary carries the
            # reason code only. The full reason (receipt id,
            # failed rule codes) stays in the private reports.
            "reason": _public_reason(entry.get("reason")),
            "confidence_pct": entry.get("confidence_pct"),
            "confidence_source": entry.get("confidence_source"),
            "stage": str(entry.get("stage") or ""),
            "fix_hint": _public_fix_hint(entry.get("reason"),
                                         entry.get("fix_hint")),
        })
    flagged_items.sort(key=lambda entry: entry["id"])
    # ORDER-029 item 8: the flag counts come from the fidelity
    # rows, the same source the export uses. Until now
    # flagged_items only held items the sidecar named, so an
    # exported item flagged domain_unmapped in fidelity (264 in
    # run 47668675343) was counted nowhere: flagged_count 0 and
    # domain_unmapped_count 0 while fidelity flagged every
    # exported item. The fidelity file is export/fidelity.json,
    # {"items": [{question_key, status, flags: [...]}, ...]}.
    # A shipped flagged item joins flagged_items with its
    # sidecar reason and confidence when the sidecar names it,
    # else with the flag code as its reason. A held item stays
    # held unless the sidecar names it, as before; the fidelity
    # rows only add shipped items and only feed the counts.
    fidelity = _read_json_file(
        reports.parent / "export" / "fidelity.json", {})
    fidelity_items = fidelity.get("items") \
        if isinstance(fidelity, dict) else None
    fidelity_flags: dict[str, list[str]] = {}
    if isinstance(fidelity_items, list):
        for row in fidelity_items:
            if not isinstance(row, dict):
                continue
            key = str(row.get("question_key") or "").strip()
            flags = [str(f) for f in (row.get("flags") or [])
                     if str(f).strip()]
            if key and flags:
                fidelity_flags[key] = flags
    if fidelity_flags:
        seen_ids = {str(e.get("id")) for e in flagged_items}
        held_ids = {str(e.get("id")) for e in held_items}
        for key in sorted(fidelity_flags):
            if key in seen_ids or key in held_ids:
                continue
            flags = fidelity_flags[key]
            entry = flagged_by_key.get(key)
            if isinstance(entry, dict) and entry.get("flag_reason"):
                reason = str(entry["flag_reason"])
                pct = entry.get("confidence_pct")
                source = entry.get("confidence_source")
            else:
                reason = flags[0] if flags else ""
                pct = None
                source = None
            flagged_items.append({
                "id": key,
                "flags": flags,
                "flag": flags[0] if flags else "",
                "reason": reason,
                "confidence_pct": pct,
                "confidence_source": source,
                "stage": "export",
                "fix_hint": _public_fix_hint(
                    flags[0] if flags else ""),
            })
        flagged_items.sort(key=lambda entry: entry["id"])
    # t69u B05: exact ids only. The final site file is the ground
    # truth: a flagged item whose id is not among its question
    # keys moves back to held_items, restoring its original held
    # entry when one exists (its reason is the held reason, not
    # the sidecar flag_reason). A flagged item with no held entry
    # (a fidelity row that said exported but whose question is
    # absent from the file) becomes held with its flag as the
    # reason code. This subsumes the t44u P2-6 stage check: a
    # validate-site-held item is absent from the file, so it
    # moves back the same way. When no site file exists, nothing
    # shipped, so every flagged item moves back. Two different
    # full ids that share a bare suffix stay distinct: a held
    # item is never kept flagged because its suffix matches
    # another question.
    # t114 CX-01: a bare legacy id resolves only through one
    # explicit alias naming a single candidate in the full
    # trusted universe (shipped plus held plus removed
    # duplicates), via scripts/exact_id_join.py resolve_ids. A
    # bare id with two candidates is quarantined even when only
    # one is shipped, and a bare id with no alias is quarantined
    # too. The old prefix inference (every shipped id shares one
    # prefix) is gone: it resolved a bare id to the shipped
    # candidate and hid the held one.
    shipped_ids: set[str] = set()
    shipped_bare: set[str] = set()
    site_question_total = None
    # t134: flagged_total is captured before the site intersection
    # moves held flagged items back to held_items.
    flagged_total_ids = {str(e.get("id")) for e in flagged_items
                         if e.get("id")}
    for _cand in (reports.parent / (exam + ".site-format.v2.json"),
                  reports.parent / "export"
                  / (exam + ".site-format.v2.json")):
        if _cand.is_file():
            _site_doc = _read_json_file(_cand, {})
            _qs = (_site_doc.get("questions")
                   if isinstance(_site_doc, dict) else None)
            if isinstance(_qs, list):
                site_question_total = len(_qs)
                for _q in _qs:
                    if isinstance(_q, dict):
                        _k = str(_q.get("question_key") or "").strip()
                        if _k:
                            shipped_ids.add(_k)
                            shipped_bare.add(_k.rsplit("-", 1)[-1])
                # t134 reporting: the exam header count equals the
                # exported array, always. p078 resets it in the
                # vendor validate stage; the builder enforces it
                # again here so no later step can drift it.
                _exam_block = _site_doc.get("exam") \
                    if isinstance(_site_doc, dict) else None
                if isinstance(_exam_block, dict) and \
                        _exam_block.get("question_count") != len(_qs):
                    _exam_block["question_count"] = len(_qs)
                    _cand.write_text(
                        json.dumps(_site_doc, indent=2) + "\n",
                        encoding="utf-8")
            break
    _trusted_ids = set(shipped_ids)
    _trusted_ids.update(str(e.get("id")) for e in held_items
                        if isinstance(e, dict) and e.get("id"))
    _dedupe_doc = _read_json_file(dedupe_report, {})
    _removed_ids = _dedupe_doc.get("held_keys") \
        if isinstance(_dedupe_doc, dict) else None
    if isinstance(_removed_ids, list):
        _trusted_ids.update(str(_k) for _k in _removed_ids if str(_k))

    def _is_shipped(_qid):
        if _qid in shipped_ids:
            return True
        if "-" in str(_qid):
            return False
        if _resolve_ids is None:
            return False
        # The full trusted universe decides: a bare id with two
        # candidates quarantines even when only one is shipped,
        # so the resolved full id must also be shipped.
        _resolved, _quarantined, _unknown = _resolve_ids(
            [_qid], _trusted_ids, aliases=aliases, exam=exam)
        if _resolved:
            return _resolved[0] in shipped_ids
        # t128: canonical fail-closed rule, same as the
        # verifier. A bare id with no explicit alias
        # quarantines even when exactly one candidate exists
        # in the full trusted universe and it shipped.
        # Legitimate bare rows are fixed at source with an
        # alias table entry or a typed full id, never by
        # suffix inference here.
        return False

    def _quarantine_hint(_qid):
        # t114 CX-01: an ambiguous bare record carries a clear
        # diagnostic so the held entry says why it was kept back.
        if _resolve_ids is None:
            return "ambiguous_bare_id: no exact-id resolver available"
        _resolved, _quarantined, _unknown = _resolve_ids(
            [_qid], _trusted_ids, aliases=aliases, exam=exam)
        if _qid in _quarantined:
            _cands = [t for t in _trusted_ids
                      if "-" in t
                      and t.rsplit("-", 1)[-1] == str(_qid)]
            if len(_cands) > 1:
                return ("ambiguous_bare_id: %s names more than one "
                        "question; resolve with an explicit alias"
                        % _qid)
            return ("ambiguous_bare_id: %s has no explicit alias; "
                    "resolve with an explicit alias" % _qid)
        if _qid in _unknown:
            return ("unknown_bare_id: %s names no question; "
                    "resolve with an explicit alias" % _qid)
        return ""
    if flagged_items:
        _kept_flagged = []
        for _entry in flagged_items:
            _qid = str(_entry.get("id") or "")
            _entry_flags = list(_entry.get("flags") or [])
            _original = held_by_id.get(_qid)
            # Facts are not questions and never appear in a site
            # file: a dependent fact keeps its receipt flag in
            # flagged_items (t377u), and the intersection must not
            # move it to held_items.
            if "fact_receipt_unverified" in _entry_flags:
                _kept_flagged.append(_entry)
                continue
            # A verified out-of-scope item goes to ready with a
            # flag, not held (t436u, and the 0.2.81 p078 rule that
            # preserves it): the sidecar names it for the ready
            # set even though it is not in the site file, because
            # the question is verified and only its topic is
            # excluded by the current guide. The intersection
            # must not move it to held_items. The signal is the
            # out_of_scope flag on the flagged entry, or a
            # held_out_of_scope reason on its original held entry.
            # (Step 6: without this carve-out the intersection
            # moved 2V0-21.23 q022/q077-style items to held and
            # broke test_export_held_item_stays_flagged_per_t436u.)
            _orig_reason = ""
            if isinstance(_original, dict):
                _orig_reason = str(_original.get("reason") or "")
            if ("out_of_scope" in _entry_flags
                    or _orig_reason.startswith("held_out_of_scope")):
                _kept_flagged.append(_entry)
                continue
            if _is_shipped(_qid):
                _kept_flagged.append(_entry)
                continue
            if _original is not None:
                _restored = dict(_original)
                # t114 CX-01: a bare record that quarantines
                # carries the ambiguity diagnostic on its
                # restored held entry, so the hold says why it
                # was kept back instead of naming only its flag.
                _hint = _quarantine_hint(_qid)
                if _hint and "-" not in str(_qid):
                    _restored["fix_hint"] = _hint
                held_items.append(_restored)
                continue
            held_items.append({
                "id": _qid,
                "reason": _entry_flags[0] if _entry_flags else "",
                "stage": str(_entry.get("stage") or "export"),
                # t114 CX-01: a bare record that resolves to no
                # shipped question carries the ambiguity
                # diagnostic, so the held entry says why it was
                # kept back instead of naming only its flag.
                "fix_hint": (_quarantine_hint(_qid)
                             or _entry.get("fix_hint") or ""),
            })
        if len(_kept_flagged) != len(flagged_items):
            flagged_items = _kept_flagged
            held_items.sort(key=lambda entry: entry["id"])
            flagged_items.sort(key=lambda entry: entry["id"])
    # t114 M2-15: derive the public held ids from the final
    # validated disposition (the index), not only from the
    # export holds. An index-held row missing from held_items
    # is recovered: when it sits in flagged_items it moves back
    # to held with its flag as the reason (AZ-305 run
    # 48506621117: 16 index-held ids were flagged but absent
    # from the public held list), and when it sits nowhere it
    # is added with the generic held reason. A removed duplicate
    # from the dedupe report is recovered the same way, with
    # its duplicate_of reason, typed separately from an index
    # hold. Held flags stay supplemental hold evidence: a
    # flagged item whose id is index-held is never a shipped
    # flag for an off-site id. The legitimate flagged classes
    # (facts and verified out-of-scope items) are left alone.
    # The index is read best-effort here; the reconciler is the
    # fail-closed gate for missing evidence, not the summary.
    _index_doc = _read_json_file(
        reports.parent / "questions-index.json", {})
    _index_held: dict[str, dict] = {}
    _index_rows = (_index_doc.get("questions")
                   if isinstance(_index_doc, dict) else None)
    if isinstance(_index_rows, list):
        for _row in _index_rows:
            if not isinstance(_row, dict):
                continue
            if _row.get("status") == "retired":
                continue
            _qid = str(_row.get("question_id") or "").strip()
            if _qid and _row.get("export_status") == "held":
                _index_held[_qid] = _row
    _dedupe_doc = _read_json_file(dedupe_report, {})
    _removed: dict[str, str] = {}
    if isinstance(_dedupe_doc, dict):
        for _pair in _dedupe_doc.get("duplicates") or []:
            if not isinstance(_pair, dict):
                continue
            _held = str(_pair.get("held") or "").strip()
            _kept = str(_pair.get("kept") or "").strip()
            if _held and _kept:
                _full_kept = f"{exam}-{_kept}"
                _indexed_pair = _held in _index_held or f"{exam}-{_held}" in _index_held
                if (re.fullmatch(r"q[0-9]{3,}(?:o[0-9]+)?", _kept)
                        and _kept not in shipped_ids and _kept not in _index_held
                        and (_full_kept in shipped_ids
                             or (_indexed_pair and _full_kept in _index_held))):
                    _kept = _full_kept
                if ((_kept in shipped_ids or (_indexed_pair and _kept in _index_held))
                        and _kept.startswith(f"{exam}-")
                        and re.fullmatch(r"q[0-9]{3,}(?:o[0-9]+)?", _held)
                        and _held not in shipped_ids and _held not in _index_held):
                    _held = f"{exam}-{_held}"
                _removed[_held] = _kept
        for _key in _dedupe_doc.get("held_keys") or []:
            _key = str(_key or "").strip()
            if (re.fullmatch(r"q[0-9]{3,}(?:o[0-9]+)?", _key)
                    and f"{exam}-{_key}" in _removed
                    and _key not in shipped_ids and _key not in _index_held):
                _key = f"{exam}-{_key}"
            if _key and _key not in _removed:
                _removed[_key] = ""
    # A single removed source can have a short display row and a
    # qualified duplicate disposition. Collapse only matching duplicate
    # evidence; keep conflicting or explicitly held rows for the gate.
    if _removed:
        _views = _read_json_file(reports.parent / "questions.json", {})
        _bank_targets: dict[str, set[str]] = {}
        _cannot_convert = _views.get("cannot_convert") if isinstance(_views, dict) else []
        for _row in _cannot_convert if isinstance(_cannot_convert, list) else []:
            if not isinstance(_row, dict):
                continue
            _key = str(_row.get("question_key") or "")
            _parts = str(_row.get("reason") or "").split()
            if len(_parts) == 2 and _parts[0] == "duplicate_of":
                _bank_targets.setdefault(_key, set()).add(_parts[1])
        _duplicate_holds = {}
        _other_holds = []
        for _entry in held_items:
            _qid = str(_entry.get("id") or "")
            _full = f"{exam}-{_qid}"
            _canonical = (_full if _full in _removed and _qid not in _index_held
                          and _qid not in shipped_ids else _qid)
            _reason = str(_entry.get("reason") or "")
            _parts = _reason.split()
            _targets = ({_parts[1]} if len(_parts) == 2 and _parts[0] == "duplicate_of"
                        else set())
            # Public hold reasons may already have redacted the target.
            # Recover it only from the same bank's explicit disposition.
            _bank_evidence = set()
            if _canonical.startswith(f"{exam}-"):
                _short = _canonical[len(exam) + 1:]
                _bank_evidence = (_bank_targets.get(_canonical, set())
                                  | _bank_targets.get(_short, set()))
            if _parts == ["duplicate_of"]:
                _targets = _bank_evidence
            _expected = _removed.get(_canonical, "")
            _same_target = bool(_targets) and all(
                t == _expected or f"{exam}-{t}" == _expected for t in _targets)
            _corroborated_hold = bool(_bank_evidence) and all(
                t == _expected or f"{exam}-{t}" == _expected for t in _bank_evidence)
            if (_canonical in _removed and _removed[_canonical]
                    and _same_target
                    and (_canonical not in _index_held or _corroborated_hold)):
                if _canonical not in _duplicate_holds or _qid == _canonical:
                    _duplicate_holds[_canonical] = dict(
                        _entry, id=_canonical,
                        reason=("duplicate_target_held" if _expected in _index_held
                                else "duplicate_of " + _expected))
            else:
                _other_holds.append(_entry)
        held_items = _other_holds + list(_duplicate_holds.values())
    if _index_held or _removed:
        _held_ids = {str(e.get("id")) for e in held_items
                     if isinstance(e, dict) and e.get("id")}
        _flagged_by_id = {str(e.get("id")): e for e in flagged_items
                          if isinstance(e, dict) and e.get("id")}
        _recovered = 0
        for _qid in sorted(_index_held):
            if _qid in _held_ids:
                continue
            _entry = _flagged_by_id.get(_qid)
            if _entry is not None:
                _flags = list(_entry.get("flags") or [])
                if "fact_receipt_unverified" in _flags:
                    continue
                if ("out_of_scope" in _flags
                        or str(_entry.get("reason") or "")
                        .startswith("held_out_of_scope")):
                    continue
                flagged_items = [e for e in flagged_items
                                 if str(e.get("id")) != _qid]
                held_items.append({
                    "id": _qid,
                    "reason": _public_reason(
                        _entry.get("reason")
                        or (_flags[0] if _flags else "")),
                    "stage": str(_entry.get("stage") or "export"),
                    "fix_hint": _entry.get("fix_hint") or "",
                })
                _held_ids.add(_qid)
                _recovered += 1
                continue
            held_items.append({
                "id": _qid,
                "reason": "held",
                "stage": "export",
                "fix_hint": ("Index-held row absent from the "
                             "export holds; recovered from the "
                             "final disposition"),
            })
            _held_ids.add(_qid)
            _recovered += 1
        for _qid in sorted(_removed):
            if _qid in _held_ids:
                continue
            _kept = _removed[_qid]
            held_items.append({
                "id": _qid,
                "reason": ("duplicate_of " + _kept) if _kept
                          else "duplicate_of",
                "stage": "export",
                "fix_hint": ("Removed duplicate; kept held, "
                             "no fix needed"),
            })
            _held_ids.add(_qid)
            _recovered += 1
        if _recovered:
            held_items.sort(key=lambda entry: entry["id"])
            flagged_items.sort(key=lambda entry: entry["id"])
    # The domain counts cover held and flagged items together,
    # counted from the final lists so a moved item is never
    # counted twice: a flagged domain_unmapped item is still not
    # mapped, and a flagged out-of-scope item is still out of
    # scope. The counts are the same as before when no sidecar
    # is given. With fidelity rows present the unmapped count is
    # the union of the fidelity flags, the held items and the
    # flagged items by question key, so one item is never
    # counted twice; without fidelity rows the old additive
    # count stands.
    if fidelity_flags:
        unmapped_keys = {key for key, flags in fidelity_flags.items()
                         if "domain_unmapped" in flags}
        for e in held_items:
            if _reason_head(e.get("reason")) == "domain_unmapped":
                unmapped_keys.add(str(e.get("id")))
        for e in flagged_items:
            if "domain_unmapped" in (e.get("flags") or []):
                unmapped_keys.add(str(e.get("id")))
        if isinstance(domain_data.get("unmapped"), list):
            for row in domain_data["unmapped"]:
                if isinstance(row, dict):
                    key = str(row.get("question_key") or "").strip()
                    if key:
                        unmapped_keys.add(key)
        domain_unmapped_count = len(unmapped_keys)
    else:
        domain_unmapped_count = (domain_data.get("unmapped_count") or 0) \
            + sum(1 for e in held_items
                  if _reason_head(e.get("reason")) == "domain_unmapped") \
            + sum(1 for e in flagged_items
                  if "domain_unmapped" in (e.get("flags") or []))
    held_out_of_scope_total = \
        sum(1 for e in held_items
            if _reason_head(e.get("reason")) == "held_out_of_scope") \
        + sum(1 for e in flagged_items
              if "out_of_scope" in (e.get("flags") or []))
    # ORDER-027 t438u: a hold applies only to that single question.
    # The run status says so plainly: the hold scope is always
    # question_only, nothing_exportable_yet is true only when 0
    # questions exported and at least one is held, and the reason
    # counts carry reason codes only (the head before the first
    # ";"), never question text. The phases_built block reports
    # which later phases actually produced their files, so an
    # all-held run can show the pages and the research built and
    # shipped even though nothing was exported.
    # t134 honest counts: the site file is the ground truth for
    # the exported count whenever it exists; the worklist count
    # is only the fallback for an early failure with no site file.
    exported_count = site_question_total
    if not isinstance(exported_count, int):
        exported_count = work.get("exported_question_count")
    if not isinstance(exported_count, int):
        exported_count = 0
    nothing_exportable_yet = bool(exported_count == 0 and held_items)
    held_reason_counts: dict[str, int] = {}
    for entry in held_items:
        head = _reason_head(entry.get("reason"))
        held_reason_counts[head] = held_reason_counts.get(head, 0) + 1
    pages = _pages_built(reports.parent.parent.parent, exam)
    phases_built = {
        "research": (reports / "research-worklist.json").is_file(),
        "domain_mapping": (reports / "domain-mapping.json").is_file(),
        "content_gate": (reports / "content-gate.json").is_file(),
        "publish_ready": publish_ready is not None,
        "template_v1": (template_v1 or {}).get("status")
        if template_v1 else None,
        "spot_check": spot_check is not None,
        "promotion": (reports / "promotion.json").is_file(),
        "exam_pages": pages["exam_pages"],
        "vendor_pages": pages["vendor_pages"],
        "certification_pages": pages["certification_pages"],
    }
    domain_mapping = domain_data.get("status")
    # 0.2.81 (p079): a 0-question mapper "error" means nothing was
    # mapped, not that a reviewed row was invalid, so the held
    # domain_unmapped items are still the real signal and flip the
    # summary to "domain_unmapped". An "error" on a non-empty
    # question set (an invalid reviewed row) is kept as is.
    if domain_unmapped_count > 0 and (
            domain_mapping != "error"
            or domain_data.get("question_count", 0) == 0):
        domain_mapping = "domain_unmapped"
    # ORDER-027 item 4: the exported count decides the export
    # status. The worklist count is the run count; when it is
    # absent (an early failure before the worklist), the site file
    # count is used instead. A run that exported 0 items and
    # otherwise finished is "nothing exportable yet", not ok and
    # not failed: the exam simply has nothing exportable yet.
    exported = exported_count
    if exported == 0 and run_status == "ok":
        run_status = NOTHING_EXPORTABLE_YET
    # t134 intake gate block: dispatched comes from the run's own
    # intake record (split starts, else the fidelity total).
    # Held items already include removed duplicates listed in
    # held_items, so duplicates are not counted twice here.
    dispatched = split_report.get("question_starts_found") \
        if isinstance(split_report, dict) else None
    if not isinstance(dispatched, int):
        dispatched = fidelity.get("total") \
            if isinstance(fidelity, dict) else None
    if not isinstance(dispatched, int):
        dispatched = None
    intake = _intake_reconciliation(
        dispatched, sorted(shipped_ids), held_items, [])
    flagged_shipped_count = len([
        e for e in flagged_items
        if str(e.get("id")) in shipped_ids
        or str(e.get("id") or "").rsplit("-", 1)[-1] in shipped_bare])
    # Promotion blockers are templated counts and statuses; quoted
    # spans are still dropped, so no quoted text can slip through.
    public_blockers = [_strip_quoted(b) for b in blockers]

    summary = {
        "exam_code": exam,
        "run_status": run_status,
        "export_status": (NOTHING_EXPORTABLE_YET if exported == 0
                          else "exported" if isinstance(exported, int)
                          else None),
        # ORDER-028 item C: the run records how child-script
        # stdout was routed. child_stdout_public is true only
        # when the explicit --allow-child-stdout-public opt-out
        # was used; child_stdout_private_log names how the
        # private log was provided ("explicit" or "default"),
        # never a path.
        "child_stdout_public": bool(child_stdout_public),
        "child_stdout_private_log": private_log_mode,
        "hold_reason_counts": _hold_reason_counts(held_items),
        "run_exit_code": run_exit_code,
        "run_failed_step": _public_step_name(run_failed_step),
        "exported_question_count": exported,
        "held_count": len(held_items),
        "flagged_count": flagged_shipped_count,
        "flagged_shipped_count": flagged_shipped_count,
        "flagged_total_count": len(flagged_total_ids),
        "flagged_definitions": {
            "flagged_shipped": FLAGGED_SHIPPED_DEFINITION,
            "flagged_total": FLAGGED_TOTAL_DEFINITION,
            "flagged_count": "same as flagged_shipped_count",
        },
        "intake_reconciliation": intake,
        "hold_scope": "question_only",
        "nothing_exportable_yet": nothing_exportable_yet,
        "held_reason_counts": held_reason_counts,
        "phases_built": phases_built,
        "answer_not_found_count": len(work.get("answer_not_found") or []),
        "missing_exam_facts_count": len(work.get("missing_exam_facts") or []),
        "content_gate": content_data.get("status"),
        "domain_mapping": domain_mapping,
        "domain_unmapped_count": domain_unmapped_count,
        "held_out_of_scope_count": held_out_of_scope_total,
        "held_items": held_items,
        "flagged_items": flagged_items,
        "receipt_verification": receipts_data.get("status"),
        "receipt_error_count": receipts_data.get("error_count"),
        "import_gate": imported.get("status"),
        "import_created": imported.get("created_count"),
        "import_rejected": imported.get("rejected_count"),
        "publish_ready": (publish_ready or {}).get("verdict", {}).get("publish_ready")
        if publish_ready else None,
        "practice_ready": (publish_ready or {}).get("verdict", {}).get("practice_ready")
        if publish_ready else None,
        "publish_blocked_by": (publish_ready or {}).get("verdict", {}).get("blocked_by_site")
        if publish_ready else None,
        "publish_exam_checks_failed": (publish_ready or {}).get("verdict", {}).get("exam_checks_failed")
        if publish_ready else None,
        "review_answers": _sanitize_review_answers(review_answers),
        "spot_check": _sanitize_spot_check(spot_check),
        "template_v1": _sanitize_template_v1(template_v1),
        "promotion": promo.get("status"),
        "promotion_blocker_count": len(blockers),
        "promotion_blockers": public_blockers,
        "same": change_counts.get("same"),
        "changed": change_counts.get("changed"),
        "new": change_counts.get("new"),
        "retired": change_counts.get("retired"),
        "duplicate": change_counts.get("duplicate"),
        "duplicates_held": dedupe_counts.get("duplicates_held"),
        "dedupe_exact": (dedupe_counts.get("exact_text") or 0) + (dedupe_counts.get("exact_image") or 0),
        "dedupe_near": dedupe_counts.get("near_duplicate"),
        "dedupe_stem_collision": dedupe_counts.get("stem_collision"),
        "split_mismatch": {
            "question_starts_found": split_report.get("question_starts_found"),
            "answer_markers_found": split_report.get("answer_markers_found"),
            "split_mode": split_report.get("split_mode"),
            "items": split_report.get("items"),
            "fallback_items": split_report.get("fallback_items"),
            "lab_items": split_report.get("lab_items"),
            "repeated_occurrence_items": split_report.get(
                "repeated_occurrence_items"),
            "blocks_held": split_report.get("blocks_held"),
            "held_reasons": split_report.get("held_reasons") or {},
            "mismatch": split_report.get("mismatch"),
        } if split_report else None,
    }
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "public-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    # ORDER-027 item 4: the status file for a nothing-yet run,
    # written next to the phase reports, so the status is visible
    # in the run summary, the status file and the batch summary.
    if run_status == NOTHING_EXPORTABLE_YET:
        _write_status_file(
            reports, exam,
            _nothing_yet_status(exam, exported, held_items))
    # Printed log: counts and pass/fail only. No held reasons, stems, or paths.
    printed = {k: v for k, v in summary.items() if k != "promotion_blockers"}
    print(json.dumps(printed, indent=2))
    return summary


def _write_next_queue_and_layout(ws: Path, exam: str, raw_dir, run_id: str,
                                 extra_held: list,
                                 extra_flagged: list | None = None) -> None:
    """ORDER-026 P22/P37: write the work queue and check the layout.

    Runs at the end of every run, after the pipeline steps. Writes
    exams/<code>/NEXT.json and NEXT.md from this run's held items
    (write_next_queue.py) and checks the raw-exam storage layout
    (layout_check.py). Neither step ever fails the run: a failure
    here is printed and the run status stands. Skipped when no
    raw-exam location is given, because the queue and the layout
    both live in raw-exam.
    Under t436u the flagged items are written separately, as
    flagged_items.json next to held_items.json, with their flag,
    reason and confidence, so the worker queue holds only the
    items that stay held. Flagged items are the reviewer queue:
    they are tracked in the ready-flags sidecar, not in the
    worker NEXT queue. Wiring flagged items into NEXT.json as
    reviewer tasks is follow-up work for the queue owner
    (write_next_queue.py reads held_items.json only).
    """
    exam_root = _exam_root_from_raw_dir(raw_dir, exam) if raw_dir else None
    if exam_root is None:
        return
    run_dir = exam_root / "runs" / (run_id or "local")
    try:
        run_dir.mkdir(parents=True, exist_ok=True)
        held = []
        for item in extra_held or []:
            if not isinstance(item, dict):
                continue
            held.append({
                "id": str(item.get("id") or exam),
                "reason": str(item.get("reason") or ""),
                "detail": str(item.get("fix_hint") or item.get("stage") or ""),
                "owner": False,
                "input_files": [],
            })
        (run_dir / "held_items.json").write_text(
            json.dumps({"held_items": held}, indent=2) + "\n",
            encoding="utf-8")
        flagged = []
        for item in extra_flagged or []:
            if not isinstance(item, dict):
                continue
            flags = item.get("flags")
            if not isinstance(flags, list) or not flags:
                flag = str(item.get("flag") or "")
                flags = [flag] if flag else []
            flagged.append({
                "id": str(item.get("id") or exam),
                "flags": flags,
                "reason": str(item.get("reason") or ""),
                "confidence_pct": item.get("confidence_pct"),
                "confidence_source": item.get("confidence_source"),
                "detail": str(item.get("fix_hint") or item.get("stage") or ""),
                "owner": False,
                "input_files": [],
            })
        (run_dir / "flagged_items.json").write_text(
            json.dumps({"flagged_items": flagged}, indent=2) + "\n",
            encoding="utf-8")
        (run_dir / "gates.json").write_text(
            json.dumps({"gates": []}, indent=2) + "\n", encoding="utf-8")
        code = run_cmd([sys.executable, str(HERE / "write_next_queue.py"),
                        "--run-dir", str(run_dir), "--exam", exam,
                        "--out-dir", str(exam_root)], allowed=(0, 1, 2))
        print("run_three_phase: next queue written (exit %d)" % code)
    except Exception:  # never fail the run for the queue step
        # No exception detail is printed: it can name a path.
        print("run_three_phase: next queue skipped")
    try:
        raw_root = exam_root.parent.parent
        if exam_root.parent.name == "exams" and raw_root.is_dir():
            layout_out = ws / "out" / exam / "phase-reports" / "layout-check.json"
            code = run_cmd([sys.executable, str(HERE / "layout_check.py"),
                            "--root", str(raw_root),
                            "--out", str(layout_out)], allowed=(0, 1, 2))
            print("run_three_phase: layout check written (exit %d)" % code)
    except Exception:  # never fail the run for the layout step
        # No exception detail is printed: it can name a path.
        print("run_three_phase: layout check skipped")


def _refresh_summary_promotion(reports):
    """Refresh the promotion fields of the written public summary.

    t114 MM-08: the promoter runs after reconciliation passes,
    so the draft summary was written before promotion.json
    existed. Re-read both files and record the promotion
    outcome (status, blocker count, blockers,
    phases_built.promotion) without touching any other field.
    A missing promotion.json leaves the draft values alone.
    """
    summary_path = Path(reports) / "public-summary.json"
    promote_path = Path(reports) / "promotion.json"
    if not summary_path.is_file() or not promote_path.is_file():
        return
    try:
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        promo = json.loads(promote_path.read_text(encoding="utf-8"))
    except Exception:
        return
    if not isinstance(summary, dict) or not isinstance(promo, dict):
        return
    blockers = promo.get("blockers") or []
    summary["promotion"] = promo.get("status")
    summary["promotion_blocker_count"] = len(blockers)
    summary["promotion_blockers"] = [_strip_quoted(b) for b in blockers]
    phases = summary.get("phases_built")
    if isinstance(phases, dict):
        phases["promotion"] = True
    summary_path.write_text(json.dumps(summary, indent=2) + "\n",
                            encoding="utf-8")


def _write_package_integrity_inputs(ws, exam, reports, manifest,
                                    ready_flags=None,
                                    receipts_dir=None):
    """Write reports/package-integrity-inputs.json for this run.

    t183 worker C: the strict gate reads this file, so a real
    promotion needs a real writer. Every field is derived from
    a source this run produced, never invented:

    - flags: the ready-flags sidecar (the file in the run
      review dir, else the sidecar dict the caller passed).
      Each name becomes a typed entry. The class and the
      disposition come from the reconciliation manifest: an
      exported id is shipped, a held id is hold evidence with
      disposition held, a removed duplicate is hold evidence
      with disposition removed_duplicate. A sidecar id in none
      of those sets is invalid input.
    - receipts: reports/receipt-verification.json, the report
      verify_saved_receipts.py wrote for this run. The claimed
      inventory is every receipt file that report checked
      (verified entries plus failed files), with the verified
      source sha256 of each entry. When the caller names the
      receipts dir, the actual inventory is the sorted
      *.source.json names in that dir, so a file the report
      never checked fails the strict check. Without a dir the
      actual list is the claimed list, and the report hash in
      sources binds the claim to the report bytes.
    - explanation_ids: site questions whose answer carries a
      non-empty explanation, the merged authored fields. The
      site file is the package, so an explanation record that
      never merged does not count.
    - pending: exported minus explained, sorted, each with a
      reason: the flag names for that question, else the
      factual fallback the manifest generator uses.

    A missing or invalid source is a writer failure. The file
    is still written, with writer_failures and none of the
    mandatory fields, so a stale inputs file from an earlier
    run can never pass and strict mode fails closed with zero
    promoter calls. Output is deterministic: sorted ids, sorted
    flag names, sorted keys, source file sha256 hashes, and no
    timestamp. Returns (failures, inputs_path).
    """
    reports = Path(reports)
    run_dir = Path(ws) / "out" / exam
    failures = []
    sources = {}
    exported = sorted(set(manifest.get("exported") or []))
    held = sorted(set(manifest.get("held") or []))
    duplicate_ids = sorted({
        d.get("removed_id")
        for d in (manifest.get("duplicates") or [])
        if isinstance(d, dict) and d.get("removed_id")})
    exported_set = set(exported)
    held_set = set(held)
    duplicate_set = set(duplicate_ids)

    # Flags from the ready-flags sidecar.
    sidecar = None
    sidecar_path = _ready_flags_sidecar_path(Path(ws), exam)
    if sidecar_path.is_file():
        doc, err = _read_json_strict(sidecar_path)
        if err or not isinstance(doc, dict):
            failures.append(
                "package integrity inputs: ready-flags sidecar "
                "is unreadable or not an object")
        else:
            sidecar = doc
            sources["ready_flags_sha256"] = hashlib.sha256(
                sidecar_path.read_bytes()).hexdigest()
    elif isinstance(ready_flags, dict) and ready_flags:
        sidecar = ready_flags
        sources["ready_flags_sha256"] = hashlib.sha256(
            json.dumps(ready_flags, sort_keys=True).encode(
                "utf-8")).hexdigest()
    else:
        failures.append(
            "package integrity inputs: ready-flags sidecar "
            "missing for this run")
    flags = {}
    if sidecar is not None:
        items = sidecar.get("items")
        entries = []
        if isinstance(items, list):
            entries = [(entry.get("question_key"), entry)
                       for entry in items
                       if isinstance(entry, dict)]
            if len(entries) != len(items):
                failures.append(
                    "package integrity inputs: ready-flags "
                    "sidecar holds a non-object item")
        elif items is None:
            entries = [(key, entry) for key, entry in
                       sorted(sidecar.items())
                       if isinstance(entry, dict)]
            if not entries and sidecar:
                failures.append(
                    "package integrity inputs: ready-flags "
                    "sidecar holds no flag items")
        else:
            failures.append(
                "package integrity inputs: ready-flags sidecar "
                "items is not a list")
        for raw_id, entry in entries:
            qid = str(raw_id or "").strip()
            names = []
            for name in entry.get("flags") or []:
                if isinstance(name, dict):
                    name = name.get("name")
                name = str(name or "").strip()
                if name and name not in names:
                    names.append(name)
            if not qid or not names:
                failures.append(
                    "package integrity inputs: ready-flags "
                    "entry without a question id or flag name")
                continue
            if qid in flags:
                failures.append(
                    "package integrity inputs: ready-flags "
                    "sidecar repeats %s" % qid)
                continue
            if qid in exported_set:
                flag_class, disposition = "shipped", "shipped"
            elif qid in held_set:
                flag_class, disposition = "hold_evidence", "held"
            elif qid in duplicate_set:
                flag_class = "hold_evidence"
                disposition = "removed_duplicate"
            else:
                failures.append(
                    "package integrity inputs: ready-flags "
                    "sidecar names unknown question %s" % qid)
                continue
            flags[qid] = [{
                "name": name, "class": flag_class,
                "disposition": disposition,
            } for name in sorted(names)]
        flags = {qid: flags[qid] for qid in sorted(flags)}

    # Receipt inventory from the verification report.
    receipts = None
    report_path = reports / "receipt-verification.json"
    report, err = _read_json_strict(report_path)
    if err or not isinstance(report, dict):
        failures.append(
            "package integrity inputs: receipt verification "
            "report missing or unreadable")
    else:
        sources["receipt_verification_sha256"] = hashlib.sha256(
            report_path.read_bytes()).hexdigest()
        verified = report.get("entries")
        failed = report.get("errors")
        count = report.get("receipt_count")
        if not isinstance(verified, list) \
                or not isinstance(failed, list) \
                or isinstance(count, bool) \
                or not isinstance(count, int):
            failures.append(
                "package integrity inputs: receipt "
                "verification report has no valid inventory")
        else:
            claimed = []
            receipt_hashes = {}
            for entry in verified:
                name = entry.get("receipt") \
                    if isinstance(entry, dict) else None
                digest = entry.get("sha256") \
                    if isinstance(entry, dict) else None
                if not isinstance(name, str) or not name \
                        or not isinstance(digest, str) \
                        or len(digest) != 64 \
                        or any(c not in "0123456789abcdef"
                               for c in digest):
                    failures.append(
                        "package integrity inputs: verified "
                        "receipt entry without a name or sha256")
                    continue
                claimed.append(name)
                receipt_hashes[name] = digest
            for entry in failed:
                name = entry.get("file") \
                    if isinstance(entry, dict) else None
                # The verifier names the folder itself when no
                # receipt was found; that is not a receipt file.
                if isinstance(name, str) and name.endswith(
                        ".source.json"):
                    claimed.append(name)
            claimed = sorted(claimed)
            if len(claimed) != len(set(claimed)):
                failures.append(
                    "package integrity inputs: receipt "
                    "verification report repeats a receipt file")
            if count != len(claimed):
                failures.append(
                    "package integrity inputs: receipt count "
                    "%s does not match the %d receipt files "
                    "the report names" % (count, len(claimed)))
            if not claimed:
                failures.append(
                    "package integrity inputs: receipt "
                    "inventory is zero for this run")
            actual = list(claimed)
            if receipts_dir is not None:
                receipts_path = Path(receipts_dir)
                if not receipts_path.is_dir():
                    failures.append(
                        "package integrity inputs: receipts "
                        "dir missing for this run")
                else:
                    actual = sorted(
                        p.name for p in
                        receipts_path.glob("*.source.json"))
            receipts = {
                "manifest_count": count,
                "manifest_files": claimed,
                "actual_files": actual,
                "receipt_sha256": {
                    name: receipt_hashes[name]
                    for name in sorted(receipt_hashes)},
            }

    # Explanation inventory from the site file.
    explanation_ids = None
    site_path = None
    for cand in (run_dir / (exam + ".site-format.v2.json"),
                 run_dir / "export"
                 / (exam + ".site-format.v2.json")):
        if cand.is_file():
            site_path = cand
            break
    if site_path is None:
        failures.append(
            "package integrity inputs: site file missing "
            "for this run")
    else:
        site_doc, err = _read_json_strict(site_path)
        questions = site_doc.get("questions") \
            if isinstance(site_doc, dict) else None
        if err or not isinstance(questions, list):
            failures.append(
                "package integrity inputs: site file is "
                "unreadable or holds no question list")
        else:
            sources["site_sha256"] = hashlib.sha256(
                site_path.read_bytes()).hexdigest()
            site_ids = []
            explained = []
            for question in questions:
                if not isinstance(question, dict):
                    continue
                qid = str(question.get("question_key")
                          or "").strip()
                if not qid:
                    continue
                site_ids.append(qid)
                answer = question.get("answer")
                explanation = answer.get("explanation") \
                    if isinstance(answer, dict) else None
                if isinstance(explanation, str):
                    has_text = bool(explanation.strip())
                elif isinstance(explanation, (list, dict)):
                    has_text = bool(explanation)
                else:
                    has_text = False
                if has_text:
                    explained.append(qid)
            manifest_site = sorted(set(
                manifest.get("site_question_ids") or []))
            if manifest_site and sorted(set(site_ids)) != manifest_site:
                failures.append(
                    "package integrity inputs: site file "
                    "questions do not match the reconciliation "
                    "manifest")
            explanation_ids = sorted(set(explained))

    inputs_path = reports / "package-integrity-inputs.json"
    reports.mkdir(parents=True, exist_ok=True)
    if failures:
        doc = {
            "exam_code": exam,
            "generated_by": "run_three_phase.py",
            "writer_failures": sorted(set(failures)),
        }
        inputs_path.write_text(
            json.dumps(doc, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        return sorted(set(failures)), inputs_path
    pending_items = sorted(exported_set - set(explanation_ids))
    pending_reasons = {}
    for qid in pending_items:
        names = [entry["name"] for entry in flags.get(qid) or []]
        pending_reasons[qid] = (
            "flagged: " + ", ".join(names) if names
            else "exported without an explanation file")
    doc = {
        "exam_code": exam,
        "generated_by": "run_three_phase.py",
        "flags": flags,
        "receipts": receipts,
        "explanation_ids": explanation_ids,
        "pending_items": pending_items,
        "pending_reasons": pending_reasons,
        "sources": {name: sources[name] for name in sorted(sources)},
    }
    inputs_path.write_text(
        json.dumps(doc, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return [], inputs_path


def _strict_package_integrity(ws, exam, reports, manifest):
    """Strict package integrity for a promotion candidate.

    t183: runs before any destination or promotion call. The
    index, site rows, held list and duplicates come from the
    reconciliation manifest. The flags, receipts, explanation
    inventory and pending lists come from
    reports/package-integrity-inputs.json, which
    _write_package_integrity_inputs derives from this run
    reports and sidecars just before this check. A missing
    inputs file, a writer failure recorded in it, or a
    missing field inside it, fails strict mode; it is never
    skipped and partial diagnostics never promote.
    Writes reports/package-integrity.json and returns
    (failures, result_path).
    """
    reports = Path(reports)
    inputs_path = reports / "package-integrity-inputs.json"
    inputs = _read_json_file(inputs_path, None)
    failures = []
    if not isinstance(inputs, dict):
        failures.append(
            "package integrity inputs missing or unreadable: %s"
            % inputs_path.name)
        inputs = {}
    for writer_failure in inputs.get("writer_failures") or []:
        failures.append(str(writer_failure))
    if _check_package is None:
        failures.append("package integrity checker unavailable")
    exported = list(manifest.get("exported") or [])
    held = list(manifest.get("held") or [])
    duplicates = [{
        "id": d.get("removed_id"), "retained": d.get("kept_id"),
        "reason": d.get("reason") or "",
    } for d in (manifest.get("duplicates") or [])
        if isinstance(d, dict)]
    package_manifest = {
        "held_items": list(manifest.get("summary_held") or []),
    }
    # Only fields the inputs file really holds go in, so a
    # missing pending field fails strict mode by name instead
    # of reading as an empty list.
    for _key in ("pending_items", "pending_reasons"):
        if _key in inputs:
            package_manifest[_key] = inputs[_key]
    if _check_package is not None:
        failures.extend(_check_package(
            {"exported": exported, "held": held,
             "incoming": len(exported) + len(held)},
            list(manifest.get("site_question_ids") or []),
            package_manifest,
            inputs.get("explanation_ids"),
            flags=inputs.get("flags"),
            duplicates=duplicates,
            receipts=inputs.get("receipts"),
            strict=True))
    site_sha = None
    run_dir = Path(ws) / "out" / exam
    for cand in (run_dir / (exam + ".site-format.v2.json"),
                 run_dir / "export" / (exam + ".site-format.v2.json")):
        if cand.is_file():
            from canonical_package import canonical_site, strict_loads
            raw = cand.read_bytes()
            site_sha = hashlib.sha256(raw).hexdigest()
            try:
                doc = strict_loads(raw.decode("utf-8"))
            except ValueError:
                doc = None
            if not canonical_site(doc, exam) or [q["question_key"] for q in doc["questions"]] != manifest.get("site_question_ids"):
                failures.append("site canonical metadata missing, ambiguous or inconsistent")
            break
    if site_sha is None:
        failures.append("missing site document for canonical metadata check")
    result = {
        "status": "fail" if failures else "pass",
        "failures": failures,
        "exam_code": exam,
        "site_sha256": site_sha,
        "exported_count": len(exported),
        "held_count": len(held),
        "duplicate_count": len(duplicates),
    }
    result_path = reports / "package-integrity.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n",
                           encoding="utf-8")
    return failures, result_path


def _finish_run(ws, exam, reports, change_counts, run_status,
                run_exit_code, run_failed_step, publish_ready_report,
                review_answers_result, spot_check_result,
                template_v1_result, extra_held, extra_flagged,
                ready_flags, promote_cmd, require_index=True,
                private_log_mode=None, aliases=None, run_id=None,
                raw_commit=None, receipts_dir=None):
    """The final boundary of a run: summary, reconciliation, promotion.

    t114 MM-08: a real promotion runs ONLY after reconciliation
    passes. The draft summary is written first (promotion.json
    does not exist yet, so its promotion fields are empty), the
    final artifacts are reconciled, and only a pass with an ok
    run status reaches the promoter with --promote. On a failed
    reconciliation the promoter is never called: no
    promotion.json is written, no destination is created,
    readiness is forced false in the rewritten summary, and the
    run exits 1. A skipped reconciliation with a real promotion
    request is a blocking failure too: a promotion candidate
    whose evidence was never verified must not promote.
    The promoter still runs in dry-run mode (no --promote in the
    command) after a pass or a skip: it only evaluates and
    writes promotion.json, creates no destination, and the
    end-to-end runs rely on that file existing.
    Returns the run exit code; the caller raises SystemExit for
    a nonzero code.
    """
    summary = _write_public_summary(
        reports, exam, change_counts, run_status,
        run_exit_code, run_failed_step,
        publish_ready=publish_ready_report,
        review_answers=review_answers_result,
        spot_check=spot_check_result,
        template_v1=template_v1_result,
        extra_held=extra_held,
        extra_flagged=extra_flagged,
        ready_flags=ready_flags,
        aliases=aliases,
        child_stdout_public=CHILD_STDOUT_PUBLIC,
        private_log_mode=private_log_mode)
    # t134 intake gate: unaccounted items fail loudly before
    # reconciliation and promotion. Held items with reasons do
    # not fail the run; only the unaccounted remainder does.
    intake = summary.get("intake_reconciliation") or {}
    if intake.get("status") == "fail" and run_status in (
            "ok", NOTHING_EXPORTABLE_YET):
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = "intake_reconciliation"
        _write_run_diagnostics(
            reports, exam, run_failed_step, run_exit_code,
            "IntakeReconciliation",
            "; ".join(intake.get("failures") or []),
            run_id, raw_commit)
        _write_public_summary(
            reports, exam, change_counts, run_status,
            run_exit_code, run_failed_step,
            publish_ready=publish_ready_report,
            review_answers=review_answers_result,
            spot_check=spot_check_result,
            template_v1=template_v1_result,
            extra_held=extra_held,
            extra_flagged=extra_flagged,
            ready_flags=ready_flags,
            aliases=aliases,
            child_stdout_public=CHILD_STDOUT_PUBLIC,
            private_log_mode=private_log_mode)
        return run_exit_code
    failures, manifest = _reconcile_final_artifacts(
        ws, exam, reports, summary, run_status,
        require_index=require_index,
        require_evidence=bool(promote_cmd)
        and "--promote" in promote_cmd)
    status = manifest.get("status")
    wants_promotion = bool(promote_cmd) and "--promote" in promote_cmd
    if status == "fail":
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = "reconciliation (see reconciliation.json)"
        _rewrite_summary_with_reconciliation(
            reports, exam, manifest, run_status, run_exit_code,
            run_failed_step)
        return run_exit_code
    if status != "pass" and wants_promotion:
        # Skipped reconciliation, real promotion requested: the
        # evidence was never verified, so this is a blocking
        # failure. No promoter call, exit 1.
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = "reconciliation skipped: no raw dir"
        _rewrite_summary_with_reconciliation(
            reports, exam, manifest, run_status, run_exit_code,
            run_failed_step)
        return run_exit_code
    if promote_cmd:
        if wants_promotion:
            if status == "pass" and run_status == "ok":
                # t183: write the package integrity inputs
                # from this run reports and sidecars, then run
                # strict integrity before any destination or
                # promotion call. A missing or invalid source
                # fails closed: zero promoter calls.
                _write_package_integrity_inputs(
                    ws, exam, reports, manifest,
                    ready_flags=ready_flags,
                    receipts_dir=receipts_dir)
                integrity_failures, integrity_path = \
                    _strict_package_integrity(
                        ws, exam, reports, manifest)
                manifest["package_integrity"] = {
                    "status": "fail" if integrity_failures else "pass",
                    "failures": integrity_failures,
                }
                if integrity_failures:
                    run_status = "failed"
                    run_exit_code = 1
                    run_failed_step = (
                        "package integrity (see package-integrity.json)")
                    manifest["status"] = "fail"
                    manifest["failures"] = (
                        list(manifest.get("failures") or [])
                        + integrity_failures)
                    _rewrite_summary_with_reconciliation(
                        reports, exam, manifest, run_status,
                        run_exit_code, run_failed_step)
                    return run_exit_code
                run_cmd(list(promote_cmd) + [
                    "--package-integrity", str(integrity_path)],
                    allowed=(0, 2))
                _refresh_summary_promotion(reports)
        else:
            # Dry run: evaluate and write promotion.json only.
            run_cmd(promote_cmd, allowed=(0, 2))
            _refresh_summary_promotion(reports)
    _rewrite_summary_with_reconciliation(
        reports, exam, manifest, run_status, run_exit_code,
        run_failed_step)
    return run_exit_code if run_status != "ok" else 0


def main(argv: list[str] | None = None, *, native_package_caller=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--workspace", required=True, type=Path)
    ap.add_argument("--upstream", required=True, type=Path)
    ap.add_argument("--raw-dir", type=Path)
    ap.add_argument("--baseline-dir", type=Path, help="Previous run folder holding questions-index.json (the last build manifest, e.g. a step 6 run). When given, the version diff compares against it and only new and changed questions go to review and import.")
    ap.add_argument("--exam-links", type=Path)
    ap.add_argument("--ready-root", type=Path)
    ap.add_argument("--raw-commit", default="")
    ap.add_argument("--sandbox", type=Path, help="Site import sandbox (copy of a3009daa5). Optional.")
    ap.add_argument("--capture-official", action="store_true")
    # ORDER-009 Research item 3 (wired by the parallel receipts
    # agent): verify saved official-source receipts. Only when
    # --receipts-dir is given; --allow-host names the official
    # hosts and is required with it.
    ap.add_argument("--receipts-dir", type=Path, default=None,
                    help="Private dir with saved official-source receipts, "
                         "verified by verify_saved_receipts.py. Optional. "
                         "Default when absent: exams/<exam>/review/receipts/ "
                         "under --raw-dir, when it holds saved receipts and "
                         "a host list is available (ORDER-014 G3).")
    ap.add_argument("--allow-host", action="append", default=[],
                    help="Official host allowed for saved receipts. "
                         "Repeatable; required when --receipts-dir is given. "
                         "Default when absent: the host list in "
                         "exams/<exam>/research/official-hosts.json under "
                         "--raw-dir (ORDER-014 G3).")
    ap.add_argument("--research", type=Path, default=None,
                    help="Research facts file for the worklist and the "
                         "content gate. Default when absent: "
                         "exams/<exam>/research/facts.json under --raw-dir, "
                         "when it exists (ORDER-014 G3, ORDER-017 T3).")
    ap.add_argument("--run-id", default="",
                    help="Run id used as the spot-check sample seed. "
                         "Default: the first 12 chars of --raw-commit, "
                         "or 'local' when no commit is given.")
    ap.add_argument("--review-dir", type=Path,
                    help="Review pack root holding <run>/answers.json. "
                         "Default: <workspace>/out/<exam>/review.")
    ap.add_argument("--corrections", type=Path,
                    help="Owner-corrections file the review answers are "
                         "merged into. Default: <raw-dir>/review/"
                         "owner-corrections.json when --raw-dir already is "
                         "the exam folder, else <raw-dir>/exams/<exam>/"
                         "review/owner-corrections.json when --raw-dir is "
                         "a parent, else <workspace>/out/<exam>/review/"
                         "owner-corrections.json. A path that exists on "
                         "disk wins over the shape guess (ORDER-014 G1).")
    ap.add_argument("--template-references", type=Path, default=None,
                    help="References file for the Template v1 build. "
                    "Default when absent: exams/<exam>/research/"
                    "references-verified.json under --raw-dir, when "
                    "it exists (ORDER-021 X4).")
    ap.add_argument("--template-topics", type=Path, default=None,
                    help="Topics sidecar for the Template v1 build. "
                    "Default when absent: the builder discovers "
                    "topics-<exam>.json next to the references file.")
    ap.add_argument("--template-vendor", default=None,
                    help="Vendor for the Template v1 file. Manual local "
                    "override only; the pipeline never passes it. "
                    "Default: the display name from the config map.")
    ap.add_argument("--template-vendor-slug", default=None,
                    help="Vendor slug for the Template v1 file. Default: "
                    "workspace catalog.csv vendor_slug, else the manifest "
                    "vendor_slug.")
    ap.add_argument("--template-certification", default=None,
                    help="Certification for the Template v1 file. Manual "
                    "local override only; the pipeline never passes it. "
                    "Default: facts.json fact-related_certification.")
    ap.add_argument("--template-version", default=None,
                    help="Version for the Template v1 file. Manual local "
                    "override only; the pipeline never passes it. "
                    "Default: the guide date from facts.json, else 1.")
    ap.add_argument("--template-vendor-map", type=Path, default=None,
                    help="Vendor display name map JSON (Z2). Default: "
                    "config/vendor_display_names.json in the skill.")
    ap.add_argument("--template-version-code", default=None,
                    help="Official guide revision stamp for the "
                    "Template v1 version (for example REV. 12/2023). "
                    "No default: a missing version code holds the "
                    "Template v1 step instead of inventing one.")
    ap.add_argument("--template-weights", type=Path, default=None,
                    help="Weights file JSON mapping domain name to "
                    "official weight_percentage.")
    ap.add_argument("--template-research-domains", type=Path,
                    default=None,
                    help="Research domains file JSON "
                    "(exams/<CODE>/research/domains.json). Default "
                    "when absent: that file under --raw-dir. When no "
                    "--template-weights file is given, the runner "
                    "derives weights from this file with "
                    "scripts/derive_domain_weights.py (P21) and "
                    "passes the derived weights to the Template v1 "
                    "build; when this file is absent too, the build "
                    "is held with no_official_exam_guide (P11).")
    ap.add_argument("--template-domains", type=Path, default=None,
                    help="Domains file JSON (guide section numbers "
                    "and official weights). Default when absent: "
                    "docs/musi/domains/<CODE>.json under --raw-dir.")
    ap.add_argument("--template-domain-map", type=Path, default=None,
                    help="Reviewed domain map JSON. Default when "
                    "absent: this run's phase-reports/"
                    "domain-mapping.json.")
    ap.add_argument("--template-receipts-dir", type=Path, default=None,
                    help="Saved receipts dir for reference titles. "
                    "Default when absent: review/receipts under "
                    "--raw-dir.")

    ap.add_argument("--promote", action="store_true")
    # t114 CX-01: the versioned alias table (bare id to one full
    # id) for the exact ID join. When omitted, the table is
    # discovered from the workspace or the raw exam folder.
    ap.add_argument("--aliases", type=Path)
    # t114 MM-15: the reviewed repair decisions file (version 1:
    # id, source_digest, option_bindings, approved/pending/
    # rejected per id). Validated before export; the vendor
    # patch applies it at stage_export.
    ap.add_argument("--repair-overlay", type=Path)
    ap.add_argument(
        "--ocr",
        choices=("tesseract", "ensemble"),
        default="tesseract",
        help="OCR read for image questions. tesseract is the old path (default, so old runs do not change). ensemble uses the merged ensemble report (from scripts/merge_ocr_shards.py) in place of the old Tesseract read, then calls score_confidence after export.",
    )
    ap.add_argument("--ensemble-report", type=Path,
                    help="Merged ensemble.json, required when --ocr ensemble.")
    ap.add_argument("--ensemble-config", type=Path,
                    help="config/ensemble.json for the confidence score (default: the skill config).")
    ap.add_argument(
        "--private-log",
        type=Path,
        help="Capture child command output here and print only counts. Used on the public runner. "
             "Optional: without it the runner uses a default private log under the run workspace.",
    )
    ap.add_argument(
        "--allow-child-stdout-public",
        action="store_true",
        help="Opt out of the default private child log: let child script stdout reach the runner "
             "stdout (the public log). For local debugging only. The run records this choice in "
             "the public summary as child_stdout_public.",
    )
    ap.add_argument("--python", default=sys.executable)
    args = ap.parse_args(argv)
    global PRIVATE_LOG, CHILD_STDOUT_PUBLIC
    CHILD_STDOUT_PUBLIC = bool(args.allow_child_stdout_public)
    env_log = (os.environ.get("CERTPASSLY_PRIVATE_LOG") or "").strip()
    ws = args.workspace.resolve()
    exam = args.exam
    if native_package_caller is not None:
        native_package_caller.bind_coordinator(args, ws)
    # ORDER-028 item C: child stdout is private by default. An
    # explicit --private-log file or CERTPASSLY_PRIVATE_LOG wins;
    # otherwise the default private log under the run workspace is
    # used. Only the explicit --allow-child-stdout-public opt-out
    # leaves child stdout off the private log.
    PRIVATE_LOG, private_log_mode = _resolve_private_log(
        args.private_log, env_log, CHILD_STDOUT_PUBLIC, ws, exam)
    # ORDER-014 G3: when the receipts flags are absent and the
    # committed files exist under --raw-dir, default to them, so
    # the public runner verifies saved receipts without a
    # workflow change. This runs before the receipts-without-host
    # error check below, and leaves both flags as given when the
    # files are absent.
    explanations_dir = None
    pages: list = []
    if args.raw_dir and native_package_caller is None:
        args.receipts_dir, args.allow_host = _default_receipts(
            args.raw_dir, exam, args.receipts_dir, args.allow_host)
        args.research = _default_research(args.raw_dir, exam, args.research)
        explanations_dir, pages = _default_authoring(args.raw_dir, exam)
    if exam.startswith("TEST-") and args.promote:
        args.promote = False
    # t114 CX-01: the alias table for the exact ID join. An
    # explicit --aliases wins; otherwise discover it from the
    # workspace or the raw exam folder. A missing or malformed
    # table is an empty table, so bare ids quarantine.
    aliases: dict = {}
    aliases_path = args.aliases \
        or _find_aliases_path(ws, args.raw_dir, exam)
    if aliases_path is not None:
        aliases_doc = _read_json_file(aliases_path, {})
        if isinstance(aliases_doc, dict):
            aliases = {str(k): str(v) for k, v in aliases_doc.items()
                       if str(k) and str(v)}
    # t114 MM-15: validate the reviewed repair input before
    # export. A malformed file fails loudly here, never after
    # the pipeline already exported. The digest match itself
    # happens in the vendor patch, against the extracted source.
    repair_overlay = None
    if args.repair_overlay is not None:
        repair_overlay, _repair_error = _load_repair_overlay(
            args.repair_overlay)
        if _repair_error is not None:
            print("run_three_phase: %s" % _repair_error,
                  file=sys.stderr)
            raise SystemExit(2)
        if isinstance(repair_overlay, dict) \
                and repair_overlay.get("exam") is not None \
                and str(repair_overlay.get("exam")) != exam:
            print("run_three_phase: repair overlay names exam %s, "
                  "want %s" % (repair_overlay.get("exam"), exam),
                  file=sys.stderr)
            raise SystemExit(2)
    if args.raw_dir:
        prep = [args.python, str(HERE / "prepare_exam_workspace.py"),
                "--raw-dir", str(args.raw_dir), "--workspace", str(ws),
                "--exam", exam]
        if args.exam_links:
            prep.extend(["--exam-links", str(args.exam_links)])
        example = args.upstream.resolve() / "config" / "pipeline.example.yaml"
        if example.is_file():
            prep.extend(["--pipeline-example", str(example)])
        run(prep)
        # ORDER-022 Z2: a catalog exam whose vendor slug has no
        # display-name map entry holds here. The run records the
        # hold in the public summary and exits 0 without building.
        hold_path = ws / "vendor-hold.json"
        if hold_path.is_file():
            hold = _read_json_file(hold_path, {})
            extra = []
            if isinstance(hold, dict) and hold.get("reason"):
                extra.append({"id": exam,
                              "reason": str(hold.get("reason") or ""),
                              "stage": "prepare",
                              "fix_hint": str(hold.get("fix_hint") or "")})
            print("run_three_phase: held at prepare: %s"
                  % _public_reason(
                      hold.get("reason") if isinstance(hold, dict) else ""))
            _write_public_summary(
                ws / "out" / exam / "phase-reports", exam, {}, "held",
                0, "", extra_held=extra,
                child_stdout_public=CHILD_STDOUT_PUBLIC,
                private_log_mode=private_log_mode)
            return 0
    pipeline = args.upstream.resolve() / "scripts" / "run_pipeline.py"
    # 0.2.36 item 2: the public summary is written even when a
    # step fails, so the Public-safe summary step always has a
    # file. A failing child command raises SystemExit in run();
    # we record it here, fall through to the summary, and only
    # then re-raise, so the job still exits non-zero.
    run_status = "ok"
    run_exit_code = 0
    run_failed_step = ""
    # ORDER-026 P22: the run id is used by the end-of-run queue
    # writer, so it is bound here, not only in the spot-check
    # block. Same rule as there: --run-id, else the first 12 chars
    # of --raw-commit, else "local".
    run_id = args.run_id
    if not run_id:
        _raw_commit = args.raw_commit or ""
        run_id = (_raw_commit[:12]
                  if _raw_commit and set(_raw_commit) != {"0"}
                  else "local")
    # ORDER-009 verification results, recorded in the summary.
    publish_ready_report = None
    review_answers_result = None
    spot_check_result = None
    # ORDER-021 X4: Template v1 build result, recorded in the
    # summary the same way. None when the step never ran.
    template_v1_result = None
    # ORDER-008 addendum item 4: set when the pipeline's validate_site
    # stage failed. The later steps still run; the run is marked failed
    # at the end.
    validate_failed = False
    # ORDER-009: set when saved-receipt verification hit a builder
    # fault. ORDER-025 t377u: a single bad receipt never sets this;
    # only the items and facts that depend on it are held, and the
    # run continues. The flag is set only when the receipts dir is
    # missing entirely (the verifier cannot run at all).
    receipts_failed = False
    # ORDER-025 t377u: flagged items and facts from the receipt-holds
    # step, passed to the public summary as extra_flagged. P12 import-gate
    # holds join extra_held (the exam stays held); P18 style flags join
    # extra_flagged. Under t436u receipt and style items are flagged
    # ready, not held.
    extra_held: list[dict] = []
    extra_flagged: list[dict] = []
    ready_flags_sidecar: Path | None = None
    # t114 MM-08: the promotion command is built in the try
    # block below, but it is only RUN in _finish_run, after
    # reconciliation passes. None here means the build never
    # ran (an early failure), and _finish_run never promotes.
    promote_cmd: list | None = None
    change_counts = {}
    change_ids = {}
    reports = ws / "out" / exam / "phase-reports"
    reports.mkdir(parents=True, exist_ok=True)
    if not pipeline.is_file():
        print(f"ERROR: upstream runner missing: {pipeline}", file=sys.stderr)
        _write_run_diagnostics(
            reports, exam, "run_pipeline.py", 2,
            "MissingUpstreamRunner",
            "upstream runner missing", run_id, args.raw_commit)
        _write_public_summary(reports, exam, change_counts, "failed", 2,
                              "upstream runner missing: %s" % pipeline,
                              child_stdout_public=CHILD_STDOUT_PUBLIC,
                              private_log_mode=private_log_mode)
        return 2
    # The dedupe stage runs inside the upstream pipeline, but the
    # skill's dedupe script lives in this repo, not in the upstream
    # checkout. On the runner the two are separate folders, and
    # paths.skill_root() points at the upstream folder (it has
    # reference/site-format), not at the skill. Tell the dedupe stage
    # where the skill is, through the environment, so it finds
    # scripts/dedupe.py and config/dedupe_thresholds.json.
    os.environ["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(SKILL_ROOT)
    # ORDER-014B item 1 (p045): CERTPASSLY_SKILL_ROOT is the upstream
    # checkout (it holds reference/site-format), so point it at the
    # upstream folder, not at the skill. The old code set it to
    # SKILL_ROOT for the receipt gate, which made paths.skill_root()
    # resolve to the skill folder and run_pipeline.py preflight fail
    # with "site-format v1 not found" (Run A 47458279926, exit 1
    # about 0.1 s after run_pipeline.py starts). The receipt gate
    # readers now use their own variable, CERTPASSLY_RECEIPT_SKILL_ROOT.
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(args.upstream.resolve())
    os.environ["CERTPASSLY_RECEIPT_SKILL_ROOT"] = str(SKILL_ROOT)
    if args.ocr == "ensemble" and (not args.ensemble_report or not Path(args.ensemble_report).is_file()):
        print("ERROR: --ocr ensemble needs --ensemble-report <merged ensemble.json>", file=sys.stderr)
        _write_public_summary(reports, exam, change_counts, "failed", 2,
                              "--ocr ensemble needs --ensemble-report",
                              child_stdout_public=CHILD_STDOUT_PUBLIC,
                              private_log_mode=private_log_mode)
        return 2
    if args.receipts_dir and not args.allow_host:
        print("ERROR: --receipts-dir needs at least one --allow-host", file=sys.stderr)
        _write_public_summary(reports, exam, change_counts, "failed", 2,
                              "--receipts-dir needs --allow-host",
                              child_stdout_public=CHILD_STDOUT_PUBLIC,
                              private_log_mode=private_log_mode)
        return 2
    try:
        if args.ocr == "ensemble":
            # Stage 1: intake and extract only. This produces
            # split.json, ocr.json and the items, with the old
            # Tesseract read.
            prep_cmd = [args.python, str(pipeline), "--root", str(ws), "--exam", exam, "--offline",
                        "--stage", "intake", "--stage", "extract"]
            if native_package_caller is None:
                run(prep_cmd, cwd=ws)
            else:
                native_package_caller.prepare_ensemble(prep_cmd, ws, exam)
            # Stage 2: overlay the ensemble text onto ocr.json and
            # split.json, in place of the old Tesseract read. Held
            # items (no majority, time budget) are not filled.
            run([args.python, str(HERE / "apply_ensemble_ocr.py"),
                 "--ensemble-report", str(args.ensemble_report),
                 "--out-dir", str(ws / "out" / exam),
                 "--upstream", str(args.upstream.resolve())])
            # Stage 2b: build question structure from the ensemble
            # text for unbuilt screenshot items (Yes/No rows from
            # the OCR line coordinates, DRAG DROP pairs by word
            # alignment). Only exact parses are written; anything
            # else stays held. Writes structure.json and enriches
            # split.json (drag_drop _structure) and visual_draft.json
            # (yes_no rows) in place.
            run([args.python, str(HERE / "build_structure_from_ensemble.py"),
                 "--split", str(ws / "out" / exam / "extracted" / "split.json"),
                 "--ensemble", str(args.ensemble_report),
                 "--visual", str(ws / "out" / exam / "extracted" / "visual_draft.json"),
                 "--out", str(ws / "out" / exam / "structure.json")])
            # Stage 3: the remaining stages. The export stage reads the
            # overlaid ocr.json, so the site file gets the ensemble
            # text, and the fidelity gate still holds what fails.
            # ORDER-008 addendum item 4: a validate_site failure does
            # not stop the run. The pipeline exits 1 for it, after all
            # its stages ran; tolerate that exit here, record it, and
            # continue to fingerprint, worklist and domain map. Any
            # other non-zero exit is a harder failure and stops the run.
            validate_failed = _run_pipeline_export(
                [args.python, str(pipeline), "--root", str(ws), "--exam", exam,
                 "--offline", "--stage", "dedupe", "--stage", "export",
                 "--stage", "validate_site", "--stage", "package"]
                + (["--receipts-dir", str(args.receipts_dir)] if args.receipts_dir else [])
                + (["--repair-overlay", str(args.repair_overlay)] if args.repair_overlay else []),
                ws, exam, native_package_caller)
        else:
            # ORDER-010 item 3 (p033): thread the receipts dir to the
            # pipeline, so the export stage and the answer_research
            # stage grade researched keys against saved receipts.
            # Without it no researched key is researched_official.
            pipeline_cmd = [args.python, str(pipeline), "--root", str(ws), "--exam", exam, "--offline"]
            if args.receipts_dir:
                pipeline_cmd += ["--receipts-dir", str(args.receipts_dir)]
            if args.repair_overlay:
                pipeline_cmd += ["--repair-overlay",
                                 str(args.repair_overlay)]
            validate_failed = _run_pipeline_export(pipeline_cmd, ws, exam, native_package_caller)
        exp = export_dir(ws, exam)
        site = site_file(ws, exam)
        # t44u bug 5 (ORDER-029 item 3 follow-up): emit verifiable
        # lab tasks held as cannot_convert into the site file, so a
        # flagged lab_task actually ships. The emission runs before
        # the domain mapper and the sidecar writer, so the emitted
        # questions are domain-mapped and flagged like any other.
        # The site file changed after the pipeline validated it, so
        # validate_site and package run again on the amended file;
        # a failure there is treated the same way as the pipeline
        # failure above (non-fatal only when validate_site alone
        # failed).
        emitted_lab = _emit_ship_flagged_lab_tasks(
            site, exp / "cannot-convert.json",
            ws / "out" / exam / "questions.json",
            exp / "fidelity.json")
        if emitted_lab:
            print("run_three_phase: emitted %d lab_task questions: %s"
                  % (len(emitted_lab), ", ".join(emitted_lab)))
            # t52u item 3: save the earlier validate_site holds
            # before the re-run. The re-run deletes the stale
            # validate-site files at start and rewrites them for
            # the amended file, so holds on questions already
            # removed from the file would vanish from the final
            # report. They stay held and are merged back below.
            _validate_report = ws / "out" / exam / "validate-site.json"
            _validate_held = ws / "out" / exam / "validate-site-held.json"
            _saved_report_held, _saved_held_file = \
                _read_first_pass_holds(_validate_report, _validate_held)
            # t84u MM-08: persist the earlier holds durably
            # BEFORE the child runs. The child deletes the stale
            # validate-site files at start, and an interruption
            # would otherwise lose the holds, which until now
            # lived only in two local variables. The snapshot
            # is a separate file the child never touches, so a
            # later recovery can read it back.
            _earlier_holds_path = (
                ws / "out" / exam / "validate-site-earlier-holds.json")
            _earlier_holds_path.write_text(
                json.dumps({
                    "saved_report_held": _saved_report_held,
                    "saved_held_file": _saved_held_file,
                }, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8")
            revalidate_cmd = [args.python, str(pipeline), "--root", str(ws),
                              "--exam", exam, "--offline",
                              "--stage", "validate_site", "--stage", "package"]
            if args.receipts_dir:
                revalidate_cmd += ["--receipts-dir", str(args.receipts_dir)]
            try:
                validate_failed = _run_pipeline_export(revalidate_cmd, ws, exam, native_package_caller)
            except (KeyboardInterrupt, SystemExit, OSError):
                # The child may fail after deleting the stale report. Keep
                # earlier holds even for nonvalidation failures and errors
                # that run_cmd raises before returning (exit != 0 or 1).
                _snapshot = _read_json_file(_earlier_holds_path, {})
                _snap_report = (_snapshot.get("saved_report_held")
                                or _saved_report_held)
                _snap_file = (_snapshot.get("saved_held_file")
                              or _saved_held_file)
                _merge_earlier_validate_holds(
                    ws / "out" / exam, _snap_report, _snap_file)
                raise
            _merge_earlier_validate_holds(
                ws / "out" / exam, _saved_report_held, _saved_held_file)
            if (ws / "out" / exam
                    / "validate-site-revalidation-failure.json").is_file():
                # t69u B06: the re-run wrote no report, so the
                # amended export was never validated. The run
                # fails; the earlier holds stay preserved in the
                # failure record and the reconstructed report.
                raise SystemExit(1)
            else:
                # t84u MM-08: the revalidation succeeded and the
                # merge preserved everything into the report and
                # the held file, so the snapshot is redundant.
                # Remove it so a later step never reads a stale
                # copy; a failure record keeps its snapshot.
                try:
                    _earlier_holds_path.unlink()
                except OSError:
                    pass
        # ORDER-022 Z3: add the official exam facts to the v2 exam
        # block (duration, passing_score, version,
        # last_vendor_update) from the research facts file, the
        # same file the content gate reads. A missing fact leaves
        # its field out, never invented. The step runs only when
        # the facts file is known and the site file exists. A
        # script fault (missing file, bad JSON, no exam block)
        # fails the run loudly.
        if args.research and site.is_file():
            run([args.python, str(HERE / "add_exam_facts.py"),
                 "--site-file", str(site),
                 "--facts", str(args.research),
                 "--report", str(reports / "exam-facts.json")])
        if args.raw_dir:
            # ORDER-022 Z4: with no baseline dir and no prior import
            # record, this is a first import. The seed index in the
            # exam folder is built from this same run, so it must not
            # act as a silent baseline that reads everything as same.
            first_import = not args.baseline_dir and not _has_prior_import(args.raw_dir, exam)
            fp_cmd = [args.python, str(HERE / "question_fingerprint.py"),
                      "--exam", exam, "--run-dir", str(ws / "out" / exam),
                      "--raw-dir", str(args.raw_dir),
                      "--reports-dir", str(reports)]
            if args.baseline_dir and (args.baseline_dir / "questions-index.json").is_file():
                fp_cmd.extend(["--baseline-dir", str(args.baseline_dir),
                               "--last-run", args.baseline_dir.name])
            elif first_import:
                fp_cmd.append("--first-import")
            run(fp_cmd)
            cr = reports / "change-report.json"
            if cr.is_file():
                cr_data = json.loads(cr.read_text(encoding="utf-8")) or {}
                change_counts = cr_data.get("counts") or {}
                change_ids = cr_data.get("ids") or {}
            # Import scope: only new and changed questions go to review and
            # import. Unchanged keep their ids and verified data. When there
            # is no baseline every question is new, so the scope is all keys.
            scope_keys = sorted(set((change_ids.get("new") or []) + (change_ids.get("changed") or [])))
            if first_import:
                scope_note = ("First import: no baseline exists, so nothing is unchanged. "
                              "All %d exported keys go to review and import." % len(scope_keys))
            else:
                scope_note = "Only these question keys go to review and import. Unchanged questions keep their ids and verified data."
            (reports / "import-scope.json").write_text(json.dumps({
                "exam_code": exam,
                "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "baseline": args.baseline_dir.name if args.baseline_dir else "",
                "first_import": bool(first_import),
                "counts": {"new": len(change_ids.get("new") or []), "changed": len(change_ids.get("changed") or [])},
                "keys": scope_keys,
                "note": scope_note,
            }, indent=2) + "\n", encoding="utf-8")
            # Hard check: no retired key may appear in the site file. A
            # retired key in the export fails the run.
            if site.is_file():
                run([args.python, str(HERE / "check_no_retired.py"),
                     "--exam", exam, "--site-file", str(site),
                     "--retired-file", str(reports / "retired.json"),
                     "--change-report", str(cr)])
            # With --ocr ensemble, write the confidence score into
            # questions-index.json (index only, never the site file).
            # The index is written by question_fingerprint.py above.
            if args.ocr == "ensemble":
                index_path = ws / "out" / exam / "questions-index.json"
                if index_path.is_file():
                    sc_cmd = [args.python, str(HERE / "score_confidence.py"),
                              "--index", str(index_path),
                              "--ensemble-report", str(args.ensemble_report),
                              "--items-dir", str(ws / "out" / exam / "extracted" / "items"),
                              "--site-file", str(site)]
                    if args.ensemble_config:
                        sc_cmd.extend(["--config", str(args.ensemble_config)])
                    run(sc_cmd)
        worklist = reports / "research-worklist.json"
        worklist_cmd = [args.python, str(HERE / "build_research_worklist.py"),
                        "--exam", exam, "--export-dir", str(exp),
                        "--output", str(worklist)]
        # ORDER-017 T3: the worklist reads the research facts file,
        # so the facts the run reports are the committed facts, not
        # an empty set. The file is the same one the content gate
        # reads (see the G3 default above).
        if args.research:
            worklist_cmd.extend(["--research", str(args.research)])
        run(worklist_cmd)
        # ORDER-009 verification: check saved official-source receipts.
        # verify_saved_receipts.py exits 0 when every receipt is clean
        # and 1 with per-receipt failures. No receipts are verified
        # when --receipts-dir is not given.
        # ORDER-025 t377u: a single bad receipt never fails the whole
        # run. Only the items and facts that depend on it are flagged
        # (receipt_unverified for an item, fact_receipt_unverified
        # for a fact, naming the receipt id), listed in the run
        # report, and everything else builds. The run still fails
        # only for a builder fault: the verifier crashing (any exit
        # other than 0 or 1, which run_cmd already raises on) or the
        # receipts dir missing entirely.
        if args.receipts_dir:
            if not args.receipts_dir.is_dir():
                print("run_three_phase: receipts dir missing",
                      file=sys.stderr)
                receipts_failed = True
            else:
                receipts_cmd = [args.python, str(HERE / "verify_saved_receipts.py"),
                                "--private-dir", str(args.receipts_dir),
                                "--private-report",
                                str(reports / "receipt-verification.json")]
                for host in args.allow_host:
                    receipts_cmd.extend(["--allow-host", host])
                rc = run_cmd(receipts_cmd, allowed=(0, 1))
                if rc != 0:
                    holds_cmd = [args.python, str(HERE / "receipt_holds.py"),
                                 "--report",
                                 str(reports / "receipt-verification.json"),
                                 "--review-dir", str(ws / "review"),
                                 "--receipts-dir", str(args.receipts_dir),
                                 "--output",
                                 str(reports / "receipt-holds.json")]
                    if args.research:
                        holds_cmd.extend(["--facts-file", str(args.research)])
                    answer_keys = _find_answer_keys_path(
                        ws, args.raw_dir, exam)
                    if answer_keys is not None:
                        holds_cmd.extend(["--answer-keys", str(answer_keys)])
                    holds_rc = run_cmd(holds_cmd, allowed=(0, 2))
                    if holds_rc == 0:
                        extra_flagged = _read_receipt_holds(
                            reports / "receipt-holds.json")
                    else:
                        print("run_three_phase: receipt holds failed; "
                              "the run still continues", file=sys.stderr)
        domain_report = reports / "domain-mapping.json"
        # ORDER-009: the domain mapper takes reviewed rows only. The
        # official allowed-name list is <workspace>/domains.json
        # (copied by prepare_exam_workspace.py); the reviewed rows are
        # <workspace>/review/domain-mapping.json when they exist, and
        # are omitted otherwise, so every question stays
        # domain_unmapped. ORDER-029 item 6: the list is resolved
        # from every official place it can live (the workspace
        # copy, docs/musi/domains/<exam>.json, research/
        # domains.json), not only the workspace copy, so a run
        # whose prepare copy is missing still finds the list.
        # When no list exists anywhere, the mapper runs in
        # --flag-unmapped mode and flags every question
        # domain_unmapped with the missing list recorded, instead
        # of erroring with 0 counts.
        # ORDER-028 item B: the mapper runs in
        # --flag-unmapped mode, so a missing domain row produces a
        # flagged ready item (domain Unassigned in the site file,
        # flag domain_unmapped in the ready-flags sidecar) instead
        # of holding the item or the exam. The mapper exits 0 only
        # when every question is mapped or flagged and 2 otherwise;
        # both are tolerated here, and the promotion gate reads the
        # report. --out-questions writes the applied domains back
        # into the site file in place, as the old mapper did; the
        # mapper writes it only when no reviewed row is invalid, so
        # a row naming an unknown domain assigns nothing and leaves
        # the site file untouched.
        domains_file = _find_official_domains_file(ws, args.raw_dir, exam)
        domain_cmd = [args.python, str(HERE / "map_exam_domains.py"),
                      "--questions", str(site),
                      "--domains",
                      str(domains_file or (ws / "domains.json")),
                      "--out", str(domain_report),
                      "--out-questions", str(site),
                      "--flag-unmapped",
                      "--ready-flags-out",
                      str(_ready_flags_sidecar_path(ws, exam))]
        mapping_file = ws / "review" / "domain-mapping.json"
        if mapping_file.is_file():
            domain_cmd.extend(["--mapping", str(mapping_file)])
        run_cmd(domain_cmd, allowed=(0, 2))
        content = reports / "content-gate.json"
        # ORDER-018 U1: the merge writes authored fields into both
        # built files, not the site file alone. questions.json is the
        # vendor technical bank, built from pipeline items that never
        # see the authoring records, so without this it carries no
        # explanation, difficulty or references at all. The merge also
        # writes each valid difficulty onto the site question itself
        # (top-level difficulty, a schema field) and never writes
        # learner.explanation, which the schema forbids. A merge
        # failure is reported, not fatal: the run still writes the
        # promotion decision, and the honest content gate now reports
        # the bare file as blocked_needs_content with the missing keys.
        if explanations_dir:
            merge_cmd = [args.python, str(HERE / "merge_authored_fields.py"),
                         "--site-file", str(site),
                         "--explanations-dir", str(explanations_dir),
                         "--output", str(site)]
            questions_file = ws / "out" / exam / "questions.json"
            if questions_file.is_file():
                merge_cmd.extend(["--questions-file", str(questions_file)])
            rc = run_cmd(merge_cmd, allowed=(0, 1))
            if rc != 0:
                print("run_three_phase: authored-fields merge failed; "
                      "the content gate will see the bare site file")
        # ORDER-025 t416u/t418u: apply the answer-keys record. An
        # uncertain or missing key is never held or disapproved; the
        # item ships to ready with the researched key and the four
        # fields, and only a source failure is held. The step is a
        # no-op when no record exists, and a failure is reported,
        # not fatal, like the authored-fields merge: the content
        # gate then sees the unapplied site file.
        answer_keys = _find_answer_keys_path(ws, args.raw_dir, exam)
        if answer_keys is not None:
            keys_cmd = [args.python, str(HERE / "apply_answer_keys.py"),
                        "--site-file", str(site),
                        "--record", str(answer_keys),
                        "--explanations-dir", str(ws / "review"),
                        "--report",
                        str(reports / "answer-keys-applied.json"),
                        # ORDER-027 item 7 (t436u): an answer letter that
                        # cannot be mapped ships flagged, not held; the
                        # flag lands in the ready-flags sidecar.
                        "--ready-flags",
                        str(ws / "review" / ("ready-flags-%s.json" % exam))]
            if explanations_dir:
                keys_cmd.extend(["--explanations-dir",
                                 str(explanations_dir)])
            rc = run_cmd(keys_cmd, allowed=(0, 1))
            if rc != 0:
                print("run_three_phase: answer-keys apply failed; "
                      "the content gate will see the unapplied site file")
        # ORDER-025 P18: style-check the explanations. Every
        # explanation follows the writing guideline (FULL-PLAN
        # sections 7 and 17) with no budget limit on writing; the
        # check is sentence length, banned template phrases, no
        # typographic dashes or emojis, receipt present, coverage of
        # the right and wrong options, an official quote, and writer
        # prose of 120 words or fewer. Under t436u a style failure
        # flags the item with its reasons (explanation_style_failed),
        # never silently dropped and never auto-fixed. The check is
        # reported, not fatal, like the authored-fields merge: the
        # run continues and the summary lists each failed item as
        # flagged, not held.
        style_report = reports / "explanation-style.json"
        style_dirs: list[Path] = []
        if explanations_dir:
            style_dirs.append(Path(explanations_dir))
        review_expl_dir = ws / "review"
        if review_expl_dir.is_dir() and review_expl_dir not in style_dirs:
            style_dirs.append(review_expl_dir)
        if style_dirs:
            style_cmd = [args.python,
                         str(HERE / "check_explanation_style.py"),
                         "--output", str(style_report),
                         "--exam", exam]
            for d in style_dirs:
                style_cmd.extend(["--explanations-dir", str(d)])
            style_rc = run_cmd(style_cmd, allowed=(0, 1))
            if style_rc == 1:
                extra_flagged.extend(_read_style_holds(style_report))
        # ORDER-027 t436u stage 1: write the ready-flags sidecar
        # from the export, receipt, style and answer-keys reports
        # and mark reviewer_needed on the flagged items in the
        # site file, before the import gate hashes it. A writer
        # failure never fails the run; the gates then keep today's
        # behavior.
        ready_flags_sidecar = _run_ready_flags_writer(
            args, ws, exam, reports, site)
        # Content gate is allowed to exit 2; we still write promotion decision.
        content_cmd = [args.python, str(HERE / "check_content_gate.py"),
                       "--site-file", str(site), "--output", str(content)]
        # ORDER-017 T4: the gate reads the authoring pages as extra
        # authored text and the research facts file, so the facts
        # the gate checks are the committed facts.
        for page in pages:
            content_cmd.extend(["--extra", str(page)])
        if args.research:
            content_cmd.extend(["--facts-file", str(args.research)])
        run_cmd(content_cmd, allowed=(0, 2))
        # ORDER-021 X4: Template v1 (Lane A) build with the topics
        # sidecar merge, inside the pipeline. The builder reads the
        # site file, the explanation records, the verified
        # references file and the topics sidecar (discovered next
        # to the references file when --template-topics is absent).
        # image_based_choice stays out of Lane A, held with the
        # ruled reason lane_b_image_based_choice. A build failure
        # is reported, not fatal, like the authored-fields merge:
        # a derived Lane A file never stops a build (ORDER-020 A1).
        # An exit 2 from the builder is a script fault (bad wiring
        # arguments) and fails the run, as run_cmd does.
        # ORDER-022 Z1: the header comes from the official facts
        # file (args.research, defaulted from the raw dir), the
        # catalog vendor_slug and the Z2 vendor display name map,
        # never from the site file exam block. The builder reports
        # blocked when no official domain weight exists
        # (missing_official_domain_weights) and held when a header
        # value has no official source; both are held statuses,
        # not failures, and no Template v1 file is written then.
        # The runner must store the corrected left-out file in
        # the run folder either way. P21 (ORDER-023 addendum A2):
        # when no explicit weights file is given, weights are
        # derived from the research domains file
        # (exams/<CODE>/research/domains.json) by
        # scripts/derive_domain_weights.py and the derived weights
        # file is stored in the run folder; when no research
        # domains file exists either, the build is held with
        # no_official_exam_guide (P11) and nothing is invented.
        template_out = ws / "out" / exam / (exam + ".template-v1.json")
        template_left_out = ws / "out" / exam / (
            exam + ".template-v1.left-out.json")
        references_path = args.template_references
        if references_path is None and args.raw_dir:
            references_path = _default_template_v1_references(
                args.raw_dir, exam)
        if explanations_dir is not None and references_path is not None:
            # ORDER-022 Z1/Z2: the header comes from the official
            # facts file, the catalog vendor_slug and the Z2 vendor
            # display name map, never from the site file exam block.
            # A catalog slug with no map entry holds the step with
            # vendor_display_name_missing (Z2, via _template_metadata);
            # a missing facts file or slug holds it too (Z1). The
            # builder reports blocked when no official domain weight
            # exists (missing_official_domain_weights); both are held
            # statuses, not failures, and no Template v1 file is
            # written then. The runner must store the corrected
            # left-out file in the run folder either way.
            vendor_slug = _template_vendor_slug(
                args.raw_dir, exam, args.template_vendor_slug)
            if not vendor_slug:
                vendor_slug = _catalog_vendor_slug(
                    ws, args.raw_dir, exam)
            metadata = _template_metadata(
                site, exam, args.template_vendor,
                args.template_certification, args.template_version,
                raw_dir=args.raw_dir, workspace=ws,
                skill_root=SKILL_ROOT, facts_path=args.research,
                vendor_slug=vendor_slug,
                catalog_exam=_exam_in_links(args.exam_links, exam))
            domains_path = args.template_domains
            if domains_path is None and args.raw_dir:
                domains_path = _default_template_v1_domains(
                    args.raw_dir, exam)
            domain_map_path = args.template_domain_map
            if domain_map_path is None:
                domain_map_path = _default_template_v1_domain_map(
                    ws, exam)
            receipts_dir = args.template_receipts_dir
            if receipts_dir is None and args.raw_dir:
                receipts_dir = _default_template_v1_receipts_dir(
                    args.raw_dir, exam)
            if metadata["held_reason"]:
                template_v1_result = {
                    "status": "held",
                    "reason": metadata["held_reason"],
                    "included_count": 0,
                    "left_out_count": 0,
                    "output": None,
                    "left_out": str(template_left_out),
                    "weights_file": None,
                    "weight_sources": [],
                }
                print("template_v1 held: %s"
                      % _public_reason(metadata["held_reason"]))
            elif not args.research or not vendor_slug:
                # No facts file or no vendor slug: the header has
                # no official source, so the step is held, not
                # run with a guessed header. The builder would
                # exit 2 on the missing flags; holding here keeps
                # the run green and the reason honest.
                template_v1_result = {
                    "status": "held",
                    "reason": "missing_official_exam_facts"
                    if not args.research else "missing_vendor_slug",
                    "included_count": 0,
                    "left_out_count": 0,
                    "output": None,
                    "left_out": str(template_left_out),
                    "weights_file": None,
                    "weight_sources": [],
                }
                print("template_v1 held: %s"
                      % template_v1_result["reason"])
            else:
                # P21: derive weights from the research domains
                # file when no explicit weights file is given. The
                # derived weights file is written to the run folder
                # so the run report can show where each weight came
                # from. When neither a weights file nor a research
                # domains file exists, no official guide was found
                # (P11): the build is held with
                # no_official_exam_guide and nothing is invented.
                research_domains = args.template_research_domains
                if research_domains is None and args.raw_dir:
                    research_domains = (
                        _default_template_v1_research_domains(
                            args.raw_dir, exam))
                derived_weights_path = ws / "out" / exam / (
                    exam + ".derived-weights.json")
                weights_path = args.template_weights
                weights_file = None
                derive_hold = None
                if weights_path is None and research_domains is not None:
                    derive_rc = run_cmd(
                        [args.python,
                         str(HERE / "derive_domain_weights.py"),
                         "--domains", str(research_domains),
                         "--output", str(derived_weights_path)],
                        allowed=(0, 1))
                    if derive_rc == 0:
                        weights_path = derived_weights_path
                        weights_file = str(derived_weights_path)
                    else:
                        derive_hold = "derived_weights_failed"
                        print("template_v1 held: %s" % derive_hold)
                template_cmd = [args.python,
                                str(HERE / "build_template_v1.py"),
                                "--site-file", str(site),
                                "--explanations-dir",
                                str(explanations_dir),
                                "--references", str(references_path),
                                "--output", str(template_out),
                                "--left-out", str(template_left_out),
                                "--lane-b",
                                "image_based_choice="
                                "lane_b_image_based_choice"]
                template_cmd.extend(["--facts", str(args.research)])
                template_cmd.extend(["--vendor-slug", vendor_slug])
                if args.template_vendor_map:
                    template_cmd.extend(["--vendor-map",
                                         str(args.template_vendor_map)])
                if args.template_version_code:
                    template_cmd.extend(["--version-code",
                                         args.template_version_code])
                if weights_path:
                    template_cmd.extend(["--weights",
                                         str(weights_path)])
                if weights_path is None and research_domains is None:
                    template_cmd.extend(["--no-official-guide"])
                if domains_path:
                    template_cmd.extend(["--domains",
                                         str(domains_path)])
                if domain_map_path:
                    template_cmd.extend(["--domain-map",
                                         str(domain_map_path)])
                if receipts_dir:
                    template_cmd.extend(["--receipts-dir",
                                         str(receipts_dir)])
                if args.template_topics:
                    template_cmd.extend(["--topics",
                                         str(args.template_topics)])
                if derive_hold:
                    # The derive step failed on the research file,
                    # so the builder is not run: the held report
                    # names the derive failure, not a missing
                    # weight, and no Template v1 file is written.
                    report = {
                        "exam": exam,
                        "status": "held",
                        "reason": derive_hold,
                        "included_count": 0,
                        "left_out_count": 0,
                        "dropped_invalid_references": 0,
                        "left_out": [],
                        "topic_disagreements": [],
                        "blocked_sections": [],
                        "weights": {},
                    }
                    template_left_out.parent.mkdir(
                        parents=True, exist_ok=True)
                    template_left_out.write_text(
                        json.dumps(report, indent=2) + "\n",
                        encoding="utf-8")
                    template_v1_result = {
                        "status": "held",
                        "reason": derive_hold,
                        "included_count": 0,
                        "left_out_count": 0,
                        "output": None,
                        "left_out": str(template_left_out),
                        "weights_file": None,
                        "weight_sources": [],
                    }
                    rc = None
                elif not site.is_file():
                    # ORDER-027 t438u: no site file means every
                    # question was held, so Template v1 has nothing
                    # to build from. The builder would exit 2 on
                    # the missing file and fail the run; hold the
                    # step instead, with the held report written,
                    # and let the run continue.
                    report = {
                        "exam": exam,
                        "status": "held",
                        "reason": "no_site_file",
                        "included_count": 0,
                        "left_out_count": 0,
                        "dropped_invalid_references": 0,
                        "left_out": [],
                        "topic_disagreements": [],
                        "blocked_sections": [],
                        "weights": {},
                    }
                    template_left_out.parent.mkdir(
                        parents=True, exist_ok=True)
                    template_left_out.write_text(
                        json.dumps(report, indent=2) + "\n",
                        encoding="utf-8")
                    template_v1_result = {
                        "status": "held",
                        "reason": "no_site_file",
                        "included_count": 0,
                        "left_out_count": 0,
                        "output": None,
                        "left_out": str(template_left_out),
                        "weights_file": None,
                        "weight_sources": [],
                    }
                    rc = None
                else:
                    rc = run_cmd(template_cmd, allowed=(0, 1))
                if rc == 0:
                    template_report = _read_json_file(
                        template_left_out, {})
                    status = template_report.get("status") or "built"
                    weight_sources = sorted({
                        str(entry.get("weight_source"))
                        for entry in
                        (template_report.get("weights") or {}).values()
                        if isinstance(entry, dict)
                        and entry.get("weight_source")})
                    template_v1_result = {
                        "status": status,
                        "reason": template_report.get("reason"),
                        "included_count":
                            template_report.get("included_count"),
                        "left_out_count":
                            template_report.get("left_out_count"),
                        "output": str(template_out)
                        if status == "built" else None,
                        "left_out": str(template_left_out),
                        "weights_file": weights_file,
                        "weight_sources": weight_sources,
                    }
                    print("template_v1 %s: %s included, %s left out"
                          % (status,
                             template_report.get("included_count"),
                             template_report.get("left_out_count")))
                    if template_report.get("reason"):
                        print("template_v1 reason: %s"
                              % _public_reason(template_report.get("reason")))
                    if weight_sources:
                        print("template_v1 weight sources: %s"
                              % ", ".join(
                                  s for s in weight_sources
                                  if re.fullmatch(r"[a-z][a-z0-9_]*", s)))
                elif rc is None:
                    # Held by the derive step above; the result is
                    # already set.
                    pass
                else:
                    template_v1_result = {
                        "status": "failed",
                        "reason":
                            "build_template_v1.py exited %s" % rc,
                        "output": str(template_out),
                        "left_out": str(template_left_out),
                        "weights_file": weights_file,
                        "weight_sources": [],
                    }
                    print("run_three_phase: Template v1 build "
                          "failed; the run continues without it")

        elif explanations_dir is None:
            template_v1_result = {
                "status": "skipped",
                "reason": "no authoring explanations dir",
            }
            print("template_v1 skipped: no authoring explanations dir")
        else:
            template_v1_result = {
                "status": "skipped",
                "reason": "no references-verified.json",
            }
            print("template_v1 skipped: no references-verified.json")
        import_report = reports / "import-gate.json"
        # ORDER-025 P12: every run runs the site template validate
        # (G43) and the V2 dry-run import against a throwaway sandbox
        # copy. The sandbox is a disposable copy only; never
        # production, the live site worktree, port 8330, or MariaDB
        # 3306/8332. A failure holds this exam with its reasons and
        # never stops other exams (ORDER-020 A1). A sandbox that
        # cannot be reached is recorded as not run, never as passed.
        # The sandbox lives on Exam's box (H3); when --sandbox is
        # not given, the import test is recorded not run.
        if args.sandbox:
            gate_cmd = [args.python,
                        str(HERE / "run_site_import_gate.py"),
                        "--sandbox", str(args.sandbox),
                        "--site-file", str(site),
                        "--output", str(import_report)]
            if (template_v1_result.get("status") == "built"
                    and template_out.is_file()):
                gate_cmd.extend(["--template", str(template_out)])
            gate_rc = run_cmd(gate_cmd, allowed=(0, 2))
            gate_data = _read_json_file(import_report, {})
            if gate_rc != 0 or gate_data.get("status") != "passed":
                if not gate_data:
                    # The gate wrote no report: the sandbox could
                    # not be reached. Record it as not run.
                    if not args.sandbox.is_dir():
                        not_run_reason = (
                            "import_gate_not_run: sandbox missing")
                    elif not (args.sandbox / "artisan").is_file():
                        not_run_reason = (
                            "import_gate_not_run: sandbox is not a "
                            "Laravel app")
                    else:
                        not_run_reason = (
                            "import_gate_not_run: import gate failed "
                            "without a report")
                    import_report.write_text(json.dumps({
                        "exam_code": exam,
                        "status": "not_run",
                        "reason": not_run_reason,
                        "site_file": str(site),
                    }, indent=2) + "\n", encoding="utf-8")
                    print("run_three_phase: " + not_run_reason)
                else:
                    gate_reasons: list[str] = []
                    if gate_data.get("status"):
                        gate_reasons.append(
                            "status %s" % gate_data["status"])
                    rejected = gate_data.get("rejected_count")
                    if rejected:
                        gate_reasons.append(
                            "%s rejected" % rejected)
                    failed = gate_data.get("failed_count")
                    if failed:
                        gate_reasons.append("%s failed" % failed)
                    for cmd in gate_data.get("site_commands") or []:
                        if (isinstance(cmd, dict) and cmd.get("ran")
                                and cmd.get("exit_code")):
                            gate_reasons.append(
                                "%s exited %s"
                                % (cmd.get("command"),
                                   cmd.get("exit_code")))
                    reason = ("import_gate_failed: "
                              + "; ".join(gate_reasons)
                              if gate_reasons else "import_gate_failed")
                    extra_held.append({
                        "id": exam,
                        "reason": reason,
                        "stage": "import_gate",
                        "fix_hint": "fix the import failure, then rerun"})
                    print("run_three_phase: import gate did not pass; "
                          "the exam is held, the run continues")
        else:
            import_report.write_text(json.dumps({
                "exam_code": exam,
                "status": "not_run",
                "reason": "no_sandbox_configured",
                "site_file": str(site),
            }, indent=2) + "\n", encoding="utf-8")
        # ORDER-009 verification item 5: publish readiness. A draft
        # import is not publish readiness, so the runner calls
        # check_publish_ready.py after the import gate and records
        # its verdict. The facts file holds only what this run
        # measured; anything unknown stays absent, so the check
        # reports it as not ready instead of the runner inventing it.
        publish_report = reports / "publish-ready.json"
        publish_facts = reports / "publish-facts.json"
        publish_facts.write_text(
            json.dumps(_build_publish_facts(site, domain_report), indent=2)
            + "\n", encoding="utf-8")
        # ORDER-027 item 2: the check prints its full report to
        # stdout, so it runs captured: its output goes to the
        # private log only, never to the public log. The runner
        # prints only the verdict counts below. A non-zero exit
        # still fails the run, as run() did before.
        if site.is_file():
            _rc, _out, _err = _run_captured(
                [args.python, str(HERE / "check_publish_ready.py"),
                 str(site), "--facts", str(publish_facts),
                 "--report", str(publish_report)] +
                _publish_ready_sidecars(args.raw_dir, exam) +
                _publish_ready_domain_map(domain_report) +
                _publish_ready_explanations_dir(explanations_dir) +
                _publish_ready_flags(ready_flags_sidecar))
            if _rc != 0:
                raise SystemExit(_rc)
        else:
            # ORDER-027 t438u: no site file means every question
            # was held, so there is nothing to check. Run the
            # checker on an empty v2 doc instead of failing the
            # run: the report honestly says 0 items and not
            # publish ready, and the run continues to the later
            # phases. The empty doc is checker input only; it is
            # never written as the run site file.
            empty_site = reports / "empty-site-file.json"
            empty_site.write_text(json.dumps(
                {"exam": {"exam_code": exam}, "questions": []},
                indent=2) + "\n", encoding="utf-8")
            _rc, _out, _err = _run_captured(
                [args.python, str(HERE / "check_publish_ready.py"),
                 str(empty_site), "--facts", str(publish_facts),
                 "--report", str(publish_report)] +
                _publish_ready_sidecars(args.raw_dir, exam) +
                _publish_ready_domain_map(domain_report) +
                _publish_ready_explanations_dir(explanations_dir) +
                _publish_ready_flags(ready_flags_sidecar))
            if _rc != 0:
                raise SystemExit(_rc)
        publish_ready_report = _read_json_file(publish_report, {})
        # ORDER-027 t436u stage 2: merge the publish-ready flags
        # into the same sidecar. The site file is never touched
        # here: the import gate already hashed it.
        ready_flags_sidecar = _run_ready_flags_writer(
            args, ws, exam, reports, site, merge=True) \
            or ready_flags_sidecar
        verdict = (publish_ready_report or {}).get("verdict") or {}
        print("publish_ready verdict publish_ready=%s practice_ready=%s "
              "blocked_by_site=%s"
              % (verdict.get("publish_ready"), verdict.get("practice_ready"),
                 ",".join(verdict.get("blocked_by_site") or [])))
        # ORDER-009 verification item 6: review answers. Run only
        # when answers.json exists in the review dir. No answers
        # file means the step is skipped, not a failure, and no
        # owner answer is ever invented. A rejected answer does not
        # fail the run; the rejection is recorded for Exam to fix.
        review_root = args.review_dir or (ws / "out" / exam / "review")
        # ORDER-014 G2: committed answers reach the workspace only
        # through <workspace>/review (prepare_exam_workspace.py);
        # check it when the primary review root has no answers.
        # An explicit --review-dir is used alone, as before.
        fallback_root = None if args.review_dir else ws / "review"
        pack_dir, answers_path = _find_review_answers(
            review_root, fallback_root)
        if answers_path is None:
            review_answers_result = {
                "status": "skipped",
                "reason": "no answers.json",
            }
            print("review_answers skipped: no answers.json")
        else:
            if args.corrections:
                corrections_path = args.corrections
            else:
                corrections_path = _resolve_corrections_path(
                    args.raw_dir, exam, ws)
            rc, out, err = _run_captured(
                [args.python, str(HERE / "apply_review_answers.py"),
                 "--pack-dir", str(pack_dir),
                 "--answers", str(answers_path),
                 "--corrections", str(corrections_path),
                 "--exam-code", exam])
            try:
                applied = json.loads(out.strip().splitlines()[-1])
            except Exception:
                tail = ((err.strip().splitlines() or out.strip().splitlines()
                         or ["no output"])[-1])
                applied = {"accepted": [], "rejected": [
                    "apply_review_answers output was not JSON: %s" % tail]}
                rc = 1
            accepted = applied.get("accepted") or []
            rejected = applied.get("rejected") or []
            review_answers_result = {
                "status": "applied" if rc == 0 else "applied_with_rejections",
                "pack_dir": str(pack_dir),
                "accepted_count": len(accepted),
                "accepted": accepted,
                "rejected_count": len(rejected),
                "rejected": rejected,
                "corrections": str(corrections_path),
            }
            print("review_answers %s: %d accepted, %d rejected"
                  % (review_answers_result["status"], len(accepted),
                     len(rejected)))
        # ORDER-009 verification item 7: spot-check sample. The
        # sample file has empty result fields only; nothing fills
        # them automatically. When there is no questions index (no
        # --raw-dir run) the step is skipped, not a failure.
        index_path = ws / "out" / exam / "questions-index.json"
        spot_path = reports / "spot-check.json"
        if not index_path.is_file():
            spot_check_result = {
                "status": "skipped",
                "reason": "no questions-index.json",
            }
            print("spot_check skipped: no questions-index.json")
        else:
            run_id = args.run_id
            if not run_id:
                raw_commit = args.raw_commit or ""
                run_id = (raw_commit[:12]
                          if raw_commit and set(raw_commit) != {"0"}
                          else "local")
            # ORDER-020 W2: the spot-check reads the images the run
            # already has. The old call passed no split and no media
            # dir, so every item came back with an empty page and
            # image_status not_available even though the run dir holds
            # the split and the media crops. Pass both when they
            # exist; --strict fails loudly (naming the item and the
            # expected path) instead of writing not_available when a
            # split-named image is not in the media dir. A text
            # question names no image, so strict mode never fails on
            # it. Without a media dir the sample still builds with
            # not_available, as before (a local text-only copy).
            # ORDER-021 X2: the W2 wiring only covers the few
            # exhibit questions. On Run G the sample held 0 image
            # questions, so the spot-check looked for no file at
            # all and strict stayed silent. Pass the run source
            # PDF too, so every sampled page is rendered from it
            # into out/<exam>/media/pages and the text questions
            # get a page image. A page the PDF cannot render
            # holds that sample item (held_source_image) instead
            # of failing the run; a missing PDF or a missing
            # PyMuPDF in strict mode fails loudly.
            spot_cmd = [args.python, str(HERE / "spot_check_sample.py"),
                        "sample", "--exam", exam, "--run-id", run_id,
                        "--index", str(index_path), "--output", str(spot_path)]
            split_path = ws / "out" / exam / "extracted" / "split.json"
            if split_path.is_file():
                spot_cmd += ["--split", str(split_path)]
            media_dir = ws / "out" / exam / "media" / "src"
            if media_dir.is_dir():
                spot_cmd += ["--media-dir", str(media_dir), "--strict"]
            source_pdf = _find_source_pdf(ws, exam, args.raw_dir)
            if source_pdf is not None:
                spot_cmd += ["--pdf", str(source_pdf), "--pages-dir",
                             str(ws / "out" / exam / "media" / "pages")]
            # ORDER-023 B1: pass the site file, so the sample seed
            # is keyed to the fingerprint of the exported question
            # records, not to the raw commit. Two raw commits with
            # identical records then give the same sample, and the
            # staged filled file can be carried into the next run.
            # The carry itself runs after the fill, not here: the
            # runner writes the fresh sample, and a later carry
            # step compares it with the staged filled file.
            if site.is_file():
                spot_cmd += ["--site-file", str(site)]
            run(spot_cmd)
            spot_data = _read_json_file(spot_path, {})
            spot_check_result = {
                "status": "sampled",
                "run_id": run_id,
                "exported": spot_data.get("exported"),
                "sample_size": spot_data.get("sample_size"),
                "records_fingerprint": spot_data.get("records_fingerprint"),
                "seed_source": spot_data.get("seed_source"),
            }
            print("spot_check sampled: %s of %s questions, run %s"
                  % (spot_data.get("sample_size"),
                     spot_data.get("exported"), run_id))
        promote_out = reports / "promotion.json"
        promote_cmd = [args.python, str(HERE / "promote_ready_exam.py"),
                       "--exam", exam, "--site-file", str(site),
                       "--ready-root", str(args.ready_root or (ws / "ready-exams-dry")),
                       "--raw-commit", args.raw_commit or ("0" * 40),
                       "--worklist", str(worklist), "--content-gate", str(content),
                       "--domain-gate", str(domain_report),
                       "--output", str(promote_out)]
        if ready_flags_sidecar is not None \
                and Path(ready_flags_sidecar).is_file():
            promote_cmd.extend(["--ready-flags",
                                str(ready_flags_sidecar)])
        if import_report.is_file():
            promote_cmd.extend(["--import-gate", str(import_report)])
        if args.promote:
            promote_cmd.append("--promote")
        # t114 MM-08: do NOT call the promoter here. The command
        # runs in _finish_run, only after _reconcile_final_artifacts
        # passes; a failed or skipped reconciliation must never
        # reach promote_ready_exam.py.
    except SystemExit as exc:
        run_status = "failed"
        run_exit_code = int(exc.code) if isinstance(exc.code, int) else 1
        run_failed_step = _LAST_CMD
        _write_run_diagnostics(
            reports, exam, _LAST_CMD, run_exit_code,
            "SystemExit", str(exc.code), run_id, args.raw_commit)
    except Exception as exc:  # t134: never lose the cause
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = _LAST_CMD or type(exc).__name__
        _write_run_diagnostics(
            reports, exam, run_failed_step, run_exit_code,
            type(exc).__name__, str(exc), run_id, args.raw_commit)
    if validate_failed and run_status == "ok":
        # ORDER-027 item 4: skip the empty-site validation failure
        # when the run exported nothing. The validate_site stage
        # fails an empty site file ("questions must contain at
        # least one question"), which is exactly the all-held
        # state: every item was held, so the site file is empty.
        # That is not a builder fault, so the run is not failed;
        # it ends with "nothing exportable yet" and exit 0. A
        # validate failure with items exported is still a failure,
        # and so is a run with 0 questions and 0 holds (nothing
        # was detected at all).
        if _pipeline_empty_validation_only(ws, exam):
            run_status = NOTHING_EXPORTABLE_YET
            run_exit_code = 0
            run_failed_step = ""
        else:
            # ORDER-008 addendum item 4: validate_site failed, but the
            # later steps ran. The file is not import-ready, so the run is
            # failed, not ok.
            run_status = "failed"
            run_exit_code = 1
            run_failed_step = "validate_site (see validate-site.json)"
    elif run_status == "ok" and _exported_count(ws, exam) == 0:
        # A run that finished without a validate failure but
        # exported nothing is the same state: nothing exportable
        # yet, exit 0.
        run_status = NOTHING_EXPORTABLE_YET
        run_exit_code = 0
    if receipts_failed and run_status == "ok":
        # ORDER-025 t377u: only a builder fault in receipt
        # verification fails the run (the receipts dir missing
        # entirely). A single bad receipt never sets this flag;
        # its dependents are flagged and listed instead.
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = ("receipt verification "
                           "(see receipt-verification.json)")
    # ORDER-026 P22/P37: write the work queue from this run's held
    # items and check the raw-exam storage layout. Never fails the
    # run; the helper prints and moves on when it cannot run.
    # t436u: the flagged items go separately, as flagged_items.json.
    ready_flags = _read_json_file(ready_flags_sidecar, {}) \
        if ready_flags_sidecar is not None else None
    _write_next_queue_and_layout(ws, exam, args.raw_dir, run_id,
                                 extra_held, extra_flagged)
    # t114 MM-08: the final boundary lives in _finish_run: the
    # draft summary is written, the t134 intake gate and the
    # final artifacts are reconciled, and the promoter runs only
    # after a pass. The promotion call used to sit before
    # reconciliation; it must never run on a failed or skipped
    # reconciliation or a failed intake gate.
    code = _finish_run(
        ws, exam, reports, change_counts, run_status, run_exit_code,
        run_failed_step, publish_ready_report, review_answers_result,
        spot_check_result, template_v1_result, extra_held, extra_flagged,
        ready_flags, promote_cmd, require_index=bool(args.raw_dir),
        private_log_mode=private_log_mode, aliases=aliases,
        run_id=run_id, raw_commit=args.raw_commit,
        receipts_dir=args.receipts_dir)
    if code != 0:
        if native_package_caller is not None:
            native_package_caller.abort()
        raise SystemExit(code)
    if native_package_caller is not None:
        native_package_caller.finish(run_status=run_status, exit_code=code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
