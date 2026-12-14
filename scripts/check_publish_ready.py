#!/usr/bin/env python3
"""Check whether a site v2 import file is truly publish ready.

This is build step 0b (FULL-PLAN section 4) and the simulator readiness
check (section 10). The import gate alone does not prove publish
readiness: it only runs the v2 importer and checks the item is saved as
a draft. This script checks, per exam and per item, whether the file is
truly publish ready on the site.

Input: a site v2 import file (JSON, top level exam and questions) plus
an exam facts file (JSON, workbook or Template v1 data). Runs locally
only. Standard library only. No network. No site code in the repo.
No paid AI.

Per item checks (each item gets a status and a reason list):
  ready: a Lane A choice type (single_choice, multiple_select,
    true_false) with every check passed.
  ready_with_flag: the item is verified but carries a t436u flag
    (owner rule, skill 0.2.78): a reason the ready-flags sidecar
    (--ready-flags, exams/<CODE>/review/ready-flags-<CODE>.json)
    names for this item becomes a flag instead of a hold, and the
    item goes to ready-exams flagged, not held. The flag reasons
    are answer_not_found, researched_unverified, html_guard,
    no_rubric, no_topic, no_explanation, short_explanation,
    no_references, no_reviewer, ref_domain and topic_mismatch
    (11 of the 16 reasons check_item produces). A flagged item
    is not publish ready: the verdict stays not ready while any
    flagged item remains, because a reviewer must still confirm
    it before publish. Without a sidecar, every reason is a hold
    exactly as before.
  draft: a publishable non-choice type (Lane B). There is no automated
    path for these: the v2 importer creates no option rows, no topic
    and no explanation or reference rows, so an admin finishes them
    in the editors. The draft_needs list says what the admin must add.
  held: a problem that must be fixed. Reasons:
    unknown_type, long_answer_not_publishable, delivery_mode_held,
    type_not_publishable, no_option_rows. These five stay held
    under t436u: an unpublishable type or an item with fewer than
    2 options cannot be built as a publishable v2 question.

The topic_mismatch reason is the ORDER-023 A8 gate: when an
explanation record is given (--explanations-dir), every record
topic must equal the mapped domain for that item. A record whose
topic differs holds the item with reason topic_mismatch. It never
fails the run: the report is still written and the exit code stays
0. A record with no topic field is not a mismatch, and a record
whose item has no mapped domain anywhere is not compared.

The no_reviewer reason is a genuine open gap: no human reviewer has
reviewed the item. The report carries an open_gaps section naming it,
with the item keys and a note. No reviewer is ever invented.

Topics and references may come from the v2 file itself, from the
facts file (--facts, which the runner builds as publish-facts.json),
or from the authoring sidecars: --topics (topics-<CODE>.json, the
same sidecar build_template_v1.py --topics reads, with the same
default discovery next to the --references file) and --references
(references-verified.json, the same file build_template_v1.py
--references reads). A sidecar reference counts only when it has an
https url and a non-empty verified_at value, the same rule
build_template_v1.py uses. A topic or reference found in a sidecar
is never treated as invented: the sidecar is committed research
data, and the report still names every item that truly lacks one.

The topic of an exported question is its mapped domain, the same
name as the section (ORDER-022 Y2/Z5). The checker resolves it in
this order, first non-empty string wins: the site file question
topic field, the site file question domain field, the reviewed
domain map (--domain-map, phase-reports/domain-mapping.json,
passed explicitly by the runner), then the facts topics
(publish-facts topics merged with the topics sidecar). A question
counts as no_topic only when no source yields a topic.
Explanation records are never read for the topic itself: their
topic can disagree with the mapped domain, and the mapped domain
wins. They are read only by the topic_mismatch gate
(--explanations-dir, ORDER-023 A8), which compares each record
topic with the mapped domain and holds a mismatched item.
Each item result records topic_source, and the report says
whether the map was consulted.

Type knowledge does not depend on the registry file alone. When the
vendor question_types.json is missing (the registry the runner sees
can be empty, which once reported every item unknown_type), the
checker falls back to KNOWN_V2_TYPES for the real v2 choice types
single_choice, multiple_select and image_based_choice, with the
publishable flags the vendor registry records for them.

Per exam checks (the 10 simulator readiness checks, section 10):
  exam_exists, duration_minutes, question_count, domains_match,
  topics, passing_percent, exam_v2, practice_mode, testlet_groups,
  media_alt.

Verdict: publish_ready and practice_ready are never true while
EXAM-001, EXAM-002, EXAM-003 or EXAM-004 is open or exam_v2 is off.
Those are recorded as blocked_by_site. A draft import alone is never
counted as proof of publish readiness.

Optional --db: a sqlite file produced by the import gate (throwaway
sandbox). When given, the script opens it read only and cross-checks
that the imported question rows match the JSON file (count and keys).
When not given, the sqlite cross-check is skipped and reported as such.

Exit codes: 0 the report was written (the verdict may still be not
ready), 1 the input file is missing or invalid, 2 usage error.
The exit code does not say the exam is ready; read the verdict.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

# Lane A: the 3 choice types Template v1 covers. Lane B: every other
# publishable type, v2 draft only.
LANE_A_TYPES = ("single_choice", "multiple_select", "true_false")
# Choice types that need at least 2 answer option rows.
CHOICE_TYPES = ("single_choice", "multiple_select", "true_false",
                "image_based_choice")
# Types that are never in a publishable file.
HELD_TYPES = ("sectioned_delivery", "unscored_pretest", "adaptive_delivery")
# Reviewer graded publishable types. They need a rubric.
REVIEWER_GRADED_TYPES = ("simulation_ui", "terminal_task", "lab_task",
                         "code_answer", "audio_response")
# Real v2 types the checker knows even when the vendor registry file
# is missing. The publishable flags match the vendor registry
# (vendor/certpassly-exam-pipeline/reference/site-format/v2/
# question_types.json at pin c8d44005). The registry stays the
# authority when it is present; this table only fills a gap, so a
# run with an empty registry no longer reports every item
# unknown_type. Scoped to the three choice types in the Run G file;
# any other real v2 type still needs the registry file.
KNOWN_V2_TYPES = {"single_choice": {"publishable": True},
                  "multiple_select": {"publishable": True},
                  "image_based_choice": {"publishable": True}}
# Note for the no_reviewer open gap, used on the item and in the
# report. The wording says what is missing and what must happen;
# it never names a reviewer.
NO_REVIEWER_NOTE = ("no human reviewer has reviewed this item; "
                    "a reviewer must be assigned before publish")
# A less-than sign followed by a letter, "!", "/" or "?".
HTML_GUARD = re.compile(r"<[A-Za-z!/?]")
# The site pass or fail is a fixed 70 percent (EXAM-010, by design).
FIXED_PASSING_PERCENT = 70
# Site defects that block publish readiness until Ori fixes them.
SITE_DEFECTS = ("EXAM-001", "EXAM-002", "EXAM-003", "EXAM-004")


# Reasons check_item can report that owner rule t436u turns
# into a ready-with-flag instead of a hold, when the ready-flags
# sidecar names the item with that flag. The five reasons not
# listed here (delivery_mode_held, long_answer_not_publishable,
# unknown_type, type_not_publishable, no_option_rows) stay held:
# an unpublishable type or fewer than 2 options cannot be built.
T436U_FLAG_REASONS = ("answer_not_found", "researched_unverified",
                      "html_guard", "no_rubric", "no_topic",
                      "no_explanation", "short_explanation",
                      "no_references", "no_reviewer", "ref_domain",
                      "topic_mismatch")


def _normalize_ready_flags(ready_flags):
    """A ready-flags sidecar as {question_key: entry}.

    Accepts a loaded sidecar dict ({"items": [...]} or a bare
    mapping), a bare list of entries, or a path to the sidecar
    file. A missing or unreadable sidecar reads as no flags, so
    a run without one keeps today's behavior. Entries are
    indexed under both their exact key and their bare key.
    """
    if ready_flags is None:
        return {}
    if isinstance(ready_flags, (str, Path)):
        try:
            import write_ready_flags as _wrf
            return _wrf.load_sidecar(ready_flags)
        except ImportError:
            pass
        try:
            with open(ready_flags, encoding="utf-8") as fh:
                ready_flags = json.load(fh)
        except (OSError, ValueError):
            return {}
    if isinstance(ready_flags, dict) and "items" in ready_flags:
        items = ready_flags.get("items") or []
    elif isinstance(ready_flags, list):
        items = ready_flags
    elif isinstance(ready_flags, dict):
        return {str(k): v for k, v in ready_flags.items()}
    else:
        return {}
    out = {}
    for entry in items:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("question_key") or "").strip()
        if not key:
            continue
        out[key] = entry
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, entry)
    return out


def _sidecar_entry(ready_flags, key):
    """The ready-flags sidecar entry for one question key."""
    if not ready_flags:
        return None
    entry = ready_flags.get(key)
    if entry is not None:
        return entry
    return ready_flags.get(_bare_key(key))


def _text_of(value):
    """Plain text from a rich text block or a plain string.

    Reads the plain string form, the old {"blocks": [{"text": ...}]}
    form, and the v2 paragraph-block form: a list of blocks shaped
    {"type": "paragraph", "content": [{"text": ...}]}. A block with
    no text, content or blocks contributes nothing.
    """
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        text = value.get("text")
        if text is not None:
            parts.append(str(text))
        for key in ("content", "blocks"):
            items = value.get(key)
            if isinstance(items, list):
                for item in items:
                    parts.append(_text_of(item))
        return " ".join(p for p in parts if p)
    if isinstance(value, list):
        return " ".join(_text_of(v) for v in value)
    return str(value) if value is not None else ""


def _all_strings(obj):
    """Every string found in a nested value, for the html guard check."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _all_strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _all_strings(value)


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise ValueError("file not found: " + str(path))
    except json.JSONDecodeError as exc:
        raise ValueError("invalid JSON in " + str(path) + ": " + str(exc))


def _bare_key(key):
    """Bare question key ("q033") for a full key ("2V0-21.23-q033").

    Same rule as build_template_v1.py: the bare form is the last
    dash-separated segment when it looks like a question number.
    """
    tail = str(key).split("-")[-1]
    # t131 p085: a repeat occurrence key is qNNNo<k> (q005o2). The
    # occurrence suffix is part of the identity, so the bare form
    # keeps it; stripping it would collapse occurrences together.
    body = tail[1:]
    if tail.startswith("q") and "o" in body:
        number, _, occurrence = body.partition("o")
        if number.isdigit() and occurrence.isdigit():
            return tail
    elif len(tail) > 1 and tail[0] == "q" and body.isdigit():
        return tail
    return str(key)


def _nonempty_str(value):
    """A stripped non-empty string, or None.

    A value counts as a topic only when it is a string with at
    least one non-space character. Empty and whitespace-only
    values do not count.
    """
    if not isinstance(value, str):
        return None
    value = value.strip()
    return value or None


def _normalize_topics(value):
    """Normalize a topics sidecar to {key: topic string}.

    Accepts the shipped sidecar shape (a dict with a "topics"
    mapping), a flat mapping of question key to entry, an entry
    that is a plain topic string, or a dict entry with a "topic"
    field. Entries are indexed under both their exact key and
    their bare key, so a bare-key entry matches a full-key
    question and vice versa. Entries with no usable topic are
    dropped. Raises ValueError when the value is not a JSON object.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("topics sidecar is not a JSON object")
    mapping = value.get("topics")
    if not isinstance(mapping, dict):
        mapping = value
    out = {}
    for key, entry in mapping.items():
        if not isinstance(key, str) or not key.strip():
            continue
        topic = None
        if isinstance(entry, str):
            topic = entry
        elif isinstance(entry, dict):
            topic = entry.get("topic")
        else:
            continue
        if not isinstance(topic, str):
            continue
        topic = topic.strip()
        if not topic:
            continue
        key = key.strip()
        out[key] = topic
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, topic)
    return out


def _normalize_domain_map(value):
    """Normalize a domain-mapping report to {key: domain string}.

    Accepts the shape map_exam_domains.py writes: a dict with a
    "mapped" list of {"question_key", "domain"} rows. Rows with
    no usable domain are dropped. Entries are indexed under both
    their exact key and their bare key, the same rule the
    sidecars use. A question on the "unmapped" list has no row
    here, so it resolves to no topic from the map. Raises
    ValueError when the value is not a JSON object or "mapped"
    is not a list.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("domain map is not a JSON object")
    mapped = value.get("mapped")
    if not isinstance(mapped, list):
        raise ValueError("domain map has no mapped list")
    out = {}
    for row in mapped:
        if not isinstance(row, dict):
            continue
        key = row.get("question_key")
        if not isinstance(key, str) or not key.strip():
            continue
        domain = _nonempty_str(row.get("domain"))
        if domain is None:
            continue
        key = key.strip()
        out[key] = domain
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, domain)
    return out


def _normalize_references(value):
    """Normalize a references sidecar to {key: [url string]}.

    Accepts the shape build_template_v1.py --references reads: a
    dict mapping a question key to a list of {"url", "verified_at"}
    entries. An entry counts only when it has an https url and a
    non-empty verified_at value, the same rule
    build_template_v1.py uses; anything else is dropped, never
    repaired. Entries are indexed under both their exact key and
    their bare key. Raises ValueError when the value is not a JSON
    object.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("references sidecar is not a JSON object")
    out = {}
    for key, entries in value.items():
        if not isinstance(key, str) or not key.strip():
            continue
        kept = []
        if isinstance(entries, list):
            for entry in entries:
                if not isinstance(entry, dict):
                    continue
                url = entry.get("url")
                verified_at = entry.get("verified_at")
                if (isinstance(url, str) and url.startswith("https://")
                        and isinstance(verified_at, str)
                        and verified_at.strip()):
                    kept.append(url)
        if not kept:
            continue
        key = key.strip()
        out[key] = kept
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, kept)
    return out


def _load_explanation_topics(explanations_dir):
    """Explanation record topics by question key (ORDER-023 A8).

    Reads one JSON file per question from a directory shaped like
    exams/<CODE>/authoring/explanations/, the same shape
    merge_authored_fields.py reads. A record key is its
    "question_key" field, else the file stem, the same rule the
    merge step uses. Entries are indexed under both their exact
    key and their bare key, the same rule the sidecars use. Only
    records with a non-empty string topic are kept; a record with
    no usable topic has nothing to compare and is not a
    mismatch. An unreadable or non-object file is skipped with a
    printed note, never a failure: a bad record file is a data
    problem, not a checker fault, and the gate must never fail
    the run.
    """
    out = {}
    path = Path(explanations_dir)
    for record_path in sorted(path.glob("*.json")):
        try:
            with open(record_path, encoding="utf-8") as fh:
                data = json.load(fh)
        except (OSError, ValueError) as exc:
            print("check_publish_ready: skip unreadable explanation "
                  "record %s: %s" % (record_path.name, exc))
            continue
        if not isinstance(data, dict):
            continue
        key = data.get("question_key") or record_path.stem
        if not isinstance(key, str) or not key.strip():
            continue
        topic = _nonempty_str(data.get("topic"))
        if topic is None:
            continue
        key = key.strip()
        out[key] = topic
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, topic)
    return out


def _mapped_domain(question, domain_map=None):
    """The mapped domain for one question, for the topic gate.

    The reviewed domain map (--domain-map) is the authority when
    it names the item; else the site file question domain field;
    else the site file question topic field. This is the value
    the explanation record topic must equal. It is not the
    _resolve_topic order: the site topic field is only a fallback
    here, because a stale site topic must not hide a stale record
    topic.
    """
    key = question.get("question_key", "?")
    if domain_map:
        domain = _nonempty_str(_sidecar_lookup(domain_map, key))
        if domain is not None:
            return None if domain == "Unassigned" else domain
    domain = _nonempty_str(question.get("domain"))
    if domain is not None:
        # ORDER-028 item B: the Unassigned label the mapper
        # writes for a domain_unmapped flagged item is not a
        # mapped domain, so it counts as no mapped domain here
        # and the explanation topic is never compared against it.
        return None if domain == "Unassigned" else domain
    return _nonempty_str(question.get("topic"))


def _sidecar_lookup(mapping, key):
    """Sidecar entry for a question key, exact key first, then bare."""
    if not mapping:
        return None
    entry = mapping.get(key)
    if entry is not None:
        return entry
    return mapping.get(_bare_key(key))


def _resolve_topic(question, facts, domain_map=None):
    """Resolve the topic of one question, with its source.

    Precedence, first non-empty string wins (ORDER-022 Y2/Z5):
    the site file question topic field, the site file question
    domain field (the mapped domain), the reviewed domain map
    (--domain-map), then the facts topics (publish-facts topics
    merged with the topics sidecar). Explanation records are
    never read here: their topic can disagree with the mapped
    domain (Run H q110), and the mapped domain wins.
    Returns (topic or None, source), where source is one of
    site_topic, site_domain, domain_map, facts_topics, none.
    """
    key = question.get("question_key", "?")
    topic = _nonempty_str(question.get("topic"))
    if topic is not None:
        return topic, "site_topic"
    topic = _nonempty_str(question.get("domain"))
    if topic is not None:
        return topic, "site_domain"
    if domain_map:
        topic = _nonempty_str(_sidecar_lookup(domain_map, key))
        if topic is not None:
            return topic, "domain_map"
    topic = _nonempty_str(_sidecar_lookup(facts.get("topics") or {}, key))
    if topic is not None:
        return topic, "facts_topics"
    return None, "none"


def apply_sidecars(facts, topics, references):
    """Merge sidecar topics and references into a facts dict.

    Returns a new facts dict. A topic or reference already in the
    facts file wins; the sidecar only fills gaps. The merged facts
    carry topics as {key: topic string} and references as
    {key: [url string]}, both indexed by exact and bare key.
    """
    merged = dict(facts)
    merged_topics = _normalize_topics(merged.get("topics"))
    for key, topic in (topics or {}).items():
        merged_topics.setdefault(key, topic)
    if merged_topics:
        merged["topics"] = merged_topics
    merged_refs = _normalize_references(merged.get("references"))
    for key, urls in (references or {}).items():
        merged_refs.setdefault(key, urls)
    if merged_refs:
        merged["references"] = merged_refs
    return merged


def check_item(question, facts, registry, domain_map=None,
               explanation_topics=None, ready_flags=None):
    """Check one question. Returns a dict with status and reasons.

    ready_flags is a ready-flags sidecar (a loaded dict, a list
    of entries, or a path), or None. When it names this item with
    a flag for a reason in T436U_FLAG_REASONS, that reason moves
    from reasons (held) to flagged_reasons and the item status
    becomes ready_with_flag instead of held. Reasons outside
    that list stay held, and an item with no sidecar entry keeps
    today's behavior exactly.
    """
    ready_flags = _normalize_ready_flags(ready_flags)
    key = question.get("question_key", "?")
    typ = question.get("type", "")
    learner = question.get("learner") or {}
    answer = question.get("answer") or {}
    reasons = []
    flagged_reasons = []
    draft_needs = []
    open_gaps = []
    lane = "A" if typ in LANE_A_TYPES else "B"
    # The registry is the authority when it names the type. When
    # it does not (the file can be missing on the runner), the
    # built-in table covers the real v2 choice types, so they are
    # never reported unknown_type for a missing file.
    type_info = (registry.get("types", {}) or {}).get(typ)
    if type_info is None:
        type_info = KNOWN_V2_TYPES.get(typ)
    publishable = (type_info or {}).get("publishable")

    # Type must be publishable.
    if typ in HELD_TYPES:
        reasons.append("delivery_mode_held")
    elif typ == "long_answer":
        reasons.append("long_answer_not_publishable")
    elif type_info is None:
        reasons.append("unknown_type")
    elif not publishable:
        reasons.append("type_not_publishable")

    # answer_not_found items are never published (EXAM-006).
    if answer.get("status") == "answer_not_found":
        reasons.append("answer_not_found")

    # html_guard: hold the item, never edit the text (EXAM-009).
    for text in _all_strings(question):
        if HTML_GUARD.search(text):
            reasons.append("html_guard")
            break

    # Reviewer graded types need a rubric.
    if typ in REVIEWER_GRADED_TYPES:
        rubrics = facts.get("rubrics") or {}
        if not rubrics.get(typ) and not rubrics.get(key):
            reasons.append("no_rubric")

    # Choice types need at least 2 answer option rows.
    if typ in CHOICE_TYPES:
        choices = learner.get("choices") or []
        if len(choices) < 2:
            reasons.append("no_option_rows")

    # Topic, explanation, references and reviewer. The topic is
    # the mapped domain, resolved in the order site topic field,
    # site domain field, reviewed domain map, facts topics
    # (ORDER-022 Y2/Z5). The resolver is shared with the exam
    # check 5 and the Lane B draft needs, so the three can never
    # disagree. The references come from the v2 answer first,
    # then from the facts file (merged with the references
    # sidecar by apply_sidecars).
    topic, topic_source = _resolve_topic(question, facts, domain_map)
    # ORDER-023 A8 gate: an explanation record topic must equal
    # the mapped domain. A mismatch holds the item with reason
    # topic_mismatch, in either lane, and never fails the run.
    # A record with no topic, or an item with no mapped domain,
    # is not compared.
    record_topic = None
    mapped_domain = None
    if explanation_topics:
        record_topic = _nonempty_str(
            _sidecar_lookup(explanation_topics, key))
        if record_topic is not None:
            mapped_domain = _mapped_domain(question, domain_map)
            if mapped_domain is not None \
                    and record_topic != mapped_domain:
                reasons.append("topic_mismatch")
    explanation = _text_of(answer.get("explanation") or "")
    references = answer.get("references") or []
    if not references:
        sidecar_refs = _sidecar_lookup(facts.get("references") or {}, key)
        if sidecar_refs:
            references = list(sidecar_refs)
    reviewer = facts.get("reviewer") or answer.get("reviewer")
    allowed = facts.get("allowed_reference_domains") or []
    if lane == "A":
        if topic is None:
            reasons.append("no_topic")
        if not explanation:
            reasons.append("no_explanation")
        elif len(explanation.strip()) < 50:
            reasons.append("short_explanation")
        if not references:
            reasons.append("no_references")
        if not reviewer:
            reasons.append("no_reviewer")
            # A missing reviewer is a genuine open gap, named here
            # with its reason. No reviewer is invented.
            open_gaps.append({"reason": "no_reviewer",
                              "note": NO_REVIEWER_NOTE})
    else:
        if topic is None:
            draft_needs.append("topic")
        if not explanation:
            draft_needs.append("explanation")
        if not references:
            draft_needs.append("references")
        if not reviewer:
            draft_needs.append("reviewer")

    # References must be https and on an allowed domain (EXAM-008).
    # One bad link rejects the whole file, so it is a hold, not a draft.
    for ref in references:
        url = ref if isinstance(ref, str) else (ref.get("url") or "")
        if not url.startswith("https://"):
            reasons.append("ref_domain")
            break
        host = url[len("https://"):].split("/")[0].split(":")[0]
        if allowed and host not in allowed:
            reasons.append("ref_domain")
            break

    # t436u: a reason the ready-flags sidecar names for this item
    # becomes a flag instead of a hold. The sidecar entry lists
    # the flags; only reasons in T436U_FLAG_REASONS move. The
    # researched_unverified status is not a reason in the list
    # above, so it is flagged here when the sidecar names it.
    # An item with no sidecar entry keeps today's behavior.
    entry = _sidecar_entry(ready_flags, key)
    if entry is not None:
        sidecar_flags = set(entry.get("flags") or [])
        for reason in list(reasons):
            if reason in T436U_FLAG_REASONS \
                    and reason in sidecar_flags:
                reasons.remove(reason)
                flagged_reasons.append(reason)
        if answer.get("status") == "researched_unverified" \
                and "researched_unverified" in sidecar_flags:
            flagged_reasons.append("researched_unverified")
        # ORDER-028 item B: a domain_unmapped flag on the item
        # means the mapper shipped it with domain Unassigned.
        # The item is ready with that flag, never held for its
        # domain, and the flag is named here so the report shows
        # it. Other reasons still hold the item.
        if "domain_unmapped" in sidecar_flags \
                and question.get("domain") in (None, "", "Unassigned") \
                and "domain_unmapped" not in flagged_reasons:
            flagged_reasons.append("domain_unmapped")
        # ORDER-029 item 3: a reviewer-graded type has no machine
        # key by design, so when the sidecar flags the item as
        # reviewer graded (lab_task_reviewer_graded, or the
        # generic reviewer_graded flag), the answer_not_found
        # reason is a flag, not a hold. The rubric itself is
        # still required (no_rubric above); with a rubric
        # present, the item is reviewer graded, not held.
        if typ in REVIEWER_GRADED_TYPES \
                and "answer_not_found" in reasons:
            reviewer_flags = {typ + "_reviewer_graded",
                              "reviewer_graded"}
            if sidecar_flags & reviewer_flags:
                reasons.remove("answer_not_found")
                flagged_reasons.append("answer_not_found")

    if reasons:
        status = "held"
    elif flagged_reasons:
        status = "ready_with_flag"
    elif lane == "B":
        status = "draft"
    else:
        status = "ready"
    result = {"question_key": key, "type": typ, "lane": lane,
              "status": status, "reasons": sorted(set(reasons)),
              "flagged_reasons": sorted(set(flagged_reasons)),
              "draft_needs": sorted(set(draft_needs)),
              "topic_source": topic_source,
              "open_gaps": open_gaps}
    if "topic_mismatch" in result["reasons"]:
        result["topic_mismatch"] = {
            "record_topic": record_topic,
            "mapped_domain": mapped_domain}
    return result


def check_exam(v2file, facts, items, domain_map=None,
               ready_flags=None):
    """The 10 simulator readiness checks (FULL-PLAN section 10).

    ready_flags is a ready-flags sidecar (a loaded dict, a list
    of entries, or a path), or None. An item the sidecar flags
    domain_unmapped does not fail the domains_match check for
    its Unassigned domain: it ships flagged, and the check
    names it as flagged instead of bad.
    """
    ready_flags = _normalize_ready_flags(ready_flags)
    exam = v2file.get("exam") or {}
    checks = []

    def add(name, passed, detail=""):
        checks.append({"check": name, "pass": passed, "detail": detail})

    # 1. The exam must already exist, with a current version.
    exists = bool(facts.get("exam_exists")) and bool(
        facts.get("exam_version_current", True))
    add("exam_exists", exists,
        "exam exists with a current version" if exists
        else "exam does not exist or has no current version")

    # 2. duration_minutes must be set, from the official source only.
    duration = facts.get("duration_minutes")
    duration_ok = isinstance(duration, (int, float)) and duration > 0 \
        and facts.get("duration_source") == "official"
    add("duration_minutes", duration_ok,
        "duration_minutes %s from official source" % duration
        if duration_ok else "duration_minutes missing or not from official source")

    # 3. question_count must be set (official count).
    count = facts.get("question_count_official")
    count_ok = isinstance(count, (int, float)) and count > 0
    add("question_count", count_ok,
        "official question_count %s" % count
        if count_ok else "official question_count missing")

    # 4. Domain text must match the exam domain name exactly.
    # A question with no domain key counts as a bad domain, reported
    # as <missing>; the old code joined the raw values and crashed
    # with TypeError when one was None (new mapper output carries no
    # domain key at all for unmapped questions). ORDER-028 item B:
    # an item the sidecar flags domain_unmapped is not bad: its
    # Unassigned domain ships with the flag, so it is named as
    # flagged and never fails this check.
    domains = facts.get("domains") or []
    flagged_unmapped = []
    for q in items:
        entry = _sidecar_entry(ready_flags, q.get("question_key", "?"))
        if entry is not None \
                and "domain_unmapped" in (entry.get("flags") or []):
            flagged_unmapped.append(q.get("question_key"))
    flagged_unmapped = sorted(set(flagged_unmapped))
    bad_domains = sorted({q.get("domain") or "<missing>" for q in items
                          if q.get("domain") not in domains
                          and q.get("question_key") not in flagged_unmapped})
    if not bad_domains:
        detail = "all question domains match an exam domain"
        if flagged_unmapped:
            detail += ("; %d flagged domain_unmapped: %s"
                       % (len(flagged_unmapped),
                          ", ".join(flagged_unmapped)))
        add("domains_match", True, detail)
    else:
        add("domains_match", False,
            "domains not in the exam: " + ", ".join(bad_domains))

    # 5. Topic: a question counts as having a topic when any of
    # the four sources yields one (ORDER-022 Y2/Z5). This uses
    # the same resolver as check_item, so the per-item count and
    # this exam check can never disagree. The detail names the
    # count and the keys that have no topic anywhere.
    missing_topics = [q.get("question_key") for q in items
                      if _resolve_topic(q, facts, domain_map)[0] is None]
    add("topics", not missing_topics,
        "every question has a topic"
        if not missing_topics
        else "%d questions have no topic: %s"
        % (len(missing_topics), ", ".join(missing_topics)))

    # 6. Passing note: the site pass or fail is a fixed 70 percent.
    passing = facts.get("passing_percent", FIXED_PASSING_PERCENT)
    add("passing_percent", passing == FIXED_PASSING_PERCENT,
        "fixed 70 percent pass (EXAM-010)"
        if passing == FIXED_PASSING_PERCENT
        else "passing percent is %s, the site uses a fixed 70" % passing)

    # 7. exam_v2 switch status.
    exam_v2 = bool(facts.get("exam_v2"))
    add("exam_v2", exam_v2,
        "exam_v2 is on" if exam_v2 else "exam_v2 is off (default)")

    # 8. Practice mode note (EXAM-004).
    practice = bool(facts.get("practice_mode_v2"))
    add("practice_mode", practice,
        "practice mode serves v2 items"
        if practice else "practice mode has no v2 path (EXAM-004)")

    # 9. Testlet groups must be valid: rows sharing one testlet_group
    # repeat identical content_blocks, each with its own child_type.
    testlet_bad = []
    groups = {}
    for q in items:
        if q.get("type") != "testlet":
            continue
        interaction = (q.get("learner") or {}).get("interaction") or {}
        group = interaction.get("testlet_group")
        if not group:
            testlet_bad.append(q.get("question_key"))
            continue
        blocks = json.dumps((q.get("learner") or {}).get("content_blocks"),
                            sort_keys=True)
        groups.setdefault(group, set()).add(blocks)
    for group, blocks in groups.items():
        if len(blocks) != 1:
            testlet_bad.append("group " + group)
    add("testlet_groups", not testlet_bad,
        "testlet groups valid"
        if not testlet_bad else "invalid testlet rows: " + ", ".join(testlet_bad))

    # 10. Media alt text: every media item needs alt text of 1 or more chars.
    no_alt = []
    for q in items:
        media = (q.get("learner") or {}).get("media") or []
        if isinstance(media, dict):
            media = [media]
        for m in media:
            if not (m.get("alt") or "").strip():
                no_alt.append(q.get("question_key"))
                break
    add("media_alt", not no_alt,
        "every media item has alt text"
        if not no_alt else "media without alt text: " + ", ".join(no_alt))

    return checks


def check_sqlite(db_path, questions):
    """Cross-check a throwaway sqlite sandbox against the JSON file."""
    if not db_path:
        return {"checked": False, "detail": "no sqlite file given"}
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)
    except sqlite3.Error as exc:
        return {"checked": False, "detail": "cannot open sqlite file: " + str(exc)}
    try:
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cur.fetchall()}
        # The import gate stores questions in a table named questions
        # or site_questions. Accept either.
        table = None
        for name in ("questions", "site_questions", "imported_questions"):
            if name in tables:
                table = name
                break
        if table is None:
            return {"checked": False,
                    "detail": "no questions table in the sqlite file"}
        cur = conn.execute("SELECT question_key FROM \"%s\"" % table)
        db_keys = {row[0] for row in cur.fetchall()}
        json_keys = {q.get("question_key") for q in questions}
        missing = sorted(json_keys - db_keys)
        extra = sorted(db_keys - json_keys)
        ok = not missing and not extra
        return {"checked": True, "pass": ok,
                "detail": "sqlite rows match the JSON file"
                if ok else "missing in sqlite: %s; extra in sqlite: %s"
                % (", ".join(missing) or "none", ", ".join(extra) or "none")}
    except sqlite3.Error as exc:
        return {"checked": False, "detail": "sqlite error: " + str(exc)}
    finally:
        conn.close()


def build_report(v2file, facts, registry, db_path=None,
                 domain_map=None, domain_map_path=None,
                 explanation_topics=None, explanations_dir=None,
                 ready_flags=None):
    """Run every check and build the report dict."""
    ready_flags = _normalize_ready_flags(ready_flags)
    questions = v2file.get("questions") or []
    exam_code = (v2file.get("exam") or {}).get("exam_code") \
        or facts.get("exam_code") or "?"
    item_results = [check_item(q, facts, registry, domain_map,
                               explanation_topics, ready_flags)
                    for q in questions]
    exam_checks = check_exam(v2file, facts, questions, domain_map,
                             ready_flags)
    sqlite_check = check_sqlite(db_path, questions)

    counts = {"items": len(questions),
              "ready": sum(1 for i in item_results if i["status"] == "ready"),
              "ready_with_flag": sum(
                  1 for i in item_results
                  if i["status"] == "ready_with_flag"),
              "draft": sum(1 for i in item_results if i["status"] == "draft"),
              "held": sum(1 for i in item_results if i["status"] == "held")}
    held_by_reason = {}
    for item in item_results:
        for reason in item["reasons"]:
            held_by_reason[reason] = held_by_reason.get(reason, 0) + 1
    counts["held_by_reason"] = dict(sorted(held_by_reason.items()))
    flagged_by_reason = {}
    for item in item_results:
        for reason in item.get("flagged_reasons") or []:
            flagged_by_reason[reason] = \
                flagged_by_reason.get(reason, 0) + 1
    counts["flagged_by_reason"] = dict(sorted(flagged_by_reason.items()))

    # Genuine open gaps: reasons that are not a checker error and
    # not a pass, but work still owed before publish. Today that is
    # only no_reviewer. The section names the gap, the item keys,
    # and the note; it never invents the missing reviewer. A
    # flagged no_reviewer is still an open gap: the flag says a
    # reviewer must be assigned before publish.
    open_gaps = {}
    missing_reviewer = [i["question_key"] for i in item_results
                        if "no_reviewer" in i["reasons"]
                        or "no_reviewer" in (i.get("flagged_reasons")
                                             or [])]
    if missing_reviewer:
        open_gaps["no_reviewer"] = {
            "count": len(missing_reviewer),
            "items": missing_reviewer,
            "note": NO_REVIEWER_NOTE}

    # Verdict: never practice_ready or publish_ready while a site
    # defect is open or exam_v2 is off. A flagged item is not
    # publish ready either: a reviewer must confirm it first.
    blocked = []
    open_defects = facts.get("blocked_by_site")
    if open_defects is None:
        open_defects = list(SITE_DEFECTS)
    for defect in open_defects:
        if defect in SITE_DEFECTS:
            blocked.append(defect)
    if not facts.get("exam_v2"):
        blocked.append("exam_v2_off")
    exam_failed = [c["check"] for c in exam_checks if not c["pass"]]
    publish_ready = (not blocked and not exam_failed
                     and counts["held"] == 0
                     and counts["ready_with_flag"] == 0
                     and counts["ready"] > 0)
    practice_ready = False
    if "EXAM-004" in open_defects or not facts.get("exam_v2"):
        practice_ready = False
    verdict = {"publish_ready": publish_ready,
               "practice_ready": practice_ready,
               "blocked_by_site": sorted(set(blocked)),
               "exam_checks_failed": exam_failed}

    # A site domain that disagrees with the reviewed map row for
    # the same key is a warning, not a silent pass: the site
    # domain wins, but the report names the disagreement so a
    # later audit can see it.
    topic_warnings = []
    if domain_map:
        for q in questions:
            site_domain = _nonempty_str(q.get("domain"))
            map_domain = _nonempty_str(
                _sidecar_lookup(domain_map, q.get("question_key", "?")))
            if (site_domain is not None and map_domain is not None
                    and site_domain != map_domain):
                topic_warnings.append(
                    {"question_key": q.get("question_key", "?"),
                     "site_domain": site_domain,
                     "map_domain": map_domain})

    # ORDER-023 A8 gate summary: every explanation record topic
    # that differs from the mapped domain, with both values, so
    # the count is visible without digging into the items. The
    # count is 0 when the gate is off or every record matches.
    topic_mismatches = []
    for item in item_results:
        detail = item.get("topic_mismatch")
        if detail is not None:
            topic_mismatches.append(
                {"question_key": item["question_key"],
                 "record_topic": detail["record_topic"],
                 "mapped_domain": detail["mapped_domain"]})

    return {"exam_code": exam_code,
            "generated_by": "check_publish_ready.py (build step 0b)",
            "counts": counts,
            "verdict": verdict,
            "open_gaps": open_gaps,
            "topic_mismatches": {
                "checked": explanation_topics is not None,
                "count": len(topic_mismatches),
                "items": topic_mismatches,
                "note": (("explanation record topics checked from "
                          + explanations_dir
                          if explanations_dir is not None
                          else "explanation record topics checked")
                         if explanation_topics is not None
                         else "explanation record topics not checked: "
                              "no --explanations-dir given")},
            "domain_map": {
                "consulted": domain_map is not None,
                "path": domain_map_path,
                "note": (("domain map consulted from " + domain_map_path
                          if domain_map_path is not None
                          else "domain map consulted")
                         if domain_map is not None
                         else "domain map not consulted: "
                              "no --domain-map given")},
            "topic_warnings": topic_warnings,
            "exam_checks": exam_checks,
            "sqlite": sqlite_check,
            "items": item_results}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check whether a site v2 import file is publish ready.")
    parser.add_argument("v2file", help="site v2 import file (JSON)")
    parser.add_argument("--facts", required=True,
                        help="exam facts file (JSON, workbook or Template v1 data)")
    parser.add_argument("--registry",
                        help="question_types.json to read publishable flags from "
                             "(default: vendor copy in this repo)")
    parser.add_argument("--db",
                        help="throwaway sqlite sandbox from the import gate (optional)")
    parser.add_argument("--topics",
                        help="topics sidecar JSON (topics-<exam>.json, the "
                             "same file build_template_v1.py --topics reads; "
                             "default: topics-<exam>.json next to the "
                             "--references file when present)")
    parser.add_argument("--references",
                        help="references sidecar JSON "
                             "(references-verified.json, the same file "
                             "build_template_v1.py --references reads)")
    parser.add_argument("--domain-map",
                        help="reviewed domain-mapping report JSON "
                             "(phase-reports/domain-mapping.json). The "
                             "checker reads the mapped domain from it. "
                             "Omitted means the map is not consulted "
                             "and the report says so.")
    parser.add_argument("--explanations-dir",
                        help="authoring explanations directory "
                             "(exams/<CODE>/authoring/explanations/, "
                             "one JSON record per question). The "
                             "checker compares each record topic "
                             "with the mapped domain and holds a "
                             "mismatched item with reason "
                             "topic_mismatch (ORDER-023 A8). Omitted "
                             "means the gate is off and the report "
                             "says so. The gate never fails the run.")
    parser.add_argument("--ready-flags",
                        help="ready-flags sidecar JSON "
                             "(exams/<CODE>/review/ready-flags-<CODE>.json, "
                             "written by write_ready_flags.py). A reason "
                             "the sidecar names for an item becomes a "
                             "t436u flag instead of a hold, and the item "
                             "status becomes ready_with_flag. Omitted "
                             "means every reason is a hold, as before.")
    parser.add_argument("--report",
                        help="write the JSON report to this path")
    args = parser.parse_args(argv)

    try:
        v2file = _load_json(args.v2file)
        facts = _load_json(args.facts)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if not isinstance(v2file, dict) or "questions" not in v2file:
        print("v2 file must be a JSON object with exam and questions",
              file=sys.stderr)
        return 1
    if not isinstance(facts, dict):
        print("facts file must be a JSON object", file=sys.stderr)
        return 1

    # Sidecars: topics and references the v2 file itself does not
    # carry. A sidecar given on the command line must exist and be
    # valid; a missing or invalid file is an error, not a silent
    # pass. When --topics is omitted, the topics sidecar is looked
    # for next to the --references file, the same default discovery
    # build_template_v1.py uses.
    try:
        topics = {}
        references = {}
        if args.references:
            references = _normalize_references(_load_json(args.references))
        topics_path = args.topics
        if topics_path is None and args.references:
            exam_code = (v2file.get("exam") or {}).get("exam_code") or ""
            candidate = Path(args.references).parent / (
                "topics-%s.json" % exam_code.strip())
            if candidate.is_file():
                topics_path = str(candidate)
        if topics_path is not None:
            topics = _normalize_topics(_load_json(topics_path))
        facts = apply_sidecars(facts, topics, references)
        # The domain map is an explicit flag, not silent
        # discovery. A map file passed on the command line must
        # exist and be valid; a missing or invalid file is an
        # error, not a silent pass, the same rule as an explicitly
        # passed sidecar. When the flag is omitted, the map is
        # simply not consulted.
        domain_map = None
        domain_map_path = None
        if args.domain_map is not None:
            domain_map = _normalize_domain_map(_load_json(args.domain_map))
            domain_map_path = str(args.domain_map)
        # The explanations dir is an explicit flag, not silent
        # discovery. A dir passed on the command line must exist
        # and be a directory; a missing path is an error, not a
        # silent pass, the same rule as an explicitly passed
        # sidecar. When the flag is omitted, the gate is off.
        # A bad record file inside the dir is skipped by the
        # loader, never a run failure (ORDER-023 A8).
        explanation_topics = None
        explanations_dir = None
        if args.explanations_dir is not None:
            explanations_dir = Path(args.explanations_dir)
            if not explanations_dir.is_dir():
                raise ValueError("explanations dir not found: "
                                 + str(args.explanations_dir))
            explanation_topics = _load_explanation_topics(
                explanations_dir)
            explanations_dir = str(explanations_dir)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1

    registry = {}
    if args.registry:
        try:
            registry = _load_json(args.registry)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    else:
        here = Path(__file__).resolve().parent.parent
        vendor = here / "vendor" / "certpassly-exam-pipeline" / "reference" \
            / "site-format" / "v2" / "question_types.json"
        if vendor.exists():
            registry = _load_json(vendor)

    report = build_report(v2file, facts, registry, args.db,
                          domain_map, domain_map_path,
                          explanation_topics, explanations_dir,
                          args.ready_flags)
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
