"""Private coordinator guard around paced_fetcher. No network transport is provided."""
from contextlib import contextmanager
import fcntl
import json
import os
from pathlib import Path
import secrets
import tempfile

from paced_fetcher import RateLimitStop, paced_fetch
from phase2_admit import Blocked, TOKEN, decode, fields, matches, require
from phase2_admit_saved import private_directory


@contextmanager
def locked(scope):
    private_directory(scope)
    lock = os.open(scope / "worker.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    except BlockingIOError:
        raise Blocked("fetch_scope_already_running") from None
    finally:
        os.close(lock)


def read_state(scope):
    p = scope / "fetch-state.json"
    require(not p.is_symlink(), "invalid_fetch_state")
    if not p.exists():
        return {"status": "idle", "stop_id": None}
    require(p.is_file() and p.stat().st_size <= 2048, "invalid_fetch_state")
    value = decode(p.read_bytes())
    fields(value, "status stop_id", "invalid_fetch_state")
    require(value["status"] in ("idle", "running", "rate_limited", "failed"), "invalid_fetch_state")
    require(value["stop_id"] is None if value["status"] == "idle"
            else matches(TOKEN, value["stop_id"]), "invalid_fetch_state")
    return value


def write_state(scope, status, stop_id):
    fd, name = tempfile.mkstemp(prefix="state.", dir=scope)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as f:
            json.dump({"status": status, "stop_id": stop_id}, f)
            f.flush()
            os.fsync(f.fileno())
        os.replace(name, scope / "fetch-state.json")
        d = os.open(scope, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(d)
        finally:
            os.close(d)
    finally:
        if os.path.exists(name):
            os.unlink(name)


def fetch_once(scope: Path, keys, transport, *, batch_size=5, pause_seconds=5, max_calls=30):
    """A coordinator scope is one approved source/credential queue.

    Use opaque IDs, not URLs/credentials, for fetch keys; transport maps them to
    preapproved sources. Direct calls to paced_fetch are not a Phase 2 path.
    """
    with locked(scope):
        state = read_state(scope)
        require(state["status"] == "idle", "fetch_scope_paused")
        keys = list(keys)
        require(type(max_calls) is int and max_calls > 0 and all(matches(TOKEN, k) for k in keys),
                "invalid_fetch_keys_or_budget")
        stop_id = secrets.token_hex(16)
        write_state(scope, "running", stop_id)
        try:
            data = paced_fetch(keys, transport, scope / "checkpoint.json", scope / "cache",
                               batch_size=batch_size, pause_seconds=pause_seconds, max_calls=max_calls)
        except RateLimitStop:
            write_state(scope, "rate_limited", stop_id)
            raise Blocked("source_rate_limited") from None
        except Exception:  # Fail closed on transport or checkpoint errors.
            write_state(scope, "failed", stop_id)
            raise Blocked("source_fetch_failed") from None
        write_state(scope, "idle", None)
        return data


def owner_resume(scope: Path, stop_id: str):
    """Call only from the independently authenticated private owner control path."""
    with locked(scope):
        state = read_state(scope)
        require(state["status"] == "rate_limited" and state["stop_id"] == stop_id,
                "owner_resume_not_bound_to_pause")
        write_state(scope, "idle", None)
