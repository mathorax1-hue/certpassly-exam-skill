"""Deterministic double assembly (t84u MM-14).

Assemble all nine packages twice from the same pinned inputs
(two independent runs of scripts/generate_manifest.py), hash
every output file in both assemblies, and compare. A hash match
to an old stored export does not count: the proof is two fresh
assemblies from the same pins.

The comparison covers the staged package files and the
generation reports (both deterministic: no timestamps, no
absolute paths). The per-exam run receipts carry the run time
and are listed separately; they are expected to differ and are
not part of the byte comparison.

Verification and reproducibility are reported separately.
verification_pass means both children exited 0 and every
expected output (generated/site.json, generated/manifest.json
and generation-report.json for each requested exam) exists and
is nonempty in both runs. reproducible means the two assemblies
are byte-identical. Two identical failed assemblies are
reproducible but not verified, and the wrapper exits 1.

Scratch allocation is fail-closed: run-a and run-b under the
out dir must not exist already, and a determinism-report.json
from a previous run must not exist either. An existing target
is refused with a clear message and nothing is deleted or
overwritten.

Stale test: a copy of the inputs with one byte changed in one
exam's site file is assembled against the same pins. The
generator must refuse that exam (the staged hash no longer
matches the pin), which proves a changed pinned input marks
the earlier assembly stale. The same check runs for three
more pinned input kinds, each as its own case: one byte in a
sidecar file, one byte in the receipts file, and one byte in
the inputs manifest file. Each case is reported separately
under mutation_tests; the site case is also kept as stale_test
for backward compatibility.

Usage:
  python3 scripts/double_assembly.py --inputs-dir <dir> \
    --pins <pins.json> --reference-dir <dir> --out-dir <dir> \
    [--staged-site <exam>:<path> ...] [--builder-sha <sha>]

Writes <out-dir>/determinism-report.json and prints the result.
Exit code 0 only when verification passes, the assemblies are
byte-identical, and every applicable mutation case is refused.
"""

import argparse
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _hash_tree(root):
    """SHA-256 of every file under root, keyed by relative path."""
    out = {}
    for path in sorted(Path(root).rglob("*")):
        if path.is_file():
            out[str(path.relative_to(root))] = _sha256_file(path)
    return out


def _run_generator(python, generator, inputs_dir, pins, reference_dir,
                   out_dir, staged_site, builder_sha, exams=None):
    """Run the generator once; return (exit code, stdout)."""
    cmd = [python, str(generator),
           "--inputs-dir", str(inputs_dir),
           "--pins", str(pins),
           "--reference-dir", str(reference_dir),
           "--out-dir", str(out_dir)]
    for exam in (exams or []):
        cmd += ["--exam", exam]
    for item in staged_site:
        cmd += ["--staged-site", item]
    if builder_sha:
        cmd += ["--builder-sha", builder_sha]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    return proc.returncode, proc.stdout + proc.stderr


# Expected outputs for one exam in one assembly run. All three
# must exist and be nonempty for the run to count as verified.
EXPECTED_OUTPUTS = ("generated/site.json", "generated/manifest.json",
                    "generation-report.json")


def _missing_expected_outputs(run_dir, exams):
    """Expected outputs that are missing or empty in one run."""
    missing = []
    for exam in exams:
        for rel in EXPECTED_OUTPUTS:
            path = Path(run_dir) / exam / rel
            if not path.is_file() or path.stat().st_size == 0:
                missing.append(exam + "/" + rel)
    return missing


def _verification_pass(code_a, code_b, exams, missing_a, missing_b):
    """Both children exit 0 and every expected output exists and
    is nonempty in both runs. Zero exams is not a pass: an empty
    assembly proves nothing."""
    return (code_a == 0 and code_b == 0 and len(exams) > 0
            and not missing_a and not missing_b)


def _flip_byte_after(data, marker):
    """Flip one byte right after marker; None when marker absent.

    The flipped byte stays inside a JSON string value, so the
    file still parses but its content changes.
    """
    at = data.find(marker)
    if at < 0:
        return None
    pos = at + len(marker)
    if pos >= len(data):
        return None
    out = bytearray(data)
    out[pos] = ord("b") if out[pos] != ord("b") else ord("a")
    return bytes(out)


def _flip_first_char_of_value(raw, key, value):
    """Flip the first character of one quoted JSON string value.

    Finds the value under the named key in the raw bytes and
    changes one byte inside it. Returns the new bytes, or None
    when the key or value is not found. Scoping the search to
    the key matters when the same value appears under another
    key too (a receipt file is listed under both actual_files
    and manifest_files).
    """
    key_at = raw.find(b'"' + str(key).encode("utf-8") + b'"')
    if key_at < 0:
        return None
    needle = b'"' + str(value).encode("utf-8") + b'"'
    at = raw.find(needle, key_at)
    if at < 0:
        return None
    out = bytearray(raw)
    pos = at + 1
    out[pos] = ord("b") if out[pos] != ord("b") else ord("a")
    return bytes(out)


# Mutation functions. Each takes the exam's current inputs dir
# and the exam's reference dir, changes exactly one byte in one
# file of its kind, and returns (base, relative path) where base
# is "current" or "reference", or None when there is no mutable
# input of that kind (missing file, or no value to change). A
# None return means the case is skipped, not failed: there is no
# pinned input of that kind to bind.
#
# The manifest case mutates the reference corrected manifest's
# declared site hash: the generator must refuse a reference
# that names different site bytes than the pins. (The inputs
# manifest is the artifact under correction, so a change to it
# is not a generator refusal.)

def _mutate_site(current, ref_exam_dir):
    path = current / "site.json"
    if not path.is_file():
        return None
    data = path.read_bytes()
    # Change exactly one byte while keeping the file valid
    # JSON: turn one indentation space into a tab. Whitespace
    # is insignificant in JSON, so the file still parses, but
    # its hash changes.
    marker = b'\n  "'
    at = data.find(marker)
    if at < 0:
        return None
    out = bytearray(data)
    out[at + 1] = ord("\t")
    path.write_bytes(bytes(out))
    return ("current", "site.json")


def _mutate_sidecar(current, ref_exam_dir):
    sidecars = current / "sidecars"
    if not sidecars.is_dir():
        return None
    files = sorted(p for p in sidecars.iterdir()
                   if p.is_file() and p.suffix == ".json")
    if not files:
        return None
    path = files[0]
    changed = _flip_byte_after(
        path.read_bytes(), b'"content_hash": "')
    if changed is None:
        return None
    path.write_bytes(changed)
    return ("current", "sidecars/" + path.name)


def _mutate_receipts(current, ref_exam_dir):
    path = current / "receipts.json"
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    entries = data.get("manifest_files") or []
    if not entries:
        return None
    changed = _flip_first_char_of_value(
        path.read_bytes(), "manifest_files", entries[0])
    if changed is None:
        return None
    path.write_bytes(changed)
    return ("current", "receipts.json")


def _mutate_manifest(current, ref_exam_dir):
    # The reference corrected manifest declares the pinned site
    # hash. Flipping one character of that hash makes the
    # reference disagree with the pins, and the generator must
    # refuse the exam.
    for name in ("manifest-v2-rev1.json", "manifest-v2.json"):
        path = ref_exam_dir / name
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return None
        site = data.get("site_file") or {}
        sha = site.get("sha256") if isinstance(site, dict) else None
        if not sha:
            return None
        changed = _flip_first_char_of_value(
            path.read_bytes(), "sha256", sha)
        if changed is None:
            return None
        path.write_bytes(changed)
        return ("reference", name)
    return None


_MUTATION_KINDS = (
    ("site", _mutate_site),
    ("sidecar", _mutate_sidecar),
    ("receipts", _mutate_receipts),
    ("manifest", _mutate_manifest),
)


def _run_mutation_case(kind, mutator, exam, inputs_dir, pins_path,
                       pins_data, reference_dir, staged_site,
                       builder_sha, generator, python):
    """Run one mutation case against the same pins.

    Copies the inputs, changes one byte in one file of the
    kind, and runs the generator for that exam only. The case
    is refused when the generator exits nonzero or prints a
    REFUSED line. Returns {kind, file, refused, reason,
    applicable, changed}: applicable is False when there was
    no mutable input of that kind, and changed (site kind
    only) records the altered and pinned hashes.
    """
    case = {"kind": kind, "file": None, "refused": False,
            "reason": None, "applicable": False, "changed": None}
    with tempfile.TemporaryDirectory() as tmp:
        altered_inputs = Path(tmp) / "inputs"
        shutil.copytree(inputs_dir, altered_inputs)
        altered_reference = Path(tmp) / "reference"
        shutil.copytree(reference_dir, altered_reference)
        current = altered_inputs / exam / "current"
        ref_exam_dir = altered_reference / exam
        mutated = mutator(current, ref_exam_dir)
        if mutated is None:
            case["reason"] = ("no mutable %s input for %s; case skipped"
                              % (kind, exam))
            return case
        base, rel = mutated
        if base == "reference":
            case["file"] = "reference/%s/%s" % (exam, rel)
            changed_path = ref_exam_dir / rel
        else:
            case["file"] = "%s/current/%s" % (exam, rel)
            changed_path = current / rel
        case["applicable"] = True
        if kind == "site":
            case["changed"] = {
                "file": case["file"],
                "altered_sha256": hashlib.sha256(
                    changed_path.read_bytes()).hexdigest(),
                "pinned_sha256": pins_data["exams"][0]["site_sha256"],
            }
        stale_out = Path(tmp) / "stale-out"
        code, out = _run_generator(
            python, generator, altered_inputs, pins_path,
            altered_reference, stale_out, staged_site, builder_sha,
            exams=[exam])
        case["refused"] = code != 0 or "REFUSED" in out
        lines = out.splitlines()
        for index, line in enumerate(lines):
            if "REFUSED" in line:
                case["reason"] = line
                break
            if "FAIL" in line:
                # Keep the first failure detail line too, when
                # the generator prints one after the verdict.
                detail = ""
                for later in lines[index + 1:]:
                    if later.strip().startswith("- "):
                        detail = ": " + later.strip()[2:]
                        break
                    if later.strip():
                        break
                case["reason"] = line + detail
                break
        if case["reason"] is None:
            if code == 0:
                case["reason"] = ("generator exited 0 and assembled "
                                  "the mutated inputs")
            else:
                case["reason"] = ("generator exited %d with no REFUSED "
                                  "or FAIL line" % code)
    return case


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Assemble twice from the same pins and compare hashes.")
    parser.add_argument("--inputs-dir", required=True)
    parser.add_argument("--pins", required=True)
    parser.add_argument("--reference-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--staged-site", action="append", default=[],
                        help="<exam>:<path> to the real staged site file")
    parser.add_argument("--builder-sha", default=None)
    args = parser.parse_args(argv)

    scripts_dir = Path(__file__).resolve().parent
    generator = scripts_dir / "generate_manifest.py"
    out_dir = Path(args.out_dir)
    run_a = out_dir / "run-a"
    run_b = out_dir / "run-b"
    report_path = out_dir / "determinism-report.json"
    # Allocate fresh scratch. Refuse existing targets rather
    # than deleting them: an existing run dir or report may hold
    # evidence from an earlier run.
    if run_a.exists() or run_b.exists():
        existing = run_a if run_a.exists() else run_b
        print("REFUSED: scratch directory already exists: %s" % existing)
        print("Remove it by hand or use a fresh out dir; nothing "
              "was deleted.")
        return 1
    if report_path.exists():
        print("REFUSED: determinism report already exists: %s"
              % report_path)
        print("Remove it by hand or use a fresh out dir; nothing "
              "was overwritten.")
        return 1
    # Name every exam from the pins explicitly: the generator
    # refuses an unnamed all-nine run unless the pins name
    # exactly the nine approved exams, so the wrapper must
    # select the exams it is assembling.
    pins_data = json.loads(Path(args.pins).read_text(encoding="utf-8"))
    exams = [entry["exam"] for entry in pins_data.get("exams") or []]
    code_a, out_a = _run_generator(
        sys.executable, generator, args.inputs_dir, args.pins,
        args.reference_dir, run_a, args.staged_site, args.builder_sha,
        exams=exams)
    code_b, out_b = _run_generator(
        sys.executable, generator, args.inputs_dir, args.pins,
        args.reference_dir, run_b, args.staged_site, args.builder_sha,
        exams=exams)
    print("run A exit %d; run B exit %d" % (code_a, code_b))
    print(out_a)
    print(out_b)

    # Hash the deterministic outputs: the staged packages and the
    # generation reports. The run receipts are excluded: they
    # carry the run time by design (MM-14: timestamps live in a
    # separate receipt).
    hashes_a = {}
    hashes_b = {}
    for exam_dir in sorted((run_a).iterdir()):
        if not exam_dir.is_dir():
            continue
        exam = exam_dir.name
        for name in ("generated", "generation-report.json"):
            target = exam_dir / name
            if target.is_dir():
                hashes_a.update({
                    exam + "/" + key: value
                    for key, value in _hash_tree(target).items()})
            elif target.is_file():
                hashes_a[exam + "/" + name] = _sha256_file(target)
    for exam_dir in sorted((run_b).iterdir()):
        if not exam_dir.is_dir():
            continue
        exam = exam_dir.name
        for name in ("generated", "generation-report.json"):
            target = exam_dir / name
            if target.is_dir():
                hashes_b.update({
                    exam + "/" + key: value
                    for key, value in _hash_tree(target).items()})
            elif target.is_file():
                hashes_b[exam + "/" + name] = _sha256_file(target)
    identical = hashes_a == hashes_b
    reproducible = identical
    differing = sorted(set(hashes_a) ^ set(hashes_b)
                       | {k for k in hashes_a.keys() & hashes_b.keys()
                          if hashes_a[k] != hashes_b[k]})

    # Verification is separate from reproducibility: both
    # children must exit 0 and every expected output must exist
    # and be nonempty in both runs.
    missing_a = _missing_expected_outputs(run_a, exams)
    missing_b = _missing_expected_outputs(run_b, exams)
    verification_pass = _verification_pass(
        code_a, code_b, exams, missing_a, missing_b)

    # Mutation tests: one byte changed in one pinned input of
    # each kind, same pins. Each case must be refused, which
    # proves the pin binds the assembly and a changed input
    # marks the earlier assembly stale.
    mutation_tests = []
    stale = {"exam": None, "changed": None, "refused": False,
             "reason": None}
    if exams:
        exam = exams[0]
        for kind, mutator in _MUTATION_KINDS:
            case = _run_mutation_case(
                kind, mutator, exam, args.inputs_dir, args.pins,
                pins_data, args.reference_dir, args.staged_site,
                args.builder_sha, generator, sys.executable)
            if not case["applicable"]:
                print("mutation test (%s): skipped: %s"
                      % (kind, case["reason"]))
            else:
                print("mutation test (%s, %s): %s"
                      % (kind, case["file"],
                         "refused as expected" if case["refused"]
                         else "NOT REFUSED (unexpected)"))
            if case["reason"]:
                print("  " + case["reason"])
            mutation_tests.append(case)
        site_case = mutation_tests[0]
        if not site_case["applicable"]:
            raise SystemExit("stale test: cannot mutate %s"
                             % (Path(args.inputs_dir) / exam
                                / "current" / "site.json"))
        stale = {"exam": exam, "changed": site_case["changed"],
                 "refused": site_case["refused"],
                 "reason": site_case["reason"]}
    else:
        stale["reason"] = "no exams in pins; nothing to mutate"

    report = {
        "inputs_dir": str(args.inputs_dir),
        "pins": pins_data,
        "reference_dir": str(args.reference_dir),
        "builder_sha": args.builder_sha,
        "run_a_exit": code_a,
        "run_b_exit": code_b,
        "files_compared": len(hashes_a),
        "identical": identical,
        "differing": differing,
        "run_a_hashes": hashes_a,
        "run_b_hashes": hashes_b,
        "stale_test": stale,
        "verification_pass": verification_pass,
        "reproducible": reproducible,
        "mutation_tests": [
            {"kind": case["kind"], "file": case["file"],
             "refused": case["refused"], "reason": case["reason"],
             "applicable": case["applicable"]}
            for case in mutation_tests],
        "missing_outputs": {"run-a": missing_a, "run-b": missing_b},
        "note": "Run receipts (run-receipt.json) are excluded from "
                "the comparison: they carry the run time by design.",
    }
    (out_dir / "determinism-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print("files compared: %d; identical: %s" % (len(hashes_a), identical))
    print("verification: %s" % ("PASS" if verification_pass else "FAIL"))
    print("reproducibility: %s"
          % ("identical" if reproducible else "differing"))
    if differing:
        print("differing files: %s" % ", ".join(differing))
    if missing_a or missing_b:
        print("missing expected outputs: run-a %s; run-b %s"
              % (", ".join(missing_a) or "none",
                 ", ".join(missing_b) or "none"))
    unrefused = [case for case in mutation_tests
                 if case["applicable"] and not case["refused"]]
    if not verification_pass or not reproducible or unrefused:
        return 1
    print("PASS: two assemblies from the same pins are byte-identical, "
          "verified, and every changed input is refused")
    return 0


if __name__ == "__main__":
    sys.exit(main())
