from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked  # noqa: E402
from phase2_fetch_pause import fetch_once, owner_resume, read_state  # noqa: E402


def test_429_survives_process_boundary_and_preserves_completed_bytes(tmp_path):
    calls = []

    def transport(key):
        calls.append(key)
        return (429, b"") if key == "second" else (200, b"cached")

    with pytest.raises(Blocked, match="source_rate_limited"):
        fetch_once(tmp_path, ["first", "second", "third"], transport, pause_seconds=0)
    assert calls == ["first", "second"]
    with pytest.raises(Blocked, match="fetch_scope_paused"):
        fetch_once(tmp_path, ["first", "second", "third"], transport, pause_seconds=0)
    assert calls == ["first", "second"]
    state = read_state(tmp_path)
    assert state["status"] == "rate_limited"
    with pytest.raises(Blocked, match="owner_resume_not_bound_to_pause"):
        owner_resume(tmp_path, "unrelated")
    owner_resume(tmp_path, state["stop_id"])
    assert fetch_once(tmp_path, ["first", "second", "third"],
                      lambda k: (200, k.encode()), pause_seconds=0) == {
        "first": b"cached", "second": b"second", "third": b"third",
    }
    with pytest.raises(Blocked, match="owner_resume_not_bound_to_pause"):
        owner_resume(tmp_path, state["stop_id"])


def test_failed_transport_stops_affected_scope_only(tmp_path):
    left = tmp_path / "left"
    right = tmp_path / "right"
    left.mkdir(mode=0o700)
    right.mkdir(mode=0o700)
    with pytest.raises(Blocked, match="source_fetch_failed"):
        fetch_once(left, ["first"], lambda _: (500, b""), pause_seconds=0)
    assert read_state(left)["status"] == "failed"
    with pytest.raises(Blocked, match="fetch_scope_paused"):
        fetch_once(left, ["first"], lambda _: (200, b"unused"), pause_seconds=0)
    assert fetch_once(right, ["second"], lambda _: (200, b"ok"), pause_seconds=0) == {"second": b"ok"}
