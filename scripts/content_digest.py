"""Versioned per-question content digest (t114, ChatGPT section 10).

A sidecar (explanation record) is bound to its site question by a
content hash: the verifier recomputes the digest from the pinned
site question and compares it with the hash the sidecar declares.
A tally file (content_hash.json counts) is never trusted on its
own: the counts must match the recomputed per-ID results, and a
tally that claims a clean total while a sidecar is missing or
mismatched fails.

Recipes (all SHA-256, hex):
- content-hash-v1 ("Definition A", the pilot method): the
  newline-joined stem text plus choice texts from the site file
  question, where each text is the space-joined "text" values of
  the block contents. Source: the Phase B1 pilot finish script
  order029/track-b-phase-b1/work/verify_explanations.py,
  function content_hash(). Verified on 10 December 2026: it
  reproduces 174 of the 180 stored CISM hashes and the pilot
  hashes.
- content-hash-v2: for non-choice questions (yes_no_matrix,
  inline_dropdown), which carry an interaction instead of
  choices: the newline-joined stem text plus the canonical JSON
  (sorted keys, compact separators) of the learner interaction
  object. This covers the 75 SC-900 matrix and dropdown items
  that Definition A cannot hash.
- content-hash-legacy-cism-repair: the six CISM items q149, q153,
  q159, q161, q163, q181, whose stored hashes Definition A does
  not reproduce (the MM-15 stem-and-choice extraction defect).
  Their stored values are kept, not recomputed, and are accepted
  only when the sidecar records bound_source_digest equal to the
  v1 digest of the current site question. When the site content
  changes, the binding breaks and the item must be rebound: the
  stored hash alone never passes.
- content-hash-legacy-nse4-b ("Definition B", NSE4 only): the
  SHA-256 of the canonical JSON of {question_key, body,
  correct_options, wrong_options, official_quotes} from the
  sidecar record itself. Verified 10 December 2026: it
  reproduces 34 of 34 stored NSE4 hashes. NSE4 is already
  complete and is not recomputed here.

A sidecar declares its recipe in content_hash_recipe; when it
declares none, the recipe is inferred from the site question
(choices -> v1, interaction -> v2). A declared recipe that does
not match the question shape fails. A question with neither
choices nor an interaction has no hashable learner content and
fails.

Nothing here reads files or the network; the driver loads the
sidecar bytes and passes them in. All fixtures are synthetic.
"""

import hashlib
import json

RECIPE_V1 = "content-hash-v1"
RECIPE_V2 = "content-hash-v2"
RECIPE_LEGACY_CISM = "content-hash-legacy-cism-repair"
RECIPE_LEGACY_NSE4 = "content-hash-legacy-nse4-b"

# The six CISM items whose stored hashes are kept, not recomputed.
LEGACY_CISM_IDS = (
    "CISM-q149", "CISM-q153", "CISM-q159",
    "CISM-q161", "CISM-q163", "CISM-q181",
)


def text_of(blocks):
    """Space-joined "text" values of the block contents (Definition A)."""
    parts = []
    for block in blocks or []:
        for item in block.get("content", []):
            if "text" in item:
                parts.append(item["text"])
    return " ".join(parts)


def _canonical_json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False)


def content_digest(question):
    """Return (recipe, hexdigest) for one site question.

    Choices -> v1 (Definition A). Interaction -> v2 (stem plus
    canonical interaction JSON). Neither -> ValueError.
    """
    learner = question.get("learner") or {}
    stem = text_of(learner.get("stem"))
    if "choices" in learner:
        choices = [text_of(choice) for choice in learner["choices"]]
        canon = "\n".join([stem] + choices)
        return RECIPE_V1, hashlib.sha256(canon.encode("utf-8")).hexdigest()
    if "interaction" in learner:
        canon = "\n".join([stem, _canonical_json(learner["interaction"])])
        return RECIPE_V2, hashlib.sha256(canon.encode("utf-8")).hexdigest()
    raise ValueError(
        "question %s has neither choices nor an interaction to hash"
        % question.get("question_key"))


def content_digest_nse4_b(record):
    """Definition B digest from a sidecar record's own fields."""
    fields = {
        "question_key": record.get("question_key"),
        "body": record.get("body"),
        "correct_options": record.get("correct_options"),
        "wrong_options": record.get("wrong_options"),
        "official_quotes": record.get("official_quotes"),
    }
    return hashlib.sha256(
        _canonical_json(fields).encode("utf-8")).hexdigest()


def verify_sidecar(question, sidecar):
    """Verify one sidecar against its pinned site question.

    Returns a dict with ok (bool), reason (str or None), recipe,
    expected and declared digests, and the question ID. The
    sidecar's question_key must equal the site question's ID
    exactly; a wrong ID fails even when the hash matches.
    """
    qid = question.get("question_key")
    result = {"question_id": qid, "ok": False, "reason": None,
              "recipe": None, "expected": None, "declared": None}
    if not isinstance(sidecar, dict):
        result["reason"] = "sidecar is not a JSON object"
        return result
    if sidecar.get("question_key") != qid:
        result["reason"] = (
            "sidecar question_key %r does not match the site question %r"
            % (sidecar.get("question_key"), qid))
        return result
    declared = sidecar.get("content_hash")
    result["declared"] = declared
    if not isinstance(declared, str) or len(declared) != 64:
        result["reason"] = "sidecar declares no valid content_hash"
        return result
    recipe = sidecar.get("content_hash_recipe")
    try:
        inferred, digest = content_digest(question)
    except (ValueError, TypeError, AttributeError) as exc:
        result["reason"] = "site question has no hashable content: %s" % exc
        return result
    if recipe is None:
        recipe = inferred
    result["recipe"] = recipe
    if recipe == RECIPE_LEGACY_CISM:
        bound = sidecar.get("bound_source_digest")
        if bound is None:
            result["reason"] = (
                "legacy CISM sidecar records no bound_source_digest; "
                "the stored hash cannot be bound to the site content")
            return result
        result["expected"] = bound
        if bound != digest:
            result["reason"] = (
                "legacy CISM binding broken: the site content changed "
                "(bound_source_digest %s, current v1 digest %s); "
                "the item must be rebound" % (bound, digest))
            return result
        result["ok"] = True
        return result
    if recipe == RECIPE_LEGACY_NSE4:
        expected = content_digest_nse4_b(sidecar)
        result["expected"] = expected
        if declared != expected:
            result["reason"] = (
                "legacy NSE4 digest mismatch: declared %s, recomputed %s"
                % (declared, expected))
            return result
        result["ok"] = True
        return result
    if recipe != inferred:
        result["reason"] = (
            "sidecar declares recipe %s but the site question needs %s"
            % (recipe, inferred))
        return result
    result["expected"] = digest
    if declared != digest:
        result["reason"] = (
            "content_hash mismatch: declared %s, recomputed %s"
            % (declared, digest))
        return result
    result["ok"] = True
    return result


def verify_sidecar_set(expected_ids, site_questions, sidecars):
    """Verify the sidecars for a set of explained question IDs.

    expected_ids: the explained IDs (exported minus pending).
    site_questions: {question ID: site question dict}.
    sidecars: {question ID: sidecar record dict}.
    Returns a dict with pass (bool), total, verified, missing,
    mismatched, unexpected (sidecars for held or unknown IDs),
    per-ID results, and failures (list of strings). A missing
    sidecar, a mismatched digest, a wrong ID, or a sidecar for a
    held or unknown question all fail.
    """
    failures = []
    results = {}
    missing = []
    mismatched = []
    unexpected = []
    verified = []
    for qid in sorted(expected_ids):
        sidecar = sidecars.get(qid)
        if sidecar is None:
            missing.append(qid)
            failures.append("missing sidecar for explained question %s" % qid)
            continue
        question = site_questions.get(qid)
        if question is None:
            mismatched.append(qid)
            failures.append(
                "explained question %s has a sidecar but no site question"
                % qid)
            continue
        check = verify_sidecar(question, sidecar)
        results[qid] = check
        if check["ok"]:
            verified.append(qid)
        else:
            mismatched.append(qid)
            failures.append("%s: %s" % (qid, check["reason"]))
    for qid in sorted(sidecars):
        if qid not in set(expected_ids):
            unexpected.append(qid)
            failures.append(
                "sidecar staged for a question that is not explained: %s"
                % qid)
    return {
        "pass": not failures,
        "total": len(expected_ids),
        "verified": verified,
        "missing": missing,
        "mismatched": mismatched,
        "unexpected": unexpected,
        "results": results,
        "failures": failures,
    }


def read_sidecar_dir(path):
    """Read <path>/<question_id>.json files. Returns (sidecars, failures).

    A file whose record question_key disagrees with its filename
    is a failure, not a silent rename. Malformed JSON is a
    failure. The directory itself may be absent: the caller
    decides whether that is a failure.
    """
    from pathlib import Path
    sidecars = {}
    failures = []
    root = Path(path)
    if not root.is_dir():
        return sidecars, failures
    for file_path in sorted(root.glob("*.json")):
        qid = file_path.stem
        try:
            record = json.loads(file_path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            failures.append("sidecar file %s is unreadable: %s"
                            % (file_path.name, exc))
            continue
        if not isinstance(record, dict) or record.get("question_key") != qid:
            failures.append(
                "sidecar file %s does not carry question_key %s"
                % (file_path.name, qid))
            continue
        sidecars[qid] = record
    return sidecars, failures
