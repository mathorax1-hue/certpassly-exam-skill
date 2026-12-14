"""t183 reusable helpers: paced fetcher, writer lease, package staging.

Synthetic only. Covers Main paced-reader acceptance shape: batching
with pauses, checkpoint resume, simulated 429 hard stop with no retry,
cache tamper, call budget; lease conflict, stale lease, idempotent
reducer replay and tamper; staging determinism, pin mismatch, zero
inventory, ready-exams refusal, secret name refusal, tamper verify.
"""
import hashlib
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import paced_fetcher
import package_staging
import writer_lease


def test_paced_batches_pause_and_cache(tmp_path):
    calls, pauses = [], []
    def fetch(key):
        calls.append(key)
        return 200, ("data-" + key).encode()
    out = paced_fetcher.paced_fetch(
        ["a", "b", "c"], fetch, tmp_path / "cp.json", tmp_path / "cache",
        batch_size=2, pause_seconds=5, sleep=pauses.append)
    assert out == {"a": b"data-a", "b": b"data-b", "c": b"data-c"}
    assert calls == ["a", "b", "c"] and pauses == [5]
    # Resume: nothing refetched.
    out2 = paced_fetcher.paced_fetch(
        ["a", "b", "c"], fetch, tmp_path / "cp.json", tmp_path / "cache",
        batch_size=2, pause_seconds=5, sleep=pauses.append)
    assert out2 == out and calls == ["a", "b", "c"]


def test_paced_429_hard_stop_then_resume(tmp_path):
    calls = []
    def fetch(key):
        calls.append(key)
        return (429, b"") if key == "b" else (200, key.encode())
    with pytest.raises(paced_fetcher.RateLimitStop):
        paced_fetcher.paced_fetch(["a", "b", "c"], fetch,
                                  tmp_path / "cp.json", tmp_path / "cache",
                                  pause_seconds=0)
    assert calls == ["a", "b"]  # no retry, c never attempted
    def fetch_ok(key):
        calls.append(key)
        return 200, key.encode()
    out = paced_fetcher.paced_fetch(["a", "b", "c"], fetch_ok,
                                    tmp_path / "cp.json", tmp_path / "cache",
                                    pause_seconds=0)
    assert out == {"a": b"a", "b": b"b", "c": b"c"}
    assert calls == ["a", "b", "b", "c"]  # a served from cache


def test_paced_failure_budget_tamper_duplicates(tmp_path):
    with pytest.raises(paced_fetcher.FetchFailure):
        paced_fetcher.paced_fetch(["x"], lambda k: (500, b""),
                                  tmp_path / "cp.json", tmp_path / "cache",
                                  pause_seconds=0)
    with pytest.raises(ValueError):
        paced_fetcher.paced_fetch(["x", "x"], lambda k: (200, b""),
                                  tmp_path / "cp2.json", tmp_path / "cache",
                                  pause_seconds=0)
    with pytest.raises(paced_fetcher.FetchFailure):
        paced_fetcher.paced_fetch(["a", "b"], lambda k: (200, b"v"),
                                  tmp_path / "cp3.json", tmp_path / "cache",
                                  pause_seconds=0, max_calls=1)
    paced_fetcher.paced_fetch(["a"], lambda k: (200, b"v"),
                              tmp_path / "cp4.json", tmp_path / "cache",
                              pause_seconds=0)
    cached = list((tmp_path / "cache").glob("*.bin"))
    for blob in cached:
        blob.write_bytes(b"tampered")
    with pytest.raises(ValueError):
        paced_fetcher.paced_fetch(["a"], lambda k: (200, b"v"),
                                  tmp_path / "cp4.json", tmp_path / "cache",
                                  pause_seconds=0)


def test_lease_conflict_stale_release(tmp_path):
    path = tmp_path / "lease.json"
    writer_lease.acquire_lease(path, "EXAM-1", "main", ttl_seconds=60, now=100)
    with pytest.raises(writer_lease.LeaseConflict):
        writer_lease.acquire_lease(path, "EXAM-1", "builder", now=110)
    writer_lease.acquire_lease(path, "EXAM-1", "builder", now=1000)  # stale
    with pytest.raises(writer_lease.LeaseConflict):
        writer_lease.release_lease(path, "main")
    writer_lease.release_lease(path, "builder")
    writer_lease.acquire_lease(path, "EXAM-1", "main", now=1001)


def test_reducer_replay_digest_and_conflict():
    events = [{"key": "k1", "exam": "E1", "action": "queued"},
              {"key": "k2", "exam": "E1", "action": "leased"}]
    state, digest = writer_lease.reduce_events(events)
    state2, digest2 = writer_lease.reduce_events(events + events[:1])
    assert state == state2 and digest == digest2  # replay is a no-op
    _, digest3 = writer_lease.reduce_events(
        events + [{"key": "k3", "exam": "E1", "action": "tampered"}])
    assert digest3 != digest
    with pytest.raises(writer_lease.LeaseConflict):
        writer_lease.reduce_events(
            events + [{"key": "k1", "exam": "E1", "action": "other"}])


def _input(tmp_path, name, data):
    src = tmp_path / ("src-" + name.replace("/", "-"))
    src.write_bytes(data)
    return {"path": name, "source": str(src),
            "sha256": hashlib.sha256(data).hexdigest()}


def test_staging_deterministic_and_verify(tmp_path):
    inputs = [_input(tmp_path, "b.json", b"{}"),
              _input(tmp_path, "a/x.json", b"[]")]
    inv1 = package_staging.assemble(inputs, tmp_path / "run-a")
    inv2 = package_staging.assemble(inputs, tmp_path / "run-b")
    assert inv1 == inv2
    assert package_staging.verify_staging(tmp_path / "run-a") == inv1
    (tmp_path / "run-a" / "b.json").write_bytes(b"tampered")
    with pytest.raises(ValueError):
        package_staging.verify_staging(tmp_path / "run-a")


def test_staging_refusals(tmp_path):
    good = _input(tmp_path, "a.json", b"{}")
    with pytest.raises(ValueError):
        package_staging.assemble([], tmp_path / "o1")
    with pytest.raises(ValueError):
        package_staging.assemble([good], tmp_path / "ready-exams" / "o2")
    bad = dict(good, sha256="0" * 64)
    with pytest.raises(ValueError):
        package_staging.assemble([bad], tmp_path / "o3")
    secret = _input(tmp_path, "api-token.json", b"{}")
    with pytest.raises(ValueError):
        package_staging.assemble([secret], tmp_path / "o4")
    with pytest.raises(ValueError):
        package_staging.assemble([good, good], tmp_path / "o5")
