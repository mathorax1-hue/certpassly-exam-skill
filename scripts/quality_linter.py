#!/usr/bin/env python3
"""Deterministic explanation linting, quarantine classification, and scorecards."""
from __future__ import annotations

from collections import Counter
import csv
import io
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import new_dir, write
import automated_builder as ab
import fleet_recovery as fr
import pre_ai_gatekeeper as gate

ROOT_CAUSES = (
    "source_match_gap", "domain_mismatch", "forbidden_phrase", "pass1_needs_review",
    "pass2_rejected", "broken_source", "ambiguous_answer",
)
STOP = set("""
a an the and or of to in on for with by from as at is are be been being this that these those
it its into than then their there they them which what when where who how why use using used
can could should would will may must do does did not no yes only all any each other more most
one two true false add create set make your you we our if so such also both either
""".split())
NUMBERS = {
    "0": "zero", "1": "one", "2": "two", "3": "three", "4": "four", "5": "five",
    "6": "six", "7": "seven", "8": "eight", "9": "nine", "10": "ten",
    "11": "eleven", "12": "twelve",
}
IRREGULAR = {
    "axes": "axis", "children": "child", "indices": "index", "indexes": "index",
    "criteria": "criterion", "data": "data", "people": "person",
}

# Only explicit option references are treated as letters. Technical terms such as
# "Plan B", "Type A", and parenthesized abbreviations are not automatically options.
LETTER = r"[A-Z]"
REF = re.compile(
    r"(?i:\b(?:options?|choices?|answers?|alternatives?|selections?)\b)"
    r"\s*(?:(?i:is|are)\s+)?[:#]?\s*"
    r"(\(?[A-Z]\)?(?:\s*(?:,|/|&|(?i:and)|(?i:or))\s*\(?[A-Z]\)?)*)"
    r"(?![A-Za-z0-9])")
PREFIX_REF = re.compile(r"(?:^|[;\n]\s*|\.\s+)([A-Z])[.)]\s+(?=[A-Z][a-z])")
PAREN_REF = re.compile(r"\(([A-Z])\)")
CORRECT_REF = re.compile(
    r"(?i:\b(?:correct|right)\s+(?:answer|option|choice)s?\s*(?:is|are|:|=)\s*)"
    r"(?i:options?|choices?)?\s*"
    r"(\(?[A-Z]\)?(?:\s*(?:,|&|(?i:and))\s*\(?[A-Z]\)?)*)(?![A-Za-z0-9])")
ASSERT_REF = re.compile(
    r"(?i:\b(?:options?|choices?|answers?)\s+)"
    r"(\(?[A-Z]\)?(?:\s*(?:,|&|(?i:and))\s*\(?[A-Z]\)?)*)"
    r"\s+(?i:is|are)\s+(?i:the\s+)?(?i:correct|right)\b")


def norm(text):
    return " ".join(unicodedata.normalize("NFKC", text or "").casefold().split())


def stem_word(word):
    word = IRREGULAR.get(word, word)
    if len(word) > 5 and word.endswith("ization"):
        return word[:-7]
    if len(word) > 5 and word.endswith("ation"):
        return word[:-5]
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("ing"):
        return word[:-3]
    if len(word) > 4 and word.endswith("ed"):
        return word[:-2]
    if len(word) > 3 and word.endswith("es") and not word.endswith(("ses", "xes")):
        return word[:-1]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def tokens(text):
    return re.findall(r"[a-z0-9]+(?:[.+#-][a-z0-9]+)*", norm(text))


def related(a, b):
    a, b = stem_word(a), stem_word(b)
    if a == b:
        return True
    if NUMBERS.get(a) == b or NUMBERS.get(b) == a:
        return True
    if len(a) >= 5 and len(b) >= 5:
        n = 0
        for x, y in zip(a, b):
            if x != y:
                break
            n += 1
        return n >= 5 and n >= min(len(a), len(b)) - 2
    return False


def letters(group):
    return re.findall(r"(?<![A-Za-z])[A-Z](?![A-Za-z])", group)


def referenced_letters(explanation):
    refs = []
    for pattern in (REF, CORRECT_REF, PREFIX_REF):
        for m in pattern.finditer(explanation):
            for letter in letters(m.group(1)):
                if letter not in refs:
                    refs.append(letter)
    # A parenthesized capital letter is an option reference when it begins a clause
    # or follows a list marker. Avoid acronyms and ordinary parenthetical text.
    for m in PAREN_REF.finditer(explanation):
        before = explanation[:m.start()].rstrip()
        after = explanation[m.end():]
        if (not before or before[-1] in ".;,:") or re.match(
                r"\s+(?:is|are|was|were)\s+(?:correct|incorrect|wrong)\b", after, re.I):
            letter = m.group(1)
            if letter not in refs:
                refs.append(letter)
    return refs


def addresses(choice, explanation):
    c, e = norm(choice), norm(explanation)
    c = c.strip(" .;:")
    if not c:
        return False
    if re.search(r"(?<!\w)" + re.escape(c) + r"(?!\w)", e):
        return True
    split = lambda value: re.sub(r"(?<=[a-z])(?=[A-Z])", " ", value or "")
    ct = tokens(split(choice))
    et = tokens(split(explanation))
    if not ct:
        return False
    meaningful = [t for t in ct if t not in STOP and (len(t) > 2 or any(ch.isdigit() for ch in t))]
    if not meaningful:
        meaningful = ct
    hits = sum(any(related(t, x) for x in et) for t in meaningful)
    if hits:
        return True
    # Percentages may be written out.
    if "%" in c:
        nums = re.findall(r"\d+(?:\.\d+)?", c)
        if nums and all(n in et or NUMBERS.get(n) in et for n in nums):
            return True
    return False


def lint(q, explanation, domain, official_domains):
    """Return deterministic errors. An empty list means the explanation may proceed."""
    errors = list(ab.explanation_errors(explanation))
    names = [d["name"] if isinstance(d, dict) else d for d in official_domains]
    if not isinstance(domain, str) or domain not in names:
        errors.append("domain_not_official")
    for match in gate.forbidden_matches([q, {"domain": domain, "explanation": explanation}]):
        errors.append("forbidden_or_held_content: matched " + repr(match))
    if not isinstance(explanation, str) or not explanation.strip():
        errors.append("explanation_rationale_missing")
        return list(dict.fromkeys(errors))

    if any(unicodedata.category(ch) in ("Cc", "Cf") and ch not in ("\n", "\t")
           for ch in explanation):
        errors.append("explanation_control_character")
    if re.search(r"[\r\n\t]|  +|^\s|\s$", explanation):
        errors.append("explanation_whitespace")
    if re.search(r"(?:\*\*|(?<!\w)__[^_]+__(?!\w)|\x60|^#{1,6}\s|\[[^\]]+\]\([^)]+\))", explanation):
        errors.append("explanation_markup")
    if "\ufffd" in explanation:
        errors.append("explanation_replacement_character")
    if explanation.rstrip() and explanation.rstrip()[-1] not in ".!?":
        errors.append("explanation_missing_terminal_punctuation")

    learner = q.get("learner", {}) if isinstance(q, dict) else {}
    choices = [fr.flat(c) for c in learner.get("choices", [])]
    answer = q.get("answer", {}).get("answer_key") if isinstance(q, dict) else None
    if (not isinstance(answer, list) or not answer
            or any(type(i) is not int or not 0 <= i < len(choices) for i in answer)):
        errors.append("invalid_answer_key")
        return list(dict.fromkeys(errors))

    valid = {chr(ord("A") + i) for i in range(min(len(choices), 26))}
    correct = {chr(ord("A") + i) for i in answer}
    refs = referenced_letters(explanation)
    for letter in refs:
        if letter not in valid:
            errors.append("explanation_unknown_option: " + letter)

    asserted = set()
    for pattern in (CORRECT_REF, ASSERT_REF):
        for m in pattern.finditer(explanation):
            asserted.update(letters(m.group(1)))
    if asserted and asserted != correct:
        errors.append("explanation_answer_key_mismatch")

    for i in answer:
        letter = chr(ord("A") + i)
        if letter not in refs and not addresses(choices[i], explanation):
            errors.append("explanation_does_not_address_answer: " + letter)

    # Reject a rationale that merely restates the answer.
    words = tokens(explanation)
    if len(set(words)) < 5:
        errors.append("explanation_rationale_missing")
    return list(dict.fromkeys(errors))


def classify(reasons):
    """Tag quarantine reasons without guessing. Preserve an explicit fallback."""
    if reasons is None:
        values = []
    elif isinstance(reasons, str):
        values = [reasons]
    elif isinstance(reasons, dict):
        values = [str(reasons.get(k, "")) for k in ("reason", "previous_reason") if reasons.get(k)]
    else:
        values = [str(r) for r in reasons]
    tags = []

    def add(tag):
        if tag not in tags:
            tags.append(tag)

    for value in values:
        low = value.casefold()
        if not low.strip():
            continue
        if re.search(r"source_verification|source_match|source occurrence|unmatched|no matching source", low):
            add("source_match_gap")
        if re.search(r"forbidden|affiliated with|endorsed_by", low):
            add("forbidden_phrase")
        if re.search(r"domain_rejected|domain_not_official|domain_mismatch|domain_pair|existing_domain|"
                     r"outside.*syllabus|official domain|does not fit.*domain|domain.*does not", low):
            add("domain_mismatch")
        if re.search(r"conflict|ambigu|independent_answer_disagreement|alias_answer_disagreement|"
                     r"multiple correct|more than one correct|recorded answer.*(?:wrong|incorrect)", low):
            add("ambiguous_answer")
        if re.search(r"empty_|invalid_option|duplicate_options|invalid_true_false|invalid_answer|"
                     r"answer_count|unsupported_question|malformed|learner_content|visual|image|"
                     r"broken_source|preflight_hygiene|phase1_unavailable", low):
            add("broken_source")
        if "author_flagged" in low or "author_reason_present" in low or "needs_review" in low:
            add("pass1_needs_review")
        if re.search(r"explanation_rejected|verifier_reason|pass2|independent_answer_disagreement|"
                     r"verifier_response|previously_quarantined", low):
            add("pass2_rejected")
    if not tags:
        tags.append("other")
    return tags


def tag_quarantine(items):
    out = {}
    for key, reasons in items.items():
        values = [reasons] if isinstance(reasons, str) else (
            [str(reasons.get("reason", "")), str(reasons.get("previous_reason", ""))]
            if isinstance(reasons, dict) else list(reasons))
        values = [v for v in values if v]
        tags = classify(values)
        out[key] = {"root_cause": tags[0], "root_causes": tags, "reasons": values}
    return out


COLUMNS = (
    "exam_code", "canonical_exam", "vendor", "status", "gatekeeper_status",
    "original", "verified", "quarantined", "pre_quarantined", "cache_hits",
    "cache_hit_percent", "ai_questions", "ai_reviews_saved", "root_causes", "blockers",
)


def _cell(value):
    if value is None:
        return ""
    if isinstance(value, (list, tuple, set)):
        value = "; ".join(str(v) for v in value)
    if isinstance(value, dict):
        value = "; ".join(f"{k}={v}" for k, v in sorted(value.items()))
    text = " ".join(str(value).split())
    # Prevent spreadsheet formula execution.
    if text.startswith(("=", "+", "-", "@")):
        text = "'" + text
    return text


def render_scorecard(rows, title="Exam Builder v3 scorecard"):
    rows = list(rows)
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=COLUMNS, delimiter="\t", lineterminator="\n",
                            extrasaction="ignore")
    writer.writeheader()
    for row in rows:
        writer.writerow({k: _cell(row.get(k, "")) for k in COLUMNS})
    statuses = Counter(str(r.get("status", "")) for r in rows)
    totals = {k: sum(int(r.get(k) or 0) for r in rows)
              for k in ("original", "verified", "quarantined", "pre_quarantined",
                        "cache_hits", "ai_questions", "ai_reviews_saved")}
    lines = ["# " + title, "", f"Catalog exams: {len(rows)}.", "",
             "| Status | Exams |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in sorted(statuses.items())]
    lines += ["", "| Measure | Count |", "|---|---:|"]
    lines += [f"| {k} | {v} |" for k, v in totals.items()]
    lines += ["", "| Exam | Status | Gatekeeper | Original | Verified | Quarantined | AI questions | Blockers |",
              "|---|---|---|---:|---:|---:|---:|---|"]
    for r in rows:
        vals = [_cell(r.get(k, "")).replace("|", "/") for k in
                ("exam_code", "status", "gatekeeper_status", "original", "verified",
                 "quarantined", "ai_questions", "blockers")]
        lines.append("| " + " | ".join(vals) + " |")
    lines.append("")
    return buf.getvalue(), "\n".join(lines)


def write_scorecard(output, rows, title="Exam Builder v3 scorecard", master=False):
    output = Path(output)
    if not output.exists():
        new_dir(output)
    tsv, md = render_scorecard(rows, title)
    write(output / ("MASTER-SCORECARD.tsv" if master else "scorecard.tsv"), tsv.encode())
    write(output / "SCORECARD.md", md.encode())
    return {"tsv": str(output / ("MASTER-SCORECARD.tsv" if master else "scorecard.tsv")),
            "markdown": str(output / "SCORECARD.md")}
