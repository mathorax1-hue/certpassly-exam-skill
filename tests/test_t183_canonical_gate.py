"""Canonical parser, unified strict gate, safe append writer,
reconciliation CLI. Synthetic only."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import canonical_package
import log_append
import strict_package_gate

GOOD = {"exam": "SYN", "site_ids": ["SYN-q001"],
        "exported_ids": ["SYN-q001"], "held_ids": ["SYN-q002"],
        "flags": {"SYN-q001": [{"name": "reviewer_needed",
                                "class": "shipped"}]},
        "receipts": {"SYN-q001": "a" * 64}, "pending_ids": []}


def test_canonical_good_and_digest_stable():
    assert canonical_package.parse_package(dict(GOOD)) == GOOD
    assert (canonical_package.canonical_digest(GOOD)
            == canonical_package.canonical_digest(dict(GOOD)))


def test_canonical_rejects_dup_key_null_untyped_unknown_overlap():
    with pytest.raises(ValueError):
        canonical_package.strict_loads('{"a": 1, "a": 2}')
    for mutate in (
            lambda d: d.update(receipts=None),
            lambda d: d.update(flags={"SYN-q001": ["reviewer_needed"]}),
            lambda d: d.update(extra=1),
            lambda d: d.update(held_ids=["SYN-q001"]),
            lambda d: d.update(flags={"SYN-q001": [
                {"name": "x", "class": "bogus"}]})):
        bad = json.loads(json.dumps(GOOD))
        mutate(bad)
        with pytest.raises(ValueError):
            canonical_package.parse_package(bad)
    legacy = json.loads(json.dumps(GOOD))
    legacy["flags"] = {"SYN-q001": ["reviewer_needed"]}
    legacy["input_version"] = "legacy-v1"
    assert canonical_package.parse_package(legacy) == legacy


def test_strict_gate_all_sections_mandatory_no_masking():
    good = {name: (lambda: []) for name in strict_package_gate.SECTIONS}
    assert strict_package_gate.run_strict_gate(good)["pass"]
    missing = dict(good)
    del missing["writing"]
    result = strict_package_gate.run_strict_gate(missing)
    assert not result["pass"] and "writing" in result["failures"]
    both = dict(good)
    both["receipts"] = lambda: ["receipt bad"]
    both["media"] = lambda: ["media bad"]
    result = strict_package_gate.run_strict_gate(both)
    assert set(result["failures"]) == {"receipts", "media"}


def test_append_log_once_stale_and_duplicate(tmp_path):
    path = tmp_path / "log.md"
    path.write_bytes(b"line one\n")
    digest = hashlib.sha256(b"line one\n").hexdigest()
    new = log_append.append_log(path, "line two", digest, "k1")
    assert path.read_bytes().startswith(b"line one\nline two\n")
    with pytest.raises(ValueError):
        log_append.append_log(path, "line two", new, "k1")
    with pytest.raises(ValueError):
        log_append.append_log(path, "line three", digest, "k2")


def _recon_input(tmp_path, site_ids):
    data = {"incoming_ids": ["SYN-q001", "SYN-q002"],
            "index_exported": ["SYN-q001"], "index_held": ["SYN-q002"],
            "duplicates": [], "site_question_ids": site_ids,
            "summary_held": ["SYN-q002"], "summary_flagged": [],
            "held_reasons": {"SYN-q002": {"reason": "ocr_low",
                                          "stage": "fidelity"}}}
    path = tmp_path / "in.json"
    path.write_text(json.dumps(data))
    return path


def test_reconcile_cli_pass_fail_malformed(tmp_path):
    script = str(ROOT / "scripts" / "reconcile_package.py")
    ok = subprocess.run([sys.executable, script,
                         str(_recon_input(tmp_path, ["SYN-q001"]))],
                        capture_output=True, text=True)
    assert ok.returncode == 0 and json.loads(ok.stdout)["pass"]
    wrong = subprocess.run([sys.executable, script,
                            str(_recon_input(tmp_path, ["SYN-q999"]))],
                           capture_output=True, text=True)
    assert wrong.returncode == 1 and not json.loads(wrong.stdout)["pass"]
    bad = tmp_path / "bad.json"
    bad.write_text('{"incoming_ids": null}')
    malformed = subprocess.run([sys.executable, script, str(bad)],
                               capture_output=True, text=True)
    assert malformed.returncode == 2
