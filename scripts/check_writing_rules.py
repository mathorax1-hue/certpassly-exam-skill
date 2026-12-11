#!/usr/bin/env python3
"""Checker for the machine-checkable writing rules WR-MC-1 to WR-MC-10.

Source of the rules: raw-exam docs/WRITING-RULES.md, section 11. The rules
file is the authority; if this script and that file disagree, the file wins.

Reading grade (WR-MC-2) uses the Flesch-Kincaid grade formula, computed with
the standard library only:

    grade = 0.39 * (words / sentences) + 11.8 * (syllables / words) - 15.59

Syllables are counted with a documented heuristic: count groups of adjacent
vowels (a, e, i, o, u, y) in each word, subtract one for a silent trailing
"e" when the word has more than one group, add one for a trailing "le"
preceded by a consonant, and count at least one syllable per word. This is
an approximation, not a dictionary lookup, and it is applied the same way
to every page so results are comparable.

Input: one JSON file describing a page or an explanation. Shape:

    {
      "page_type": "exam" | "vendor" | "certification" | "explanation",
      "title": "SYN-100 Practice Test | CertPassly",
      "meta_description": "...",
      "breadcrumb": ["Home", "Vendor X", "SYN-100"],
      "body": "Prose text. Marked official quotes sit in double quotes.",
      "official_quotes": ["verbatim official quote, without quote marks"],
      "fact_tables": ["Exam snapshot", "Exam format", "Skills measured",
                      "Cost and scheduling", "Candidate profile"],
      "facts_checked_line": "Official facts checked: 2026-12-01",
      "faq": [{"question": "...", "answer": "..."}],
      "structured_data": {
        "BreadcrumbList": {"items": [{"name": "Home"}, {"name": "SYN-100"}]},
        "EducationalOccupationalCredential": {"name": "..."}
      },
      "explanation": {
        "text": "Option A is right because ... \"official quote\" ... Source: https://...",
        "correct_option": {"label": "A", "text": "Alpha service"},
        "wrong_options": [{"label": "B", "text": "Beta service"}],
        "source_url": "https://..."
      },
      "other_pages": [
        {"id": "other-page", "title": "...", "meta_description": "...",
         "body": "...", "faq_answers": ["..."]}
      ],
      "normalization_names": ["SYN-100", "Synthetic Vendor"],
      "allowlist_sentences": ["One approved site-wide legal footer sentence."]
    }

Only the fields a rule needs are required. A missing field fails the rule
that needs it, except where the rule is marked not applicable (WR-MC-7 and
WR-MC-8 do not apply to page_type "explanation"; WR-MC-10 applies only to
explanations, and a page without an "explanation" object passes it as
not applicable).

WR-MC-9 normalisation replaces exam codes (tokens like SYN-100), official
names given in "normalization_names", standalone numbers and ISO dates with
placeholders before comparing pages. Thresholds from the rules file:
5-gram Jaccard 0.20 or higher fails, meta token Jaccard 0.80 or higher
fails, any shared 12-word sequence fails, any shared 10-word FAQ sequence
fails, any shared sentence of 8 or more words fails (except the section 4
allowlist: official titles and codes, verbatim official quotes, the five
fact-table titles, breadcrumb labels, the approved legal footer, and
navigation or button labels).

Banned strings (WR-MC-5) are the section 11 machine list from the rules
file. Two phrases named in section 9 but not in the section 11 machine
list, "landscape of" and "leverage", are not machine-failed here; the
section 11 list is the machine-checkable authority. Competitor names live
in the companion file SEO-INTENT-RULES.md, which is not in this repo, so
they are loaded only when the caller passes --competitor-names (one name
per line). The "exam dump" exception follows the rules file: it may appear
only in an FAQ answer that also contains "does not provide dumps" or
"do not provide dumps".

No question text and no answer keys appear in this script or its tests.
Standard library only. No prose is written by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from pathlib import Path

DASHES = ("‐", "‑", "‒", "–", "—", "―", "−")  # U+2010..U+2015 and U+2212
DASH_RE = re.compile("[\u2010\u2011\u2012\u2013\u2014\u2015\u2212]")
EMOJI_RE = re.compile(
    "[\U0001F000-\U0001FAFF\U00002700-\U000027BF\U00002600-\U000026FF\U0000FE0F]"
)
REVIEW_RE = re.compile(r"Review|AggregateRating|ratingValue")

BANNED = (
    "innovior",
    "free update",
    "free updates",
    "guaranteed pass",
    "100% pass",
    "pass guarantee",
    "real exam questions",
    "actual exam questions",
    "exact exam questions",
    "braindump",
    "brain dump",
    "unlock your potential",
    "world-class",
    "carefully crafted",
    "comprehensive suite",
    "one-stop shop",
    "in today's fast-paced",
    "delve",
    "nestled",
    "tapestry",
    "it's important to note",
    "furthermore",
    "moreover",
)

FACT_TABLE_HEADINGS = (
    "Exam snapshot",
    "Exam format",
    "Skills measured",
    "Cost and scheduling",
    "Candidate profile",
)
STRUCTURED_TYPES = (
    "BreadcrumbList",
    "EducationalOccupationalCredential",
)
# G100 (FULL-PLAN section 23): the site emits no Course node and no
# FAQPage node by design, so neither is a required structured-data
# type, and WR-MC-8 fails when either one is present.
DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")
CODE_RE = re.compile(r"\b[A-Z]{2,}\s*-\s*\d[\dA-Z]*\b")
NUMBER_RE = re.compile(r"\b\d+(?:\.\d+)?\b")
WORD_RE = re.compile(r"[A-Za-z0-9]+(?:['-][A-Za-z0-9]+)?")
VOWEL_GROUP_RE = re.compile(r"[aeiouy]+", re.I)

# WR-MC-9 thresholds from the rules file.
SHINGLE_N = 5
SHINGLE_JACCARD_LIMIT = 0.20
META_JACCARD_LIMIT = 0.80
LONG_SEQUENCE_WORDS = 12
FAQ_SEQUENCE_WORDS = 10
MIN_SHARED_SENTENCE_WORDS = 8


def _words(text: str) -> list[str]:
    return WORD_RE.findall(text)


def _count_syllables(word: str) -> int:
    w = re.sub(r"[^a-z]", "", word.lower())
    if not w:
        return 0
    groups = len(VOWEL_GROUP_RE.findall(w))
    if w.endswith("e") and groups > 1:
        groups -= 1
    if w.endswith("le") and len(w) > 2 and w[-3] not in "aeiouy":
        groups += 1
    return max(groups, 1)


def _strip_quoted(text: str) -> str:
    """Remove double-quoted spans (marked official quotes)."""
    return re.sub(r'"[^"]*"', " ", text)


def _sentences(text: str) -> list[str]:
    parts = [p.strip() for p in re.split(r"(?<=[.!?])\s+", text.strip()) if p.strip()]
    return parts


def _norm_ws(text: str) -> str:
    return " ".join(text.split()).lower()


def _normalize_for_compare(text: str, names: list[str]) -> str:
    out = _strip_quoted(text)
    for name in names:
        if name:
            out = out.replace(name, " NAME ")
    out = CODE_RE.sub(" CODE ", out)
    out = DATE_RE.sub(" DATE ", out)
    out = NUMBER_RE.sub(" NUM ", out)
    return _norm_ws(out)


def _shingles(words: list[str], n: int) -> set[tuple[str, ...]]:
    return {tuple(words[i:i + n]) for i in range(max(0, len(words) - n + 1))}


def _jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 0.0
    return len(a & b) / len(a | b)


def _all_text(page: dict) -> str:
    parts = [str(page.get("title") or ""), str(page.get("meta_description") or "")]
    parts.extend(str(b) for b in (page.get("breadcrumb") or []))
    body = page.get("body") or ""
    if isinstance(body, list):
        parts.extend(str(p) for p in body)
    else:
        parts.append(str(body))
    for pair in page.get("faq") or []:
        if isinstance(pair, dict):
            parts.append(str(pair.get("question") or ""))
            parts.append(str(pair.get("answer") or ""))
    expl = page.get("explanation") or {}
    if isinstance(expl, dict):
        parts.append(str(expl.get("text") or ""))
    return "\n".join(parts)


def _body_text(page: dict) -> str:
    body = page.get("body") or ""
    if isinstance(body, list):
        text = " ".join(str(p) for p in body)
    else:
        text = str(body)
    for pair in page.get("faq") or []:
        if isinstance(pair, dict):
            text += " " + str(pair.get("answer") or "")
    return text


def _rule(rule_id: str, passed: bool, details: list[str],
          not_applicable: bool = False) -> dict:
    return {
        "rule": rule_id,
        "passed": passed,
        "not_applicable": not_applicable,
        "details": details,
    }


def check(page: dict, competitor_names: list[str] | None = None,
          packaged_answer: dict | None = None) -> dict:
    competitor_names = competitor_names or []
    page_type = str(page.get("page_type") or "exam")
    body = _body_text(page)
    prose = _strip_quoted(body)
    # Also drop explicitly listed official quotes from the prose checks.
    for quote in page.get("official_quotes") or []:
        prose = prose.replace(str(quote), " ")
    sentences = _sentences(prose)
    sentence_words = [_words(s) for s in sentences]
    rules: dict[str, dict] = {}

    # WR-MC-1 Sentence length: each body sentence 25 words or fewer,
    # page average 20 words or fewer (official quotes excluded).
    details = []
    over = [(s, len(w)) for s, w in zip(sentences, sentence_words) if len(w) > 25]
    for s, n in over:
        details.append(f"sentence of {n} words exceeds 25: {s[:80]}")
    avg = (sum(len(w) for w in sentence_words) / len(sentence_words)
           if sentence_words else 0.0)
    if avg > 20:
        details.append(f"average sentence length {avg:.1f} exceeds 20 words")
    if not sentences:
        details.append("no body sentences found")
    rules["WR-MC-1"] = _rule("WR-MC-1", not details, details)

    # WR-MC-2 Reading grade: Flesch-Kincaid grade 9.0 or lower; target 6-8.
    details = []
    total_words = sum(len(w) for w in sentence_words)
    total_syll = sum(_count_syllables(w) for ws in sentence_words for w in ws)
    if sentences and total_words:
        grade = (0.39 * (total_words / len(sentences))
                 + 11.8 * (total_syll / total_words) - 15.59)
        details.append(
            f"Flesch-Kincaid grade {grade:.1f} "
            f"({total_words} words, {len(sentences)} sentences, "
            f"{total_syll} syllables; target 6.0-8.0, limit 9.0)")
        passed = grade <= 9.0
    else:
        details.append("no body prose to grade")
        passed = False
    rules["WR-MC-2"] = _rule("WR-MC-2", passed, details)

    # WR-MC-3 Dash characters.
    text = _all_text(page)
    found = sorted(set(DASH_RE.findall(text)))
    rules["WR-MC-3"] = _rule(
        "WR-MC-3", not found,
        [f"dash character U+{ord(c):04X} present" for c in found])

    # WR-MC-4 Emojis.
    found_emoji = sorted(set(EMOJI_RE.findall(text)))
    rules["WR-MC-4"] = _rule(
        "WR-MC-4", not found_emoji,
        [f"emoji or dingbat U+{ord(c):04X} present" for c in found_emoji])

    # WR-MC-5 Banned strings (case-insensitive), with the exam-dump exception.
    details = []
    lowered = _norm_ws(text)
    for phrase in list(BANNED) + [n.lower() for n in competitor_names]:
        if phrase and phrase.lower() in lowered:
            details.append(f"banned string present: {phrase}")
    if "exam dump" in lowered or "exam dumps" in lowered:
        ok = False
        for pair in page.get("faq") or []:
            if isinstance(pair, dict):
                ans = _norm_ws(str(pair.get("answer") or ""))
                if ("exam dump" in ans or "exam dumps" in ans) and (
                        "does not provide dumps" in ans
                        or "do not provide dumps" in ans):
                    ok = True
        if not ok:
            details.append(
                "exam dump(s) used outside an FAQ answer that says "
                "CertPassly does not provide dumps")
    rules["WR-MC-5"] = _rule("WR-MC-5", not details, details)

    # WR-MC-6 Title and meta.
    details = []
    title = str(page.get("title") or "")
    meta = str(page.get("meta_description") or "")
    if not title:
        details.append("title missing")
    else:
        if len(title) > 70:
            details.append(f"title is {len(title)} characters, over 70")
        if "CertPassly" not in title:
            details.append("title does not contain CertPassly")
    if not meta:
        details.append("meta description missing")
    else:
        if not 120 <= len(meta) <= 160:
            details.append(
                f"meta description is {len(meta)} characters, outside 120-160")
        if _norm_ws(meta) == _norm_ws(title):
            details.append("meta description duplicates the title")
    others = page.get("other_pages") or []
    for other in others:
        if isinstance(other, dict):
            if str(other.get("title") or "") and _norm_ws(
                    str(other.get("title"))) == _norm_ws(title) and title:
                details.append("title is not unique against another page")
            if str(other.get("meta_description") or "") and _norm_ws(
                    str(other.get("meta_description"))) == _norm_ws(meta) and meta:
                details.append(
                    "meta description is not unique against another page")
    rules["WR-MC-6"] = _rule("WR-MC-6", not details, details)

    # WR-MC-7 Required fields on vendor, certification and exam pages.
    if page_type == "explanation":
        rules["WR-MC-7"] = _rule(
            "WR-MC-7", True, ["not applicable to an explanation"],
            not_applicable=True)
    else:
        details = []
        if not title:
            details.append("unique title missing")
        if not meta:
            details.append("unique meta description missing")
        breadcrumb = page.get("breadcrumb") or []
        if not breadcrumb:
            details.append("visible breadcrumb missing")
        tables = page.get("fact_tables") or []
        table_text = " ".join(str(t) for t in tables)
        for heading in FACT_TABLE_HEADINGS:
            if heading not in table_text:
                details.append(f"fact-table heading missing: {heading}")
        checked = str(page.get("facts_checked_line") or "")
        if not re.search(r"Official facts checked: \d{4}-\d{2}-\d{2}", checked):
            details.append(
                "Official facts checked: YYYY-MM-DD line missing")
        faq = page.get("faq") or []
        if len(faq) < 5:
            details.append(f"only {len(faq)} FAQ pairs, need at least 5")
        sd = page.get("structured_data") or {}
        for kind in STRUCTURED_TYPES:
            if kind not in sd:
                details.append(f"JSON-LD missing: {kind}")
        if REVIEW_RE.search(json.dumps(sd)):
            details.append(
                "review or rating markup present in structured data")
        rules["WR-MC-7"] = _rule("WR-MC-7", not details, details)

    # WR-MC-8 Structured data match.
    if page_type == "explanation":
        rules["WR-MC-8"] = _rule(
            "WR-MC-8", True, ["not applicable to an explanation"],
            not_applicable=True)
    else:
        details = []
        sd = page.get("structured_data") or {}
        visible = _norm_ws(_all_text(page))
        if "Course" in sd:
            # G100: the site emits no Course node by design.
            details.append("Course node present; the site emits none")
        if "FAQPage" in sd:
            # G100: the site emits no FAQPage node by design.
            details.append("FAQPage node present; the site emits none")
        cred = sd.get("EducationalOccupationalCredential") or {}
        if isinstance(cred, dict):
            cname = _norm_ws(str(cred.get("name") or ""))
            if cname and cname not in visible:
                details.append(
                    "credential name does not appear in visible text")
        crumbs = sd.get("BreadcrumbList") or {}
        if isinstance(crumbs, dict):
            for item in crumbs.get("items") or []:
                if isinstance(item, dict):
                    nm = _norm_ws(str(item.get("name") or ""))
                    if nm and nm not in visible:
                        details.append(
                            f"breadcrumb name not in visible text: {nm}")
        if not sd:
            details.append("no structured data supplied")
        rules["WR-MC-8"] = _rule("WR-MC-8", not details, details)

    # WR-MC-9 Near-duplicate detection against other_pages.
    details = []
    names = list(page.get("normalization_names") or [])
    own_norm = _normalize_for_compare(body, names)
    own_words = _words(own_norm)
    own_sentences = [s for s in _sentences(_strip_quoted(body)) if s.strip()]
    allowlist = {_norm_ws(s) for s in (page.get("allowlist_sentences") or [])}
    allowlist |= {_norm_ws(h) for h in FACT_TABLE_HEADINGS}
    allowlist |= {_norm_ws(str(b)) for b in (page.get("breadcrumb") or [])}
    for quote in page.get("official_quotes") or []:
        allowlist.add(_norm_ws(str(quote)))
    for other in others:
        if not isinstance(other, dict):
            continue
        oid = str(other.get("id") or "other page")
        other_body = str(other.get("body") or "")
        other_norm = _normalize_for_compare(other_body, names)
        other_words = _words(other_norm)
        # 1. Shared sentence of 8 or more words.
        for s in own_sentences:
            if len(_words(s)) >= MIN_SHARED_SENTENCE_WORDS:
                ns = _norm_ws(s)
                if ns in allowlist:
                    continue
                if ns in _norm_ws(_strip_quoted(other_body)):
                    details.append(
                        f"sentence shared with {oid}: {s[:60]}")
        # 2. 5-gram Jaccard 0.20 or higher.
        jac = _jaccard(_shingles(own_words, SHINGLE_N),
                       _shingles(other_words, SHINGLE_N))
        if jac >= SHINGLE_JACCARD_LIMIT:
            details.append(
                f"5-gram Jaccard {jac:.2f} with {oid} at or over 0.20")
        # 3. Shared 12-word sequence.
        own_12 = _shingles(own_words, LONG_SEQUENCE_WORDS)
        other_12 = _shingles(other_words, LONG_SEQUENCE_WORDS)
        if own_12 & other_12:
            details.append(f"12-word sequence shared with {oid}")
        # 4. Meta token Jaccard 0.80 or higher.
        meta_jac = _jaccard(set(_words(_norm_ws(meta))),
                            set(_words(_norm_ws(
                                str(other.get("meta_description") or "")))))
        if meta and meta_jac >= META_JACCARD_LIMIT:
            details.append(
                f"meta token Jaccard {meta_jac:.2f} with {oid} "
                "at or over 0.80")
        # 5. FAQ answers share a 10-word sequence.
        own_faq = " ".join(
            _normalize_for_compare(str(p.get("answer") or ""), names)
            for p in (page.get("faq") or []) if isinstance(p, dict))
        other_faq = " ".join(
            _normalize_for_compare(str(a), names)
            for a in (other.get("faq_answers") or []))
        if _shingles(_words(own_faq), FAQ_SEQUENCE_WORDS) & _shingles(
                _words(other_faq), FAQ_SEQUENCE_WORDS):
            details.append(f"FAQ answer 10-word sequence shared with {oid}")
    rules["WR-MC-9"] = _rule("WR-MC-9", not details, details)

    # WR-MC-10 Explanations.
    expl = page.get("explanation")
    if not isinstance(expl, dict):
        rules["WR-MC-10"] = _rule(
            "WR-MC-10", True, ["no explanation supplied; not applicable"],
            not_applicable=True)
    else:
        details = []
        text = str(expl.get("text") or "")
        quotes = re.findall(r'"[^"]+"', text)
        if not quotes:
            details.append("no official quote in quotation marks")
        url = str(expl.get("source_url") or "")
        if not url.startswith("https://"):
            details.append("source URL missing or not https")
        if "https://" in text:
            pass
        correct = expl.get("correct_option") or {}
        wrongs = expl.get("wrong_options") or []
        if isinstance(correct, dict):
            label = str(correct.get("label") or "")
            ctext = str(correct.get("text") or "")
            if label and not (
                    re.search(rf"\boption\s+{re.escape(label)}\b", text, re.I)
                    or re.search(rf"\b{re.escape(label)}\b", text)):
                details.append("correct option not named")
            elif ctext and _norm_ws(ctext) not in _norm_ws(text):
                if not (label and re.search(
                        rf"\boption\s+{re.escape(label)}\b", text, re.I)):
                    details.append("correct option not named")
        for wrong in wrongs:
            if not isinstance(wrong, dict):
                continue
            label = str(wrong.get("label") or "")
            wtext = str(wrong.get("text") or "")
            named = False
            if label and re.search(rf"\boption\s+{re.escape(label)}\b",
                                   text, re.I):
                named = True
            if wtext and _norm_ws(wtext) in _norm_ws(text):
                named = True
            if not named:
                details.append(
                    f"wrong option not named: {label or wtext}")
        # t84u MM-16: when the packaged answer is supplied (the
        # answer the site file actually grades, as {"label", "text"}),
        # the explanation must agree with it. The checks above only
        # read the explanation's own prose, so a self-consistent but
        # wrong sidecar passed: correct_option says B, the text
        # teaches B, but the packaged key is C. That sidecar is now
        # rejected. Without a packaged answer the rule is unchanged.
        if isinstance(packaged_answer, dict):
            plabel = str(packaged_answer.get("label") or "").strip()
            ptext = str(packaged_answer.get("text") or "").strip()
            if isinstance(correct, dict):
                clabel = str(correct.get("label") or "").strip()
                ctext = str(correct.get("text") or "").strip()
                if plabel and clabel and clabel.upper() != plabel.upper():
                    details.append(
                        "correct option label disagrees with packaged "
                        f"answer: explanation says {clabel}, "
                        f"package says {plabel}")
                if ptext and ctext and _norm_ws(ctext) != _norm_ws(ptext):
                    details.append(
                        "correct option text disagrees with packaged answer")
            for wrong in wrongs:
                if not isinstance(wrong, dict):
                    continue
                wlabel = str(wrong.get("label") or "").strip()
                wtext = str(wrong.get("text") or "").strip()
                if plabel and wlabel and wlabel.upper() == plabel.upper():
                    details.append(
                        "packaged answer is listed as a wrong option: "
                        f"{wlabel}")
                elif ptext and wtext and _norm_ws(wtext) == _norm_ws(ptext):
                    details.append(
                        "packaged answer text is listed as a wrong option")
        writer_words = len(_words(_strip_quoted(text)))
        if writer_words > 120:
            details.append(
                f"writer prose is {writer_words} words, over 120")
        rules["WR-MC-10"] = _rule("WR-MC-10", not details, details)

    failed = [r for r in rules.values()
              if not r["passed"] and not r["not_applicable"]]
    return {
        "schema_version": 1,
        "status": "passed" if not failed else "failed",
        "rule_count": len(rules),
        "failed_count": len(failed),
        "failed_rules": [r["rule"] for r in failed],
        "rules": rules,
    }


def _resolve_packaged_answer(site_doc: dict, question_id: str) -> dict:
    """Resolve the packaged answer for one question from a site file.

    The site file is the pinned site-format v2 document. The answer
    is resolved from the packaged option IDs and exact text: the
    question's answer_key indexes learner.choices, and the label
    (A, B, C, ...) plus the exact choice text are returned. Returns
    {"label", "text"} on success or {"error": <reason>} when the
    binding data are missing or inconsistent, so the caller fails
    the rule instead of guessing.
    """
    questions = site_doc.get("questions") if isinstance(site_doc, dict) else None
    if not isinstance(questions, list):
        return {"error": "site file has no questions list"}
    matches = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        if (question.get("question_key") == question_id
                or question.get("id") == question_id):
            matches.append(question)
    if not matches:
        return {"error": "question %s not found in site file" % question_id}
    if len(matches) > 1:
        return {"error": "question %s matches %d site rows"
                % (question_id, len(matches))}
    question = matches[0]
    answer = question.get("answer") or {}
    key = answer.get("answer_key") if isinstance(answer, dict) else None
    if not isinstance(key, list) or len(key) != 1:
        return {"error": "question %s has no single packaged answer key"
                % question_id}
    try:
        index = int(key[0])
    except (TypeError, ValueError):
        return {"error": "question %s has a non-integer answer key"
                % question_id}
    learner = question.get("learner") or {}
    choices = learner.get("choices") if isinstance(learner, dict) else None
    if not isinstance(choices, list) or not choices:
        return {"error": "question %s has no packaged choices"
                % question_id}
    if index < 0 or index >= len(choices):
        return {"error": "question %s answer key %d is outside its "
                "%d packaged choices" % (question_id, index, len(choices))}
    blocks = choices[index]
    if not isinstance(blocks, list):
        return {"error": "question %s choice %d has no content blocks"
                % (question_id, index)}
    texts = []
    for block in blocks:
        if not isinstance(block, dict):
            continue
        for item in block.get("content") or []:
            if isinstance(item, dict) and item.get("text"):
                texts.append(str(item["text"]))
    text = " ".join(texts).strip()
    if not text:
        return {"error": "question %s packaged option text is empty"
                % question_id}
    return {"label": chr(ord("A") + index), "text": text}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--input", required=True, type=Path)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--competitor-names", type=Path,
                    help="optional file, one competitor name per line")
    # t114 MM-16: explanation verification against the packaged
    # answer. --site-file is the pinned site-format v2 file and
    # --question-id names the question in it. The packaged answer
    # is resolved from the packaged option IDs and exact text and
    # supplied to check(); a missing or inconsistent binding fails
    # WR-MC-10 instead of passing on the explanation alone.
    # --site-sha256 pins the site bytes: the file must hash to it.
    ap.add_argument("--site-file", type=Path, default=None,
                    help="pinned site-format v2 file for explanation "
                    "verification")
    ap.add_argument("--question-id", default=None,
                    help="question id in the site file; requires --site-file")
    ap.add_argument("--site-sha256", default=None,
                    help="expected SHA-256 of the site file bytes")
    args = ap.parse_args(argv)
    if not args.input.is_file():
        print(f"ERROR: input not found: {args.input}", file=sys.stderr)
        return 2
    if args.question_id and not args.site_file:
        print("ERROR: --question-id requires --site-file", file=sys.stderr)
        return 2
    competitors: list[str] = []
    if args.competitor_names:
        competitors = [ln.strip() for ln in
                       args.competitor_names.read_text(
                           encoding="utf-8").splitlines() if ln.strip()]
    page = json.loads(args.input.read_text(encoding="utf-8"))
    if not isinstance(page, dict):
        print("ERROR: input is not a JSON object", file=sys.stderr)
        return 2
    packaged_answer = None
    binding_error = None
    binding = None
    if args.site_file is not None and args.question_id is not None:
        if not args.site_file.is_file():
            print(f"ERROR: site file not found: {args.site_file}",
                  file=sys.stderr)
            return 2
        site_bytes = args.site_file.read_bytes()
        if args.site_sha256:
            digest = hashlib.sha256(site_bytes).hexdigest()
            if digest != args.site_sha256.lower():
                print("ERROR: site file hash does not match the pinned "
                      f"SHA-256: {args.site_file}", file=sys.stderr)
                return 2
        try:
            site_doc = json.loads(site_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            print("ERROR: site file is not JSON: %s" % args.site_file,
                  file=sys.stderr)
            return 2
        if not isinstance(site_doc, dict):
            print("ERROR: site file is not a JSON object: %s"
                  % args.site_file, file=sys.stderr)
            return 2
        page_key = page.get("question_key") or page.get("question_id")
        if page_key and str(page_key) != str(args.question_id):
            binding_error = (
                "input question %s does not match --question-id %s"
                % (page_key, args.question_id))
        else:
            resolved = _resolve_packaged_answer(site_doc, args.question_id)
            if "error" in resolved:
                binding_error = resolved["error"]
            else:
                packaged_answer = {"label": resolved["label"],
                                   "text": resolved["text"]}
                binding = {"question_id": args.question_id,
                           "packaged_answer": packaged_answer,
                           "site_file": str(args.site_file)}
    report = check(page, competitors, packaged_answer=packaged_answer)
    if binding_error is not None:
        # The binding data are missing or inconsistent: fail WR-MC-10
        # explicitly instead of letting the explanation pass alone.
        rule = report["rules"]["WR-MC-10"]
        rule["passed"] = False
        rule["not_applicable"] = False
        rule["details"] = ["packaged answer binding failed: %s"
                           % binding_error]
        report["status"] = "failed"
        if "WR-MC-10" not in report["failed_rules"]:
            report["failed_rules"].append("WR-MC-10")
        report["failed_count"] = len(report["failed_rules"])
        report["binding"] = {"question_id": args.question_id,
                             "error": binding_error}
        print(f"ERROR: {binding_error}", file=sys.stderr)
    elif binding is not None:
        report["binding"] = binding
    for rule_id in sorted(report["rules"]):
        rule = report["rules"][rule_id]
        state = ("SKIP" if rule["not_applicable"]
                 else "PASS" if rule["passed"] else "FAIL")
        print(f"{rule_id}: {state}")
        for detail in rule["details"]:
            print(f"  - {detail}")
    print(f"status: {report['status']} "
          f"({report['failed_count']} of {report['rule_count']} rules failed)")
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
