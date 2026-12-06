#!/usr/bin/env python3
"""Wrapper for the real site v2 importer, run only in a throwaway sandbox.

The wrapper also runs the site-side release commands (G43, G81, G98,
G120, FULL-PLAN section 23) in the same throwaway sandbox: the
Template v1 validate step, the catalog workbook dry run, the SEO
launch check, and the release command list. Every command is recorded
in the report with its exit code and a short output excerpt; a command
that cannot run is recorded as not run, never as passed. Nothing here
touches the live site, the production database, or port 8330.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
PHP_SCRIPT = HERE / "site_import_gate.php"

# G120 (FULL-PLAN section 23): the site release commands, in order.
RELEASE_COMMANDS = (
    "certpassly:publication-preflight",
    "exams:contamination-audit",
    "seo:launch-check",
    "exams:integrity-audit",
    "questions:option-explanation-gaps",
    "certpassly:publication-pilot-report",
    "certpassly:export-entity-release-matrix",
)
# G43: Template v1 validate. G81: workbook dry run. G98: SEO launch check.
TEMPLATE_VALIDATE_COMMAND = "exam:template validate"
WORKBOOK_DRY_RUN_COMMAND = "certpassly:catalog-workbook-import --mode=dry_run"
SEO_LAUNCH_CHECK_COMMAND = "seo:launch-check"


def run_site_command(sandbox: Path, php: str, command: str,
                     extra: list[str] | None = None) -> dict:
    """Run one artisan command in the throwaway sandbox and record it.

    Returns {"command", "ran", "exit_code", "output"}. A command that
    cannot run (no artisan, php failure, timeout) is recorded with
    ran false and exit_code None, never as passed.
    """
    record = {"command": command, "ran": False, "exit_code": None,
              "output": ""}
    artisan = sandbox / "artisan"
    if not artisan.is_file():
        record["output"] = "no artisan file in the sandbox"
        return record
    argv = [php, str(artisan)] + command.split() + list(extra or [])
    try:
        result = subprocess.run(argv, check=False, capture_output=True,
                                text=True, timeout=300, cwd=str(sandbox))
    except (OSError, subprocess.TimeoutExpired) as exc:
        record["output"] = f"could not run: {exc}"
        return record
    record["ran"] = True
    record["exit_code"] = result.returncode
    combined = (result.stdout or "") + (result.stderr or "")
    record["output"] = combined.strip()[:2000]
    return record


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sandbox", required=True, type=Path)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--php", default="php")
    ap.add_argument("--grade-all", action="store_true")
    ap.add_argument("--template", type=Path, default=None,
                    help="Template v1 file to validate (G43: "
                    "exam:template validate)")
    ap.add_argument("--workbook", type=Path, default=None,
                    help="workbook directory to dry-run import (G81: "
                    "certpassly:catalog-workbook-import --mode=dry_run)")
    ap.add_argument("--launch-check", action="store_true",
                    help="run the SEO launch check in the sandbox (G98)")
    ap.add_argument("--release-commands", action="store_true",
                    help="run the G120 site release command list in the "
                    "sandbox; each command is recorded, never assumed")
    args = ap.parse_args(argv)
    if not args.sandbox.is_dir():
        print("ERROR: sandbox not found", file=sys.stderr)
        return 2
    if not (args.sandbox / "artisan").is_file():
        print("ERROR: sandbox is not a Laravel app", file=sys.stderr)
        return 2
    if not args.site_file.is_file():
        print("ERROR: site file not found", file=sys.stderr)
        return 2
    php = args.php if Path(args.php).exists() or shutil.which(args.php) else None
    if not php:
        print("ERROR: php is not installed", file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    # ORDER-012 item 2: delete any stale report first. A previous run's
    # report at --output would otherwise be read back and shown as this
    # run's counts when PHP throws before writing a new one -- and, while
    # the PHP exit-0 bug (item 1) lived, the wrapper then returned 0 too.
    # With the stale file gone, a throw means no report exists, so the
    # check below returns 2 even if PHP's exit code lies; and the final
    # return still maps a non-zero PHP exit code to 2, so the wrapper
    # never returns 0 when PHP threw.
    try:
        args.output.unlink(missing_ok=True)
    except OSError as exc:
        print(f"ERROR: cannot remove stale report {args.output}: {exc}", file=sys.stderr)
        return 2
    cmd = [php, str(PHP_SCRIPT), f"--sandbox={args.sandbox}", f"--file={args.site_file}", f"--report={args.output}"]
    if args.grade_all:
        cmd.append("--grade-all")
    # ORDER-028 item C: the PHP importer reads the site file, so
    # its stdout can carry exam text. Capture it instead of
    # letting it inherit this script's stdout; the report file is
    # the record of the import, and this script prints counts
    # only. On failure only the exit code is printed, never the
    # captured output.
    result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    if not args.output.is_file():
        # ORDER-011 item 3: exit 0 with no report is not an import pass.
        print("ERROR: import gate wrote no report", file=sys.stderr)
        return 2
    try:
        data = json.loads(args.output.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print("ERROR: import gate report is not valid JSON", file=sys.stderr)
        return 2
    sha = hashlib.sha256(args.site_file.read_bytes()).hexdigest()
    data["site_file"] = str(args.site_file)
    data["site_file_sha256"] = sha
    data["site_file_bytes"] = args.site_file.stat().st_size
    # Site-side release commands (G43, G81, G98, G120): run in the
    # throwaway sandbox and record each one. A command that cannot
    # run is recorded as not run, never as passed.
    site_commands: list[dict] = []
    if php:
        if args.template is not None:
            site_commands.append(run_site_command(
                args.sandbox, php, TEMPLATE_VALIDATE_COMMAND,
                [f"--file={args.template}"]))
        if args.workbook is not None:
            site_commands.append(run_site_command(
                args.sandbox, php, WORKBOOK_DRY_RUN_COMMAND,
                [f"--dir={args.workbook}"]))
        if args.launch_check:
            site_commands.append(run_site_command(
                args.sandbox, php, SEO_LAUNCH_CHECK_COMMAND))
        if args.release_commands:
            for command in RELEASE_COMMANDS:
                site_commands.append(run_site_command(
                    args.sandbox, php, command))
    data["site_commands"] = site_commands
    args.output.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    samples = data.get("grading_samples") or []
    graded_ok = sum(1 for s in samples if isinstance(s, dict) and s.get("correct_response_accepted") and s.get("wrong_response_rejected"))
    graded_failed = sum(1 for s in samples if isinstance(s, dict) and not (s.get("correct_response_accepted") and s.get("wrong_response_rejected")) and not s.get("manual_or_skipped"))
    print(json.dumps({
        "status": data.get("status"),
        "exam_code": data.get("exam_code"),
        "created_count": data.get("created_count"),
        "draft_count": data.get("draft_count"),
        "rejected_count": data.get("rejected_count"),
        "held_count": data.get("held_count"),
        "graded": len(samples),
        "graded_ok": graded_ok,
        "graded_failed": graded_failed,
        "site_file_sha256": sha,
        "site_commands": [
            {"command": c["command"], "ran": c["ran"],
             "exit_code": c["exit_code"]} for c in site_commands
        ],
    }))
    return 0 if result.returncode == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
