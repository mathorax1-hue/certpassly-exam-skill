"""Verify a staged log file is a pure append to the fetched remote log.

Used before any append-only log push (REPORTS.md, track-a.md,
track-b.md): the staged file must start with the fetched bytes
exactly. Length alone is not enough: a stale base can have the same
byte count with different content, so the check is a byte-for-byte
prefix comparison plus a non-empty append. The remote head can move
between fetch and push; when it does, fetch again and reapply the
append before pushing.
"""

def verify_append(fetched, staged):
    """Return (ok, reason).

    ok is True only when staged is fetched plus a non-empty append.
    fetched and staged are bytes.
    """
    if not staged.startswith(fetched):
        return (
            False,
            "staged log does not start with the fetched remote bytes "
            "(stale base or edited history)",
        )
    if len(staged) == len(fetched):
        return False, "staged log adds nothing to the fetched remote bytes"
    return (
        True,
        "staged log is the fetched remote bytes plus an append of "
        "%d bytes" % (len(staged) - len(fetched)),
    )


def append_log(path, entry, expected_sha256, idempotency_key):
    """Append one entry exactly once, bound to the fetched bytes.

    Refuses when current bytes do not hash to expected_sha256 (stale
    base), when the idempotency marker is already present (duplicate
    append), and re-verifies the prefix after writing with fsync.
    Returns the new sha256.
    """
    import hashlib
    import os
    from pathlib import Path

    path = Path(path)
    current = path.read_bytes() if path.exists() else b""
    if hashlib.sha256(current).hexdigest() != expected_sha256:
        raise ValueError("stale base: current log hash does not match "
                         "the fetched hash")
    marker = ("<!-- append-key:%s -->" % idempotency_key).encode("utf-8")
    if marker in current:
        raise ValueError("duplicate append refused for key %s"
                         % idempotency_key)
    text = entry if entry.endswith("\n") else entry + "\n"
    addition = text.encode("utf-8") + marker + b"\n"
    if current and not current.endswith(b"\n"):
        addition = b"\n" + addition
    with open(path, "ab") as handle:
        handle.write(addition)
        handle.flush()
        os.fsync(handle.fileno())
    staged = path.read_bytes()
    ok, reason = verify_append(current, staged)
    if not ok:
        raise ValueError("append verification failed: %s" % reason)
    return hashlib.sha256(staged).hexdigest()
