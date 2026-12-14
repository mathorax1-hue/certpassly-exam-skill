#!/usr/bin/env python3
"""Ship-flagged decisions for verifiable held items (ORDER-029, t436u).

Owner rule t436u: anything that can be verified in any way goes to
ready with a clear flag, a reason and a confidence level, and is not
held. Only exact duplicates and items that cannot be built at all
stay held. Owner rule t438u: a hold applies only to that single
question, never to the whole exam or any other phase. Every decision
here is per item, so a hold never spreads.

This module decides two hold groups and nothing else:

1. cannot_convert lab tasks (CKA, ORDER-029 item 3). A CKA item has
   no options and no type rule matched it, so the export stage held
   it as cannot_convert. But lab_task is already a site accepted
   type: enabled, publishable, reviewer graded, no sandbox, no auto
   grade (scripts/check_site_sync.py). When the stem states a
   hands-on task on a named cluster object and the task text is
   verified by a second read that agrees (or by a check against the
   PDF text layer), the item ships as type lab_task with flag
   lab_task_reviewer_graded, confidence 50, source c4_verified, and
   answer status answer_not_found: a reviewer grades it in a live
   cluster, and no machine key is ever guessed. When the text is
   not verified, or the stem is a fragment with no task at all, the
   item stays held with its reason.

2. OCR-below-90 holds (NSE4, ORDER-029 item 4). The run held these
   as ocr_low. Where the text is verified by a second read that
   agrees, or by a check against the source PDF text layer, the
   item ships flagged ocr_below_threshold with a confidence level,
   not held. Where the text cannot be verified, the item stays held
   with its reason. When the passes disagree but the PDF text layer
   settles the text, the ocr_passes_disagree flag is added too.

Confidence is capped at 97 and never reaches 100. A verified lab
task uses the C4 verified floor of 50, the same floor
scripts/ready_flags.py uses for an item verified by at least one
independent check. A verified low-OCR item uses the lower of the
agreeing reads when both confidences are known, else the C4 floor
of 50 when only the text layer verifies it.

The module only decides. It does not edit the export stage, the
sidecar writer, or any run file. The coordinator wires the decision
into the export stage at the integration points listed at the end
of this docstring:

- run_three_phase.py, in the export stage where cannot-convert.json
  is written: for each cannot_convert item, call decide() here; a
  ship decision moves the item out of cannot-convert.json into the
  site file as type lab_task with answer.reviewer_needed true, and
  the sidecar entry from sidecar_entry() goes to the ready flags.
- scripts/write_ready_flags.py, build_sidecar(): for each
  cannot_convert item and each ocr_low item, call decide() here and
  add the sidecar entry from sidecar_entry() when it ships, so the
  flag survives the rebuild.
- scripts/check_publish_ready.py: a lab_task item with the
  lab_task_reviewer_graded flag and a rubric is reviewer graded,
  not a hold; it needs the same no_rubric treatment as the other
  reviewer graded types.

Input item shape (all fields optional except question_key):

    {"question_key": "CKA-q030",
     "question_type": "cannot_convert",
     "hold_reason": "no type rule matched; answer key is not certain",
     "stem": "Create a pod ...",
     "ocr_confidence": 91.9,
     "second_read_confidence": 92.0,
     "ocr_agree": True,
     "text_layer_agree": False}

hold_reason is the vendor hold reason as stored in
cannot-convert.json. The export overwrites it with the fidelity
gate reason, so a cannot_convert item carries "no type rule
matched; ..." and an OCR hold carries prose such as "OCR
overall confidence 91.9 is below 95". question_type is the
bank type from questions.json (technical_question_record), for
example "cannot_convert". Either one routes the item; both are
accepted so the caller can pass whichever it has.

Usage as a library:
    from ship_flagged import decide, sidecar_entry
    decision = decide(item)
    if decision["decision"] == "ship":
        entry = sidecar_entry(decision)

Usage as a CLI:
    python scripts/ship_flagged.py --input items.json --output decisions.json
Exit codes: 0 ok, 1 bad input, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

MAX_CONFIDENCE = 97
C4_VERIFIED_PCT = 50
C4_SOURCE = "c4_verified"
SECOND_READ_SOURCE = "second_read_agree"

LAB_TASK_FLAG = "lab_task_reviewer_graded"
LAB_TASK_TYPE = "lab_task"
LOW_OCR_FLAG = "ocr_below_threshold"
PASSES_DISAGREE_FLAG = "ocr_passes_disagree"

LAB_TASK_REASON = (
    "Hands-on lab task. No type rule matched it, so it was held as "
    "cannot_convert, but the task text is verified by a second read "
    "that agrees, and the task names a concrete cluster action a "
    "reviewer can run and check. It ships as type lab_task, graded "
    "by a reviewer, with no machine key."
)
LOW_OCR_REASON = (
    "OCR confidence is below the fidelity bar. The text was confirmed "
    "by a second read that agrees, so the item ships flagged for the "
    "reviewer to confirm the low confidence words."
)
TEXT_LAYER_REASON = (
    "OCR passes disagree on the listed words. The shipped text is the "
    "version confirmed by the PDF text layer, and the disagreement is "
    "flagged for the reviewer."
)

# Hold reason heads this module treats as an OCR-below-90 hold.
OCR_LOW_HEADS = ("ocr_low", "ocr_below_threshold", "ocr_passes_disagree",
                 "ocr_low_confidence")
# Hold reason heads that are exact duplicates: they stay held.
DUPLICATE_HEADS = ("duplicate", "duplicate_of", "exact_duplicate")

# Exact classifier antecedents for interactive items. A generic fidelity
# clause appended after one of these does not make the question a lab.
UNREADABLE_INTERACTION_HOLDS = {
    "drag drop marker is present but pairs were not read reliably": "drag_drop_pairs_unreadable",
    "drop-down marker is present but blanks were not read reliably": "dropdown_blanks_unreadable",
    "drag_drop_pairs_unreadable": "drag_drop_pairs_unreadable",
    "dropdown_blanks_unreadable": "dropdown_blanks_unreadable",
}

# Boilerplate the dump prepends to a stem; it carries no task.
_BOILERPLATE = re.compile(
    r"^\s*(solution\s+below\.?\s*)?(explanation:\s*solution\s*)?",
    re.IGNORECASE)
# A shell prompt or terminal transcript is not a task instruction.
_TRANSCRIPT = re.compile(r"@\w+[:~]|:\~\s*\$|\$\s+\w+ctl", re.IGNORECASE)
# Narration about a status changing is not a task instruction.
_NARRATION = re.compile(
    r"let'?s see what has changed|our .* status (is|has)|"
    r"this status will change",
    re.IGNORECASE)
# A cluster command: kubectl, kubeadm, etcdctl, kubelet, systemctl
# on kubelet, or ssh to a named node. kubect1 is the common OCR
# misread of kubectl (lowercase L read as digit 1).
_COMMAND = re.compile(
    r"\b(kubect[l1]|kubeadm|etcdctl|kubelet)\b|"
    r"\bsystemctl\b.{0,40}\bkubelet\b|"
    r"\bssh\b.{0,40}\bnode\b",
    re.IGNORECASE)
# A task verb on a Kubernetes object, or a named output file.
_TASK_VERB = re.compile(
    r"\b(create|configure|schedule|scale|ensure|monitor|check|list|"
    r"save|view|run|delete|edit|inspect|investigate|set|drain|"
    r"label|taint|apply|get|describe|count|write)\b.{0,80}"
    r"\b(pods?|deployments?|services?|namespaces?|persistentvolumes?|"
    r"persistentvolumeclaims?|pvcs?|configmaps?|secrets?|nodes?|"
    r"clusters?|ingress|daemonsets?|statefulsets?|jobs?|cronjobs?|"
    r"roles?|rolebindings?|volumes?|logs?|replicas?|images?|"
    r"containers?)\b",
    re.IGNORECASE)
# Definitional prose about a cluster concept, not a task: the stem
# opens by defining a term ("a persistent volume is a piece of
# storage"). A real command still overrides this guard.
_EXPLANATION = re.compile(
    r"\b(is|are) a (piece|part|type|kind) of\b|"
    r"\b(is|are) a cluster-level resource\b",
    re.IGNORECASE)
_OUTPUT_FILE = re.compile(r"/opt/[A-Za-z0-9_./-]+", re.IGNORECASE)
_TASK_MARKER = re.compile(r"\b(task weight|score\s*:|context\s*:)\b",
                          re.IGNORECASE)


def reason_head(reason):
    """The head of a hold reason string, before any colon."""
    text = str(reason or "").strip()
    if not text:
        return ""
    return text.split(":", 1)[0].strip().lower()


def clean_stem(stem):
    """A stem with the solution boilerplate stripped."""
    text = str(stem or "")
    return _BOILERPLATE.sub("", text).strip()


def is_lab_task(stem):
    """True when the stem states a hands-on Kubernetes lab task.

    A fragment, a narration, a terminal transcript, explanatory
    text, or garbled text with no readable instruction is not a
    lab task, even when it names a cluster object.
    """
    text = clean_stem(stem)
    if not text:
        return False
    if len(text.split()) < 8:
        return False
    if _TRANSCRIPT.search(text):
        return False
    if _NARRATION.search(text):
        return False
    if _COMMAND.search(text):
        return True
    if _EXPLANATION.search(text[:200]):
        return False
    if _TASK_VERB.search(text):
        return True
    return bool(_OUTPUT_FILE.search(text) and _TASK_MARKER.search(text))


def text_verified(item):
    """True when a second read agrees or the text layer agrees.

    ocr_agree true means a second OCR read produced the same text.
    text_layer_agree true means a check against the source PDF text
    layer produced the same text. Either one verifies the text.
    """
    if not isinstance(item, dict):
        return False
    return bool(item.get("ocr_agree")) or bool(item.get("text_layer_agree"))


def _clamp_pct(value):
    """A confidence pct as an int capped at 97, or None."""
    if isinstance(value, bool):
        return None
    try:
        pct = int(value)
    except (TypeError, ValueError):
        return None
    if pct < 0:
        return None
    return min(pct, MAX_CONFIDENCE)


def _low_ocr_confidence(item):
    """Confidence pct and source for a verified low-OCR item.

    The lower of the agreeing reads when both confidences are
    known, else the C4 verified floor of 50 when only the text
    layer verifies the text.
    """
    first = _clamp_pct(item.get("ocr_confidence"))
    second = _clamp_pct(item.get("second_read_confidence"))
    if first is not None and second is not None:
        return min(first, second), SECOND_READ_SOURCE
    if first is not None and bool(item.get("ocr_agree")):
        return first, SECOND_READ_SOURCE
    return C4_VERIFIED_PCT, C4_SOURCE


def _ship(question_key, ship_type, flags, flag_reason, pct, source,
          answer_status):
    """One ship decision in the sidecar entry shape."""
    return {
        "question_key": str(question_key or "").strip(),
        "decision": "ship",
        "ship_type": ship_type,
        "flags": list(flags),
        "flag_reason": str(flag_reason),
        "confidence_pct": int(pct),
        "confidence_source": str(source),
        "reviewer_needed": True,
        "answer_status": str(answer_status),
    }


def _hold(question_key, reason):
    """One hold decision. The reason names why it stays held."""
    return {
        "question_key": str(question_key or "").strip(),
        "decision": "hold",
        "ship_type": None,
        "flags": [],
        "flag_reason": "",
        "confidence_pct": None,
        "confidence_source": "",
        "reviewer_needed": True,
        "answer_status": None,
        "hold_reason": str(reason),
    }


def decide_lab_task(item):
    """The t436u decision for one cannot_convert item.

    Ships only when the stem states a lab task and the task text is
    verified. Anything else stays held: unverified text, or a stem
    with no task at all, cannot be built as a lab task.
    """
    key = str((item or {}).get("question_key") or "").strip()
    if not is_lab_task((item or {}).get("stem") or ""):
        return _hold(key, "cannot_convert: no verifiable lab task in "
                          "the stem")
    if not text_verified(item or {}):
        return _hold(key, "cannot_convert: lab task text is not "
                          "verified by a second read or the text layer")
    return _ship(key, LAB_TASK_TYPE, [LAB_TASK_FLAG], LAB_TASK_REASON,
                 C4_VERIFIED_PCT, C4_SOURCE, "answer_not_found")


def decide_low_ocr(item):
    """The t436u decision for one OCR-below-90 hold.

    Ships flagged when a second read agrees or the text layer
    agrees. Stays held when the text cannot be verified.
    """
    key = str((item or {}).get("question_key") or "").strip()
    if not str((item or {}).get("stem") or "").strip():
        return _hold(key, "ocr_low: no stem text to verify")
    if not text_verified(item or {}):
        return _hold(key, "ocr_low: text is not verified by a second "
                          "read or the text layer")
    flags = [LOW_OCR_FLAG]
    reason = LOW_OCR_REASON
    if not bool(item.get("ocr_agree")) and bool(item.get("text_layer_agree")):
        # The passes disagree, but the text layer settled the text.
        flags.append(PASSES_DISAGREE_FLAG)
        reason = reason + " " + TEXT_LAYER_REASON
    pct, source = _low_ocr_confidence(item)
    return _ship(key, None, flags, reason, pct, source,
                 (item or {}).get("question_type") or "")


def decide(item):
    """The ship-or-hold decision for one held item.

    Routes on the hold reason and the bank type. Exact duplicates
    always stay held. cannot_convert items go through the lab
    task decision. OCR-below-90 holds go through the low-OCR
    decision. Any other reason stays held: no flag is ever
    guessed for it.

    The reason shapes are the real vendor ones, not the public
    codes. The export overwrites the hold reason with the
    fidelity gate reason, so a cannot_convert item carries the
    gate reason ("no type rule matched; answer key is not
    certain; ...") instead of the classifier reason
    ("cannot_convert: no type rule matched ..."), and an OCR
    hold carries prose ("OCR overall confidence 91.9 is below
    95", "OCR words below 90: ...", "OCR passes disagree on:
    ...") instead of the public code ocr_low. The routing
    matches all three: the classifier head, the bank type, and
    the gate reason text. A duplicate is caught by keyword,
    because the duplicate reason ("duplicate_of q032") carries
    the key after the code.
    """
    if not isinstance(item, dict):
        return _hold("", "no ship-flagged rule applies: not an item")
    key = str(item.get("question_key") or "").strip()
    reason = str(item.get("hold_reason") or "")
    head = reason_head(reason)
    qtype = str(item.get("question_type") or "").strip().lower()
    low = reason.lower()
    if head in DUPLICATE_HEADS or "duplicate" in low:
        return _hold(key, "duplicate: exact duplicates stay held")
    # A declared reviewer-graded type is an explicit human hold. The
    # fidelity report can append generic "no type rule matched" or OCR
    # prose to that reason; those diagnostics must not turn simulation,
    # terminal or code items into auto-emitted lab tasks (or OCR ships).
    if (qtype in ("simulation_ui", "terminal_task", "code_answer")
            or head.startswith("reviewer-graded type ")
            or re.match(r"^reviewer_graded(?:\b|_)", head)):
        return _hold(key, "reviewer_graded: explicit reviewer hold takes precedence")
    first_clause = low.split(";", 1)[0].split(":", 1)[0].strip()
    interaction_hold = UNREADABLE_INTERACTION_HOLDS.get(first_clause)
    if interaction_hold is not None:
        return _hold(key, interaction_hold)
    # A cannot_convert item. The classifier reason head is
    # cannot_convert, and the fidelity gate reason contains "no
    # type rule matched": the export overwrites the hold reason
    # with the gate reason, so both name the same condition. The
    # bank type is only a fallback when no hold reason was
    # passed at all: a reason that names a different condition
    # (for example a missing key) is authoritative, and the type
    # must not override it.
    if head == "cannot_convert" or "no type rule matched" in low:
        return decide_lab_task(item)
    if not reason and qtype == "cannot_convert":
        return decide_lab_task(item)
    # An OCR-below-90 hold. The gate reason is prose, so the
    # test is the OCR keyword, not a code head. The public code
    # for these reasons is ocr_low. A cannot_convert item whose
    # gate reason also names OCR text was already routed above.
    if head in OCR_LOW_HEADS or "ocr" in low:
        return decide_low_ocr(item)
    return _hold(key, "no ship-flagged rule applies to hold reason "
                      + head)


def decide_many(items):
    """Decisions for a list of held items, in input order."""
    if not isinstance(items, list):
        return []
    return [decide(item) for item in items if isinstance(item, dict)]


def sidecar_entry(decision):
    """A ready-flags sidecar entry for a ship decision.

    The shape matches scripts/ready_flags.py build_entry: the flag
    list, the reason, the confidence pct and source, reviewer_needed
    true, and the answer status. A hold decision has no entry.
    """
    if not isinstance(decision, dict):
        return None
    if decision.get("decision") != "ship":
        return None
    return {
        "question_key": str(decision.get("question_key") or "").strip(),
        "flags": list(decision.get("flags") or []),
        "flag_reason": str(decision.get("flag_reason") or "").strip(),
        "confidence_pct": int(decision.get("confidence_pct")),
        "confidence_source": str(decision.get("confidence_source") or ""),
        "reviewer_needed": True,
        "answer_status": str(decision.get("answer_status") or ""),
        "citation": "",
    }


def main(argv=None):
    """CLI: decide a JSON list of held items, write decisions."""
    parser = argparse.ArgumentParser(
        description="Ship-flagged decisions for verifiable held items.")
    parser.add_argument("--input", required=True,
                        help="JSON list of held item dicts.")
    parser.add_argument("--output", required=True,
                        help="Where to write the decisions JSON list.")
    args = parser.parse_args(argv)
    try:
        items = json.loads(Path(args.input).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("cannot read input %s: %s" % (args.input, exc),
              file=sys.stderr)
        return 1
    if not isinstance(items, list):
        print("input %s is not a JSON list" % args.input, file=sys.stderr)
        return 1
    decisions = decide_many(items)
    Path(args.output).write_text(
        json.dumps(decisions, indent=2) + "\n", encoding="utf-8")
    shipped = sum(1 for d in decisions if d["decision"] == "ship")
    print("%d items, %d ship flagged, %d stay held"
          % (len(decisions), shipped, len(decisions) - shipped))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
