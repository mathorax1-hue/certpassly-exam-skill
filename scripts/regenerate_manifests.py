"""Regenerate every package manifest from pinned inputs (t128 step 4).

One documented command regenerates all manifests itself, so no
one patches them by hand:

  python3 scripts/regenerate_manifests.py \
    --inputs-dir <dir> --pins <pins.json> \
    --reference-dir <dir> --out-dir <dir> [--exam <code> ...]

The command validates the pins file first (every exam entry must
carry exam, run_id, site_sha256, site_blob and site_bytes; a
missing or malformed pin refuses the run before anything is
generated), refuses an output directory inside a ready-exams
tree, then runs the manifest generator twice into run-a and
run-b under the output directory and requires the generated
manifest bytes to be identical across both runs. It writes a
deterministic regeneration-report.json (no timestamps) naming
each exam, its generated manifest SHA-256, and the double-run
identity result. Exit 0 only when every requested exam
regenerated, passed verification, and both runs agree byte for
byte. A mutated pin, a missing pin, an unknown exam, or a
non-identical second run exits nonzero and names the cause.
"""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import generate_manifest

_HEX64 = re.compile(r"^[0-9a-f]{64}$")
_HEX40 = re.compile(r"^[0-9a-f]{40}$")
_REQUIRED_PIN_FIELDS = ("exam", "run_id", "site_sha256", "site_blob",
                        "site_bytes")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def validate_pins(pins_data):
    """Return a list of pin problems; empty means usable."""
    problems = []
    if not isinstance(pins_data, dict):
        return ["pins file is not a JSON object"]
    exams = pins_data.get("exams")
    if not isinstance(exams, list) or not exams:
        return ["pins file has no exams list"]
    seen = set()
    for entry in exams:
        if not isinstance(entry, dict):
            problems.append("pin entry is not an object: %r" % (entry,))
            continue
        exam = entry.get("exam") or "<unnamed>"
        for field in _REQUIRED_PIN_FIELDS:
            if entry.get(field) in (None, ""):
                problems.append("%s: missing pin field %s" % (exam, field))
        if exam in seen:
            problems.append("%s: duplicate pin entry" % exam)
        seen.add(exam)
        sha = entry.get("site_sha256")
        if sha and not _HEX64.match(str(sha)):
            problems.append("%s: site_sha256 is not 64 hex chars" % exam)
        blob = entry.get("site_blob")
        if blob and not _HEX40.match(str(blob)):
            problems.append("%s: site_blob is not 40 hex chars" % exam)
        size = entry.get("site_bytes")
        if size is not None and (not isinstance(size, int) or size <= 0):
            problems.append("%s: site_bytes is not a positive int" % exam)
    return problems


def _manifest_hashes(out_dir, exams):
    hashes = {}
    for exam in exams:
        path = Path(out_dir) / exam / "generated" / "manifest.json"
        hashes[exam] = _sha256(path.read_bytes()) if path.is_file() else None
    return hashes


def regenerate(inputs_dir, pins_path, reference_dir, out_dir, exams=None,
               staged_site=None, sidecars_dir=None, builder_sha=None):
    """Run the generator twice; return (exit_code, report dict)."""
    out_dir = Path(out_dir)
    if "ready-exams" in out_dir.parts:
        return 2, {"outcome": "refused",
                   "refusal": "output directory is inside a ready-exams "
                              "tree; regeneration writes staging only"}
    try:
        pins_data = json.loads(Path(pins_path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        return 2, {"outcome": "refused",
                   "refusal": "pins file unreadable: %s" % exc}
    problems = validate_pins(pins_data)
    if problems:
        return 2, {"outcome": "refused",
                   "refusal": "invalid pins: " + "; ".join(problems)}
    pinned = [entry["exam"] for entry in pins_data["exams"]]
    wanted = list(exams) if exams else pinned
    unknown = sorted(set(wanted) - set(pinned))
    if unknown:
        return 2, {"outcome": "refused",
                   "refusal": "unknown exams (not in the pins file): %s"
                              % ", ".join(unknown)}
    if not wanted:
        return 2, {"outcome": "refused",
                   "refusal": "zero exams requested; nothing to regenerate"}

    def _run(run_dir):
        argv = ["--inputs-dir", str(inputs_dir), "--pins", str(pins_path),
                "--reference-dir", str(reference_dir),
                "--out-dir", str(run_dir)]
        for exam in wanted:
            argv += ["--exam", exam]
        for item in staged_site or []:
            argv += ["--staged-site", item]
        for item in sidecars_dir or []:
            argv += ["--sidecars-dir", item]
        if builder_sha:
            argv += ["--builder-sha", builder_sha]
        try:
            return generate_manifest.main(argv)
        except SystemExit as exc:
            print("REFUSED: %s" % exc)
            return 2

    out_dir.mkdir(parents=True, exist_ok=True)
    code_a = _run(out_dir / "run-a")
    code_b = _run(out_dir / "run-b")
    hashes_a = _manifest_hashes(out_dir / "run-a", wanted)
    hashes_b = _manifest_hashes(out_dir / "run-b", wanted)
    identical = hashes_a == hashes_b and all(
        value is not None for value in hashes_a.values())
    report = {
        "outcome": "regenerated" if (code_a == 0 and code_b == 0
                                     and identical) else "failed",
        "exams": wanted,
        "manifest_sha256": hashes_a,
        "double_run_byte_identical": identical,
        "run_a_exit": code_a,
        "run_b_exit": code_b,
    }
    if not identical:
        differing = sorted(e for e in wanted
                           if hashes_a.get(e) != hashes_b.get(e)
                           or hashes_a.get(e) is None)
        report["differing_or_missing"] = differing
    (out_dir / "regeneration-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    for exam in wanted:
        print("%s: manifest sha256 %s" % (exam, hashes_a.get(exam)))
    print("double-run byte identical: %s" % identical)
    if code_a != 0 or code_b != 0:
        return 1, report
    return (0 if identical else 1), report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Regenerate all package manifests from pinned "
                    "inputs, twice, and prove byte identity.")
    parser.add_argument("--inputs-dir", required=True)
    parser.add_argument("--pins", required=True)
    parser.add_argument("--reference-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--exam", action="append", default=None,
                        help="one exam code; repeatable; default is "
                             "every exam in the pins file")
    parser.add_argument("--staged-site", action="append", default=[],
                        help="<exam>:<path> staged site override")
    parser.add_argument("--sidecars-dir", action="append", default=[],
                        help="<exam>:<path> sidecars override")
    parser.add_argument("--builder-sha", default=None)
    args = parser.parse_args(argv)
    code, report = regenerate(
        args.inputs_dir, args.pins, args.reference_dir, args.out_dir,
        exams=args.exam, staged_site=args.staged_site,
        sidecars_dir=args.sidecars_dir, builder_sha=args.builder_sha)
    if report.get("refusal"):
        print("REFUSED: %s" % report["refusal"])
    return code


if __name__ == "__main__":
    sys.exit(main())
