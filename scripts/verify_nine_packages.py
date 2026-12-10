"""Nine-package driver (t84u MM-09).

Run the fail-closed package verifier against all nine Track B
packages from pinned stored files and write one JSON report per
package. The driver reads exam codes, run ids and pinned site
hashes from a pins file; nothing about a package is hardcoded
here. Each package is checked twice: once with its current
manifest and once with its corrected manifest, using the same
normalized inputs for everything else.

Inputs layout (built by the assembler, not by this driver):

  <inputs-dir>/<exam>/current/index.json
  <inputs-dir>/<exam>/current/site.json
  <inputs-dir>/<exam>/current/manifest.json
  <inputs-dir>/<exam>/current/explanations.json
  <inputs-dir>/<exam>/current/flags.json
  <inputs-dir>/<exam>/current/duplicates.json
  <inputs-dir>/<exam>/current/receipts.json
  <inputs-dir>/<exam>/current/researched-keys.json (optional)
  <inputs-dir>/<exam>/current/aliases.json (optional)
  <inputs-dir>/<exam>/current/location.json (optional)
  <inputs-dir>/<exam>/current/content_hash.json (optional)
  <inputs-dir>/<exam>/corrected/ (same shapes)

The driver checks each variant with run_cli from
check_package_integrity (the same code path as the command line
probe) and adds driver-level checks the CLI does not own:
package location (must be ready-exams/<exam>), stale manifest
notes, and the content_hash count on explanation files where the
explanation files are available locally. Receipt last verified
time is recorded when the receipts input carries it; a missing
last verified time is an observation, not a failure.

Usage:
  python3 scripts/verify_nine_packages.py \
    --inputs-dir <dir> --pins <pins.json> --out-dir <dir>

Exit code 0 only when all nine CURRENT manifests pass; 1 when
any current manifest fails or the driver itself cannot run. The
corrected variants are reported, they do not set the exit code.
"""

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_package_integrity import run_cli

STALE_NOTE_PHRASES = (
    "Do not push",
    "Private draft only",
    "NOT in ready-exams",
    "not copied locally",
)


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _variant_argv(variant_dir, exam=None):
    """Build the CLI argv for one variant input directory."""
    argv = []
    if exam is not None:
        argv += ["--exam", exam]
    for name in ("index", "site", "manifest", "explanations"):
        argv += ["--" + name, str(variant_dir / (name + ".json"))]
    for name, flag in (("flags", "--flags"),
                       ("duplicates", "--duplicates"),
                       ("receipts", "--receipts"),
                       ("researched-keys", "--researched-keys"),
                       ("aliases", "--aliases")):
        path = variant_dir / (name + ".json")
        if path.exists():
            argv += [flag, str(path)]
    return argv


def _driver_checks(variant_dir, manifest, exam):
    """Driver-level checks the CLI does not own. Returns a dict."""
    checks = {}

    location = _load_json(variant_dir / "location.json") \
        if (variant_dir / "location.json").exists() else {}
    actual = location.get("package_location")
    if actual is None:
        actual = (manifest.get("package_location")
                  or (manifest.get("package") or {}).get("location"))
    expected = "ready-exams/" + exam
    checks["package_location"] = {
        "actual": actual, "expected": expected,
        "pass": actual == expected,
    }
    if actual is None:
        checks["package_location"]["note"] = "package location not stated"

    note = manifest.get("note") or ""
    notes = manifest.get("notes") or []
    text = note if isinstance(note, str) else ""
    if isinstance(notes, list):
        text += "\n" + "\n".join(str(n) for n in notes)
    stale = sorted({p for p in STALE_NOTE_PHRASES if p in text})
    checks["stale_note"] = {"phrases": stale, "pass": not stale}

    if (variant_dir / "content_hash.json").exists():
        counts = _load_json(variant_dir / "content_hash.json")
        without = counts.get("without_hash", 0)
        checks["content_hash"] = {
            "total": counts.get("total"),
            "with_hash": counts.get("with_hash"),
            "without_hash": without,
            "pass": without == 0,
        }
    else:
        checks["content_hash"] = {
            "pass": None,
            "note": "explanation files not available locally",
        }

    receipts = _load_json(variant_dir / "receipts.json") \
        if (variant_dir / "receipts.json").exists() else {}
    checks["receipts_last_verified"] = {
        "last_verified": receipts.get("last_verified"),
        "note": "no last verified time recorded"
        if receipts.get("last_verified") is None else None,
    }
    return checks


def _check_variant(exam_dir, variant, pins):
    """Run one variant; return its report dict."""
    variant_dir = exam_dir / variant
    manifest = _load_json(variant_dir / "manifest.json")
    argv = _variant_argv(variant_dir, exam_dir.name)
    if pins.get("site_blob"):
        argv += ["--pinned-site-blob", pins["site_blob"]]
    if pins.get("site_sha256"):
        argv += ["--pinned-site-sha256", pins["site_sha256"]]
    if pins.get("site_bytes") is not None:
        argv += ["--pinned-site-bytes", str(pins["site_bytes"])]
    result = run_cli(argv)
    checks = _driver_checks(variant_dir, manifest, exam_dir.name)
    driver_failures = []
    if checks["package_location"]["pass"] is False:
        driver_failures.append(
            "package location is %s, expected %s"
            % (checks["package_location"]["actual"],
               checks["package_location"]["expected"]))
    if not checks["stale_note"]["pass"]:
        driver_failures.append(
            "manifest carries a stale note: %s"
            % ", ".join(checks["stale_note"]["phrases"]))
    if checks["content_hash"].get("pass") is False:
        driver_failures.append(
            "content_hash missing from %s of %s explanation files"
            % (checks["content_hash"]["without_hash"],
               checks["content_hash"]["total"]))
    failures = result["failures"] + driver_failures
    # Manifest in_count is rows plus removed duplicates, not the
    # index row count: exported + held + duplicates.
    in_count = manifest.get("in_count")
    if in_count is not None:
        expected_in = (result["exported_count"] + result["held_count"]
                       + result["duplicate_count"])
        checks["in_count"] = {
            "declared": in_count, "expected": expected_in,
            "pass": in_count == expected_in,
        }
        if in_count != expected_in:
            failures.append(
                "manifest in_count %s does not match exported %d + held %d + duplicates %d = %d"
                % (in_count, result["exported_count"],
                   result["held_count"], result["duplicate_count"],
                   expected_in))
            driver_failures.append(
                "manifest in_count %s does not match rows plus duplicates %d"
                % (in_count, expected_in))
    else:
        checks["in_count"] = {"pass": None, "note": "manifest declares no in_count"}
    return {
        "verdict": "FAIL" if failures else "PASS",
        "failures": failures,
        "cli_failures": result["failures"],
        "driver_failures": driver_failures,
        "counts": {
            "exported": result["exported_count"],
            "held": result["held_count"],
            "site": result["site_count"],
            "explanations": result["explanation_count"],
            "shipped_flags": result["shipped_flag_count"],
            "hold_evidence_flags": result["hold_evidence_flag_count"],
            "duplicates": result["duplicate_count"],
        },
        "hashes": {
            "declared_sha256": result["declared_sha256"],
            "staged_sha256": result["staged_sha256"],
            "pinned_sha256": result["pinned_sha256"],
            "declared_blob": result["declared_blob"],
            "staged_blob": result["staged_blob"],
            "pinned_blob": result["pinned_blob"],
        },
        "applied": {
            "declared_applied_shipped": result["declared_applied_shipped"],
            "computed_applied_shipped": result["computed_applied_shipped"],
            "quarantined_applied_ids": result["quarantined_applied_ids"],
        },
        "driver_checks": checks,
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Run the package verifier against all nine packages.")
    parser.add_argument("--inputs-dir", required=True)
    parser.add_argument("--pins", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)

    inputs_dir = Path(args.inputs_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pins_data = _load_json(args.pins)
    exams = pins_data["exams"]
    results = []
    for pins in exams:
        exam = pins["exam"]
        exam_dir = inputs_dir / exam
        if not exam_dir.is_dir():
            raise SystemExit("missing inputs for %s under %s" % (exam, inputs_dir))
        report = {
            "exam": exam,
            "run_id": pins.get("run_id"),
            "pins": {
                "site_sha256": pins.get("site_sha256"),
                "site_blob": pins.get("site_blob"),
                "site_bytes": pins.get("site_bytes"),
                "ready_exams_pin": pins_data.get("ready_exams_pin"),
            },
            "current": _check_variant(exam_dir, "current", pins),
            "corrected": _check_variant(exam_dir, "corrected", pins),
        }
        (out_dir / ("%s.json" % exam)).write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        results.append((exam, report["current"]["verdict"],
                        report["corrected"]["verdict"]))
    print("exam: current / corrected")
    for exam, current, corrected in results:
        print("%s: %s / %s" % (exam, current, corrected))
    current_failures = [e for e, c, _ in results if c == "FAIL"]
    if current_failures:
        print("FAIL: %d of %d current packages fail: %s"
              % (len(current_failures), len(results), ", ".join(current_failures)))
        return 1
    print("PASS: all %d current packages pass" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
