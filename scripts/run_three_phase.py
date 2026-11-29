#!/usr/bin/env python3
"""Run the three-phase CertPassly path in a private workspace.

Phase 1: pinned upstream technical stages (no AI, no web).
Phase 2: research worklist, plus official-source capture only when a URL is already known and --capture-official is set.
Phase 3: domain mapping, content gate, required local site importer gate before promotion, optional promotion.

Prints a public-safe counts summary only. Held reasons and question text stay
in the raw-exam reports, not in the printed summary.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent

PRIVATE_LOG: Path | None = None
# The last child command started (set by run_cmd). When a step
# fails, the summary records it, so the failure is visible in the
# public-safe summary instead of only in the private log.
_LAST_CMD: str = ""


def run_cmd(cmd: list[str], cwd: Path | None = None, allowed: tuple[int, ...] = (0,)) -> int:
    global _LAST_CMD
    _LAST_CMD = " ".join(str(c) for c in cmd)
    if PRIVATE_LOG is not None:
        PRIVATE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with PRIVATE_LOG.open("a", encoding="utf-8") as fh:
            fh.write("$ %s\n" % " ".join(str(c) for c in cmd))
            result = subprocess.run(cmd, cwd=cwd, stdout=fh, stderr=subprocess.STDOUT, check=False)
    else:
        result = subprocess.run(cmd, cwd=cwd, check=False)
    if result.returncode not in allowed:
        print("run_three_phase_failed exit=%s" % result.returncode)
        raise SystemExit(result.returncode)
    return result.returncode


def run(cmd: list[str], cwd: Path | None = None) -> None:
    run_cmd(cmd, cwd=cwd, allowed=(0,))


def _pipeline_validate_failed(ws: Path, exam: str) -> bool:
    """True when the pipeline's validate_site stage failed.

    ORDER-008 addendum item 4: a validate_site failure is reported,
    not fatal. The pipeline writes validate-site.json; when it says
    pass is False, the failure was validate_site (relative media urls,
    an empty site file, a type error), so the later steps
    (fingerprint, worklist, domain map) still run. The run is still
    marked failed at the end. When there is no report, or it passed,
    a non-zero pipeline exit is a harder failure and the run stops.
    """
    report = ws / "out" / exam / "validate-site.json"
    if not report.is_file():
        return False
    try:
        data = json.loads(report.read_text(encoding="utf-8"))
    except Exception:
        return False
    return data.get("pass") is False


def site_file(workspace: Path, exam: str) -> Path:
    out = workspace / "out" / exam
    for cand in (out / f"{exam}.site-format.v2.json", out / "export" / f"{exam}.site-format.v2.json"):
        if cand.is_file():
            return cand
    raise SystemExit(f"ERROR: site v2 file not found under {out}")


def export_dir(workspace: Path, exam: str) -> Path:
    out = workspace / "out" / exam
    if (out / "export").is_dir():
        return out / "export"
    return out



def _read_json_file(path, default):
    """Read a JSON file, returning default when it is missing or bad."""
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except Exception:
        return default


def _write_public_summary(reports, exam, change_counts, run_status,
                          run_exit_code, run_failed_step):
    """Write phase-reports/public-summary.json from whatever reports
    exist. This runs even when a step failed (0.2.36 item 2), so the
    Public-safe summary step always has a file to read. Missing
    reports read as empty; the run_status says whether the run
    finished or failed, and run_failed_step names the child command
    that failed. No held reasons, stems or paths are written here.
    """
    reports = Path(reports)
    worklist = reports / "research-worklist.json"
    content = reports / "content-gate.json"
    promote_out = reports / "promotion.json"
    import_report = reports / "import-gate.json"
    domain_report = reports / "domain-mapping.json"
    dedupe_report = reports / "dedupe-report.json"
    work = _read_json_file(worklist, {})
    content_data = _read_json_file(content, {})
    promo = _read_json_file(promote_out, {})
    imported = _read_json_file(import_report, {})
    domain_data = _read_json_file(domain_report, {})
    dedupe_counts = _read_json_file(dedupe_report, {}).get("counts") or {}
    blockers = promo.get("blockers") or []
    summary = {
        "exam_code": exam,
        "run_status": run_status,
        "run_exit_code": run_exit_code,
        "run_failed_step": run_failed_step,
        "exported_question_count": work.get("exported_question_count"),
        "held_count": len(work.get("held") or []),
        "answer_not_found_count": len(work.get("answer_not_found") or []),
        "missing_exam_facts_count": len(work.get("missing_exam_facts") or []),
        "content_gate": content_data.get("status"),
        "domain_mapping": domain_data.get("status"),
        "domain_unmapped_count": domain_data.get("unmapped_count"),
        "import_gate": imported.get("status"),
        "import_created": imported.get("created_count"),
        "import_rejected": imported.get("rejected_count"),
        "promotion": promo.get("status"),
        "promotion_blocker_count": len(blockers),
        "promotion_blockers": blockers,
        "same": change_counts.get("same"),
        "changed": change_counts.get("changed"),
        "new": change_counts.get("new"),
        "retired": change_counts.get("retired"),
        "duplicate": change_counts.get("duplicate"),
        "duplicates_held": dedupe_counts.get("duplicates_held"),
        "dedupe_exact": (dedupe_counts.get("exact_text") or 0) + (dedupe_counts.get("exact_image") or 0),
        "dedupe_near": dedupe_counts.get("near_duplicate"),
        "dedupe_stem_collision": dedupe_counts.get("stem_collision"),
    }
    reports.mkdir(parents=True, exist_ok=True)
    (reports / "public-summary.json").write_text(
        json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    # Printed log: counts and pass/fail only. No held reasons, stems, or paths.
    printed = {k: v for k, v in summary.items() if k != "promotion_blockers"}
    print(json.dumps(printed, indent=2))
    return summary


def main(argv: list[str] | None = None) -> int:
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
    ap.add_argument("--promote", action="store_true")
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
        help="Capture child command output here and print only counts. Used on the public runner.",
    )
    ap.add_argument("--python", default=sys.executable)
    args = ap.parse_args(argv)
    global PRIVATE_LOG
    env_log = (os.environ.get("CERTPASSLY_PRIVATE_LOG") or "").strip()
    if args.private_log:
        PRIVATE_LOG = Path(args.private_log).resolve()
    elif env_log:
        PRIVATE_LOG = Path(env_log).resolve()
    else:
        PRIVATE_LOG = None
    ws = args.workspace.resolve()
    exam = args.exam
    if exam.startswith("TEST-") and args.promote:
        args.promote = False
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
    pipeline = args.upstream.resolve() / "scripts" / "run_pipeline.py"
    # 0.2.36 item 2: the public summary is written even when a
    # step fails, so the Public-safe summary step always has a
    # file. A failing child command raises SystemExit in run();
    # we record it here, fall through to the summary, and only
    # then re-raise, so the job still exits non-zero.
    run_status = "ok"
    run_exit_code = 0
    run_failed_step = ""
    # ORDER-008 addendum item 4: set when the pipeline's validate_site
    # stage failed. The later steps still run; the run is marked failed
    # at the end.
    validate_failed = False
    change_counts = {}
    change_ids = {}
    reports = ws / "out" / exam / "phase-reports"
    reports.mkdir(parents=True, exist_ok=True)
    if not pipeline.is_file():
        print(f"ERROR: upstream runner missing: {pipeline}", file=sys.stderr)
        _write_public_summary(reports, exam, change_counts, "failed", 2,
                              "upstream runner missing: %s" % pipeline)
        return 2
    # The dedupe stage runs inside the upstream pipeline, but the
    # skill's dedupe script lives in this repo, not in the upstream
    # checkout. On the runner the two are separate folders, and
    # paths.skill_root() points at the upstream folder (it has
    # reference/site-format), not at the skill. Tell the dedupe stage
    # where the skill is, through the environment, so it finds
    # scripts/dedupe.py and config/dedupe_thresholds.json.
    os.environ["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(SKILL_ROOT)
    if args.ocr == "ensemble" and (not args.ensemble_report or not Path(args.ensemble_report).is_file()):
        print("ERROR: --ocr ensemble needs --ensemble-report <merged ensemble.json>", file=sys.stderr)
        _write_public_summary(reports, exam, change_counts, "failed", 2,
                              "--ocr ensemble needs --ensemble-report")
        return 2
    try:
        if args.ocr == "ensemble":
            # Stage 1: intake and extract only. This produces
            # split.json, ocr.json and the items, with the old
            # Tesseract read.
            run([args.python, str(pipeline), "--root", str(ws), "--exam", exam, "--offline",
                 "--stage", "intake", "--stage", "extract"], cwd=ws)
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
            rc = run_cmd([args.python, str(pipeline), "--root", str(ws), "--exam", exam, "--offline",
                 "--stage", "dedupe", "--stage", "export", "--stage", "validate_site",
                 "--stage", "package"], cwd=ws, allowed=(0, 1))
            if rc != 0 and not _pipeline_validate_failed(ws, exam):
                print("run_three_phase_failed exit=%s" % rc)
                raise SystemExit(rc)
            if rc != 0:
                validate_failed = True
        else:
            rc = run_cmd([args.python, str(pipeline), "--root", str(ws), "--exam", exam, "--offline"], cwd=ws, allowed=(0, 1))
            if rc != 0 and not _pipeline_validate_failed(ws, exam):
                print("run_three_phase_failed exit=%s" % rc)
                raise SystemExit(rc)
            if rc != 0:
                validate_failed = True
        exp = export_dir(ws, exam)
        site = site_file(ws, exam)
        if args.raw_dir:
            fp_cmd = [args.python, str(HERE / "question_fingerprint.py"),
                      "--exam", exam, "--run-dir", str(ws / "out" / exam),
                      "--raw-dir", str(args.raw_dir),
                      "--reports-dir", str(reports)]
            if args.baseline_dir and (args.baseline_dir / "questions-index.json").is_file():
                fp_cmd.extend(["--baseline-dir", str(args.baseline_dir),
                               "--last-run", args.baseline_dir.name])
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
            (reports / "import-scope.json").write_text(json.dumps({
                "exam_code": exam,
                "generated_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                "baseline": args.baseline_dir.name if args.baseline_dir else "",
                "counts": {"new": len(change_ids.get("new") or []), "changed": len(change_ids.get("changed") or [])},
                "keys": scope_keys,
                "note": "Only these question keys go to review and import. Unchanged questions keep their ids and verified data.",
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
        run([args.python, str(HERE / "build_research_worklist.py"),
             "--exam", exam, "--export-dir", str(exp), "--output", str(worklist)])
        domain_report = reports / "domain-mapping.json"
        run_cmd([args.python, str(HERE / "map_exam_domains.py"),
                 "--site-file", str(site), "--output", str(domain_report)]
                + (["--raw-dir", str(args.raw_dir)] if args.raw_dir else [])
                + (["--workspace", str(ws)] if ws else []), allowed=(0, 2))
        content = reports / "content-gate.json"
        # Content gate is allowed to exit 2; we still write promotion decision.
        run_cmd([args.python, str(HERE / "check_content_gate.py"),
                 "--site-file", str(site), "--output", str(content)], allowed=(0, 2))
        import_report = reports / "import-gate.json"
        if args.sandbox:
            run_cmd([args.python, str(HERE / "run_site_import_gate.py"),
                     "--sandbox", str(args.sandbox), "--site-file", str(site),
                     "--output", str(import_report)], allowed=(0, 2))
        promote_out = reports / "promotion.json"
        promote_cmd = [args.python, str(HERE / "promote_ready_exam.py"),
                       "--exam", exam, "--site-file", str(site),
                       "--ready-root", str(args.ready_root or (ws / "ready-exams-dry")),
                       "--raw-commit", args.raw_commit or ("0" * 40),
                       "--worklist", str(worklist), "--content-gate", str(content),
                       "--domain-gate", str(domain_report),
                       "--output", str(promote_out)]
        if import_report.is_file():
            promote_cmd.extend(["--import-gate", str(import_report)])
        if args.promote:
            promote_cmd.append("--promote")
        run_cmd(promote_cmd, allowed=(0, 2))
    except SystemExit as exc:
        run_status = "failed"
        run_exit_code = int(exc.code) if isinstance(exc.code, int) else 1
        run_failed_step = _LAST_CMD
    if validate_failed and run_status == "ok":
        # ORDER-008 addendum item 4: validate_site failed, but the
        # later steps ran. The file is not import-ready, so the run is
        # failed, not ok.
        run_status = "failed"
        run_exit_code = 1
        run_failed_step = "validate_site (see validate-site.json)"
    _write_public_summary(reports, exam, change_counts, run_status,
                          run_exit_code, run_failed_step)
    if run_status != "ok":
        raise SystemExit(run_exit_code)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
