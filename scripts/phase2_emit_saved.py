"""Durably publish a sanitized event from the authenticated private readback caller."""
import os
import tempfile
from pathlib import Path

from phase2_admit import TOKEN, decode, matches, read_under, require, sha, validate
from phase2_admit_saved import private_directory
from phase2_translate_saved import canonical, translate


def sync_directory(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def persist_once(root, name, data):
    # Each visible name appears complete and is never overwritten, including on replay.
    with tempfile.NamedTemporaryFile(dir=root, prefix=".phase2-") as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
        try:
            os.link(tmp.name, root / name)
        except FileExistsError:
            require(read_under(root, name, len(data)) == data, "spool_replay_conflict")
    sync_directory(root)


def emit_saved(captured, expected, accepted_receipt_sha, bundles, events, question_ids):
    """Call only after authenticated write + exact readback; no raw input or CLI fallback."""
    bundles, events = Path(bundles), Path(events)
    private_directory(bundles)
    private_directory(events)
    require(bundles.resolve() != events.resolve(), "spool_roots_must_differ")
    blobs, digest = translate(captured, expected, accepted_receipt_sha)
    if question_ids is not None:
        require(isinstance(question_ids, list) and bool(question_ids)
                and all(matches(TOKEN, i) for i in question_ids)
                and len(set(question_ids)) == len(question_ids), "invalid_save_selection")
        drafts = {r["id"] for r in decode(blobs["dispositions.json"]) if r["state"] == "draft"}
        require(set(question_ids) <= drafts, "selection_not_draft")
        question_ids = sorted(question_ids)
    name = "handoff-" + digest
    bundle = bundles / name
    bundle.mkdir(mode=0o700, exist_ok=True)
    private_directory(bundle)
    for path, data in blobs.items():
        persist_once(bundle, path, data)
    validate(bundle, digest)
    sync_directory(bundles)
    event = canonical(dict(schema=1, accepted=True, bundle=name,
                           handoff_sha256=digest, question_ids=question_ids))
    persist_once(events, "accepted-" + sha(event) + ".json", event)
    return {"status": "event_persisted", "handoff_sha256": digest}
