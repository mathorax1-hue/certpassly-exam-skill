"""All data here is generated; no exam material or external services."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import phase2_admit as phase2  # noqa: E402


def dump(path, value):
    data = json.dumps(value).encode()
    path.write_bytes(data)
    return phase2.sha(data)


@pytest.fixture()
def inputs(tmp_path):
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    state = tmp_path / "private"
    state.mkdir(mode=0o700)
    inventory = ["row1", "row2", "row3", "row4"]
    rows = [{"id": "row1", "state": "draft", "version": 1, "domain": "Basics", "revision": "a" * 64},
            {"id": "row2", "state": "hold", "reason": "diagram_unreadable"},
            {"id": "row3", "state": "duplicate", "retained_id": "row1"},
            {"id": "row4", "state": "draft", "version": 1, "domain": "Basics", "revision": "b" * 64}]
    m = {"exam_metadata": dict(vendor="fixture", name="Demo", certification="Demo Cert", exam_code="DEMO-001"), "schema": 1, "namespace": "private", "promote": False,
         "vendor": "fixture", "exam": "DEMO-001", "version": "v1", "run_id": "r1",
         "technical_status": "verified", "package_status": "verified",
         "builder_sha": "a" * 40, "runner_sha": "b" * 40, "source_sha256": "c" * 64,
         "artifacts": {}}

    def save():
        for role, data in (("inventory", inventory), ("dispositions", rows)):
            path = bundle / (role + ".json")
            m["artifacts"][role] = {"path": path.name, "sha256": dump(path, data)}
        return dump(bundle / "handoff.json", m)

    return bundle, state / "jobs.sqlite", m, inventory, rows, save


def test_cli_and_exact_jobs(inputs):
    bundle, q, _, _, _, save = inputs
    cmd = [sys.executable, phase2.__file__, "--handoff-dir", str(bundle),
           "--trusted-sha256", save(), "--private-queue", str(q)]
    for expected in ({"created": 6, "status": "research_queued"},
                     {"created": 0, "status": "already_admitted"}):
        out = subprocess.run(cmd, capture_output=True, text=True, check=True)
        assert json.loads(out.stdout) == expected
    with sqlite3.connect(q) as db:
        assert db.execute("SELECT DISTINCT item FROM research_jobs ORDER BY item").fetchall() == [
            ("",), ("row1",), ("row4",)]
    assert q.stat().st_mode & 0o777 == 0o600


def test_same_run_new_digest_rejected(inputs):
    bundle, q, m, _, _, save = inputs
    assert phase2.admit(bundle, save(), q)["created"] == 6
    m["source_sha256"] = "d" * 64
    with pytest.raises(phase2.Blocked, match="run_identity_already_admitted"):
        phase2.admit(bundle, save(), q)


def test_two_simultaneous_workers_get_one_admission(inputs):
    bundle, q, _, _, _, save = inputs
    digest = save()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: phase2.admit(bundle, digest, q), [1, 2]))
    assert sorted([r["created"] for r in results]) == [0, 6]


def test_wrong_trusted_digest_produces_no_queue(inputs):
    bundle, q, _, _, _, save = inputs
    save()
    with pytest.raises(phase2.Blocked, match="handoff_digest_mismatch"):
        phase2.admit(bundle, "f" * 64, q)
    assert not q.exists()


def test_tampered_attachment_produces_no_queue(inputs):
    bundle, q, _, _, _, save = inputs
    digest = save()
    (bundle / "inventory.json").write_bytes(b"[]")
    with pytest.raises(phase2.Blocked, match="artifact_digest_mismatch"):
        phase2.admit(bundle, digest, q)
    assert not q.exists()


@pytest.mark.parametrize(("field", "value", "error"), [
    ("namespace", "public", "unsafe_handoff"),
    ("promote", True, "unsafe_handoff"),
    ("promote", 0, "unsafe_handoff"),
    ("schema", True, "unsafe_handoff"),
    ("source_sha256", "z" * 64, "invalid_pin"),
    ("builder_sha", "abc", "invalid_pin"),
    ("technical_status", "running", "technical_or_package_not_verified"),
    ("package_status", "failed", "technical_or_package_not_verified"),
    ("exam", "Other / Exam", "invalid_identity"),
])
def test_manifest_rejections(inputs, field, value, error):
    bundle, q, m, _, _, save = inputs
    m[field] = value
    with pytest.raises(phase2.Blocked, match=error):
        phase2.admit(bundle, save(), q)
    assert not q.exists()


@pytest.mark.parametrize(("case", "error"), [
    ("swap", "occurrence_partition_mismatch"),
    ("repeat", "invalid_or_repeated_occurrence"),
    ("duplicate_inventory", "duplicate_inventory_occurrence"),
    ("dangling", "duplicate_target_not_retained"),
    ("generic_hold", "missing_specific_hold_reason"),
    ("all_held", "no_eligible_drafts"),
    ("answer_payload", "invalid_draft_fields"),
])
def test_partition_and_payload_checks(inputs, case, error):
    bundle, q, _, inv, rows, save = inputs
    if case == "swap":
        rows[0]["id"] = "row99"
    elif case == "repeat":
        rows[1]["id"] = "row1"
    elif case == "duplicate_inventory":
        inv.append("row1")
    elif case == "dangling":
        rows[2]["retained_id"] = "row2"
    elif case == "generic_hold":
        rows[1]["reason"] = "unknown"
    elif case == "all_held":
        rows[:] = [{"id": item, "state": "hold", "reason": "diagram_unreadable"} for item in inv]
    else:
        rows[0]["extra_content"] = "private"
    with pytest.raises(phase2.Blocked, match=error):
        phase2.admit(bundle, save(), q)
    assert not q.exists()


def test_symlink_attachment_refused(inputs):
    bundle, q, _, _, _, save = inputs
    digest = save()
    target = bundle / "inventory.json"
    copy = bundle / "copy.json"
    target.rename(copy)
    target.symlink_to(copy)
    with pytest.raises(phase2.Blocked, match="symlink_in_bundle"):
        phase2.admit(bundle, digest, q)
    assert not q.exists()


def test_duplicate_json_key_refused(inputs):
    bundle, q, _, _, _, _ = inputs
    raw = b'{"schema":1,"schema":1}'
    (bundle / "handoff.json").write_bytes(raw)
    with pytest.raises(phase2.Blocked, match="duplicate_json_key"):
        phase2.admit(bundle, phase2.sha(raw), q)
    assert not q.exists()


def test_nonprivate_queue_directory_refused(inputs):
    bundle, q, _, _, _, save = inputs
    q.parent.chmod(0o755)
    with pytest.raises(phase2.Blocked, match="queue_directory_not_private"):
        phase2.admit(bundle, save(), q)
    assert not q.exists()


def test_wrong_exam_cannot_reuse_trusted_event(inputs):
    bundle, q, m, _, _, save = inputs
    expected = save()
    m["exam"] = "DEMO-002"
    save()
    with pytest.raises(phase2.Blocked, match="handoff_digest_mismatch"):
        phase2.admit(bundle, expected, q)
    assert not q.exists()

def test_select_one_then_expand_without_duplicate_jobs(inputs):
    bundle, q, _, _, _, save = inputs
    digest = save()
    assert phase2.admit(bundle, digest, q, ["row4"])["created"] == 4
    with sqlite3.connect(q) as db:
        assert db.execute("SELECT DISTINCT item FROM research_jobs ORDER BY item").fetchall() == [
            ("",), ("row4",)]
    assert phase2.admit(bundle, digest, q, ["row4"])["created"] == 0
    assert phase2.admit(bundle, digest, q)["created"] == 2
    assert phase2.admit(bundle, digest, q)["created"] == 0


@pytest.mark.parametrize("selection", [["row2"], ["row3"], ["wrong"], ["row1", "row1"]])
def test_ineligible_selection_cannot_enqueue_anything(inputs, selection):
    bundle, q, _, _, _, save = inputs
    with pytest.raises(phase2.Blocked, match="selection_not_eligible"):
        phase2.admit(bundle, save(), q, selection)
    assert not q.exists()


def test_saved_event_processes_valid_slice_and_reports_blocked_separately(inputs):
    from phase2_admit_saved import process
    bundle, q, _, _, _, save = inputs
    root = q.parent.parent / "bundles"
    root.mkdir(mode=0o700)
    events = q.parent.parent / "events"
    events.mkdir(mode=0o700)
    digest = save()
    bundle.rename(root / bundle.name)
    event = {"schema": 1, "accepted": True, "bundle": bundle.name,
             "handoff_sha256": digest, "question_ids": ["row1"]}
    dump(events / "02-valid.json", event)
    dump(events / "01-invalid.json", dict(event, handoff_sha256="0" * 64))
    dump(events / "03-not-accepted.json", dict(event, accepted=False))
    assert process(events, root, q) == {
        "events": 3, "created": 4, "already_admitted": 0, "blocked": 2,
        "reason_counts": {"handoff_digest_mismatch": 1, "unaccepted_save_event": 1},
    }
    assert process(events, root, q)["already_admitted"] == 1
    assert process(events, root, q)["created"] == 0


@pytest.mark.parametrize("field,value", [("domain", " UNKNOWN "), ("version", True),
                                          ("domain", "held"), ("version", 0)])
def test_draft_metadata_required(inputs, field, value):
    bundle, queue, _, _, rows, save = inputs
    rows[0][field] = value
    with pytest.raises(phase2.Blocked, match="canonical_metadata"):
        phase2.admit(bundle, save(), queue)
    assert not queue.exists()


def test_reserved_exam_metadata(inputs):
    bundle, queue, manifest, _, _, save = inputs
    manifest["exam_metadata"]["vendor"] = " Example Vendor "
    with pytest.raises(phase2.Blocked, match="canonical_metadata"):
        phase2.admit(bundle, save(), queue)
