"""One-writer lease and idempotent append reducer (t183 Builder).

Main operates the queue; Builder owns this reusable code. A lease file
names exactly one writer per exam. A second writer, a stale lease, or
a replayed idempotency key never silently succeeds. The reducer folds
an append-only event log into state deterministically: replaying the
same log always yields the same digest, and a tampered event changes
the digest.
"""
from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path


class LeaseConflict(Exception):
    pass


def acquire_lease(lease_path, exam, writer, ttl_seconds=3600, now=None):
    """Acquire the single writer lease for an exam. Returns the lease."""
    now = time.time() if now is None else now
    lease_path = Path(lease_path)
    if lease_path.exists():
        current = json.loads(lease_path.read_text(encoding="utf-8"))
        if current.get("exam") != exam:
            raise LeaseConflict("lease file is for a different exam")
        if current.get("writer") != writer and current.get("expires", 0) > now:
            raise LeaseConflict(
                "exam %s is leased by %s until %s"
                % (exam, current.get("writer"), current.get("expires")))
    lease = {"exam": exam, "writer": writer,
             "acquired": now, "expires": now + ttl_seconds}
    lease_path.parent.mkdir(parents=True, exist_ok=True)
    tmp = lease_path.with_suffix(lease_path.suffix + ".tmp")
    tmp.write_text(json.dumps(lease, indent=1, sort_keys=True) + "\n",
                   encoding="utf-8")
    tmp.replace(lease_path)
    return lease


def release_lease(lease_path, writer):
    lease_path = Path(lease_path)
    if not lease_path.exists():
        raise LeaseConflict("no lease to release")
    current = json.loads(lease_path.read_text(encoding="utf-8"))
    if current.get("writer") != writer:
        raise LeaseConflict("only the lease holder can release")
    lease_path.write_text(json.dumps(
        {"exam": current.get("exam"), "writer": None, "expires": 0},
        indent=1, sort_keys=True) + "\n", encoding="utf-8")


def reduce_events(events):
    """Fold append-only events into state. Idempotency keys apply once.

    Each event: {"key": idempotency key, "exam": code, "action": str}.
    A repeated key with identical content is a no-op replay; a repeated
    key with different content is a conflict and raises.
    Returns (state, digest) where digest is sha256 of canonical state.
    """
    seen = {}
    state = {}
    for event in events:
        key = event.get("key")
        if not key or not event.get("exam") or not event.get("action"):
            raise ValueError("event needs key, exam and action: %r" % (event,))
        canonical = json.dumps(event, sort_keys=True)
        if key in seen:
            if seen[key] != canonical:
                raise LeaseConflict(
                    "idempotency key %s replayed with different content" % key)
            continue
        seen[key] = canonical
        state.setdefault(event["exam"], []).append(event["action"])
    digest = hashlib.sha256(
        json.dumps(state, sort_keys=True).encode("utf-8")).hexdigest()
    return state, digest
