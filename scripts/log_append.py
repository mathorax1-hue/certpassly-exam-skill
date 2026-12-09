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
