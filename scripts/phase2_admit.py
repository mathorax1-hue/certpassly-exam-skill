#!/usr/bin/env python3
"""Offline admission for a separate, private post-save research stage."""
from __future__ import annotations

from canonical_package import canonical_site, canonical_text
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import sys

TOKEN = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}")
SHA40 = re.compile(r"[0-9a-f]{40}")
SHA64 = re.compile(r"[0-9a-f]{64}")
LIMIT = 32 * 1024 * 1024


class Blocked(ValueError):
    """A fixed reason code, safe to log without source data."""


def require(condition, reason):
    if not condition:
        raise Blocked(reason)


def fields(obj, keys, error):
    require(isinstance(obj, dict) and set(obj) == set(keys.split()), error)


def unique_object(pairs):
    value = {}
    for key, item in pairs:
        require(key not in value, "duplicate_json_key")
        value[key] = item
    return value


def decode(data):
    return json.loads(data, object_pairs_hook=unique_object,
                      parse_constant=lambda _: require(False, "invalid_json_constant"))


def sha(data):
    return hashlib.sha256(data).hexdigest()


def matches(pattern, value):
    return isinstance(value, str) and bool(pattern.fullmatch(value))


def read_under(root, rel, limit=LIMIT):
    require(isinstance(rel, str) and bool(rel) and "\\" not in rel
            and "\x00" not in rel, "invalid_private_path")
    path = PurePosixPath(rel)
    require(not path.is_absolute() and path.parts
            and all(x not in {"..", ""} for x in rel.split("/")), "invalid_private_path")
    current = root
    for piece in path.parts:
        current = current / piece
        require(not current.is_symlink(), "symlink_in_bundle")
    require(current.is_file(), "missing_artifact")
    with current.open("rb") as handle:
        data = handle.read(limit + 1)
    require(len(data) <= limit, "artifact_too_large")
    return data


def validate(bundle, trusted_digest):
    """The expected handoff digest MUST arrive from trusted private save, not the bundle."""
    require(matches(SHA64, trusted_digest), "invalid_trusted_digest")
    require(bundle.is_dir() and not bundle.is_symlink(), "invalid_bundle_directory")
    manifest = read_under(bundle, "handoff.json", 8192)
    require(sha(manifest) == trusted_digest, "handoff_digest_mismatch")
    m = decode(manifest)
    if isinstance(m, dict) and "saved_receipt_sha256" in m:
        require(matches(SHA64, m["saved_receipt_sha256"]) and m.get("package_status") == "verified",
                "invalid_saved_receipt_pin")
        receipt_field = " saved_receipt_sha256"
    else:
        receipt_field = ""
    fields(m, "schema namespace vendor exam exam_metadata version source_sha256 builder_sha runner_sha run_id "
              "technical_status package_status promote artifacts" + receipt_field, "invalid_handoff_fields")
    require(type(m["schema"]) is int and m["schema"] == 1
            and m["namespace"] == "private" and m["promote"] is False,
            "unsafe_handoff")
    require(m["technical_status"] == "verified" and m["package_status"] in ("verified", "not_required"),
            "technical_or_package_not_verified")
    for k in ("vendor", "exam", "version", "run_id"):
        require(matches(TOKEN, m[k]), "invalid_identity")
    require(canonical_text(m["vendor"], "vendor") and canonical_text(m["version"]), "invalid_identity")
    for key, pattern in (("source_sha256", SHA64), ("builder_sha", SHA40), ("runner_sha", SHA40)):
        require(matches(pattern, m[key]), "invalid_pin")
    fields(m["artifacts"], "inventory dispositions", "invalid_artifact_roles")
    artifacts = {}
    for role, item in m["artifacts"].items():
        fields(item, "path sha256", "invalid_artifact_metadata")
        require(matches(SHA64, item["sha256"]), "invalid_artifact_digest")
        data = read_under(bundle, item["path"])
        require(sha(data) == item["sha256"], "artifact_digest_mismatch")
        artifacts[role] = decode(data)
    inventory, dispositions = artifacts["inventory"], artifacts["dispositions"]
    require(isinstance(inventory, list) and isinstance(dispositions, list)
            and all(matches(TOKEN, item) for item in inventory), "invalid_occurrence_inventory")
    expected = set(inventory)
    require(len(inventory) == len(expected), "duplicate_inventory_occurrence")
    seen, drafts, duplicates = set(), {}, []
    for row in dispositions:
        require(isinstance(row, dict), "invalid_disposition")
        kind = row.get("state")
        if kind == "draft":
            fields(row, "id state revision domain version", "invalid_draft_fields")
            require(matches(SHA64, row["revision"]), "invalid_question_revision")
        elif kind == "hold":
            fields(row, "id state reason", "invalid_hold_fields")
            require(matches(TOKEN, row["reason"]) and row["reason"] not in ("unknown", "other", "unverified"),
                    "missing_specific_hold_reason")
        elif kind == "duplicate":
            fields(row, "id state retained_id", "invalid_duplicate_fields")
            require(matches(TOKEN, row["retained_id"]), "invalid_duplicate_target")
        else:
            raise Blocked("unknown_disposition")
        item = row["id"]
        require(matches(TOKEN, item) and item not in seen, "invalid_or_repeated_occurrence")
        seen.add(item)
        if kind == "draft":
            drafts[item] = row["revision"]
        elif kind == "duplicate":
            duplicates.append(row["retained_id"])
    require(seen == expected, "occurrence_partition_mismatch")
    require(all(item in drafts for item in duplicates), "duplicate_target_not_retained")
    require(bool(drafts), "no_eligible_drafts")
    fields(m["exam_metadata"], "vendor certification exam_code name", "invalid_canonical_metadata")
    questions = [dict(question_key=r["id"], domain=r["domain"], version=r["version"])
                 for r in dispositions if r["state"] == "draft"]
    require(canonical_site(dict(exam=m["exam_metadata"], questions=questions), m["exam"]),
            "invalid_canonical_metadata")
    return m, drafts


def queue_open(path):
    parent = path.absolute().parent
    owned = parent.stat()
    require(parent.resolve() == parent and owned.st_uid == os.getuid()
            and stat.S_IMODE(owned.st_mode) & 0o077 == 0, "queue_directory_not_private")
    flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
    fd = os.open(path, flags, 0o600)
    try:
        file = os.fstat(fd)
        require(stat.S_ISREG(file.st_mode) and file.st_uid == os.getuid()
                and stat.S_IMODE(file.st_mode) & 0o077 == 0
                and file.st_nlink == 1, "queue_file_not_private")
    finally:
        os.close(fd)
    return sqlite3.connect(path, timeout=15, isolation_level=None)


def admit(bundle, trusted_digest, queue, question_ids=None):
    manifest, drafts = validate(bundle, trusted_digest)
    key = (manifest["vendor"], manifest["exam"], manifest["version"], manifest["run_id"])
    if question_ids is not None:
        require(question_ids and len(set(question_ids)) == len(question_ids)
                and all(item in drafts for item in question_ids), "selection_not_eligible")
        drafts = {item: drafts[item] for item in question_ids}
    jobs = [("exam_facts", "", trusted_digest), ("objectives", "", trusted_digest)]
    jobs.extend((kind, item, revision) for item, revision in sorted(drafts.items())
                for kind in ("domain_mapping", "answer_and_explanation"))
    db = queue_open(queue)
    try:
        db.execute("PRAGMA foreign_keys = ON")
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS admissions
            (vendor TEXT, exam TEXT, version TEXT, run_id TEXT, digest TEXT NOT NULL,
            PRIMARY KEY(vendor,exam,version,run_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS research_jobs
            (vendor TEXT, exam TEXT, version TEXT, run_id TEXT, kind TEXT, item TEXT,
            revision TEXT NOT NULL, state TEXT NOT NULL DEFAULT 'pending',
            PRIMARY KEY(vendor,exam,version,run_id,kind,item),
            FOREIGN KEY(vendor,exam,version,run_id) REFERENCES admissions)""")
        db.execute("""CREATE TABLE IF NOT EXISTS admission_receipt_pins
            (vendor TEXT, exam TEXT, version TEXT, run_id TEXT, receipt_sha256 TEXT NOT NULL,
            PRIMARY KEY(vendor,exam,version,run_id),
            FOREIGN KEY(vendor,exam,version,run_id) REFERENCES admissions)""")
        old = db.execute("""SELECT digest FROM admissions
            WHERE vendor=? AND exam=? AND version=? AND run_id=?""", key).fetchone()
        if old:
            require(old[0] == trusted_digest, "run_identity_already_admitted")
        else:
            db.execute("INSERT INTO admissions VALUES (?,?,?,?,?)", (*key, trusted_digest))
        pin = manifest.get("saved_receipt_sha256")
        if pin is not None:
            previous = db.execute("""SELECT receipt_sha256 FROM admission_receipt_pins WHERE
                vendor=? AND exam=? AND version=? AND run_id=?""", key).fetchone()
            require(previous is None or previous[0] == pin, "saved_receipt_pin_changed")
            if previous is None:
                db.execute("INSERT INTO admission_receipt_pins VALUES (?,?,?,?,?)", (*key, pin))
        before_insert = db.total_changes
        db.executemany("""INSERT INTO research_jobs
            (vendor,exam,version,run_id,kind,item,revision) VALUES (?,?,?,?,?,?,?)
            ON CONFLICT(vendor,exam,version,run_id,kind,item) DO NOTHING""",
                       [(*key, *job) for job in jobs])
        created = db.total_changes - before_insert
        db.commit()
        return {"status": "research_queued" if created else "already_admitted", "created": created}
    finally:
        db.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--handoff-dir", type=Path, required=True)
    parser.add_argument("--trusted-sha256", required=True)
    parser.add_argument("--private-queue", type=Path, required=True)
    parser.add_argument("--question-id", action="append",
                        help="Select an exact eligible ID; repeat for a section, omit for the full exam.")
    args = parser.parse_args(argv)
    try:
        result = admit(args.handoff_dir, args.trusted_sha256, args.private_queue, args.question_id)
    except Blocked as exc:
        print(json.dumps({"status": "research_blocked", "reason": str(exc)}))
        return 2
    except (ValueError, OSError, RuntimeError, RecursionError, sqlite3.Error):
        print('{"status":"research_blocked","reason":"invalid_input_or_queue_error"}')
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
