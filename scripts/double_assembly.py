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

Stale test: a copy of the inputs with one byte changed in one
exam's site file is assembled against the same pins. The
generator must refuse that exam (the staged hash no longer
matches the pin), which proves a changed pinned input marks
the earlier assembly stale.

Usage:
  python3 scripts/double_assembly.py --inputs-dir <dir> \
    --pins <pins.json> --reference-dir <dir> --out-dir <dir> \
    [--staged-site <exam>:<path> ...] [--builder-sha <sha>]

Writes <out-dir>/determinism-report.json and prints the result.
Exit code 0 only when the two assemblies are byte-identical.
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
    for run_dir in (run_a, run_b):
        if run_dir.exists():
            shutil.rmtree(run_dir)
    code_a, out_a = _run_generator(
        sys.executable, generator, args.inputs_dir, args.pins,
        args.reference_dir, run_a, args.staged_site, args.builder_sha)
    code_b, out_b = _run_generator(
        sys.executable, generator, args.inputs_dir, args.pins,
        args.reference_dir, run_b, args.staged_site, args.builder_sha)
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
    differing = sorted(set(hashes_a) ^ set(hashes_b)
                       | {k for k in hashes_a.keys() & hashes_b.keys()
                          if hashes_a[k] != hashes_b[k]})

    # Stale test: one byte changed in one exam's site file, same
    # pins. The generator must refuse that exam, proving the pin
    # binds the assembly and a changed input marks the earlier
    # assembly stale.
    stale = {"exam": None, "changed": None, "refused": False, "reason": None}
    with tempfile.TemporaryDirectory() as tmp:
        altered_inputs = Path(tmp) / "inputs"
        shutil.copytree(args.inputs_dir, altered_inputs)
        pins_data = json.loads(Path(args.pins).read_text(encoding="utf-8"))
        exam = pins_data["exams"][0]["exam"]
        site_path = (altered_inputs / exam / "current" / "site.json")
        data = bytearray(site_path.read_bytes())
        # Change exactly one byte while keeping the file valid
        # JSON: turn one indentation space into a tab. Whitespace
        # is insignificant in JSON, so the file still parses, but
        # its hash changes.
        marker = b'\n  "'
        at = bytes(data).find(marker)
        if at < 0:
            raise SystemExit("stale test: no indentation found in %s"
                             % site_path)
        data[at + 1] = ord("\t")
        site_path.write_bytes(bytes(data))
        altered_sha = hashlib.sha256(bytes(data)).hexdigest()
        stale["exam"] = exam
        stale["changed"] = {
            "file": "%s/current/site.json" % exam,
            "altered_sha256": altered_sha,
            "pinned_sha256": pins_data["exams"][0]["site_sha256"],
        }
        stale_out = Path(tmp) / "stale-out"
        code_s, out_s = _run_generator(
            sys.executable, generator, altered_inputs, args.pins,
            args.reference_dir, stale_out, args.staged_site,
            args.builder_sha, exams=[exam])
        stale["refused"] = code_s != 0 and "REFUSED" in out_s
        for line in out_s.splitlines():
            if "REFUSED" in line:
                # The first REFUSED line is the per-exam refusal
                # with the reason; the later summary line has none.
                stale["reason"] = line
                break
        print("stale test (%s): %s" % (
            exam, "refused as expected" if stale["refused"]
            else "NOT REFUSED (unexpected)"))
        if stale["reason"]:
            print("  " + stale["reason"])

    report = {
        "inputs_dir": str(args.inputs_dir),
        "pins": json.loads(Path(args.pins).read_text(encoding="utf-8")),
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
        "note": "Run receipts (run-receipt.json) are excluded from "
                "the comparison: they carry the run time by design.",
    }
    (out_dir / "determinism-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    print("files compared: %d; identical: %s" % (len(hashes_a), identical))
    if differing:
        print("differing files: %s" % ", ".join(differing))
    if not identical or not stale["refused"]:
        return 1
    print("PASS: two assemblies from the same pins are byte-identical, "
          "and a changed input is refused")
    return 0


if __name__ == "__main__":
    sys.exit(main())
