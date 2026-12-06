#!/usr/bin/env python3
"""Review pack builder (step 8b Phase 1).

Reads a run's held list (the fidelity report), the split (built
stem, options, marked answer, pages, images), the ensemble report
when present, and the run media. For each held item it writes one
item file review/<run>/items/<qid>.json with the qid, exam, hold
reasons, cropped page image paths (PNG, max 1600 px wide), built
stem, options and marked answer, a local OCR best guess (free
models only), and one question chosen from the hold reason by a
fixed table. It also writes review/<run>/manifest.json with the
counts and the owner/research/duplicate/confirm queue split.

Every held item carries the full stem, every option, the stored
key (the marked answer from the split), the proposed key when a
researched-keys overlay row exists for the item, the hold reason,
and the official source quote with its receipt id and sha256 when
the overlay row names a source and a verified saved receipt
supports that exact URL and quote. A field that is missing is
listed in missing_fields and written as null, never guessed. The
fidelity report keys questions with the exam prefix
("EXAM-q001") while the split, the visual draft and the overlay
key them bare ("q001"); the builder strips the prefix for every
lookup, so a held item always finds its built text. That key
mismatch is why Run D and Run E packs shipped with empty stem
and options and no marked answer.

The question table is fixed and deterministic; no model and no
paid AI writes any question:
  low OCR words or pass disagreement -> "Is this text right?"
      (yes / edit)
  key not certain -> "Which answer does the page mark?"
      (pick one of the options)
  nothing built / no type rule -> "Type the question, choices
      and answer" (form, prefilled with the local OCR guess)
  exhibit name low confidence -> "Is this file name right?"
      (yes / edit)

Routing (03:00 owner rule): an item with no marked answer, or
whose key is uncertain, goes to the research queue, not to the
owner. An item a person can judge (a built question with a
marked answer, or a page image where a human must confirm what
is circled) goes to the owner queue. The item file carries a
"queue" field ("owner" or "research").

P14 (ORDER-026 review at scale): the pack is sorted by the Z7
confidence percentage, lowest first. Only items below the config
threshold (config/review_confidence.yaml, owner_queue_threshold,
starts at 75) stay in the owner queue. An owner-routed item at
or above the threshold moves to the batch summary (queue
"spot_review") for spot review. An item with no ai_suggestion
has no percentage and keeps its routed queue. A suggestion never
changes a stored key: only the queue field moves.

Confirm queue (ORDER-013 option D): an exported question whose
key is researched_unverified gets one more item, with queue
"confirm" and question kind "confirm_researched_key". The list
comes from the real export and fidelity output (a fidelity row
with status exported and researched true), never from the overlay
alone. The entry carries the researched key from the site file,
the source URL and exact quote from the overlay, the cropped
page image, and the yes/no question "Is this key right?". A
field that is missing is listed in missing_fields and shown as
missing, never filled by guessing.

Duplicate queue (ORDER-021 X6): a held duplicate has no
fidelity row, so the held list above never sees it. Its record
lives in extracted/dedupe-held.json (question_key, duplicate_of,
kind). Each one gets one item with queue "duplicate" and
question kind "duplicate_of", stating the duplicate target, that
no owner action is needed, that it stays held, and that no
fidelity row exists for it in this run.

t436u (ORDER-027): a held item the ready-flags sidecar names is
ready with a flag, not held. It gets a pack item with queue
"flagged_ready" carrying its flag, reason and confidence, and
the manifest counts it under flagged_ready, never under held.
A confirm item the sidecar names carries its flag, reason and
confidence too. A sidecar that does not name an item adds
nothing: no flag is invented. The item claims no key,
no stem and no options. A duplicate that already has a fidelity
row already has its own held item, and an exported question is
not held, so neither gets a second item.

Cross-exam pick-one (ORDER-028 item A, P10): the cross-exam
duplicates report (scripts/cross_exam_dupes.py) lists pairs of
the same question in two exams. Each pair touching this exam
gets one pick-one card with queue "cross_exam" and question
kind "pick_one_cross_exam", naming the pair, its match type and
score, the choices, and the decision and status. A pair with no
decision is awaiting_decision and holds nothing: flag only. A
decided pair shows the decision, read back from the
owner-corrections files of the exams in the pair. These items
are never counted as held. The report is optional: without it
the pack builds exactly as before.

Deterministic, no network, no paid AI. Images are copied from
the run media and resized to at most 1600 px wide as PNG; the
source media is never modified. The output lives in private
raw-exam only; add review/ to check_public_safety.

Usage:
  python scripts/build_review_pack.py --run-dir <run dir> \\
    --exam-code <CODE> --run-id <id> --out-dir review/<run>
    [--fidelity-report <fidelity.json>] [--split <split.json>]
    [--ensemble-report <ensemble.json>] [--media-dir <media/src>]
    [--max-images 3] [--max-width 1600]
    [--researched-keys <researched-keys.json>]
    [--receipts-dir <receipts dir>] [--vendor acme]
    [--ai-suggestions <evidence-set dir>]
    [--confidence-config <review_confidence.yaml>]
    [--cross-exam-report <cross_exam_duplicates.json>]
"""
from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
from pathlib import Path

# Question kinds in the fixed table.
QUESTION_TEXT_RIGHT = "text_right"
QUESTION_WHICH_ANSWER = "which_answer"
QUESTION_TYPE_IT = "type_it"
QUESTION_FILE_NAME_RIGHT = "file_name_right"
# The confirm queue (ORDER-013 option D): an exported question whose
# key is researched_unverified. The owner confirms the key, corrects
# it, or rejects it. It is not a held question: it already exported.
QUESTION_CONFIRM_RESEARCHED_KEY = "confirm_researched_key"
QUEUE_CONFIRM = "confirm"
# The duplicate queue (ORDER-021 X6): a held duplicate has no
# fidelity row, so it has no reviewable question and no action
# for anyone. It gets a pack item so every held item is visible,
# with queue "duplicate" and question kind "duplicate_of". It
# stays held and it never goes to the owner queue.
QUESTION_DUPLICATE = "duplicate_of"
QUEUE_DUPLICATE = "duplicate"
# The flagged-ready queue (ORDER-027 t436u): a held item the
# ready-flags sidecar names is ready with a flag, not held. It
# gets a pack item with queue "flagged_ready" carrying its flag,
# reason and confidence, so the owner queue sees it as a flagged
# ready item. It is never counted as held and never routed to
# the owner or research queue as a held item.
QUEUE_FLAGGED_READY = "flagged_ready"
# The cross-exam queue (ORDER-028 item A, P10): a question that
# shows up in two exams of one certification gets one pick-one
# card per pair, with queue "cross_exam" and question kind
# "pick_one_cross_exam". The card names the pair, its match type
# and score, the choices, and the decision and status: a pair
# with no decision is awaiting_decision and both questions stay
# (flag only, never held); a decided pair shows the decision.
# The decision lives in the owner-corrections files of the exams
# in the pair, so a decision recorded from either exam's pack
# shows here. These items are never counted as held.
QUESTION_PICK_ONE_CROSS_EXAM = "pick_one_cross_exam"
QUEUE_CROSS_EXAM = "cross_exam"

QUESTION_TEXT = {
    QUESTION_TEXT_RIGHT: "Is this text right?",
    QUESTION_WHICH_ANSWER: "Which answer does the page mark?",
    QUESTION_TYPE_IT: "Type the question, choices and answer",
    QUESTION_FILE_NAME_RIGHT: "Is this file name right?",
    QUESTION_CONFIRM_RESEARCHED_KEY: "Is this key right?",
    QUESTION_DUPLICATE: "No action needed: this question is a duplicate.",
    QUESTION_PICK_ONE_CROSS_EXAM: "Which exam keeps this question?",
}

MAX_IMAGES_DEFAULT = 3
MAX_WIDTH_DEFAULT = 1600
# ORDER-026 P14: the queue for an owner-routed item whose Z7
# confidence is at or above the owner queue threshold. It is
# listed in the manifest batch summary for spot review.
QUEUE_SPOT_REVIEW = "spot_review"
DEFAULT_OWNER_QUEUE_THRESHOLD = 75


def load_owner_queue_threshold(config_path=None):
    """The owner queue threshold from the confidence config.

    Reads owner_queue_threshold from config/review_confidence.yaml
    (or the given config path). A missing file or a missing key
    means the default, 75. A value that is not an integer from 0
    to 100 fails loudly: a bad threshold must not silently
    re-route the owner queue.
    """
    path = (Path(config_path) if config_path
            else _default_confidence_config())
    if not path.is_file():
        return DEFAULT_OWNER_QUEUE_THRESHOLD
    config = _load_calc_module().load_config(path)
    value = config.get("owner_queue_threshold",
                       DEFAULT_OWNER_QUEUE_THRESHOLD)
    if isinstance(value, bool) or not isinstance(value, int) \
            or not 0 <= value <= 100:
        raise ValueError(
            "config %s: owner_queue_threshold must be an integer "
            "from 0 to 100, got %r" % (path, value))
    return value


def _suggestion_confidence(item):
    """The Z7 confidence percentage on a pack item, or None.

    None means the item has no ai_suggestion block, so it has no
    percentage to sort or gate on.
    """
    if not isinstance(item, dict):
        return None
    block = item.get("ai_suggestion")
    if not isinstance(block, dict):
        return None
    pct = block.get("confidence_pct")
    if isinstance(pct, bool) or not isinstance(pct, int):
        return None
    return pct


def sort_pack_items(manifest_items, confidences):
    """Sort manifest entries by Z7 confidence, lowest first.

    Entries with a percentage sort by it, lowest first. Entries
    with no percentage keep their relative order at the end: the
    sort is stable, so their original order is preserved.
    """
    def key(entry):
        pct = confidences.get(str(entry.get("qid") or ""))
        return (pct is None, pct if pct is not None else 0)
    return sorted(manifest_items, key=key)


def _normalize_flag_key(key, exam_code=""):
    """A question key with the exam prefix stripped, for matching."""
    key = str(key or "").strip()
    prefix = (exam_code or "").strip() + "-"
    if prefix and key.startswith(prefix):
        return key[len(prefix):]
    return key


def _clean_flag_entry(entry, exam_code=""):
    """One normalized sidecar entry, or None when it names no flag.

    A malformed entry never invents a flag: no question key, or no
    flag name, means the entry is skipped. A confidence value that
    is not an integer from 0 to 100 is dropped, not guessed.
    """
    if not isinstance(entry, dict):
        return None
    key = str(entry.get("question_key") or "").strip()
    if not key:
        return None
    raw_flags = entry.get("flags")
    flags = []
    if isinstance(raw_flags, list):
        flags = [str(f).strip() for f in raw_flags if str(f).strip()]
    elif isinstance(raw_flags, str) and raw_flags.strip():
        flags = [raw_flags.strip()]
    if not flags:
        return None
    pct = entry.get("confidence_pct")
    if isinstance(pct, bool) or not isinstance(pct, int) \
            or not 0 <= pct <= 100:
        pct = None
    return {
        "question_key": key,
        "flags": flags,
        "flag_reason": str(entry.get("flag_reason") or "").strip(),
        "confidence_pct": pct,
        "confidence_source":
            str(entry.get("confidence_source") or "").strip() or None,
        "reviewer_needed": bool(entry.get("reviewer_needed", True)),
        "answer_status":
            str(entry.get("answer_status") or "").strip() or None,
    }


def _ready_flags_from_value(data, exam_code=""):
    """{bare question key: flag entry} from a loaded sidecar value.

    Accepts a list of entries, a dict with an "items" list, a
    single entry dict, or a dict keyed by question key. Anything
    else, or an entry that names no flag, yields nothing for it.
    """
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        if isinstance(data.get("items"), list):
            rows = data["items"]
        elif data.get("question_key") and data.get("flags") is not None:
            rows = [data]
        else:
            for key, value in data.items():
                if isinstance(value, dict):
                    row = dict(value)
                    row.setdefault("question_key", key)
                    rows.append(row)
    out = {}
    for row in rows:
        entry = _clean_flag_entry(row, exam_code)
        if entry is None:
            continue
        bare = _normalize_flag_key(entry["question_key"], exam_code)
        out.setdefault(bare, entry)
    return out


def _load_ready_flags_file(path, exam_code=""):
    """{bare question key: flag entry} from one sidecar file, or {}."""
    if not path:
        return {}
    return _ready_flags_from_value(_load_json_or_none(path), exam_code)


def _find_ready_flags(run_dir, exam_code, root=None, explicit=None):
    """{bare question key: flag entry} from the ready-flags sidecar.

    The sidecar lives at exams/<CODE>/review/ready-flags-<CODE>.json.
    An explicit path wins, then the workspace root, then the exam
    dir above the run dir, then the run dir itself. A missing
    sidecar, or one that names no usable flag, means no item is
    flagged: nothing is invented.
    """
    name = "ready-flags-%s.json" % exam_code
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    if root:
        candidates.append(Path(root) / "exams" / exam_code
                          / "review" / name)
    run_dir = Path(run_dir)
    candidates.append(run_dir.parent.parent / "review" / name)
    candidates.append(run_dir / "review" / name)
    candidates.append(run_dir / name)
    for path in candidates:
        if path.is_file():
            flags = _load_ready_flags_file(path, exam_code)
            if flags:
                return flags
    return {}


def _flag_entry_for(ready_flags, qid, exam_code):
    """The sidecar entry for a question key, in either key form."""
    if not ready_flags:
        return None
    for key in (qid, _strip_exam_prefix(qid, exam_code)):
        if key and key in ready_flags:
            return ready_flags[key]
    return None


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _norm_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        if value.get("text"):
            parts.append(str(value["text"]))
        for key in ("content", "spans", "items", "children"):
            if value.get(key):
                parts.append(_norm_text(value[key]))
        return " ".join(p for p in parts if p)
    if isinstance(value, list):
        return " ".join(p for p in (_norm_text(v) for v in value) if p)
    return str(value)


def _options_dict(options):
    """Normalise the split options to {letter: text}."""
    if not options:
        return {}
    if isinstance(options, dict):
        out = {}
        for key, val in options.items():
            text = _norm_text(val).strip()
            if text:
                out[str(key).lower()] = text
        return out
    if isinstance(options, list):
        out = {}
        for i, val in enumerate(options):
            text = _norm_text(val).strip()
            if text:
                out[chr(ord("a") + i)] = text
        return out
    return {}


def _stem_text(stem):
    return _norm_text(stem).strip()


def _hold_reasons(fidelity_row):
    """Split a fidelity reason string into a list of hold reasons."""
    reason = ""
    if isinstance(fidelity_row, dict):
        reason = str(fidelity_row.get("reason") or "")
    if not reason.strip():
        return ["held"]
    parts = [p.strip() for p in reason.split(";") if p.strip()]
    return parts or ["held"]


def choose_question(hold_reasons):
    """Pick one question kind from the hold reasons, by the fixed table.

    The first matching reason wins, in table order. A question with
    nothing built or no type rule gets the type-it form. A key
    problem gets the pick-one question. An OCR problem gets the
    text check. An exhibit file-name problem gets the file-name
    check. Anything else falls back to the text check.
    """
    blob = " ; ".join(hold_reasons).lower()
    if ("no type rule" in blob or "question was not built" in blob
            or "not built" in blob):
        return QUESTION_TYPE_IT
    if ("answer key is not certain" in blob or "key is not certain" in blob
            or "key not certain" in blob or "no text key" in blob
            or "pixel methods" in blob):
        return QUESTION_WHICH_ANSWER
    if "file name" in blob or "exhibit" in blob:
        return QUESTION_FILE_NAME_RIGHT
    return QUESTION_TEXT_RIGHT


def route_queue(split_item, fidelity_row, question_kind, out_of_scope=None):
    """Route an item to the owner or the research queue.

    Research queue: no marked answer, or the key is uncertain.
    Owner queue: a built question a person can judge. The
    type-it question always goes to the owner queue, because
    only a person can type the question from the page.

    ORDER-020 W3: an out-of-scope item goes to the research queue,
    never the owner queue. The routing keys on the out-of-scope
    set, not on the reason string: a stored fidelity reason can
    be stale (a 0.2.65 run wrote domain_unmapped before the
    ruling), so the set is the truth.
    """
    if out_of_scope is not None:
        qid = ""
        if isinstance(fidelity_row, dict):
            qid = str(fidelity_row.get("question_key")
                      or fidelity_row.get("qid") or "").strip()
        if qid and qid in out_of_scope:
            return "research"
    answer_raw = str((split_item or {}).get("answer_raw") or "").strip()
    key_source = ""
    if isinstance(fidelity_row, dict):
        key_source = str(fidelity_row.get("key_source") or "")
    has_mark = bool(answer_raw) or key_source.startswith("pixel:")
    if question_kind == QUESTION_TYPE_IT:
        return "owner"
    if not has_mark:
        return "research"
    if question_kind == QUESTION_WHICH_ANSWER:
        return "research"
    return "owner"


def _load_dedupe_held(dedupe_path, exam_code):
    """{bare qid: {duplicate_of, kind}} for held duplicates, or {}.

    ORDER-021 X6: the runner writes the duplicate holds to
    extracted/dedupe-held.json, a file the pack builder never
    read. Rows use the bare key ("q076") while the pack uses the
    exam-prefixed key ("EXAM-q076"); both forms are handled.
    A row with no question_key or no duplicate_of is skipped.
    A missing or unreadable file means no duplicate items.
    """
    if not dedupe_path:
        return {}
    data = _load_json_or_none(dedupe_path)
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        held = data.get("held")
        if isinstance(held, list):
            rows = held
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        qid = str(row.get("question_key") or row.get("qid") or "").strip()
        target = str(row.get("duplicate_of") or "").strip()
        if not qid or not target:
            continue
        bare = _strip_exam_prefix(qid, exam_code)
        bare_target = _strip_exam_prefix(target, exam_code)
        prefix = (exam_code or "").strip() + "-"
        full_target = bare_target
        if prefix and not bare_target.startswith(prefix):
            full_target = prefix + bare_target
        out[bare] = {"duplicate_of": full_target,
                     "kind": str(row.get("kind") or "").strip()}
    return out


def build_duplicate_items(dedupe, exam_code, run_id, seen_qids):
    """One pack item per held duplicate with no fidelity row.

    The item is a visibility marker, not a reviewable question:
    it states the duplicate target and kind, that no owner
    action is needed, that it stays held, and that no fidelity
    row exists for it in this run. It claims no key, no stem and
    no options: those fields are empty or null, never filled
    from the split, because the duplicate has no fidelity row to
    check them against. A duplicate already in the pack (it has
    a fidelity row) or already exported is skipped by the
    caller through seen_qids.
    """
    items = []
    prefix = (exam_code or "").strip() + "-"
    for bare in sorted(dedupe):
        qid = prefix + bare if prefix else bare
        if qid in seen_qids or bare in seen_qids:
            continue
        info = dedupe[bare] or {}
        target = str(info.get("duplicate_of") or "").strip()
        kind = str(info.get("kind") or "").strip()
        reason = "duplicate_of " + _strip_exam_prefix(target, exam_code)
        item = {
            "qid": qid,
            "exam": exam_code,
            "run": run_id,
            "queue": QUEUE_DUPLICATE,
            "hold_reasons": [reason],
            "question_kind": QUESTION_DUPLICATE,
            "question": "No action needed: this question is a "
                        "duplicate of %s." % target,
            "stem": "",
            "options": {},
            "marked_answer": None,
            "stored_key": None,
            "proposed_key": None,
            "question_type": "",
            "key_source": None,
            "pages": [],
            "image_paths": [],
            "source_url": None,
            "quote": None,
            "receipt_id": None,
            "receipt_sha256": None,
            "missing_fields": [],
            "ocr_best_guess": None,
            "coverage_percent": None,
            "ocr_overall_confidence": None,
            "duplicate_of": target,
            "duplicate_kind": kind,
            "has_fidelity_row": False,
            "needs_owner_action": False,
        }
        items.append(item)
    return items


def _load_out_of_scope(mapping_path, exam_code):
    """{qid: citation} for held_out_of_scope rows, or {}.

    ORDER-020 W3: the reviewed domain-mapping file names the
    questions the current guide excludes. Rows use the
    exam-prefixed key ("EXAM-q022"); the builder strips the
    prefix for lookups, so both the bare and the prefixed form
    are stored. A row with no citation still counts, with an
    empty citation.
    """
    if not mapping_path:
        return {}
    data = _load_json_or_none(mapping_path)
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("mappings", "rows", "mapping"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break
    out = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        qid = str(row.get("question_key") or row.get("id")
                  or row.get("question_id") or "").strip()
        if not qid:
            continue
        if str(row.get("status") or "").strip() != "held_out_of_scope" and \
                str(row.get("domain") or "").strip() != "held_out_of_scope":
            continue
        citation = str(row.get("citation") or "").strip()
        out[qid] = citation
        out[_strip_exam_prefix(qid, exam_code)] = citation
    return out


def _ocr_best_guess(split_item, ensemble):
    """Local OCR best guess for the item, free models only.

    Preference: the ensemble report text for the item's images,
    else the split ocr_table text, else null. Never a paid model.
    """
    if ensemble and isinstance(ensemble, dict):
        results = ensemble.get("results") or {}
        images = []
        if isinstance(split_item, dict):
            images = list(split_item.get("question_images") or []) + \
                list(split_item.get("answer_images") or [])
        texts = []
        for name in images:
            entry = results.get(name) or results.get(os.path.basename(name))
            if isinstance(entry, dict):
                text = str(entry.get("text") or "").strip()
                if text:
                    texts.append(text)
        if texts:
            return " ".join(texts)
    if isinstance(split_item, dict):
        table = split_item.get("ocr_table") or []
        cells = []
        for row in table:
            if isinstance(row, list):
                for cell in row:
                    if isinstance(cell, str) and cell.strip():
                        cells.append(cell.strip())
        if cells:
            return " ".join(cells)
    return None


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _is_real_png(path):
    """Check the file starts with the PNG magic bytes.

    The pack writes real binary PNGs, never base64 text. A file
    that fails this check is not a PNG and must not ship.
    """
    try:
        with open(path, "rb") as fh:
            return fh.read(8) == PNG_MAGIC
    except OSError:
        return False


def _copy_image(src, dest, max_width):
    """Copy an image to dest as PNG, at most max_width wide.

    Returns the dest file name, or None when the source is
    missing or unreadable. The written file is checked for the
    PNG magic bytes before it is accepted. Never modifies the
    source.
    """
    try:
        from PIL import Image
    except ImportError:
        return None
    if not src or not os.path.isfile(src):
        return None
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w > max_width:
                im = im.resize((max_width, int(h * max_width / w)),
                               Image.LANCZOS)
            im.save(dest, "PNG")
        if not _is_real_png(dest):
            dest.unlink(missing_ok=True)
            return None
        return dest.name
    except Exception:
        return None


def _receipt_map(receipts_dir, vendor):
    """{(url, norm_quote): (receipt_id, sha256)} for verified receipts.

    Reuses researched_keys._verified_receipt_keys, which only links a
    receipt that passes verify_saved_receipts (saved bytes hash,
    sha256, official host, quote in saved text). The receipt id is
    the .source.json file name without the .source.json suffix. The
    sha256 is read from the receipt record itself. Anything missing,
    unreadable or failing returns no entry, so the caller fails
    closed and the item lists the receipt as missing, never guessed.
    """
    out = {}
    if not receipts_dir or not vendor:
        return out
    try:
        import researched_keys as rk_mod
    except ImportError:
        return out
    try:
        verified = rk_mod._verified_receipt_keys(receipts_dir, vendor)
    except Exception:
        return out
    folder = Path(receipts_dir)
    for (url, norm_quote), name in (verified or {}).items():
        try:
            record = json.loads((folder / name).read_text(encoding="utf-8"))
        except Exception:
            continue
        if not isinstance(record, dict):
            continue
        sha = record.get("sha256")
        if not isinstance(sha, str) or not sha:
            continue
        receipt_id = str(name)
        if receipt_id.endswith(".source.json"):
            receipt_id = receipt_id[: -len(".source.json")]
        out[(url, norm_quote)] = (receipt_id, sha)
    return out


def _source_fields(overlay_row, receipt_map, grade_receipts=False):
    """Source URL, quote, receipt id and sha256 for one item.

    The overlay row is the only source of the URL and quote. The
    receipt is linked only when a verified saved receipt matches
    that exact URL and quote (ORDER-012 item 3, p039: case and
    spacing tolerant). A field that is missing is listed in
    missing_fields and returned as None, never guessed. The receipt
    fields are listed as missing only when receipt grading was
    asked for (a receipts dir and a vendor were given); without
    them the builder never attempted the lookup, so their absence
    is not a finding.
    """
    sources = []
    if isinstance(overlay_row, dict):
        sources = overlay_row.get("sources") or []
    first = sources[0] if sources and isinstance(sources[0], dict) else {}
    url = str(first.get("url") or "").strip() or None
    quote = str(first.get("quote") or "").strip() or None
    receipt_id = None
    receipt_sha = None
    if url and quote and receipt_map:
        norm = None
        try:
            import researched_keys as rk_mod
            norm = rk_mod._normalize_quote(quote)
        except Exception:
            norm = None
        if norm is not None:
            hit = receipt_map.get((url, norm))
            if hit:
                receipt_id, receipt_sha = hit
    missing = []
    if not url:
        missing.append("source_url")
    if not quote:
        missing.append("quote")
    if grade_receipts and not receipt_id:
        missing.append("receipt_id")
    if grade_receipts and not receipt_sha:
        missing.append("receipt_sha256")
    return {
        "source_url": url,
        "quote": quote,
        "receipt_id": receipt_id,
        "receipt_sha256": receipt_sha,
        "missing_fields": missing,
    }


def _load_json_or_none(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _copy_item_images(split_item, media_dir, images_dir, qid,
                      max_images, max_width):
    """Copy up to max_images page images for one item as PNG.

    Returns the list of relative image paths written. A missing
    image is skipped, not fatal. The source media is never modified.
    """
    image_names = []
    sources = []
    for name in list(split_item.get("question_images") or []) + \
            list(split_item.get("answer_images") or []):
        sources.append(name)
        if len(sources) >= max_images:
            break
    for i, name in enumerate(sources):
        src = media_dir / os.path.basename(str(name))
        if not src.is_file():
            # The media dir may hold the image under its full name.
            src = media_dir / str(name)
        dest = images_dir / ("%s-%d.png" % (qid, i + 1))
        made = _copy_image(src, dest, max_width)
        if made:
            image_names.append("images/" + made)
    return image_names


def _strip_exam_prefix(site_key, exam_code):
    """The site file keys a question EXAMCODE-q001; the pack uses q001."""
    key = str(site_key or "").strip()
    prefix = (exam_code or "").strip() + "-"
    if prefix and key.startswith(prefix):
        return key[len(prefix):]
    return key


def _site_questions(site_doc, exam_code):
    """{qid: question} from the exported site file, keyed by split qid."""
    out = {}
    if not isinstance(site_doc, dict):
        return out
    for q in site_doc.get("questions") or []:
        if not isinstance(q, dict):
            continue
        qid = _strip_exam_prefix(q.get("question_key"), exam_code)
        if qid:
            out[qid] = q
    return out


def _overlay_records(root, exam_code, researched_keys_path):
    """{qid: overlay row} for accepted researched keys, or {}.

    The overlay is only the source of the researched key's URL,
    quote and confidence. Which items are in the queue is decided
    by the export and the fidelity report, never by this file alone.
    """
    try:
        import researched_keys as rk_mod
    except ImportError:
        return {}
    try:
        return rk_mod.load_researched_keys(root, exam_code,
                                           explicit=researched_keys_path)
    except Exception:
        return {}


def _rejected_keys(root, exam_code):
    """{qid: [key values]} the owner already rejected, or {}.

    p042 (ORDER-013A Defect B item 4): the owner's no remembers
    WHICH key was rejected. The applier records it in the
    owner-corrections row (researched_key) for a confirm answer
    with owner_decision rejected. Both corrections locations are
    read: review/owner-corrections.json under the workspace root
    and exams/<CODE>/review/owner-corrections.json. A key that
    equals a remembered rejected key for the same item is never
    offered again; a different key is offered. No key values are
    written anywhere else; this map lives only in this call.
    """
    out = {}
    if not root:
        return out
    root = Path(root)
    candidates = [
        root / "review" / "owner-corrections.json",
        root / "exams" / str(exam_code or "") / "review"
        / "owner-corrections.json",
    ]
    for path in candidates:
        try:
            if not path.is_file():
                continue
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        rows = (data or {}).get("corrections") or []
        for row in rows:
            if not isinstance(row, dict):
                continue
            if not row.get("confirm"):
                continue
            if str(row.get("owner_decision") or "") != "rejected":
                continue
            qid = str(row.get("question_key") or "").strip()
            vals = row.get("researched_key")
            if not qid or not isinstance(vals, list) or not vals:
                continue
            out[qid] = [str(v).strip().lower() for v in vals]
    return out


def _confirm_key_values(qid, site_q, overlay_row, visual_rows):
    """The researched key values in row order, or None.

    The site file is the real export, so its answer_key decides the
    values, ordered by the visual rows. Without a site file the
    overlay row's key list is used. Without either, the key is
    missing, never guessed.
    """
    answer = (site_q or {}).get("answer") or {}
    site_key = answer.get("answer_key") if isinstance(answer, dict) else None
    if isinstance(site_key, dict) and site_key:
        order = [str(r.get("id")) for r in (visual_rows or [])
                 if isinstance(r, dict) and r.get("id")]
        for rid in sorted(str(k) for k in site_key):
            if rid not in order:
                order.append(rid)
        vals = [str(site_key[rid]).strip().lower() for rid in order
                if rid in site_key]
        if vals:
            return vals, order
    if isinstance(overlay_row, dict):
        vals = [str(v).strip().lower()
                for v in (overlay_row.get("key") or [])]
        if vals:
            order = [str(r.get("id")) for r in (visual_rows or [])
                     if isinstance(r, dict) and r.get("id")]
            return vals, order
    return None, []


def build_confirm_items(fidelity_rows, split, site_doc, visual_draft,
                        overlay, exam_code, run_id, media_dir, images_dir,
                        max_images, max_width, rejected_keys=None,
                        receipt_map=None, grade_receipts=False,
                        ready_flags=None):
    """One confirm item per exported researched_unverified question.

    The list comes from the real export and fidelity output: a row
    whose status is exported and whose researched flag is true. A
    researched_official row is not in the queue, and a held row is
    not either (it already has its own review item). The site file
    decides the status: only answer.status researched_unverified
    enters the queue. Without the site file the status cannot be
    known, so no confirm item is built. Each entry carries the
    researched key, the source URL, the exact source quote, the
    receipt id and sha256 when a verified saved receipt supports
    that source, and the yes/no confirm question. A field that is
    missing is listed in missing_fields and shown as missing, never
    filled by guessing.
    """
    site_qs = _site_questions(site_doc, exam_code)
    items = []
    for row in fidelity_rows:
        if not isinstance(row, dict):
            continue
        if row.get("status") != "exported":
            continue
        if not row.get("researched"):
            continue
        qid = str(row.get("question_key") or row.get("qid") or "").strip()
        if not qid:
            continue
        # The site questions are keyed bare ("q001"); the fidelity
        # row keys the question with the exam prefix ("EXAM-q001").
        site_q = site_qs.get(_strip_exam_prefix(qid, exam_code)) or {}
        # Only researched_unverified enters the queue. A
        # researched_official item has the same fidelity flag, so
        # the site file status is the decider.
        site_answer = site_q.get("answer") if isinstance(site_q, dict) else None
        if not isinstance(site_answer, dict) or \
                site_answer.get("status") != "researched_unverified":
            continue
        split_item = {}
        if isinstance(split, dict):
            # The fidelity row keys the question with the exam
            # prefix ("EXAM-q001"); the split keys it bare ("q001").
            split_item = split.get(_strip_exam_prefix(qid, exam_code)) or {}
        visual_item = {}
        if isinstance(visual_draft, dict):
            visual_item = visual_draft.get(
                _strip_exam_prefix(qid, exam_code)) or {}
        visual_rows = list(visual_item.get("rows") or [])
        overlay_row = (overlay or {}).get(
            _strip_exam_prefix(qid, exam_code)) or {}
        vals, order = _confirm_key_values(qid, site_q, overlay_row,
                                          visual_rows)
        # p042 (ORDER-013A Defect B item 4): never offer a key the
        # owner already rejected for this item. A different key for
        # the same item is offered again; only the exact remembered
        # key is skipped.
        remembered = (rejected_keys or {}).get(qid)
        if remembered and vals is not None and \
                [str(v).strip().lower() for v in vals] == remembered:
            continue
        key_rows = []
        for rid in order:
            text = ""
            for r in visual_rows:
                if isinstance(r, dict) and str(r.get("id")) == rid:
                    text = str(r.get("text") or "")
                    break
            key_rows.append({"id": rid, "text": text})
        sources = []
        if isinstance(overlay_row, dict):
            sources = overlay_row.get("sources") or []
        first_source = sources[0] if sources and isinstance(sources[0], dict) else {}
        source_url = str(first_source.get("url") or "").strip() or None
        quote = str(first_source.get("quote") or "").strip() or None
        confidence = str(overlay_row.get("confidence") or "").strip() or None
        src = _source_fields(overlay_row, receipt_map,
                             grade_receipts=grade_receipts)
        # _source_fields already lists source_url, quote and (when
        # grading was asked for) receipt_id and receipt_sha256 when
        # missing; the researched key is this function's own field.
        ordered = ["researched_key", "source_url", "quote",
                   "receipt_id", "receipt_sha256"]
        missing = [m for m in ordered
                   if (m == "researched_key" and vals is None)
                   or m in src["missing_fields"]]
        item = {
            "qid": qid,
            "exam": exam_code,
            "run": run_id,
            "queue": QUEUE_CONFIRM,
            "question_kind": QUESTION_CONFIRM_RESEARCHED_KEY,
            "question": QUESTION_TEXT[QUESTION_CONFIRM_RESEARCHED_KEY],
            "stem": _stem_text(split_item.get("stem")),
            "options": _options_dict(split_item.get("options")),
            "pages": list(split_item.get("pages") or []),
            "image_paths": _copy_item_images(
                split_item, media_dir, images_dir, qid,
                max_images, max_width),
            "question_type": str(site_q.get("type") or
                                 overlay_row.get("type") or ""),
            "researched_key": vals,
            "key_rows": key_rows,
            "source_url": source_url,
            "quote": quote,
            "receipt_id": src["receipt_id"],
            "receipt_sha256": src["receipt_sha256"],
            "confidence": confidence,
            "missing_fields": missing,
            "coverage_percent": row.get("coverage_percent"),
            "ocr_overall_confidence": row.get("ocr_overall_confidence"),
        }
        # t436u: a confirm item the sidecar names carries its flag,
        # reason and confidence too, so the owner sees it as a
        # flagged ready item, not as an unflagged confirm. A sidecar
        # that does not name it adds nothing.
        flag_entry = _flag_entry_for(
            ready_flags, qid, exam_code)
        if flag_entry is not None:
            item["ready_flagged"] = True
            item["flags"] = list(flag_entry["flags"])
            item["flag_reason"] = flag_entry["flag_reason"]
            item["confidence_pct"] = flag_entry["confidence_pct"]
            item["confidence_source"] = flag_entry["confidence_source"]
            item["answer_status"] = flag_entry["answer_status"]
        items.append(item)
    return items


def _load_calc_module():
    """The review confidence calculator, from this scripts dir."""
    try:
        import calc_review_confidence as mod
        return mod
    except ImportError:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import calc_review_confidence as mod
        return mod


def _default_confidence_config():
    return (Path(__file__).resolve().parent.parent
            / "config" / "review_confidence.yaml")


def _load_evidence_sets(ai_suggestions_dir):
    """{qid: evidence set} from a dir of one JSON file per qid.

    The file stem is the qid it belongs to, for example
    2V0-21.23-q033.json or q033.json. A file that is not valid
    JSON, or not an object, fails loudly: a bad evidence set is
    a builder input fault, not a missing suggestion.
    """
    out = {}
    if not ai_suggestions_dir:
        return out
    folder = Path(ai_suggestions_dir)
    if not folder.is_dir():
        raise ValueError(
            "ai-suggestions dir %s is not a directory" % folder)
    for path in sorted(folder.glob("*.json")):
        try:
            with open(path, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception as exc:
            raise ValueError(
                "ai-suggestions file %s is not valid JSON: %s"
                % (path, exc))
        if not isinstance(data, dict):
            raise ValueError(
                "ai-suggestions file %s is not a JSON object" % path)
        out[path.stem] = data
    return out


def _evidence_for_qid(evidence_sets, qid, bare_qid):
    if not evidence_sets:
        return None
    for key in (qid, bare_qid):
        if key and key in evidence_sets:
            return evidence_sets[key]
    return None


def attach_ai_suggestion(item, evidence_set, config,
                         known_receipt_ids=None):
    """Attach the ai_suggestion block to one pack item.

    Calls the confidence calculator and sets only
    item["ai_suggestion"]. It never reads or writes
    item["stored_key"], item["marked_answer"], or any other
    field: the stored key is set once from the split, before
    this runs, and nothing after it touches that field.

    The evidence set must name the same stored key as the item
    (or the same researched key for a confirm item, which has
    no stored_key field). A mismatch fails loudly: the evidence
    belongs to another item.

    When known_receipt_ids is given (the verified receipt ids
    from _receipt_map), an option whose receipt_id does not
    resolve in it is marked unsure and the reason is recorded
    on the option; the builder never invents a receipt. When
    it is None the check is skipped: no receipts dir was given,
    so no lookup was attempted.

    A validation failure raises loudly: a bad evidence set is a
    builder input fault, not a missing suggestion. Returns the
    attached block.
    """
    mod = _load_calc_module()
    evidence = copy.deepcopy(evidence_set)
    stored = item.get("stored_key")
    if stored:
        if str(evidence.get("stored_key") or "") != str(stored):
            raise mod.ValidationError(
                "evidence stored_key %r does not match item stored_key "
                "%r for %s" % (evidence.get("stored_key"), stored,
                               item.get("qid")))
    elif isinstance(item.get("researched_key"), list) \
            and item.get("researched_key"):
        joined = "".join(str(v).strip().upper()
                         for v in item["researched_key"])
        if str(evidence.get("stored_key") or "") != joined:
            raise mod.ValidationError(
                "evidence stored_key %r does not match item "
                "researched_key %r for %s"
                % (evidence.get("stored_key"), joined, item.get("qid")))
    if known_receipt_ids is not None:
        downgraded = False
        for option in evidence.get("options") or []:
            receipt_id = option.get("receipt_id")
            if receipt_id is not None \
                    and receipt_id not in known_receipt_ids:
                option["verdict"] = "unsure"
                option["class"] = "partial"
                option["receipt_id"] = None
                option["version_mismatch"] = False
                option["inference"] = False
                option["conflicting"] = False
                option["reason"] = (
                    str(option.get("reason") or "").strip()
                    + " [receipt %s did not resolve in the verified "
                      "receipts dir]" % receipt_id)
                downgraded = True
        if downgraded:
            # The evidence band text may describe a stronger band
            # than the downgraded options support, so drop it and
            # let the calculator use the config band description.
            evidence.pop("band_text", None)
    block = mod.calculate(evidence, config)
    item["ai_suggestion"] = block
    return block


def _load_cross_exam_report(explicit, run_dir, exam_code, root=None):
    """The cross-exam duplicates report dict, or None.

    An explicit path wins, then cross_exam_duplicates.json in
    the run dir, then in the run dir's parent, then in the exam
    dir under the workspace root. A missing or unreadable report
    means no cross-exam cards: the pack builds without them,
    never fails. The report is the only source of the pairs.
    """
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    run_dir = Path(run_dir)
    candidates.append(run_dir / "cross_exam_duplicates.json")
    candidates.append(run_dir.parent / "cross_exam_duplicates.json")
    if root:
        candidates.append(Path(root) / "exams" / str(exam_code or "")
                          / "cross_exam_duplicates.json")
    for path in candidates:
        data = _load_json_or_none(path)
        if isinstance(data, dict):
            return data
    return None


def _cross_exam_decisions(root, pairs):
    """{fingerprint: decision row} for the pairs, or {}.

    Reads the owner-corrections files of every exam in the
    pairs, so a decision recorded from either exam's pack is
    found. A missing cross_exam_decisions module means no
    decisions are read: the pairs still list, undecided.
    """
    try:
        import cross_exam_decisions as ced
    except ImportError:
        return {}
    codes = []
    for pair in pairs or []:
        for code in (pair.get("exam_a"), pair.get("exam_b")):
            code = str(code or "").strip()
            if code and code not in codes:
                codes.append(code)
    files = ced.find_decision_files(root, codes)
    return ced.load_decisions(files)


def build_cross_exam_items(report, exam_code, run_id, split,
                           decisions):
    """One pick-one item per cross-exam pair touching this exam.

    Returns (items, manifest_entries). The item qid names the
    pair: "<exam>-<question>-vs-<other exam>", so one question
    colliding with two exams gets two items, never one file
    overwriting another. The item carries this exam's stem,
    options and marked answer from the split, so the owner can
    judge it, plus the pair, the choices, and the decision and
    status. A pair with no decision is awaiting_decision and
    holds nothing: flag only. A decided pair shows the decision
    and the kept and dropped questions. No item here is a held
    item and none is counted as held.
    """
    try:
        import cross_exam_decisions as ced
    except ImportError:
        return [], []
    pairs = ced.pairs_from_report(report)
    items = []
    entries = []
    for pair in pairs:
        exam_a = str(pair.get("exam_a") or "").strip()
        exam_b = str(pair.get("exam_b") or "").strip()
        question_a = str(pair.get("question_a") or "").strip()
        question_b = str(pair.get("question_b") or "").strip()
        if exam_code == exam_a:
            this_q, other_exam, other_q = question_a, exam_b, question_b
        elif exam_code == exam_b:
            this_q, other_exam, other_q = question_b, exam_a, question_a
        else:
            continue
        qid = "%s-%s-vs-%s" % (exam_code, this_q, other_exam)
        split_item = {}
        if isinstance(split, dict):
            split_item = split.get(this_q) or {}
        status, decision = ced.pair_status(pair, decisions)
        item = {
            "qid": qid,
            "exam": exam_code,
            "run": run_id,
            "queue": QUEUE_CROSS_EXAM,
            "question_kind": QUESTION_PICK_ONE_CROSS_EXAM,
            "question": QUESTION_TEXT[QUESTION_PICK_ONE_CROSS_EXAM],
            "stem": _stem_text(split_item.get("stem")),
            "options": _options_dict(split_item.get("options")),
            "marked_answer": str(split_item.get("answer_raw") or "").strip() or None,
            "pages": list(split_item.get("pages") or []),
            "exam_a": exam_a,
            "exam_b": exam_b,
            "question_a": question_a,
            "question_b": question_b,
            "match_type": str(pair.get("match_type") or ""),
            "score": pair.get("score"),
            "fingerprint": str(pair.get("fingerprint") or ""),
            "cert": str(pair.get("cert") or ""),
            "pick_one_choices": ced.pick_one_choices(pair),
            "status": status,
            "decision": None,
            "missing_fields": [],
        }
        if decision is not None:
            item["decision"] = str(decision.get("cross_exam_decision") or "")
            item["keep_exam"] = str(decision.get("keep_exam") or "") or None
            item["keep_question"] = str(decision.get("keep_question") or "") or None
            item["drop_exam"] = str(decision.get("drop_exam") or "") or None
            item["drop_question"] = str(decision.get("drop_question") or "") or None
            item["decided_at"] = str(decision.get("corrected_at") or "") or None
        items.append(item)
        entries.append({"qid": qid, "queue": QUEUE_CROSS_EXAM,
                        "question_kind": QUESTION_PICK_ONE_CROSS_EXAM,
                        "status": status,
                        "decision": item["decision"]})
    return items, entries


def build_pack(run_dir, exam_code, run_id, out_dir,
               fidelity_report=None, split_path=None,
               ensemble_report=None, media_dir=None,
               max_images=MAX_IMAGES_DEFAULT,
               max_width=MAX_WIDTH_DEFAULT,
               site_file=None, visual_draft_path=None,
               researched_keys_path=None, root=None,
               receipts_dir=None, vendor=None,
               mapping_path=None, confirm_item_paths=None,
               dedupe_held_path=None, ai_suggestions_dir=None,
               confidence_config=None, ready_flags_path=None,
               cross_exam_report_path=None):
    """Build the review pack. Returns the manifest dict."""
    run_dir = Path(run_dir)
    out_dir = Path(out_dir)
    split_path = Path(split_path) if split_path else \
        run_dir / "extracted" / "split.json"
    fidelity_path = Path(fidelity_report) if fidelity_report else \
        run_dir / "export" / "fidelity.json"
    media_dir = Path(media_dir) if media_dir else run_dir / "media" / "src"
    ensemble = None
    if ensemble_report:
        try:
            ensemble = _load_json(ensemble_report)
        except Exception:
            ensemble = None
    split = _load_json(split_path)
    fidelity = _load_json(fidelity_path)
    rows = []
    if isinstance(fidelity, dict):
        rows = fidelity.get("items") or []
    elif isinstance(fidelity, list):
        rows = fidelity
    held = [r for r in rows
            if isinstance(r, dict) and r.get("status") != "exported"]
    # The confirm queue reads the real export and the visual draft.
    # The site file holds the exported key; the visual draft holds
    # the row order and row text; the overlay holds the source URL,
    # the quote and the confidence. Every one of them is optional:
    # a missing field is reported on the entry, never guessed.
    site_path = Path(site_file) if site_file else \
        run_dir / ("%s.site-format.v2.json" % exam_code)
    site_doc = _load_json_or_none(site_path)
    visual_path = Path(visual_draft_path) if visual_draft_path else \
        run_dir / "extracted" / "visual_draft.json"
    visual_draft = _load_json_or_none(visual_path)
    if root is None:
        parents = run_dir.parents
        root = str(parents[1]) if len(parents) > 1 else None
    overlay = _overlay_records(root, exam_code, researched_keys_path)
    grade_receipts = bool(receipts_dir and vendor)
    receipt_map = _receipt_map(receipts_dir, vendor) if grade_receipts else {}
    # ORDER-022 Z7: AI suggestions, one evidence-set JSON per qid.
    # An item with no evidence set gets no ai_suggestion field at
    # all (missing, not guessed). A staged confirm item copied
    # verbatim below keeps its own block as filed.
    evidence_sets = _load_evidence_sets(ai_suggestions_dir)
    suggestion_config = None
    config_path = (Path(confidence_config)
                   if confidence_config
                   else _default_confidence_config())
    if evidence_sets:
        suggestion_config = _load_calc_module().load_config(config_path)
    # ORDER-026 P14: the owner queue threshold comes from the same
    # config file as the Z7 rubric. It is read even when there are
    # no evidence sets, so the manifest always records it.
    owner_queue_threshold = load_owner_queue_threshold(config_path)
    known_receipt_ids = None
    if grade_receipts:
        known_receipt_ids = {rid for (rid, _sha)
                             in receipt_map.values()}
    # ORDER-027 t436u: the ready-flags sidecar names the held items
    # that are ready with a flag. A sidecar that does not name an
    # item means it is unflagged: no flag is invented.
    ready_flags = _find_ready_flags(run_dir, exam_code, root,
                                    ready_flags_path)
    # ORDER-020 W3: the reviewed domain-mapping file names the
    # questions the current guide excludes. They route to the
    # research queue, never the owner queue.
    out_of_scope = _load_out_of_scope(mapping_path, exam_code)
    items_dir = out_dir / "items"
    images_dir = out_dir / "images"
    items_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)
    manifest_items = []
    owner_count = 0
    research_count = 0
    flagged_count = 0
    flagged_items = []
    # ORDER-026 P14: {qid: Z7 confidence_pct} for every item that
    # got an ai_suggestion, and the batch summary (spot review)
    # entries for owner-routed items at or above the threshold.
    confidences = {}
    batch_summary = []
    for row in held:
        qid = str(row.get("question_key") or row.get("qid") or "").strip()
        if not qid:
            continue
        # The fidelity row keys the question with the exam prefix
        # ("EXAM-q001"); the split, the overlay and the visual draft
        # key it bare ("q001"). Look every one of them up by the
        # bare key, or the item ships with empty stem and options.
        skey = _strip_exam_prefix(qid, exam_code)
        split_item = {}
        if isinstance(split, dict):
            split_item = split.get(skey) or {}
        overlay_row = (overlay or {}).get(skey) or {}
        reasons = _hold_reasons(row)
        # ORDER-020 W3: an out-of-scope item shows the current
        # ruling, not the stored reason: a 0.2.65 run wrote
        # domain_unmapped before the ruling, and the pack is built
        # from the current mapping file.
        citation = None
        if skey in out_of_scope:
            citation = out_of_scope.get(skey) or ""
            reasons = ["held_out_of_scope; " + (
                citation or "out of scope per the current guide")]
        question_kind = choose_question(reasons)
        # t436u: a sidecar-named item is ready with a flag, not
        # held. It goes to the flagged-ready queue, never to the
        # owner or research queue as a held item, and it is never
        # counted as held. A sidecar that does not name it keeps
        # the routing above, including the out-of-scope rule.
        flag_entry = _flag_entry_for(ready_flags, qid, exam_code)
        if flag_entry is not None:
            queue = QUEUE_FLAGGED_READY
        else:
            queue = route_queue(split_item, row, question_kind,
                                out_of_scope)
        options = _options_dict(split_item.get("options"))
        stem = _stem_text(split_item.get("stem"))
        answer_raw = str(split_item.get("answer_raw") or "").strip()
        pages = list(split_item.get("pages") or [])
        # The proposed key, when a researched-keys overlay row
        # exists for the item. No row means no proposed key, never
        # a guessed one.
        proposed_key = None
        if isinstance(overlay_row, dict):
            vals = [str(v).strip().lower()
                    for v in (overlay_row.get("key") or [])]
            if vals:
                proposed_key = vals
        src = _source_fields(overlay_row, receipt_map,
                             grade_receipts=grade_receipts)
        # Copy up to max_images page images (question then answer).
        image_names = _copy_item_images(
            split_item, media_dir, images_dir, qid,
            max_images, max_width)
        item = {
            "qid": qid,
            "exam": exam_code,
            "run": run_id,
            "queue": queue,
            "hold_reasons": reasons,
            "question_kind": question_kind,
            "question": QUESTION_TEXT[question_kind],
            "stem": stem,
            "options": options,
            "marked_answer": answer_raw or None,
            "stored_key": answer_raw or None,
            "proposed_key": proposed_key,
            "question_type": str(row.get("type") or ""),
            "key_source": str(row.get("key_source") or "") or None,
            "pages": pages,
            "image_paths": image_names,
            "source_url": src["source_url"],
            "quote": src["quote"],
            "receipt_id": src["receipt_id"],
            "receipt_sha256": src["receipt_sha256"],
            "missing_fields": src["missing_fields"],
            "ocr_best_guess": _ocr_best_guess(split_item, ensemble),
            "coverage_percent": row.get("coverage_percent"),
            "ocr_overall_confidence": row.get("ocr_overall_confidence"),
        }
        if citation is not None:
            item["held_out_of_scope"] = True
            item["citation"] = citation or None
        if flag_entry is not None:
            item["ready_flagged"] = True
            item["flags"] = list(flag_entry["flags"])
            item["flag_reason"] = flag_entry["flag_reason"]
            item["confidence_pct"] = flag_entry["confidence_pct"]
            item["confidence_source"] = flag_entry["confidence_source"]
            item["answer_status"] = flag_entry["answer_status"]
        evidence = _evidence_for_qid(evidence_sets, qid, skey)
        if evidence is not None:
            attach_ai_suggestion(item, evidence, suggestion_config,
                                 known_receipt_ids)
        # ORDER-026 P14: the threshold gate runs after the
        # suggestion is attached, because only then is the
        # percentage known. An owner-routed item at or above the
        # threshold leaves the owner queue for the batch summary
        # (spot review). The stored key is never changed here:
        # only the queue field moves, and the item file is still
        # written, so the spot review has the item to look at.
        pct = _suggestion_confidence(item)
        if pct is not None:
            confidences[qid] = pct
        elif flag_entry is not None \
                and flag_entry.get("confidence_pct") is not None:
            # A flagged item with no ai_suggestion sorts by its
            # sidecar confidence, lowest first, like every item.
            confidences[qid] = flag_entry["confidence_pct"]
        if queue == "owner" and pct is not None \
                and pct >= owner_queue_threshold:
            queue = QUEUE_SPOT_REVIEW
            item["queue"] = QUEUE_SPOT_REVIEW
            batch_summary.append({"qid": qid, "confidence_pct": pct})
        if queue == "owner":
            owner_count += 1
        elif queue == "research":
            research_count += 1
        elif queue == QUEUE_FLAGGED_READY:
            flagged_count += 1
            flagged_items.append({
                "qid": qid,
                "flags": list(flag_entry["flags"]),
                "flag_reason": flag_entry["flag_reason"],
                "confidence_pct": flag_entry["confidence_pct"],
            })
        with open(items_dir / (qid + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        manifest_entry = {"qid": qid, "queue": queue,
                          "question_kind": question_kind}
        if flag_entry is not None:
            manifest_entry["flags"] = list(flag_entry["flags"])
            manifest_entry["confidence_pct"] = \
                flag_entry["confidence_pct"]
        manifest_items.append(manifest_entry)
    # The confirm queue (ORDER-013 option D): exported questions
    # whose key is researched_unverified. Held questions are not in
    # it, and researched_official questions are not either.
    # ORDER-021 X6: held duplicates have no fidelity row, so the
    # held loop above never saw them. Their record lives in
    # extracted/dedupe-held.json. Each one gets a pack item with
    # queue "duplicate": visible, held, no owner action. A
    # duplicate that already has a fidelity row already has its
    # own item above, and an exported question is not held, so
    # both are skipped.
    seen_qids = set()
    for row in rows:
        if isinstance(row, dict):
            seen_qids.add(str(row.get("question_key")
                              or row.get("qid") or "").strip())
    for entry in manifest_items:
        seen_qids.add(str(entry.get("qid") or "").strip())
    dedupe_path = Path(dedupe_held_path) if dedupe_held_path else \
        run_dir / "extracted" / "dedupe-held.json"
    dedupe = _load_dedupe_held(dedupe_path, exam_code)
    duplicate_items = build_duplicate_items(
        dedupe, exam_code, run_id, seen_qids)
    duplicate_count = 0
    for item in duplicate_items:
        with open(items_dir / (item["qid"] + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        manifest_items.append({"qid": item["qid"],
                               "queue": QUEUE_DUPLICATE,
                               "question_kind": QUESTION_DUPLICATE})
        duplicate_count += 1
    # t436u: the held count is the held items that are NOT flagged
    # ready. A flagged item is in manifest_items with queue
    # flagged_ready, but it is never counted as held.
    held_count = len([m for m in manifest_items
                      if m.get("queue") != QUEUE_FLAGGED_READY])
    confirm_items = build_confirm_items(
        rows, split, site_doc, visual_draft, overlay,
        exam_code, run_id, media_dir, images_dir,
        max_images, max_width,
        rejected_keys=_rejected_keys(root, exam_code),
        receipt_map=receipt_map, grade_receipts=grade_receipts,
        ready_flags=ready_flags)
    for item in confirm_items:
        evidence = _evidence_for_qid(
            evidence_sets, str(item.get("qid") or ""),
            _strip_exam_prefix(str(item.get("qid") or ""), exam_code))
        if evidence is not None:
            attach_ai_suggestion(item, evidence, suggestion_config,
                                 known_receipt_ids)
        # ORDER-026 P14: record the percentage so the pack sort
        # below orders confirm items by confidence too. The
        # threshold gate does not apply here: the confirm queue
        # is a separate queue for exported items.
        pct = _suggestion_confidence(item)
        if pct is not None:
            confidences[str(item.get("qid") or "")] = pct
        with open(items_dir / (item["qid"] + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        confirm_entry = {"qid": item["qid"], "queue": QUEUE_CONFIRM,
                         "question_kind": QUESTION_CONFIRM_RESEARCHED_KEY}
        if item.get("ready_flagged"):
            confirm_entry["flags"] = list(item.get("flags") or [])
            confirm_entry["confidence_pct"] = item.get("confidence_pct")
        manifest_items.append(confirm_entry)
    # ORDER-028 item A (P10): the cross-exam pick-one cards. One
    # item per pair touching this exam, listing the pair, its
    # decision and its status. A pair with no decision is
    # awaiting_decision and holds nothing: flag only. These items
    # are written after held_count is computed above, so they are
    # never counted as held. The report is optional: without it
    # the pack builds exactly as before.
    cross_exam_items: list[dict] = []
    cross_exam_entries: list[dict] = []
    cross_report = _load_cross_exam_report(
        cross_exam_report_path, run_dir, exam_code, root)
    if cross_report is not None:
        try:
            import cross_exam_decisions as _ced
        except ImportError:
            _ced = None
        pairs = _ced.pairs_from_report(cross_report) if _ced else []
        decisions = _cross_exam_decisions(root, pairs)
        cross_exam_items, cross_exam_entries = build_cross_exam_items(
            cross_report, exam_code, run_id, split, decisions)
    for item in cross_exam_items:
        with open(items_dir / (item["qid"] + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
    manifest_items.extend(cross_exam_entries)
    # ORDER-020 W3: staged confirm items (for example a reviewed
    # read of an exhibit image, kept as a confirm item for the
    # owner). Each file is copied verbatim into items/ under the
    # same basename: the owner record is never rewritten. A file
    # that is not a dict, has no qid, or is not a confirm item is
    # skipped. A staged file never overwrites a built item.
    staged_confirms = []
    for path in confirm_item_paths or []:
        data = _load_json_or_none(path)
        if not isinstance(data, dict):
            print("WARNING: confirm item %s is not a JSON object; skipped"
                  % path)
            continue
        if str(data.get("queue") or "") != QUEUE_CONFIRM:
            print("WARNING: confirm item %s has queue %r, not confirm; skipped"
                  % (path, data.get("queue")))
            continue
        qid = str(data.get("qid") or "").strip()
        if not qid:
            print("WARNING: confirm item %s names no qid; skipped" % path)
            continue
        dest = items_dir / (qid + ".json")
        if dest.is_file():
            print("WARNING: confirm item %s would overwrite %s; skipped"
                  % (path, dest))
            continue
        with open(dest, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        staged_confirms.append(data)
        manifest_items.append({"qid": qid, "queue": QUEUE_CONFIRM,
                               "question_kind": str(
                                   data.get("question_kind") or "")})
    # ORDER-026 P14: the pack is sorted by Z7 confidence, lowest
    # first, before the manifest is written. Items with no
    # percentage keep their relative order at the end. The batch
    # summary sorts the same way.
    manifest_items = sort_pack_items(manifest_items, confidences)
    batch_summary.sort(key=lambda entry: entry["confidence_pct"])
    manifest = {
        "exam": exam_code,
        "run": run_id,
        "held": held_count,
        "owner_queue": owner_count,
        "research_queue": research_count,
        "duplicate_queue": duplicate_count,
        "confirm_queue": len(confirm_items) + len(staged_confirms),
        "flagged_ready": flagged_count,
        "flagged_items": flagged_items,
        "cross_exam_queue": len(cross_exam_items),
        "cross_exam_items": cross_exam_entries,
        "owner_queue_threshold": owner_queue_threshold,
        "batch_summary": batch_summary,
        "items": manifest_items,
    }
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True,
                    help="Run directory (holds extracted/, export/, media/)")
    ap.add_argument("--exam-code", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out-dir", required=True,
                    help="Output directory, review/<run>")
    ap.add_argument("--fidelity-report", default=None)
    ap.add_argument("--split", default=None)
    ap.add_argument("--ensemble-report", default=None)
    ap.add_argument("--media-dir", default=None)
    ap.add_argument("--max-images", type=int, default=MAX_IMAGES_DEFAULT)
    ap.add_argument("--max-width", type=int, default=MAX_WIDTH_DEFAULT)
    ap.add_argument("--site-file", default=None,
                    help="Exported site file (default "
                         "<run-dir>/<exam>.site-format.v2.json)")
    ap.add_argument("--visual-draft", default=None,
                    help="visual_draft.json (default "
                         "<run-dir>/extracted/visual_draft.json)")
    ap.add_argument("--researched-keys", default=None,
                    help="researched-keys.json overlay path")
    ap.add_argument("--receipts-dir", default=None,
                    help="Directory of saved official receipts "
                         "(*.source.json plus saved content); links "
                         "the receipt id and sha256 to an item whose "
                         "overlay source matches a verified receipt")
    ap.add_argument("--vendor", default=None,
                    help="Vendor key for the official-host list "
                         "used to grade receipts (for example acme)")
    ap.add_argument("--root", default=None,
                    help="Workspace root holding the researched-keys "
                         "overlay (default: parent of the run dir's "
                         "parent)")
    ap.add_argument("--mapping", default=None,
                    help="Reviewed domain-mapping file naming the "
                         "held_out_of_scope questions (default: none)")
    ap.add_argument("--dedupe-held", default=None,
                    help="Duplicate holds file (default "
                         "<run-dir>/extracted/dedupe-held.json); "
                         "a held duplicate has no fidelity row, so "
                         "without this file it gets no pack item")
    ap.add_argument("--confirm-item", dest="confirm_item", action="append",
                    default=None,
                    help="A staged confirm item file to copy verbatim "
                         "into the pack (repeatable; the owner record "
                         "is never rewritten)")
    ap.add_argument("--ai-suggestions", default=None,
                    help="Directory of AI evidence-set JSON files, one "
                         "per qid (ORDER-022 Z7); a pack item with a "
                         "matching file gets an ai_suggestion block, "
                         "an item with none gets no such field")
    ap.add_argument("--confidence-config", default=None,
                    help="Review confidence rubric config (default "
                         "config/review_confidence.yaml)")
    ap.add_argument("--ready-flags", default=None,
                    help="Ready-flags sidecar JSON (default: "
                    "exams/<exam>/review/ready-flags-<exam>.json "
                    "under the workspace root or the run dir); "
                    "a sidecar-named held item is shown as flagged "
                    "ready, not held")
    ap.add_argument("--cross-exam-report", default=None,
                    help="Cross-exam duplicates report JSON (default: "
                    "cross_exam_duplicates.json in the run dir, its "
                    "parent, or exams/<exam>/ under the root); "
                    "each pair touching this exam gets one pick-one "
                    "card listing the pair, its decision and status")
    args = ap.parse_args(argv)
    manifest = build_pack(
        args.run_dir, args.exam_code, args.run_id, args.out_dir,
        fidelity_report=args.fidelity_report, split_path=args.split,
        ensemble_report=args.ensemble_report, media_dir=args.media_dir,
        max_images=args.max_images, max_width=args.max_width,
        site_file=args.site_file, visual_draft_path=args.visual_draft,
        researched_keys_path=args.researched_keys, root=args.root,
        receipts_dir=args.receipts_dir, vendor=args.vendor,
        mapping_path=args.mapping,
        dedupe_held_path=args.dedupe_held,
        confirm_item_paths=args.confirm_item,
        ai_suggestions_dir=args.ai_suggestions,
        confidence_config=args.confidence_config,
        ready_flags_path=args.ready_flags,
        cross_exam_report_path=args.cross_exam_report)
    print(json.dumps({"held": manifest["held"],
                      "owner_queue": manifest["owner_queue"],
                      "research_queue": manifest["research_queue"],
                      "duplicate_queue": manifest["duplicate_queue"],
                      "confirm_queue": manifest["confirm_queue"],
                      "flagged_ready": manifest["flagged_ready"],
                      "cross_exam_queue": manifest["cross_exam_queue"],
                      "batch_summary": len(manifest["batch_summary"]),
                      "out": str(args.out_dir)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
