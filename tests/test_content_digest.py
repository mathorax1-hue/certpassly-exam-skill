"""Versioned per-question content digest (t114, ChatGPT section 10).

Fixtures are synthetic small questions. No real exam content.
"""

import hashlib
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from content_digest import (
    RECIPE_LEGACY_CISM,
    RECIPE_LEGACY_NSE4,
    RECIPE_V1,
    RECIPE_V2,
    content_digest,
    content_digest_nse4_b,
    read_sidecar_dir,
    text_of,
    verify_sidecar,
    verify_sidecar_set,
)


def _choice(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(qid, stem_text, choice_texts):
    return {
        "question_key": qid,
        "type": "single_choice",
        "learner": {
            "stem": _choice(stem_text),
            "choices": [_choice(text) for text in choice_texts],
        },
    }


def _matrix_question(qid):
    return {
        "question_key": qid,
        "type": "yes_no_matrix",
        "learner": {
            "stem": _choice("For each statement select Yes or No."),
            "interaction": {
                "matrix": {
                    "rows": [{"id": "r1", "text": "First statement."}],
                    "columns": [{"id": "yes", "text": "Yes"},
                                {"id": "no", "text": "No"}],
                },
            },
        },
    }


def test_text_of_joins_block_contents():
    blocks = [
        {"type": "paragraph",
         "content": [{"text": "first"}, {"text": "second"}]},
        {"type": "paragraph", "content": [{"text": "third"}]},
    ]
    assert text_of(blocks) == "first second third"


def test_v1_digest_is_definition_a():
    # Definition A: sha256 of newline-joined stem plus choice texts.
    question = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    recipe, digest = content_digest(question)
    assert recipe == RECIPE_V1
    expected = hashlib.sha256(
        "Pick one.\nAlpha\nBeta".encode("utf-8")).hexdigest()
    assert digest == expected


def test_v2_digest_covers_the_interaction():
    question = _matrix_question("T-q002")
    recipe, digest = content_digest(question)
    assert recipe == RECIPE_V2
    # An interaction-only edit changes the digest; the stem alone
    # does not determine it.
    edited = _matrix_question("T-q002")
    edited["learner"]["interaction"]["matrix"]["rows"][0]["text"] = (
        "A different statement.")
    _, edited_digest = content_digest(edited)
    assert edited_digest != digest
    # The stem alone is not the digest.
    stem_only = hashlib.sha256(
        "For each statement select Yes or No.".encode("utf-8")).hexdigest()
    assert digest != stem_only


def test_question_with_neither_choices_nor_interaction_fails():
    try:
        content_digest({"question_key": "T-q003",
                        "learner": {"stem": _choice("Stem only.")}})
    except ValueError as exc:
        assert "neither choices nor an interaction" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_verify_sidecar_valid_v1_passes():
    question = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    _, digest = content_digest(question)
    check = verify_sidecar(question, {
        "question_key": "T-q001", "content_hash": digest})
    assert check["ok"] is True
    assert check["recipe"] == RECIPE_V1
    assert check["reason"] is None


def test_verify_sidecar_wrong_id_fails_even_with_a_matching_hash():
    question = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    _, digest = content_digest(question)
    check = verify_sidecar(question, {
        "question_key": "T-q999", "content_hash": digest})
    assert check["ok"] is False
    assert "does not match" in check["reason"]


def test_verify_sidecar_changed_digest_fails():
    question = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    check = verify_sidecar(question, {
        "question_key": "T-q001", "content_hash": "0" * 64})
    assert check["ok"] is False
    assert "mismatch" in check["reason"]


def test_verify_sidecar_missing_hash_fails():
    question = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    check = verify_sidecar(question, {"question_key": "T-q001"})
    assert check["ok"] is False
    assert "no valid content_hash" in check["reason"]


def test_verify_sidecar_declared_recipe_must_match_the_question():
    question = _matrix_question("T-q002")
    _, digest = content_digest(question)
    check = verify_sidecar(question, {
        "question_key": "T-q002", "content_hash": digest,
        "content_hash_recipe": RECIPE_V1})
    assert check["ok"] is False
    assert "does not match" in check["reason"] or "needs" in check["reason"]


def test_verify_sidecar_legacy_cism_binding_passes():
    question = _question("CISM-q153", "Pick one.", ["Alpha", "Beta"])
    _, digest = content_digest(question)
    check = verify_sidecar(question, {
        "question_key": "CISM-q153",
        "content_hash": "a" * 64,
        "content_hash_recipe": RECIPE_LEGACY_CISM,
        "bound_source_digest": digest})
    assert check["ok"] is True
    assert check["recipe"] == RECIPE_LEGACY_CISM


def test_verify_sidecar_legacy_cism_rebinds_when_content_changes():
    # The stored hash is kept, but the site content changed, so
    # the recorded binding no longer matches: fail, rebind needed.
    question = _question("CISM-q153", "Pick one.", ["Alpha", "Beta"])
    _, digest = content_digest(question)
    changed = _question("CISM-q153", "Pick one.", ["Alpha", "Gamma"])
    check = verify_sidecar(changed, {
        "question_key": "CISM-q153",
        "content_hash": "a" * 64,
        "content_hash_recipe": RECIPE_LEGACY_CISM,
        "bound_source_digest": digest})
    assert check["ok"] is False
    assert "must be rebound" in check["reason"]


def test_verify_sidecar_legacy_cism_without_binding_fails():
    question = _question("CISM-q153", "Pick one.", ["Alpha", "Beta"])
    check = verify_sidecar(question, {
        "question_key": "CISM-q153",
        "content_hash": "a" * 64,
        "content_hash_recipe": RECIPE_LEGACY_CISM})
    assert check["ok"] is False
    assert "bound_source_digest" in check["reason"]


def test_verify_sidecar_legacy_nse4_passes_and_tamper_fails():
    record = {
        "question_key": "NSE4-q001",
        "body": "Choose the best answer.",
        "correct_options": ["A"],
        "wrong_options": ["B", "C"],
        "official_quotes": ["The guide says A."],
    }
    digest = content_digest_nse4_b(record)
    question = _question("NSE4-q001", "Choose the best answer.", ["A"])
    good = dict(record)
    good["content_hash"] = digest
    good["content_hash_recipe"] = RECIPE_LEGACY_NSE4
    assert verify_sidecar(question, good)["ok"] is True
    tampered = dict(good)
    tampered["body"] = "Choose another answer."
    check = verify_sidecar(question, tampered)
    assert check["ok"] is False
    assert "mismatch" in check["reason"]


def test_verify_sidecar_set_missing_and_unexpected_fail():
    q1 = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    q2 = _question("T-q002", "Pick two.", ["Alpha", "Beta"])
    _, digest1 = content_digest(q1)
    result = verify_sidecar_set(
        {"T-q001", "T-q002"},
        {"T-q001": q1, "T-q002": q2},
        {"T-q001": {"question_key": "T-q001", "content_hash": digest1},
         "T-q009": {"question_key": "T-q009", "content_hash": "b" * 64}})
    assert result["pass"] is False
    assert result["missing"] == ["T-q002"]
    assert result["unexpected"] == ["T-q009"]
    assert result["verified"] == ["T-q001"]
    assert len(result["failures"]) == 2


def test_verify_sidecar_set_all_valid_passes():
    q1 = _question("T-q001", "Pick one.", ["Alpha", "Beta"])
    q2 = _matrix_question("T-q002")
    _, d1 = content_digest(q1)
    _, d2 = content_digest(q2)
    result = verify_sidecar_set(
        {"T-q001", "T-q002"},
        {"T-q001": q1, "T-q002": q2},
        {"T-q001": {"question_key": "T-q001", "content_hash": d1},
         "T-q002": {"question_key": "T-q002", "content_hash": d2}})
    assert result["pass"] is True
    assert result["total"] == 2
    assert result["verified"] == ["T-q001", "T-q002"]


def test_read_sidecar_dir_rejects_wrong_key_and_bad_json(tmp_path):
    good = tmp_path / "T-q001.json"
    good.write_text(json.dumps(
        {"question_key": "T-q001", "content_hash": "c" * 64}),
        encoding="utf-8")
    wrong = tmp_path / "T-q002.json"
    wrong.write_text(json.dumps(
        {"question_key": "T-q999", "content_hash": "c" * 64}),
        encoding="utf-8")
    broken = tmp_path / "T-q003.json"
    broken.write_text("{not json", encoding="utf-8")
    sidecars, failures = read_sidecar_dir(tmp_path)
    assert set(sidecars) == {"T-q001"}
    assert len(failures) == 2
    assert any("T-q002" in f for f in failures)
    assert any("T-q003" in f for f in failures)
