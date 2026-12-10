#!/usr/bin/env python3
"""Write the ready-flags sidecar for owner rule t436u (skill 0.2.78).

Owner rule t436u: anything that can be verified in any way goes to
ready-exams with a clear flag, a reason and a confidence level, and
is not held. Only exact duplicates and items that cannot be built
at all stay held.

The v2 schema forbids new fields on the question
(additionalProperties false at the live pin), so the flag, the
reason and the confidence live in a sidecar file next to the ready
exam, never in the v2 question object:

    exams/<CODE>/review/ready-flags-<CODE>.json

One entry per flagged item:

    {"question_key": "<CODE>-qNNN",
     "flags": ["domain_unmapped"],
     "flag_reason": "<reason text from the audit table>",
     "confidence_pct": 62,
     "confidence_source": "z7",
     "reviewer_needed": true,
     "answer_status": "researched_unverified",
     "citation": "<official guide URL consulted, or empty>"}

An answer_count_mismatch entry carries four more fields
(ORDER-029 item 13, t435u): "pdf_answer" is the shipped PDF
key as option letters ("B", or "B D" for two letters), taken
from the site file and otherwise from the vendor bank, and ""
when no key is recorded; "researched_answer" is the researched
key from the researched-keys overlay ("B D"), and "" when no
complete overlay row exists; "researched_confidence" is the
confidence level recorded on that overlay row ("High"), and ""
when there is none; "researched_answer_absent" is true when no
complete overlay row exists, so Track B research can add the
researched answer later, and false when one is attached. The
citation on a mismatch entry is the first https source URL of
the overlay row. No researched answer, confidence or citation
is ever invented: a missing row reads as absent, never guessed.

The citation (ORDER-028 addendum A1 ruling 1) is the official
source URL behind the flag, for example the guide URL from the
domains file for a domain_unmapped item. It is carried through
merges unchanged when present, and is "" when no official source
URL is available; no URL is ever invented.

In the v2 file itself, only the existing fields are used:
answer.reviewer_needed true on every flagged item, and
answer.status researched_unverified or answer_not_found where the
key is the uncertain part. Nothing else. No new v2 field is added,
and question.tags is never used for flags.

Confidence rules (audit order C1, then C2, then C3, then C4):
  C1 Z7 pct (direct 90-97, inference 75-89, partial 50-74,
     pdf_only 30-49, cap 97, never 100).
  C2 answer-keys pct (high 90-97, medium 50-89, low below 50).
  C3 score_confidence score (0-100).
  C4 fallback: 50 when the item is verified by at least one
     independent check, 30 when the only verification is the PDF
     itself (the pdf_only band floor). Never 100.
The flag reason text says which source the confidence came from.

Classification (audit main table, 74 rows):
  34 reasons go to ready with a flag, 15 stay held, 2 are
  conditional (ready when the stated verification exists, else
  stay held), stem_collision is not a hold (both kept), exam
  level Template v1 rows stay held for Template v1 but do not
  affect v2 items, fact level rows keep the fact out while the
  question is judged on its own flag.
An unknown reason head fails closed to stay held: no flag name
is ever guessed.

Usage:
    python scripts/write_ready_flags.py --exam ACM-100
        [--site-file <site v2 json>] [--cannot-convert <json>]
        [--receipt-holds <receipt-holds.json>]
        [--style-report <explanation-style.json>]
        [--answer-keys-applied <answer-keys-applied.json>]
        [--publish-ready <publish-ready.json>]
        [--domain-mapping <domain-mapping.json>]
        [--researched-keys <researched-keys overlay json>]
        [--vendor <vendor name>] [--receipts-dir <dir>]
        [--evidence <evidence json>] [--merge]
        [--mark-site] [--output <ready-flags json>]
        [--questions <questions.json>] [--fidelity <fidelity.json>]

--questions is the vendor questions.json technical bank (ORDER-029
items 3 and 4): its records carry the stem and the bank type for
held items, which the ship-flagged decision needs. --fidelity is
the export fidelity.json (ORDER-029 item 7): an exported row that
carries a flag ships with that flag in the sidecar too.

--evidence is a JSON object mapping a question key to its
verification evidence: {"verified": true, "z7_pct": 62,
"keys_pct": 85, "score": 70, "pdf_only": false,
"has_researched_key": true, "text_only_verified": false,
"schema_non_content": false}. A fidelity reason that needs an
independent check (OCR, coverage, ensemble) ships flagged only
when the evidence for that item says verified; otherwise the
item stays held. --merge loads an existing sidecar at --output
and merges the new flags into it instead of replacing it.
--mark-site sets answer.reviewer_needed true in the site file,
in place, for every flagged item present in it.

Exit 0 when the sidecar was written (even with zero flagged
items), 2 on a usage error, 1 when the sidecar cannot be
written. A missing or unreadable optional input is skipped
with a printed note, never a failure: a missing input file is
a data gap, not a builder fault.

Synthetic fixtures only in tests. No real exam text, keys,
receipts or secrets.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

# t114 CX-01: the exact ID join lives in scripts/exact_id_join.py
# (the verifier branch owns it; this branch copies it unchanged).
# The guarded import fails closed: when the module is missing,
# a bare id with no explicit alias resolves nothing.
try:
    from exact_id_join import resolve_ids as _resolve_ids
except ImportError:
    _resolve_ids = None

try:
    import ship_flagged as _ship_flagged
except ImportError:
    _ship_flagged = None


def _load_researched_keys_module():
    """The skill researched_keys module, by file path.

    The name "researched_keys" is also a module in the upstream
    pipeline checkout, so a plain import can return the cached
    upstream module in a process that loaded it first. The skill
    module is loaded from its own file path instead, so the
    flag_entries helper below is always the skill one.
    """
    try:
        import researched_keys as _rk
        if hasattr(_rk, "flag_entries"):
            return _rk
    except ImportError:
        pass
    spec = importlib.util.spec_from_file_location(
        "skill_researched_keys", HERE / "researched_keys.py")
    if spec is None or spec.loader is None:
        return None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module

RULE = "t436u"
SIDECAR_VERSION = 1
MAX_CONFIDENCE = 97

# Confidence source names, in audit order C1, C2, C3, C4. Lower
# rank is a stronger source; a merge keeps the strongest.
SOURCE_RANK = {"z7": 0, "answer_keys": 1, "score_confidence": 2,
               "fallback": 3}

# The 34 ready-with-flag rows from the audit main table. Each row
# names the flag, the reason text, the confidence order, and
# whether the row ships only when an independent check confirms
# the item (needs_verification). A row that needs verification
# stays held when the evidence for the item does not confirm it.
# needs_key means the row ships with its own flag only when a
# researched or reviewed key exists; otherwise the item ships
# flagged answer_not_found instead, never with a guessed key.
# ORDER-029 item 5: reviewer_graded_type covers the vendor
# classifier reason "reviewer-graded type <type> is never
# auto-built from a PDF" (simulation_ui, lab_task, terminal_task,
# code_answer, audio_response, long_answer). Such an item is
# never auto-built, so it stays in the reviewer queue with this
# flag and its type in the flag detail, never silently held.
# ORDER-029 item 7: answer_count_mismatch no longer needs a
# researched key. The shipped key is the PDF key, the mismatch
# itself is what is flagged, and the flag reason carries the
# mismatch detail (stem count against key count) so the reviewer
# can settle whether the stem count or the key is right.
READY_FLAGS = {
    "domain_unmapped": {
        "flag": "domain_unmapped",
        "reason": ("Domain is not mapped to an official domain. "
                   "The question text, options and key are verified, "
                   "but no reviewed domain row names this question, "
                   "so the domain is unverified."),
        "confidence": ("z7", "answer_keys", "score_confidence",
                       "fallback"),
        "needs_verification": False, "needs_key": False},
    "held_out_of_scope": {
        "flag": "out_of_scope",
        "reason": ("Topic is excluded by the current official guide. "
                   "The question is verified, but it is outside the "
                   "current guide, so a reviewer must confirm it "
                   "belongs in the ready set."),
        "confidence": ("z7", "answer_keys", "score_confidence",
                       "fallback"),
        "needs_verification": False, "needs_key": False},
    "ocr_below_threshold": {
        "flag": "ocr_below_threshold",
        "reason": ("OCR confidence is below the fidelity bar. The "
                   "text was still confirmed by an independent check "
                   "(PDF text layer, ensemble majority, or a Musi "
                   "reviewed read), so the item ships flagged for "
                   "reviewer confirmation of the low confidence words."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "ocr_passes_disagree": {
        "flag": "ocr_passes_disagree",
        "reason": ("OCR passes disagree on the listed words. The "
                   "shipped text is the version confirmed by the "
                   "deciding check (PDF text layer, ensemble "
                   "majority, or Musi read), and the disagreement "
                   "is flagged for the reviewer."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "coverage_missing_words": {
        "flag": "coverage_missing_words",
        "reason": ("The shipped text is missing source words. The "
                   "stem, options and key were confirmed by an "
                   "independent check, so the item ships flagged "
                   "for the reviewer to check the missing words."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "coverage_extra_words": {
        "flag": "coverage_extra_words",
        "reason": ("The shipped text has extra words not in the "
                   "source. The stem, options and key were confirmed "
                   "by an independent check, so the item ships "
                   "flagged for the reviewer to check the extra words."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "key_not_certain": {
        "flag": "key_not_certain",
        "reason": ("The answer key is not certain from the PDF alone. "
                   "The shipped key is the researched or reviewed key, "
                   "and the reviewer must confirm it."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": True},
    "answer_count_mismatch": {
        "flag": "answer_count_mismatch",
        "reason": ("The stem says choose N but the shipped key has a "
                   "different count. The shipped key is the PDF key, "
                   "and the reviewer must settle whether the stem "
                   "count or the key is right. The flag detail names "
                   "the counts, so the reviewer can check them."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": False},
    "reviewer_graded_type": {
        "flag": "reviewer_graded",
        "reason": ("This is a reviewer-graded question type that is "
                   "never auto-built from a PDF. A human reviewer "
                   "must build and grade it; nothing was invented "
                   "or auto-scored. The flag detail names the type."),
        "confidence": ("fallback",),
        "needs_verification": False, "needs_key": False},
    "lab_task_reviewer_graded": {
        "flag": "lab_task_reviewer_graded",
        "reason": ("Hands-on lab task. No type rule matched it, so it "
                   "was held as cannot_convert, but the task text is "
                   "verified by a second read that agrees, and the "
                   "task names a concrete cluster action a reviewer "
                   "can run and check. It ships as type lab_task, "
                   "graded by a reviewer, with no machine key."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": True, "needs_key": False},
    "answer_marks_unreliable": {
        "flag": "answer_marks_unreliable",
        "reason": ("The answer marks in the image were not reliable "
                   "enough to set the key from the image alone. The "
                   "shipped key is the researched or reviewed key, "
                   "and the reviewer must confirm it."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": True},
    "answer_not_read_exactly": {
        "flag": "answer_not_read_exactly",
        "reason": ("The answer could not be read exactly from the PDF. "
                   "The shipped key is the researched or reviewed key, "
                   "and the reviewer must confirm it."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": True},
    "receipt_unverified": {
        "flag": "receipt_unverified",
        "reason": ("A receipt this item depends on failed verification. "
                   "The item itself is verified by another check, so "
                   "it ships flagged for the reviewer to fix or "
                   "replace the receipt."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": False},
    "fact_receipt_unverified": {
        "flag": "fact_receipt_unverified",
        "reason": ("A receipt this fact depends on failed verification. "
                   "The fact ships flagged in the ready set with its "
                   "receipt marked unverified, and the reviewer must "
                   "fix or replace the receipt."),
        "confidence": ("z7", "fallback"),
        "needs_verification": False, "needs_key": False},
    "explanation_style_failed": {
        "flag": "explanation_style_failed",
        "reason": ("The explanation fails the P18 style rules. The "
                   "question and key are verified; only the "
                   "explanation prose needs a rewrite, so the item "
                   "ships flagged for the writer."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "low_confidence": {
        "flag": "low_confidence",
        "reason": ("The per-question confidence score is below the bar. "
                   "The item is verified, so it ships flagged with its "
                   "score as the confidence level."),
        "confidence": ("score_confidence",),
        "needs_verification": False, "needs_key": False},
    "ocr_no_majority": {
        "flag": "ocr_no_majority",
        "reason": ("No ensemble majority agreed on the read. The "
                   "shipped text is the version confirmed by another "
                   "check (PDF text layer, Tesseract read, or Musi "
                   "read), and the lack of a majority is flagged."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "image_missing": {
        "flag": "image_missing",
        "reason": ("The ensemble image file was missing, so no ensemble "
                   "vote exists for this image. The shipped text is "
                   "confirmed by another check, and the missing vote "
                   "is flagged."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "ensemble_image_missing": {
        "flag": "ensemble_image_missing",
        "reason": ("The ensemble read names an image that is not in "
                   "the OCR record. The shipped text is confirmed by "
                   "another check, and the missing image link is flagged."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "ocr_time_budget": {
        "flag": "ocr_time_budget",
        "reason": ("The ensemble vote ran out of time, so no ensemble "
                   "read exists. The shipped text is confirmed by "
                   "another check, and the missing vote is flagged."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": True, "needs_key": False},
    "explanation_receipt_missing": {
        "flag": "explanation_receipt_missing",
        "reason": ("The explanation has no receipt, so its facts cannot "
                   "be checked against an official source. The question "
                   "and key are verified; only the explanation is "
                   "ungrounded, so the item ships flagged for the writer "
                   "to add a receipt."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "explanation_fact_mismatch": {
        "flag": "explanation_fact_mismatch",
        "reason": ("The explanation states a fact that contradicts its "
                   "receipt quote. The question and key are verified; "
                   "the explanation is wrong, so the item ships flagged "
                   "for the writer to correct the explanation. The flag "
                   "must never be read as a key problem."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "key_conflict": {
        "flag": "key_conflict",
        "reason": ("Two sources disagree on the key. The shipped key is "
                   "the one the researched record supports, and the "
                   "reviewer must settle the conflict."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": False},
    "answer_not_found": {
        "flag": "answer_not_found",
        "reason": ("No answer key was found. No key was invented. The "
                   "item ships with a null key, scoring excluded, and "
                   "reviewer_needed true, so a reviewer must supply "
                   "the key before publish."),
        "confidence": ("z7", "answer_keys", "fallback"),
        "needs_verification": False, "needs_key": False},
    "researched_unverified": {
        "flag": "researched_unverified",
        "reason": ("The researched key is not verified against official "
                   "vendor sources. The item ships with the researched "
                   "key, the citation, and reviewer_needed true."),
        "confidence": ("answer_keys", "z7"),
        "needs_verification": False, "needs_key": False},
    "invalid_researched_key": {
        "flag": "invalid_researched_key",
        "reason": ("The researched answer key is invalid: it names an "
                   "option letter with no matching option, or it is "
                   "not a clean letter list, so no key can be mapped "
                   "from it. The item ships with the owner key (the "
                   "PDF answer) recorded, or with a null key and "
                   "status answer_not_found when there is no owner "
                   "key. No key was invented or guessed, and the "
                   "reviewer must confirm the key before publish."),
        "confidence": ("z7", "fallback"),
        "needs_verification": False, "needs_key": False},
    "html_guard": {
        "flag": "html_guard",
        "reason": ("The question text contains markup-like text that the "
                   "v2 schema forbids as raw HTML. The text is not "
                   "edited automatically. The reviewer must check "
                   "whether it is real markup or a false positive and "
                   "clean it before publish."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "no_rubric": {
        "flag": "no_rubric",
        "reason": ("The question needs a human-graded rubric and none "
                   "exists. The question content is verified; the "
                   "grading rubric is missing, so the item ships "
                   "flagged for a rubric to be written before publish."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "no_topic": {
        "flag": "no_topic",
        "reason": ("No topic could be resolved for this question. The "
                   "question text, options and key are verified, but "
                   "the topic is missing, so the item ships flagged "
                   "for a reviewer to set the topic from the official "
                   "guide."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "no_explanation": {
        "flag": "no_explanation",
        "reason": ("The question has no explanation. The question and "
                   "key are verified; the explanation is missing, so "
                   "the item ships flagged for an explanation to be "
                   "written from official sources."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "short_explanation": {
        "flag": "short_explanation",
        "reason": ("The explanation is shorter than 50 characters and "
                   "does not explain the answer. The question and key "
                   "are verified, so the item ships flagged for the "
                   "explanation to be completed."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "no_references": {
        "flag": "no_references",
        "reason": ("The question has no references. The question and key "
                   "are verified, but no official source is cited, so "
                   "the item ships flagged for references to be added "
                   "from official sources."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "no_reviewer": {
        "flag": "no_reviewer",
        "reason": ("No human reviewer has reviewed this item. The "
                   "question and key are verified, but a reviewer must "
                   "be assigned before publish."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "ref_domain": {
        "flag": "ref_domain",
        "reason": ("A reference URL is not https or is not on an allowed "
                   "domain. The question and key are verified, but the "
                   "reference cannot be used as cited, so the item "
                   "ships flagged for the reference to be fixed or "
                   "replaced."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
    "topic_mismatch": {
        "flag": "topic_mismatch",
        "reason": ("The explanation record topic disagrees with the "
                   "mapped domain. The question and key are verified, "
                   "but the topic must be settled, so the item ships "
                   "flagged for a reviewer to pick the correct topic."),
        "confidence": ("z7", "score_confidence", "fallback"),
        "needs_verification": False, "needs_key": False},
}

# The 15 stay-held rows from the audit main table: exact
# duplicates (1 row) or items that cannot be built at all (14).
STAY_HELD = {
    "duplicate_of", "no_type_rule_matched", "type_rules_not_unique",
    "structure_hold", "held_source_pdf_page", "held_source_image",
    "source_unreadable",
    "question_not_in_site_file", "retired", "delivery_mode_held",
    "long_answer_not_publishable", "unknown_type",
    "type_not_publishable", "no_option_rows", "publication_held",
}

# The 2 conditional rows: ready when the stated verification
# exists, else stay held.
CONDITIONAL_FLAGS = {
    "key_shape_invalid": {
        "flag": "key_shape_invalid",
        "reason": ("The answer key shape does not fit the question "
                   "type. The item ships flagged only when a verified "
                   "key with a valid shape exists; otherwise it stays "
                   "held, because a malformed key cannot be imported."),
        "confidence": ("z7", "answer_keys", "fallback")},
    "schema_error_appended": {
        "flag": "schema_error",
        "reason": ("The built question fails the v2 or type schema. "
                   "The item ships flagged only when the failing part "
                   "is not the question content itself, for example a "
                   "relative media URL that is a deployment issue. A "
                   "content schema error stays held until verified "
                   "data fixes it."),
        "confidence": ("z7", "score_confidence", "fallback")},
}

# Exam level rows: Template v1 stays held, v2 items unaffected,
# plus the other exam level rows. Never an item flag.
EXAM_LEVEL = {
    "vendor_display_name_missing", "missing_official_exam_facts",
    "missing_vendor_slug", "missing_official_version_code",
    "missing_official_domain_weights", "derived_weights_failed",
    "no_official_exam_guide", "template_schema",
    "import_gate_failed", "exam_checks_failed",
    "no_official_domain_list",
}

# Fact level rows: the fact stays out, the question is judged on
# its own flag. Never an item flag by themselves.
FACT_LEVEL = {"fact_key_bad", "fact_unverified"}

# Template v1 left-out rows: Template v1 keeps its own importer
# shape. The v2 item is judged by its own hold reason, never by
# the left-out reason. The one exception is a missing or duplicate
# question key, where the v2 item stays held too.
TEMPLATE_V1_LEFT_OUT = {
    "type_not_in_lane_a", "missing_prompt_or_prompt_schema",
    "fewer_than_2_options_or_missing_option_text",
    "missing_answer_key_or_invalid_answer_shape",
    "missing_topic_template_v1", "missing_or_invalid_difficulty",
    "missing_explanation_or_too_short_template_v1",
    "missing_option_rationale_or_too_short",
    "no_valid_reference_or_missing_reference_title",
    "missing_question_key_or_duplicate_or_not_object",
}

# Queue-only reason keys (write_next_queue.py REASON_MAP). No
# export, gate or check script produces them as a hold reason.
# They map to the same flag as the hold reason they name, so a
# queue entry built from one is still classified. An unknown
# queue name is never guessed: it fails closed to stay held.
QUEUE_ALIASES = {
    "key_uncertain": "researched_unverified",
    "domain_uncertain": "domain_unmapped",
    "domain_mapping_uncertain": "domain_unmapped",
    "domain_research_missing": "domain_unmapped",
    "answer_key_to_verify": "answer_not_found",
    "explanation_missing": "no_explanation",
}

# Answer statuses ordered from most to least uncertain, so a
# merge of two sources keeps the status that needs the most
# review. Only statuses the v2 schema allows are listed.
_STATUS_ORDER = ("answer_not_found", "researched_unverified",
                 "researched_official", "owner_key")


def reason_head(reason):
    """The machine-readable head of a hold reason (before ';').

    Hold reasons in cannot-convert.json are composite strings;
    the head is the text before the first semicolon. A schema
    error appended as "; schema: <errors>" is split off the same
    way, and the head schema_error_appended is returned when the
    appended text is present, so the conditional row applies.
    Receipt reasons name the receipt after a colon
    ("receipt_unverified: <receipt_id>"); the flag name is the
    part before the colon when it is a known reason.
    """
    text = str(reason or "").strip()
    if "; schema: " in text:
        return "schema_error_appended"
    head = text.split(";", 1)[0].strip()
    if ":" in head:
        prefix = head.split(":", 1)[0].strip()
        if prefix in READY_FLAGS or prefix in STAY_HELD \
                or prefix in CONDITIONAL_FLAGS \
                or prefix in EXAM_LEVEL or prefix in FACT_LEVEL \
                or prefix in TEMPLATE_V1_LEFT_OUT:
            return prefix
    # ORDER-029 item 5: the vendor classifier holds a
    # reviewer-graded type with the sentence "reviewer-graded
    # type <type> is never auto-built from a PDF". The sentence
    # is the head, not a code, so it normalizes to the
    # reviewer_graded_type row; the type itself rides in the
    # flag detail, not in the head.
    if head.startswith("reviewer-graded type ") \
            and head.endswith(" is never auto-built from a PDF"):
        return "reviewer_graded_type"
    return head


def reason_detail(reason, flag):
    """Detail text for a flag, taken from the hold reason itself.

    For answer_count_mismatch the detail is the mismatch the
    fidelity gate recorded ("stem asks for 2 choices but the
    key has 1"), so the reviewer can check the counts. For
    reviewer_graded the detail names the type ("type
    simulation_ui"). Any other flag carries no derived detail.
    """
    text = str(reason or "").strip()
    first = text.split(";", 1)[0].strip()
    if flag == "answer_count_mismatch":
        if ":" in first:
            return first.split(":", 1)[1].strip()
        return ""
    if flag == "reviewer_graded":
        prefix = "reviewer-graded type "
        if first.startswith(prefix):
            rest = first[len(prefix):]
            typ = rest.split(" is never auto-built", 1)[0].strip()
            if typ:
                return "type " + typ
        return ""
    return ""


def classify(reason, verified=False, has_researched_key=False,
             text_only_verified=False, schema_non_content=False):
    """The t436u decision for one hold reason head.

    Returns {"decision", "flag", "flag_reason", "confidence",
    "needs_verification"}. decision is one of:
      ready: the item goes to ready-exams with the flag.
      held: the item stays held; no flag is ever guessed.
      not_a_hold: stem_collision; both questions are kept.
      exam_level: a Template v1 or other exam level row; the v2
        items are unaffected.
      fact_level: a fact row; the fact stays out, the question
        is judged on its own flag.
      template_v1: a Template v1 left-out row; the v2 item is
        judged by its own hold reason.
    verified says an independent check confirmed the item (PDF
    text layer, ensemble majority, Musi reviewed read, or a
    researched official key). has_researched_key says a
    researched or reviewed key exists for a key row. The
    held_source_image narrow exception needs
    text_only_verified: the type does not require learner.media,
    the stem and every option are in the PDF text layer, and the
    key is settled. schema_non_content says an appended schema
    error is a deployment issue, not question content. Every
    condition defaults to False, so the decision fails closed
    to stay held when the verification is not shown.
    """
    head = reason_head(reason)
    if head in QUEUE_ALIASES:
        head = QUEUE_ALIASES[head]
    if head == "stem_collision":
        return {"decision": "not_a_hold", "flag": "stem_collision",
                "flag_reason": ("Same stem as another question, but "
                                "different options or key, so both are "
                                "kept. Flag is optional and does not "
                                "change the confidence."),
                "confidence": (), "needs_verification": False}
    if head in EXAM_LEVEL:
        return {"decision": "exam_level", "flag": None,
                "flag_reason": None, "confidence": (),
                "needs_verification": False}
    if head in FACT_LEVEL:
        return {"decision": "fact_level", "flag": None,
                "flag_reason": None, "confidence": (),
                "needs_verification": False}
    if head in TEMPLATE_V1_LEFT_OUT:
        return {"decision": "template_v1", "flag": None,
                "flag_reason": None, "confidence": (),
                "needs_verification": False}
    if head in CONDITIONAL_FLAGS:
        row = CONDITIONAL_FLAGS[head]
        ok = bool(verified)
        if head == "schema_error_appended":
            ok = bool(verified and schema_non_content)
        if not ok:
            return {"decision": "held", "flag": None,
                    "flag_reason": None, "confidence": (),
                    "needs_verification": True}
        return {"decision": "ready", "flag": row["flag"],
                "flag_reason": row["reason"],
                "confidence": row["confidence"],
                "needs_verification": True}
    if head in READY_FLAGS:
        row = READY_FLAGS[head]
        if row["needs_verification"] and not verified:
            return {"decision": "held", "flag": None,
                    "flag_reason": None,
                    "confidence": row["confidence"],
                    "needs_verification": True}
        if row["needs_key"] and not has_researched_key:
            # No researched or reviewed key exists at all: the
            # item ships as answer_not_found instead, never with
            # a guessed key.
            fallback = READY_FLAGS["answer_not_found"]
            return {"decision": "ready", "flag": "answer_not_found",
                    "flag_reason": fallback["reason"],
                    "confidence": fallback["confidence"],
                    "needs_verification": False}
        return {"decision": "ready", "flag": row["flag"],
                "flag_reason": row["reason"],
                "confidence": row["confidence"],
                "needs_verification": row["needs_verification"]}
    if head == "held_source_image" and text_only_verified:
        # Narrow exception (audit open question 2): the text
        # alone plus a verified read fully verify the item.
        # The default, without that proof, is stay held.
        return {"decision": "ready", "flag": "exhibit_image_missing",
                "flag_reason": ("The exhibit image the question needs "
                                "is missing, but the text alone plus a "
                                "verified read fully verify the stem, "
                                "options and key, so the item ships "
                                "flagged for the reviewer to restore "
                                "the exhibit."),
                "confidence": ("fallback",),
                "needs_verification": True}
    # Stay-held rows, and any unknown head, fail closed to held.
    # An unknown reason must not default to a guessed flag.
    return {"decision": "held", "flag": None, "flag_reason": None,
            "confidence": (), "needs_verification": False}


def _clamp_pct(value):
    """A confidence pct as an int, capped at 97, never 100."""
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return None
    return min(max(pct, 0), MAX_CONFIDENCE)


def confidence_pct(z7_pct=None, keys_pct=None, score=None,
                   verified=False, pdf_only=False,
                   order=("z7", "answer_keys", "score_confidence",
                          "fallback")):
    """One confidence pct per item, by the audit order C1 to C4.

    Returns (pct, source). C1 is the Z7 pct, C2 the answer-keys
    pct, C3 the score_confidence score, C4 the fallback: 50 when
    the item is verified by at least one independent check, 30
    when the only verification is the PDF itself. The pct is
    capped at 97 and never reaches 100. answer_not_found uses
    the C4 floor of 30 when no C1 or C2 pct exists: only the PDF
    supports anything there.
    """
    values = {"z7": _clamp_pct(z7_pct),
              "answer_keys": _clamp_pct(keys_pct),
              "score_confidence": _clamp_pct(score)}
    for source in order:
        if source == "fallback":
            if pdf_only:
                return 30, "fallback"
            return (50, "fallback") if verified else (30, "fallback")
        pct = values.get(source)
        if pct is not None:
            return pct, source
    return (50, "fallback") if verified else (30, "fallback")


def _pick_status(statuses):
    """The most uncertain v2 answer.status among the given ones."""
    for status in _STATUS_ORDER:
        if status in statuses:
            return status
    for status in statuses:
        if status:
            return status
    return None


def build_entry(question_key, flag, flag_reason, pct, source,
                answer_status=None, citation=""):
    """One sidecar entry in the task shape.

    citation is the official source URL behind the flag, or ""
    when no official source URL is available. Only a non-empty
    https URL is stored; anything else becomes "". No URL is ever
    invented.
    """
    clean = str(citation or "").strip()
    if not clean.startswith("https://"):
        clean = ""
    return {"question_key": str(question_key),
            "flags": [flag],
            "flag_reason": str(flag_reason),
            "confidence_pct": int(pct),
            "confidence_source": str(source),
            "reviewer_needed": True,
            "answer_status": answer_status,
            "citation": clean}


def merge_entry(existing, new):
    """Merge a new flag into an existing sidecar entry.

    Flags union, reasons join (distinct, in order), and the
    confidence comes from the strongest source present (z7,
    then answer_keys, then score_confidence, then fallback).
    reviewer_needed stays true. answer_status keeps the most
    uncertain status of the two. citation keeps the existing
    official URL when one is present, else takes the new one;
    an empty citation never wipes a present one.
    """
    out = dict(existing)
    flags = list(existing.get("flags") or [])
    for flag in new.get("flags") or []:
        if flag not in flags:
            flags.append(flag)
    out["flags"] = flags
    reasons = []
    for reason in (existing.get("flag_reason") or "",
                   new.get("flag_reason") or ""):
        if reason and reason not in reasons:
            reasons.append(reason)
    out["flag_reason"] = "; ".join(reasons)
    old_rank = SOURCE_RANK.get(existing.get("confidence_source"),
                               len(SOURCE_RANK))
    new_rank = SOURCE_RANK.get(new.get("confidence_source"),
                               len(SOURCE_RANK))
    if new_rank < old_rank:
        out["confidence_pct"] = new.get("confidence_pct")
        out["confidence_source"] = new.get("confidence_source")
    # A citation survives a merge: the newest non-empty one wins,
    # an empty one keeps the old citation.
    new_citation = str(new.get("citation") or "").strip()
    if new_citation.startswith("https://"):
        out["citation"] = new_citation
    out["reviewer_needed"] = True
    # ORDER-029 item 13: the mismatch evidence travels with the
    # entry. A present value wins over an absent one, and a
    # present researched answer wins over an absent flag, so a
    # merge never wipes the PDF answer or the researched answer,
    # and never marks an attached answer absent.
    for field in ("pdf_answer", "researched_answer",
                  "researched_confidence"):
        old_value = str(existing.get(field) or "").strip()
        new_value = str(new.get(field) or "").strip()
        if new_value and not old_value:
            out[field] = new_value
        elif old_value:
            out[field] = old_value
    old_absent = existing.get("researched_answer_absent")
    new_absent = new.get("researched_answer_absent")
    if old_absent is False or new_absent is False:
        out["researched_answer_absent"] = False
    elif old_absent is True or new_absent is True:
        out["researched_answer_absent"] = True
    if not str(out.get("citation") or "").strip():
        # Only a non-empty https URL is stored; anything else
        # stays "" so the key is always present but never invented.
        out["citation"] = (new_citation
                           if new_citation.startswith("https://")
                           else "")
    out["answer_status"] = _pick_status(
        [existing.get("answer_status"), new.get("answer_status")])
    return out


def load_sidecar(path):
    """Sidecar entries by question key, or {} when absent or bad.

    Accepts the sidecar shape {"items": [...]} and a bare list.
    A missing or unreadable file reads as no flags, never a
    failure: a missing sidecar means no item is flagged.
    """
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if isinstance(data, dict):
        items = data.get("items") or []
    elif isinstance(data, list):
        items = data
    else:
        return {}
    out = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("question_key") or "").strip()
        if key:
            out[key] = entry
    return out


def flagged_keys(sidecar):
    """Question keys named in a loaded sidecar, or in a path."""
    if isinstance(sidecar, (str, Path)):
        sidecar = load_sidecar(sidecar)
    if not isinstance(sidecar, dict):
        return set()
    return {str(k) for k in sidecar if k}


def _resolve_mapping_key(mapping, question_key, aliases=None, exam=None):
    """The mapping value for a key, or None when ambiguous.

    t114 CX-01: the full-universe rule from
    scripts/exact_id_join.py, applied to researched-key joins.
    Exact match first. A bare suffix resolves only when it
    names exactly one key in the mapping: two keys sharing the
    suffix quarantine (None) instead of the first match winning
    silently. The legacy carrier still works: a full site id
    finds a bare overlay key, because the overlay is keyed by
    bare split keys. An explicit alias table resolves a bare id
    the same way resolve_ids does, against the mapping keys as
    the trusted universe.
    """
    if not isinstance(mapping, dict):
        return None
    value = mapping.get(question_key)
    if value is not None:
        return value
    key = str(question_key)
    if aliases and _resolve_ids is not None:
        resolved, _quarantined, _unknown = _resolve_ids(
            [key], set(mapping), aliases=aliases, exam=exam)
        if resolved:
            return mapping.get(resolved[0])
        return None
    bare = key.rsplit("-", 1)[-1]
    if bare and bare in mapping:
        return mapping.get(bare)
    matches = [k for k in mapping
               if str(k).rsplit("-", 1)[-1] == bare]
    if len(matches) == 1:
        return mapping.get(matches[0])
    return None


def flag_for_key(sidecar, question_key):
    """The sidecar entry for one question key, or None."""
    if isinstance(sidecar, (str, Path)):
        sidecar = load_sidecar(sidecar)
    if not isinstance(sidecar, dict):
        return None
    return _resolve_mapping_key(sidecar, question_key)


def _load_json(path, default):
    """Read a JSON file, returning default when missing or bad."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default
    return data


def _evidence_for(evidence, question_key):
    """The evidence record for one question key, exact then bare.

    t114 CX-01: a bare suffix resolves only when it names
    exactly one record; two records sharing the suffix return
    {} instead of the first match winning silently.
    """
    if not isinstance(evidence, dict):
        return {}
    entry = _resolve_mapping_key(evidence, question_key)
    return entry if isinstance(entry, dict) else {}


def _confidence_from(evidence, flag, order):
    """(pct, source) for one item from its evidence record."""
    if flag == "answer_not_found":
        # Only the PDF supports anything here: C1, else C2,
        # else the C4 floor of 30.
        return confidence_pct(
            z7_pct=evidence.get("z7_pct"),
            keys_pct=evidence.get("keys_pct"),
            verified=False, pdf_only=True,
            order=("z7", "answer_keys", "fallback"))
    if flag == "low_confidence":
        # The score itself is the confidence level.
        return confidence_pct(score=evidence.get("score"),
                              verified=True, order=("score_confidence",
                                                    "fallback"))
    if flag == "researched_unverified":
        return confidence_pct(
            keys_pct=evidence.get("keys_pct"),
            z7_pct=evidence.get("z7_pct"),
            verified=bool(evidence.get("verified")),
            pdf_only=bool(evidence.get("pdf_only")),
            order=("answer_keys", "z7", "fallback"))
    return confidence_pct(
        z7_pct=evidence.get("z7_pct"),
        keys_pct=evidence.get("keys_pct"),
        score=evidence.get("score"),
        verified=bool(evidence.get("verified")),
        pdf_only=bool(evidence.get("pdf_only")),
        order=order)


def _official_citation(url):
    """The official source URL as a citation, or "".

    A citation is a single https string from the record. A missing
    or non-https value reads as no citation, never an invented URL.
    The answer-keys record carries one citation URL; when a row has
    more sources, the first official URL is the citation."""
    text = str(url or "").strip()
    if text.startswith("https://"):
        return text
    return ""


def _answer_letters(answer_key):
    """Option letters for a site answer_key index list, or "".

    The v2 site file stores the shipped key as 0-based option
    indexes ([1] is B). The letters are the reviewer-readable
    form, joined with a space like the answer-keys report
    ("B D"). A missing, empty or unusable key reads as "", never
    a guessed letter: any value that is not an index or a single
    option letter fails the whole key closed.
    """
    if not isinstance(answer_key, list) or not answer_key:
        return ""
    letters = []
    for value in answer_key:
        if isinstance(value, bool):
            return ""
        if isinstance(value, int) and 0 <= value < 26:
            letters.append(chr(ord("A") + value))
        elif isinstance(value, str):
            text = value.strip().upper()
            if len(text) == 1 and text in "ABCDEFGH":
                letters.append(text)
            else:
                return ""
        else:
            return ""
    return " ".join(letters)


def _researched_lookup(researched_keys):
    """{question key: complete overlay row} from the overlay.

    Only complete rows count (researched_keys.is_complete): a row
    without the accepted status, a key that fits its type, or
    official sources with a URL and a quote is skipped, never
    guessed. A row whose module cannot be loaded fails closed to
    no rows. Keys are stored exact and bare ("q001"), so a PDF
    key and an exam-scoped key find the same row.
    """
    lookup = {}
    if not isinstance(researched_keys, dict):
        return lookup
    rows = researched_keys.get("keys") \
        or researched_keys.get("items") or []
    if not isinstance(rows, list):
        return lookup
    rk = _load_researched_keys_module()
    if rk is None or not hasattr(rk, "is_complete"):
        return lookup
    for row in rows:
        if not isinstance(row, dict):
            continue
        try:
            if not rk.is_complete(row):
                continue
        except Exception:
            continue
        key = str(row.get("question_key") or "").strip()
        if not key:
            continue
        lookup[key] = row
    # t114 CX-01: a bare entry is added only when its suffix is
    # unique among the full keys. The old first-wins rule let
    # one row stand for two questions sharing a suffix.
    suffix_counts = {}
    for key in lookup:
        bare = key.rsplit("-", 1)[-1]
        suffix_counts[bare] = suffix_counts.get(bare, 0) + 1
    for key in list(lookup):
        bare = key.rsplit("-", 1)[-1]
        if bare and suffix_counts.get(bare) == 1 \
                and bare not in lookup:
            lookup[bare] = lookup[key]
    return lookup


def _lookup_key(mapping, question_key):
    """The mapping value for a key, exact then bare, or None.

    t114 CX-01: a bare suffix resolves only when it names
    exactly one key; two keys sharing the suffix return None.
    """
    return _resolve_mapping_key(mapping, question_key)


def _row_answer(row):
    """The researched answer of an overlay row as letters, or "".

    The row key is a list of values (option letters for the
    letter types, yes/no for yes_no_matrix), joined with a space
    like the answer-keys report. A missing or empty key reads as
    "", never a guessed answer.
    """
    key = (row or {}).get("key")
    if not isinstance(key, list) or not key:
        return ""
    return " ".join(str(v or "").strip() for v in key).strip()


def _row_citation(row):
    """The first https source URL of an overlay row, or "".

    The row sources are the official citations recorded with the
    researched answer. Only a non-empty https URL is taken; no
    URL is ever invented.
    """
    for source in (row or {}).get("sources") or []:
        if not isinstance(source, dict):
            continue
        url = _official_citation(source.get("url"))
        if url:
            return url
    return ""


def _enrich_mismatch_entries(entries, site_answers, bank, overlay):
    """Attach the shipped evidence to answer_count_mismatch entries.

    ORDER-029 item 13 (t435u): a shipped mismatch item carries,
    in the sidecar, the flag, the reason, the PDF answer (the
    shipped PDF key from the site file, else the vendor bank),
    the researched answer with its confidence, and the official
    citation from the researched-keys overlay. When no complete
    overlay row exists for the item, the item still ships flagged
    with the PDF answer and the reason (t436u), and
    researched_answer_absent is true so Track B research can add
    the researched answer later. Nothing is invented: a missing
    PDF key reads as "", a missing researched answer reads as "".
    Only mismatch entries are touched; every other flag keeps
    exactly the fields it already had.
    """
    for key, entry in entries.items():
        if "answer_count_mismatch" not in (entry.get("flags") or []):
            continue
        pdf = _lookup_key(site_answers, key)
        if not pdf:
            record = _lookup_key(bank, key)
            if isinstance(record, dict):
                pdf = _answer_letters(record.get("answer_key"))
        entry["pdf_answer"] = pdf or ""
        row = _lookup_key(overlay, key)
        if row is None:
            entry["researched_answer"] = ""
            entry["researched_confidence"] = ""
            entry["researched_answer_absent"] = True
        else:
            entry["researched_answer"] = _row_answer(row)
            entry["researched_confidence"] = str(
                row.get("confidence") or "").strip()
            entry["researched_answer_absent"] = False
            citation = _row_citation(row)
            if citation and not str(entry.get("citation")
                                    or "").strip():
                entry["citation"] = citation


def _add(entries, question_key, flag, flag_reason, pct, source,
         answer_status=None, citation=""):
    """Add or merge one flag into the entries dict."""
    if not question_key or not flag:
        return
    new = build_entry(question_key, flag, flag_reason, pct, source,
                      answer_status, citation=citation)
    if question_key in entries:
        entries[question_key] = merge_entry(entries[question_key],
                                            new)
    else:
        entries[question_key] = new


def _classify_and_add(entries, question_key, reason, evidence,
                      answer_status=None, detail=""):
    """Classify one hold reason and add its flag when it ships.

    detail is appended to the flag reason (receipt id, failed
    rules, missing words) so the reviewer sees what is wrong.
    Returns True when a flag was added, False when the item
    stays held or the reason is not an item flag.
    """
    ev = _evidence_for(evidence, question_key)
    decision = classify(
        reason,
        verified=bool(ev.get("verified")),
        has_researched_key=bool(ev.get("has_researched_key")),
        text_only_verified=bool(ev.get("text_only_verified")),
        schema_non_content=bool(ev.get("schema_non_content")))
    if decision["decision"] != "ready":
        return False
    flag = decision["flag"]
    flag_reason = decision["flag_reason"] or ""
    if not detail:
        # ORDER-029 items 5 and 7: the flag reason carries the
        # detail from the hold reason itself, so the reviewer
        # sees the mismatch counts or the reviewer-graded type.
        detail = reason_detail(reason, flag)
    if detail:
        flag_reason = flag_reason + " Detail: " + str(detail)
    pct, source = _confidence_from(ev, flag, decision["confidence"])
    _add(entries, question_key, flag, flag_reason, pct, source,
         answer_status)
    return True


def _bank_lookup(questions):
    """{question_key: record} from the vendor questions bank.

    questions.json (the vendor technical bank) lists every item
    with its stem and bank type, including held items. The lookup
    is keyed by the stored key and by the bare key (the part
    after the last dash), so a PDF key and an exam-scoped key
    find the same record.
    """
    lookup = {}
    if isinstance(questions, dict):
        for rec in questions.get("questions") or []:
            if not isinstance(rec, dict):
                continue
            k = str(rec.get("question_key") or "").strip()
            if not k:
                continue
            lookup[k] = rec
            bare = k.rsplit("-", 1)[-1]
            if bare and bare not in lookup:
                lookup[bare] = rec
    return lookup


def build_sidecar(exam, site=None, cannot_convert=None,
                  receipt_holds=None, style_report=None,
                  answer_keys_applied=None, publish_ready=None,
                  domain_mapping=None,
                  researched_keys=None, evidence=None,
                  existing=None, overlay_vendor="",
                  overlay_receipts_dir=None, questions=None,
                  fidelity=None):
    """Build the sidecar dict for one exam from its run reports.

    site is the v2 file dict (or None); its answer.status per
    question is carried into the entries. cannot_convert is the
    export cannot-convert.json list. receipt_holds is the
    receipt-holds.json dict (t377u). style_report is the
    explanation-style.json dict (P18). answer_keys_applied is
    the answer-keys-applied.json dict (t416u/t418u).
    publish_ready is the publish-ready.json dict. domain_mapping
    is the map_exam_domains.py report (phase-reports /
    domain-mapping.json); its "flagged" list carries the
    domain_unmapped flags the mapper wrote in --flag-unmapped
    mode, with their reason, pct and source.
    researched_keys is the researched-keys overlay dict (rows under "keys" or
    "items"). evidence maps a question key to its verification
    evidence (see the module docstring). existing is a loaded
    sidecar dict to merge into. questions is the vendor
    questions.json bank dict; its records carry the stem and the
    bank type for held items, which the ship-flagged decision
    needs (ORDER-029 items 3 and 4). fidelity is the export
    fidelity.json dict; an exported row that carries a flag
    ships with that flag in the sidecar too (ORDER-029 item 7:
    an answer_count_mismatch item exports, so its flag reaches
    the sidecar through its fidelity row, not through
    cannot-convert.json). Returns the sidecar dict with "items"
    (sorted by question key) and "facts" (flagged facts from
    receipt holds, with no confidence number: a fact carries no
    pct, its receipt is marked unverified).
    """
    evidence = evidence or {}
    entries: dict = {}
    facts: list[dict] = []
    site_status: dict = {}
    site_answers: dict = {}
    bank = _bank_lookup(questions)
    if isinstance(site, dict):
        for q in site.get("questions") or []:
            if not isinstance(q, dict):
                continue
            key = str(q.get("question_key") or "").strip()
            if not key:
                continue
            answer = q.get("answer") or {}
            status = str(answer.get("status") or "").strip()
            if status:
                site_status[key] = status
                # A PDF key ("q001") and an exam-scoped key
                # ("CODE-q001") name the same item; the held
                # lists use the PDF key, so the bare key is
                # stored too and the lookup never misses.
                bare = key.rsplit("-", 1)[-1]
                if bare and bare not in site_status:
                    site_status[bare] = status
            # ORDER-029 item 13: the shipped PDF key as option
            # letters, for a mismatch entry. Stored exact and
            # bare, like the status above.
            letters = _answer_letters(answer.get("answer_key"))
            if letters:
                site_answers[key] = letters
                bare = key.rsplit("-", 1)[-1]
                if bare and bare not in site_answers:
                    site_answers[bare] = letters
    # Answer-keys applied report (t416u/t418u): a shipped
    # researched key carries its flag, reason and pct into the
    # same sidecar as every other flag. researched_official
    # (high confidence, official) carries no flag. Held rows
    # (source_unreadable and friends) stay held and are skipped.
    if isinstance(answer_keys_applied, dict):
        for item in answer_keys_applied.get("applied") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            status = str(item.get("answer_status") or "").strip()
            if status not in ("researched_unverified",
                              "answer_not_found"):
                continue
            if str(item.get("flag") or "").strip() \
                    == "invalid_researched_key":
                # ORDER-028 addendum A1 Ruling 2: an invalid
                # researched key ships flagged, not held. The
                # applier's own flag, reason and pct are kept
                # (the applier's pct is already the C4 floor: the
                # record pct does not apply to an invalid key),
                # and the citation is the record's official source
                # URL, or "" when the record has none.
                row = READY_FLAGS["invalid_researched_key"]
                reason = str(item.get("flag_reason") or "").strip() \
                    or row["reason"]
                pct = _clamp_pct(item.get("flag_confidence_pct"))
                source = str(item.get("flag_confidence_source")
                             or "").strip()
                if pct is None:
                    ev = _evidence_for(evidence, key)
                    pct, source = _confidence_from(
                        ev, "invalid_researched_key",
                        row["confidence"])
                _add(entries, key, "invalid_researched_key", reason,
                     pct, source or "fallback", status,
                     citation=_official_citation(
                         item.get("citation_url")))
                continue
            ev = dict(_evidence_for(evidence, key))
            if item.get("confidence_pct") is not None:
                ev.setdefault("keys_pct", item.get("confidence_pct"))
            flag = status
            row = READY_FLAGS[flag]
            pct, source = _confidence_from(ev, flag,
                                           row["confidence"])
            _add(entries, key, flag, row["reason"], pct, source,
                 status)
    # Domain-mapping report (ORDER-028 item B): the mapper in
    # --flag-unmapped mode lists its flagged items under
    # "flagged". The stage-1 rebuild reads the report, so the
    # mapper flags survive the rebuild instead of being wiped
    # with the old sidecar. The mapper's own reason, pct and
    # source are kept; a flagged entry without them falls back
    # to the audit row and the evidence for the item. The
    # mapper's citation (the official guide URL, ORDER-028
    # addendum A1 ruling 1) is carried through unchanged; when
    # the mapper entry has none, the citation is "".
    if isinstance(domain_mapping, dict):
        row = READY_FLAGS["domain_unmapped"]
        for item in domain_mapping.get("flagged") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            if "domain_unmapped" not in (item.get("flags") or []):
                continue
            reason = str(item.get("flag_reason") or "").strip() \
                or row["reason"]
            pct = _clamp_pct(item.get("confidence_pct"))
            source = str(item.get("confidence_source") or "").strip()
            if pct is None:
                ev = _evidence_for(evidence, key)
                pct, source = _confidence_from(
                    ev, "domain_unmapped", row["confidence"])
            _add(entries, key, "domain_unmapped", reason, pct,
                 source or "fallback",
                 str(item.get("answer_status") or "").strip()
                 or site_status.get(key),
                 citation=str(item.get("citation") or "").strip())
    # Fidelity flags (ORDER-029 item 7): an exported item whose
    # fidelity row carries a flag ships with that flag in the
    # sidecar too, so the ready set names it. The flag must be a
    # known READY_FLAGS row; an unknown flag is never guessed.
    # Held rows are skipped: their flag comes from the hold
    # reason in the cannot-convert loop below, not from the row.
    # A flag already added by the domain-mapping loop merges
    # instead of duplicating (merge_entry unions flags).
    if isinstance(fidelity, dict):
        for row in fidelity.get("items") or []:
            if not isinstance(row, dict):
                continue
            if str(row.get("status") or "") != "exported":
                continue
            key = str(row.get("question_key") or "").strip()
            if not key:
                continue
            for flag in row.get("flags") or []:
                flag = str(flag or "").strip()
                if flag not in READY_FLAGS:
                    continue
                flag_row = READY_FLAGS[flag]
                flag_reason = flag_row["reason"]
                detail = reason_detail(
                    str(row.get("reason") or ""), flag)
                if detail:
                    flag_reason = flag_reason + " Detail: " + detail
                ev = _evidence_for(evidence, key)
                if (flag == "lab_task_reviewer_graded"
                        and _ship_flagged is not None):
                    # t52u P1-5: the lab flag is the ship decision's
                    # flag, and its confidence is the decision's C4
                    # (50, c4_verified). The evidence map has no
                    # entry for a lab task (its verification is the
                    # second read in the fidelity row), so the
                    # generic evidence lookup would fall to (30,
                    # fallback) and understate it.
                    pct = _ship_flagged.C4_VERIFIED_PCT
                    source = _ship_flagged.C4_SOURCE
                else:
                    pct, source = _confidence_from(
                        ev, flag, flag_row["confidence"])
                _add(entries, key, flag, flag_reason, pct, source,
                     site_status.get(key))
    # Export holds (cannot-convert.json): the head decides.
    # A fidelity row ships only when the evidence confirms it.
    # ORDER-029 items 3 and 4: a verified held item ships
    # flagged through ship_flagged.decide(). The stem and the
    # bank type come from questions.json (the vendor technical
    # bank); the OCR agreement comes from the item's fidelity
    # record. A ship decision adds the sidecar entry and the
    # item is not also classified by its hold reason, so the
    # flag is not added twice.
    if isinstance(cannot_convert, list):
        for item in cannot_convert:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            reason = str(item.get("reason") or "")
            if _ship_flagged is not None:
                rec = bank.get(key) or {}
                fid = item.get("fidelity") or {}
                if not isinstance(fid, dict):
                    fid = {}
                ocr_conf = item.get("ocr_confidence")
                if ocr_conf is None:
                    ocr_conf = fid.get("ocr_overall_confidence")
                decision = _ship_flagged.decide({
                    "question_key": key,
                    "question_type": str(rec.get("question_type")
                                        or ""),
                    "hold_reason": reason,
                    "stem": str(rec.get("stem") or ""),
                    "ocr_confidence": ocr_conf,
                    "ocr_agree": bool(fid.get("ocr_agree")),
                    "text_layer_agree": False,
                })
                if decision.get("decision") == "ship":
                    entry = _ship_flagged.sidecar_entry(decision)
                    if entry is not None:
                        for flag in entry.get("flags") or []:
                            _add(entries, key, flag,
                                 entry["flag_reason"],
                                 entry["confidence_pct"],
                                 entry["confidence_source"],
                                 entry.get("answer_status"))
                        continue
            _classify_and_add(entries, key, reason, evidence,
                              site_status.get(key))
    # t52u P1-5: a lab_task question already in the site file is
    # itself the ship decision (only verified labs are emitted
    # into it), so it carries the reviewer flag directly. The
    # fidelity loop above is the primary path (an exported
    # fidelity row with the flag); this branch covers a missing
    # or stale fidelity row, so the flag cannot be lost between
    # emission and the sidecar. The confidence is the ship
    # decision's C4 (50, c4_verified), the same values the
    # cannot-convert loop writes. t69u B02: the flag merges
    # into an existing entry instead of skipping the lab. A
    # verified lab that already carries another flag (for
    # example domain_unmapped from the mapper) keeps that flag
    # and gains the reviewer flag; _add merges without
    # duplicating a flag.
    if isinstance(site, dict) and _ship_flagged is not None:
        lab_row = READY_FLAGS.get(_ship_flagged.LAB_TASK_FLAG)
        if lab_row is not None:
            for q in site.get("questions") or []:
                if not isinstance(q, dict):
                    continue
                key = str(q.get("question_key") or "").strip()
                if not key:
                    continue
                if str(q.get("type") or "") != _ship_flagged.LAB_TASK_TYPE:
                    continue
                answer = q.get("answer") or {}
                if not bool(answer.get("reviewer_needed")):
                    continue
                _add(entries, key, _ship_flagged.LAB_TASK_FLAG,
                     lab_row["reason"], _ship_flagged.C4_VERIFIED_PCT,
                     _ship_flagged.C4_SOURCE,
                     str(answer.get("status") or "").strip()
                     or site_status.get(key))
    # Receipt holds (t377u): the dependency rule stays (only
    # dependent items and facts), the outcome changes from held
    # to ready with flag. The reason strings stay exactly as
    # they are, because the flag name is the reason head.
    if isinstance(receipt_holds, dict):
        for item in receipt_holds.get("held_items") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            reason = str(item.get("reason") or "")
            rid = str(item.get("receipt_id") or "")
            _classify_and_add(entries, key, reason, evidence,
                              site_status.get(key),
                              detail=("receipt " + rid) if rid else "")
        for fact in receipt_holds.get("held_facts") or []:
            if not isinstance(fact, dict):
                continue
            fact_id = str(fact.get("fact_id") or "").strip()
            if not fact_id:
                continue
            rid = str(fact.get("receipt_id") or "")
            reason = READY_FLAGS["fact_receipt_unverified"]["reason"]
            if rid:
                reason = reason + " Detail: receipt " + rid
            facts.append({"fact_id": fact_id,
                          "flags": ["fact_receipt_unverified"],
                          "flag_reason": reason,
                          "reviewer_needed": True,
                          "receipt_id": rid or None})
    # Style failures (P18): flag, do not hold. The failed rules
    # go in the flag detail.
    if isinstance(style_report, dict):
        for item in style_report.get("failed") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            rules = ", ".join(str(r) for r in
                              (item.get("failed_rules") or []))
            _classify_and_add(
                entries, key, "explanation_style_failed", evidence,
                site_status.get(key),
                detail=("failed rules: " + rules) if rules else "")
    # Publish-ready report: every per-item reason that is a
    # ready-with-flag row becomes a flag. Reasons already
    # flagged by the checker (flagged_reasons) are read too.
    if isinstance(publish_ready, dict):
        for item in publish_ready.get("items") or []:
            if not isinstance(item, dict):
                continue
            key = str(item.get("question_key") or "").strip()
            if not key:
                continue
            reasons = list(item.get("reasons") or [])
            reasons.extend(item.get("flagged_reasons") or [])
            for reason in reasons:
                if not isinstance(reason, str):
                    continue
                _classify_and_add(entries, key, reason, evidence,
                                  site_status.get(key))
            status = str(item.get("answer_status") or "").strip()
            if status in ("researched_unverified",
                          "answer_not_found"):
                # The checker does not list the status itself as
                # a reason; the sidecar still carries the flag.
                _classify_and_add(entries, key, status, evidence,
                                  site_status.get(key) or status)
    # Researched-keys overlay: a row whose sources are not all
    # HTTPS official (or which has no supporting receipt when
    # graded) ships flagged researched_unverified. The grading
    # itself is unchanged (researched_keys.py owns it, through
    # flag_entries).
    if isinstance(researched_keys, dict):
        rows = researched_keys.get("keys") \
            or researched_keys.get("items") or []
        if isinstance(rows, list):
            _rk = _load_researched_keys_module()
            if _rk is not None:
                for entry in _rk.flag_entries(
                        rows, overlay_vendor,
                        receipts_dir=overlay_receipts_dir):
                    key = str(entry.get("question_key") or "").strip()
                    if not key:
                        continue
                    # Overlay keys are split keys ("q001"); the
                    # sidecar uses full keys ("<CODE>-q001").
                    if "-" not in key:
                        key = str(exam) + "-" + key
                    _add(entries, key, "researched_unverified",
                         entry["flag_reason"],
                         entry["confidence_pct"],
                         entry["confidence_source"],
                         site_status.get(key)
                         or entry.get("answer_status"))
    # ORDER-029 item 13 (t435u): a shipped answer_count_mismatch
    # item carries its PDF answer, researched answer, confidence
    # and citation in the sidecar; when no researched key exists
    # the item still ships flagged and the absence is recorded,
    # so Track B research can add the researched answer later.
    _enrich_mismatch_entries(
        entries, site_answers, bank,
        _researched_lookup(researched_keys))
    if existing:
        for key, entry in existing.items():
            if key in entries:
                entries[key] = merge_entry(entry, entries[key])
            else:
                entries[key] = entry
    items = [entries[key] for key in sorted(entries)]
    return {"rule": RULE, "sidecar_version": SIDECAR_VERSION,
            "exam": str(exam), "generated_by": "write_ready_flags.py",
            "items": items, "facts": facts}


def mark_reviewer_needed(site, entries):
    """Set answer.reviewer_needed true on every flagged item in
    the site file. entries is a loaded sidecar dict (or a sidecar
    dict with an "items" list). Returns (marked, missing): the
    flagged keys found and set in the site file, and the flagged
    keys not present in it. The site dict is changed in place.
    Only the existing reviewer_needed field is set; no new v2
    field is added and answer.status is never rewritten here.
    """
    if isinstance(entries, dict) and "items" in entries:
        wanted = [str(e.get("question_key") or "")
                  for e in entries.get("items") or []
                  if isinstance(e, dict)]
    elif isinstance(entries, dict):
        wanted = list(entries)
    else:
        wanted = []
    marked = []
    missing = []
    by_key = {}
    if isinstance(site, dict):
        for q in site.get("questions") or []:
            if isinstance(q, dict) and q.get("question_key"):
                by_key[str(q.get("question_key"))] = q
    for key in wanted:
        if not key:
            continue
        q = by_key.get(key)
        if q is None:
            bare = key.rsplit("-", 1)[-1]
            for full, cand in by_key.items():
                if full.rsplit("-", 1)[-1] == bare:
                    q = cand
                    break
        if q is None:
            missing.append(key)
            continue
        answer = q.get("answer")
        if not isinstance(answer, dict):
            answer = {}
            q["answer"] = answer
        answer["reviewer_needed"] = True
        marked.append(key)
    return marked, missing


def write_sidecar(path, sidecar):
    """Write the sidecar JSON to path, creating parent dirs."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(sidecar, indent=2, ensure_ascii=False)
                    + "\n", encoding="utf-8")
    return path


def default_output_path(exam):
    """The task sidecar path: exams/<CODE>/review/ready-flags-<CODE>.json."""
    return Path("exams") / str(exam) / "review" / (
        "ready-flags-%s.json" % exam)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True,
                    help="exam code, for example ACM-100")
    ap.add_argument("--site-file", type=Path,
                    help="site v2 import file (JSON)")
    ap.add_argument("--cannot-convert", type=Path,
                    help="export cannot-convert.json")
    ap.add_argument("--receipt-holds", type=Path,
                    help="receipt-holds.json from receipt_holds.py")
    ap.add_argument("--style-report", type=Path,
                    help="explanation-style.json from "
                         "check_explanation_style.py")
    ap.add_argument("--answer-keys-applied", type=Path,
                    help="answer-keys-applied.json from "
                         "apply_answer_keys.py")
    ap.add_argument("--publish-ready", type=Path,
                    help="publish-ready.json from check_publish_ready.py")
    ap.add_argument("--domain-mapping", type=Path,
                    help="domain-mapping.json report from "
                    "map_exam_domains.py (phase-reports / "
                    "domain-mapping.json). Its flagged list carries "
                    "the domain_unmapped flags the mapper wrote in "
                    "--flag-unmapped mode, so the stage-1 rebuild "
                    "keeps them instead of wiping them.")
    ap.add_argument("--researched-keys", type=Path,
                    help="researched-keys overlay JSON")
    ap.add_argument("--vendor", default="",
                    help="vendor name for grading researched keys")
    ap.add_argument("--receipts-dir", type=Path,
                    help="dir with saved receipts, for grading "
                         "researched keys")
    ap.add_argument("--evidence", type=Path,
                    help="evidence JSON mapping question key to "
                         "verification evidence")
    ap.add_argument("--questions", type=Path,
                    help="questions.json vendor technical bank "
                         "(ORDER-029 items 3 and 4: its records "
                         "carry the stem and bank type for held "
                         "items, which the ship-flagged decision "
                         "needs)")
    ap.add_argument("--fidelity", type=Path,
                    help="export fidelity.json (ORDER-029 item 7: "
                         "an exported row that carries a flag ships "
                         "with that flag in the sidecar too)")
    ap.add_argument("--merge", action="store_true",
                    help="merge into an existing sidecar at --output "
                         "instead of replacing it")
    ap.add_argument("--mark-site", action="store_true",
                    help="set answer.reviewer_needed true in the site "
                         "file, in place, for every flagged item")
    ap.add_argument("--output", type=Path,
                    help="sidecar path (default: "
                         "exams/<CODE>/review/ready-flags-<CODE>.json)")
    args = ap.parse_args(argv)
    exam = str(args.exam).strip()
    if not exam:
        print("write_ready_flags: exam code is empty", file=sys.stderr)
        return 2
    output = args.output or default_output_path(exam)
    site = _load_json(args.site_file, None) \
        if args.site_file else None
    if args.site_file and not isinstance(site, dict):
        print("write_ready_flags: site file is not a JSON object: %s"
              % args.site_file, file=sys.stderr)
        return 2
    cannot = _load_json(args.cannot_convert, None) \
        if args.cannot_convert else None
    if args.cannot_convert and not isinstance(cannot, list):
        print("write_ready_flags: cannot-convert is not a JSON list: %s"
              % args.cannot_convert, file=sys.stderr)
        return 2
    receipt_holds = _load_json(args.receipt_holds, None) \
        if args.receipt_holds else None
    style_report = _load_json(args.style_report, None) \
        if args.style_report else None
    applied = _load_json(args.answer_keys_applied, None) \
        if args.answer_keys_applied else None
    publish_ready = _load_json(args.publish_ready, None) \
        if args.publish_ready else None
    domain_mapping = _load_json(args.domain_mapping, None) \
        if args.domain_mapping else None
    if args.domain_mapping and not isinstance(domain_mapping, dict):
        print("write_ready_flags: domain-mapping is not a JSON object: %s"
              % args.domain_mapping, file=sys.stderr)
        return 1
    researched = _load_json(args.researched_keys, None) \
        if args.researched_keys else None
    if researched is not None and args.vendor:
        researched = dict(researched)
        researched.setdefault("vendor", args.vendor)
    evidence = _load_json(args.evidence, {}) \
        if args.evidence else {}
    if not isinstance(evidence, dict):
        print("write_ready_flags: evidence is not a JSON object: %s"
              % args.evidence, file=sys.stderr)
        return 2
    questions = _load_json(args.questions, None) \
        if args.questions else None
    if args.questions and not isinstance(questions, dict):
        print("write_ready_flags: questions is not a JSON object: %s"
              % args.questions, file=sys.stderr)
        return 2
    fidelity = _load_json(args.fidelity, None) \
        if args.fidelity else None
    if args.fidelity and not isinstance(fidelity, dict):
        print("write_ready_flags: fidelity is not a JSON object: %s"
              % args.fidelity, file=sys.stderr)
        return 2
    existing = load_sidecar(output) if args.merge else {}
    sidecar = build_sidecar(
        exam, site=site, cannot_convert=cannot,
        receipt_holds=receipt_holds, style_report=style_report,
        answer_keys_applied=applied, publish_ready=publish_ready,
        domain_mapping=domain_mapping,
        researched_keys=researched, evidence=evidence,
        existing=existing, overlay_vendor=args.vendor,
        overlay_receipts_dir=args.receipts_dir,
        questions=questions, fidelity=fidelity)
    try:
        write_sidecar(output, sidecar)
    except OSError as exc:
        print("write_ready_flags: cannot write %s: %s" % (output, exc),
              file=sys.stderr)
        return 1
    if args.mark_site and site is not None and args.site_file:
        marked, missing = mark_reviewer_needed(
            site, sidecar)
        try:
            Path(args.site_file).write_text(
                json.dumps(site, indent=2, ensure_ascii=False) + "\n",
                encoding="utf-8")
        except OSError as exc:
            print("write_ready_flags: cannot rewrite site file %s: %s"
                  % (args.site_file, exc), file=sys.stderr)
            return 1
        print("write_ready_flags: reviewer_needed set on %d item(s)"
              % len(marked))
        for key in missing:
            print("write_ready_flags: flagged item not in site file: %s"
                  % key)
    print("write_ready_flags: %d flagged item(s), %d flagged fact(s) "
          "for %s -> %s"
          % (len(sidecar["items"]), len(sidecar["facts"]), exam, output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
