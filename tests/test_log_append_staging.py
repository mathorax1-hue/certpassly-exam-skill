"""Log staging: a staged log must be a pure append to the fetched remote.

Regression for the REPORTS.md overwrites (Dec 2026): a fetch minutes
old is not enough, and a byte-count match is not enough. A stale base
can have exactly the same byte count as the fresh remote with
different content, so the check compares bytes, not lengths.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from log_append import verify_append


def test_valid_append_passes():
    fetched = b"# Log\n\n- entry one\n"
    staged = fetched + b"\n- entry two\n"
    ok, reason = verify_append(fetched, staged)
    assert ok, reason
    assert "13 bytes" in reason


def test_identical_files_rejected():
    fetched = b"# Log\n\n- entry one\n"
    ok, reason = verify_append(fetched, fetched)
    assert not ok
    assert "adds nothing" in reason


def test_stale_base_with_same_byte_count_rejected():
    # The remote gained one line and lost one line of the same length,
    # so the fresh remote has the same byte count as the old base the
    # staged file was built from. Lengths match; bytes do not.
    old_base = b"# Log\n\n- entry one\n- entry two\n"
    fresh = b"# Log\n\n- entry one\n- entry 2xx\n"
    assert len(fresh) == len(old_base)
    staged = old_base + b"\n- entry three\n"
    assert len(staged) == len(fresh) + len(b"\n- entry three\n")
    ok, reason = verify_append(fresh, staged)
    assert not ok
    assert "does not start with" in reason


def test_edited_history_rejected():
    fetched = b"# Log\n\n- entry one\n"
    staged = b"# Log\n\n- entry ONE\n- entry two\n"
    ok, _reason = verify_append(fetched, staged)
    assert not ok


def test_append_plus_edit_rejected():
    fetched = b"# Log\n\n- entry one\n"
    staged = b"# Log\n\n- entry one, edited\n- entry two\n"
    ok, _reason = verify_append(fetched, staged)
    assert not ok


def test_empty_remote_with_append_passes():
    ok, _reason = verify_append(b"", b"- first entry\n")
    assert ok
