#!/usr/bin/env python3
"""Consume already-written trusted save events without touching the technical phase."""
from pathlib import Path
import argparse
import json
import os
import sqlite3
import stat

from phase2_admit import Blocked, admit, decode, fields, read_under, require


def private_directory(path):
    require(path.is_dir() and not path.is_symlink(), "directory_not_private")
    info = path.stat()
    require(path.absolute() == path.resolve() and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) & 0o077 == 0, "directory_not_private")


def process(events, bundles, queue):
    """Read completed spool files; writer must atomically rename accepted events in."""
    private_directory(events)
    private_directory(bundles)
    counts = {"events": 0, "created": 0, "blocked": 0, "already_admitted": 0}
    errors = {}
    for entry in sorted(events.glob("*.json")):
        counts["events"] += 1
        try:
            event = decode(read_under(events, entry.name, 65536))
            fields(event, "schema accepted bundle handoff_sha256 question_ids", "invalid_save_event")
            require(type(event["schema"]) is int and event["schema"] == 1
                    and event["accepted"] is True, "unaccepted_save_event")
            name = event["bundle"]
            require(isinstance(name, str) and len(name) <= 120 and name not in ("", ".", "..")
                    and name.isascii() and all(c.isalnum() or c in "-_." for c in name),
                    "invalid_bundle_name")
            ids = event["question_ids"]
            require(ids is None or (isinstance(ids, list) and all(isinstance(x, str) for x in ids)),
                    "invalid_save_selection")
            result = admit(bundles / name, event["handoff_sha256"], queue, ids)
            counts["created"] += result["created"]
            counts["already_admitted"] += int(result["status"] == "already_admitted")
        except Blocked as exc:
            counts["blocked"] += 1
            errors[str(exc)] = errors.get(str(exc), 0) + 1
        except (OSError, ValueError, RuntimeError, sqlite3.Error):
            counts["blocked"] += 1
            errors["invalid_event_or_queue_error"] = errors.get("invalid_event_or_queue_error", 0) + 1
    return {**counts, "reason_counts": errors}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trusted-events", type=Path, required=True)
    parser.add_argument("--private-bundles", type=Path, required=True)
    parser.add_argument("--private-queue", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        counts = process(args.trusted_events, args.private_bundles, args.private_queue)
    except (Blocked, OSError):
        print('{"status":"research_blocked","reason":"private_spool_unavailable"}')
        return 2
    print(json.dumps(counts, sort_keys=True))
    return 2 if counts["blocked"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
