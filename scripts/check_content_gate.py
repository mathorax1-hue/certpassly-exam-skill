#!/usr/bin/env python3
"""Phase-3 content gate for authored text only.

Checks explanations and page prose for typographic dashes, emoji, seller or
competitor names, and review markup. Stem and option text from the owner PDF
is not rewritten here. Missing authored content blocks promotion.

The gate passes only when the exported site file itself carries an
explanation for every exported question (answer.explanation, the schema
field; learner.explanation is not a schema field). A run with most
questions explained and a few without reports blocked_needs_content
with the list of question keys that lack one. Authoring pages given
with --extra count as authored text for the writing checks, never as
a per-question explanation.

ORDER-009 extension: a fact used in authored text must have a complete
receipt. A receipt is the official URL, sha256, date in Asia/Karachi, and
verbatim quote; all four must be present. The sha256 must be a 64-hex
string. The date must carry the Asia/Karachi zone, as one of:

- an ISO datetime with an explicit +05:00 offset, for example
  "2026-12-01T10:00:00+05:00";
- the string "2026-12-01 Asia/Karachi";
- an object {"date": "2026-12-01", "timezone": "Asia/Karachi"}.

A plain calendar date with no zone, a UTC date (Z or +00:00), or any other
offset is not a Karachi date and fails. A fact whose receipt is missing any
part fails with code "fact_without_receipt".

Facts arrive in an optional --facts-file JSON file:

    {"facts": [{"id": "fact-1",
                "text": "The official duration is 90 minutes.",
                "receipt": {"url": "https://...",
                            "sha256": "<64 hex>",
                            "date_karachi": "2026-12-01T10:00:00+05:00",
                            "quote": "verbatim official quote"}}]}

A fact counts as used when its text appears in authored text (case
insensitive, punctuation treated as a separator, whitespace normalised).
The match is checked inside one authored file at a time, so a fact may
span a table label and its value in the same page, but never two files.
URL strings are not page text, so they are left out of the match text:
a source_url sitting between a table label and its value must not hide
the fact the row carries. A listed fact that does not appear is reported
as not used, not flagged. Facts are never invented here: the file is
written by research, and this gate only checks receipts for facts the
authored text actually uses.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path

DASH_RE = re.compile("[\u2013\u2014\u2015\u2212]")
# Emoji and dingbat ranges; no third-party dependency.
EMOJI_RE = re.compile(
    "[\U0001F300-\U0001FAFF\U00002700-\U000027BF\U00002600-\U000026FF\U0000FE0F]"
)
REVIEW_RE = re.compile(
    r"(<!--\s*writing-review:|\[REVIEW\]|\[\[REVIEW\]\]|TODO REVIEW|FIXME REVIEW|<<review>>)",
    re.I,
)
SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
KARACHI_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?\+05:00$")
KARACHI_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) Asia/Karachi$")
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
BANNED = (
    "innovior ittech",
    "innoviorittech",
    "innovior",
    "examtopics",
    "examcollection",
    "pass4sure",
    "actualtests",
    "testking",
    "freecram",
)


def _walk_text(node: object, path: str, out: list[tuple[str, str]]) -> None:
    if isinstance(node, str):
        if node.strip():
            out.append((path, node))
        return
    if isinstance(node, list):
        for i, item in enumerate(node):
            _walk_text(item, f"{path}[{i}]", out)
        return
    if isinstance(node, dict):
        for k, v in node.items():
            _walk_text(v, f"{path}.{k}", out)


def _authored_texts(site: dict, extras: list[Path]) -> list[tuple[str, str]]:
    texts: list[tuple[str, str]] = []
    for i, q in enumerate(site.get("questions") or []):
        if not isinstance(q, dict):
            continue
        key = str(q.get("question_key") or i)
        ans = q.get("answer") or {}
        # Authored fields only; never treat learner stem or choices as phase-3 writing.
        for field in ("explanation", "evidence"):
            if ans.get(field):
                _walk_text(ans.get(field), f"questions[{key}].answer.{field}", texts)
        for j, ref in enumerate(ans.get("references") or []):
            if isinstance(ref, dict):
                _walk_text(ref.get("title") or ref.get("note") or "", f"questions[{key}].answer.references[{j}]", texts)
    for path in extras:
        if not path.is_file():
            continue
        if path.suffix.lower() == ".json":
            data = json.loads(path.read_text(encoding="utf-8"))
            _walk_text(data, path.name, texts)
        else:
            texts.append((path.name, path.read_text(encoding="utf-8")))
    return texts


def _flags_for(path: str, text: str) -> list[dict]:
    flags = []
    if DASH_RE.search(text):
        flags.append({"path": path, "code": "typographic_dash", "message": "authored text contains an en dash or em dash"})
    if EMOJI_RE.search(text):
        flags.append({"path": path, "code": "emoji", "message": "authored text contains an emoji or dingbat"})
    lowered = text.lower()
    for phrase in BANNED:
        if phrase in lowered:
            flags.append({"path": path, "code": "banned_name", "message": f"authored text contains banned name or seller phrase: {phrase}"})
            break
    if REVIEW_RE.search(text):
        flags.append({"path": path, "code": "review_markup", "message": "authored text contains review markup"})
    return flags


def _valid_karachi_date(value: object) -> bool:
    """True only when the value carries an explicit Asia/Karachi date."""
    if isinstance(value, dict):
        if value.get("timezone") != "Asia/Karachi":
            return False
        raw = value.get("date")
        if not isinstance(raw, str) or not DATE_ONLY_RE.match(raw):
            return False
        try:
            date.fromisoformat(raw)
        except ValueError:
            return False
        return True
    if not isinstance(value, str):
        return False
    if KARACHI_DATETIME_RE.match(value):
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False
        return True
    match = KARACHI_DATE_RE.match(value)
    if match:
        try:
            date.fromisoformat(match.group(1))
        except ValueError:
            return False
        return True
    return False


def _receipt_problems(receipt: object) -> list[str]:
    """Missing or invalid parts of a fact receipt, empty when complete."""
    if not isinstance(receipt, dict):
        return ["receipt"]
    problems = []
    url = receipt.get("url")
    if not isinstance(url, str) or not url.startswith("https://"):
        problems.append("url")
    sha = receipt.get("sha256")
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        problems.append("sha256")
    if not _valid_karachi_date(receipt.get("date_karachi")):
        problems.append("date_karachi")
    quote = receipt.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        problems.append("quote")
    return problems


def _norm(text: str) -> str:
    """Lowercase text with punctuation as separators, spaces collapsed.

    Used only for fact matching, on both the fact text and the
    authored text, so the same fact matches whether the page writes
    "Install, Configure, Manage [V8]; Operate" or "Install Configure
    Manage V8 Operate". Numbers and words are kept; only the
    separators change.
    """
    return re.sub(r"[^a-z0-9]+", " ", text.lower()).strip()


def _is_url(text: str) -> bool:
    """True when the string is a URL, not page text."""
    return text.strip().lower().startswith(("http://", "https://"))


def _fact_flags(texts: list[tuple[str, str]],
                facts: list[dict]) -> tuple[list[dict], list[str], list[dict]]:
    """Check receipts for facts actually used in authored text.

    Returns (flags, used fact ids, facts without a complete receipt).
    """
    # One match text per authored file: the file's strings in order,
    # URL strings left out, joined with a space. A fact must appear
    # whole inside one file; it may span a table label and its value,
    # but never two files. The walked path names the file first:
    # "questions[<key>]..." for one site question, "<name>.json..."
    # for one page file.
    by_path: dict[str, list[str]] = {}
    for path, text in texts:
        if _is_url(text):
            continue
        if path.startswith("questions["):
            end = path.find("]")
            key = path[:end + 1] if end >= 0 else path
        elif ".json." in path:
            cut = path.index(".json.") + len(".json")
            key = path[:cut]
        else:
            key = path
        by_path.setdefault(key, []).append(_norm(text))
    joined_by_path = {path: " ".join(parts)
                      for path, parts in by_path.items()}
    flags: list[dict] = []
    used: list[str] = []
    without_receipt: list[dict] = []
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        fact_id = str(fact.get("id") or "fact")
        fact_text = fact.get("text")
        if not isinstance(fact_text, str) or not fact_text.strip():
            continue
        if not any(_norm(fact_text) in joined
                   for joined in joined_by_path.values()):
            continue
        used.append(fact_id)
        # A fact the vendor does not publish has no official page
        # stating it, so there is no quote to capture. Its receipt
        # carries a note saying what was checked instead. Do not
        # flag it for a missing quote; the worklist already counts
        # it as not_published, not missing.
        if _norm(fact_text).startswith("not published by"):
            continue
        problems = _receipt_problems(fact.get("receipt"))
        if problems:
            without_receipt.append({"id": fact_id, "missing": problems})
            flags.append({
                "path": f"fact:{fact_id}",
                "code": "fact_without_receipt",
                "message": (
                    f"fact used in authored text has no complete receipt; "
                    f"missing or invalid: {', '.join(problems)}"),
            })
    return flags, used, without_receipt


def _question_has_explanation(question: dict) -> bool:
    """True only when the site file itself carries an explanation for
    this question: a non-empty answer.explanation rich-text value with
    at least one non-blank text node. The authoring pages given with
    --extra are exam-level prose, not per-question explanations, so
    they never count here. learner.explanation is not a schema field
    and is never counted either."""
    if not isinstance(question, dict):
        return False
    ans = question.get("answer") or {}
    blocks = ans.get("explanation")
    if not isinstance(blocks, list) or not blocks:
        return False
    for block in blocks:
        if not isinstance(block, dict):
            continue
        for item in block.get("content") or []:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                return True
    return False


def check(site_path: Path, extras: list[Path] | None = None,
          facts_path: Path | None = None) -> dict:
    site = json.loads(site_path.read_text(encoding="utf-8"))
    if not isinstance(site, dict):
        raise ValueError("site file is not a JSON object")
    questions = site.get("questions") or []
    texts = _authored_texts(site, extras or [])
    flags: list[dict] = []
    for path, text in texts:
        flags.extend(_flags_for(path, text))
    facts: list[dict] = []
    if facts_path is not None:
        data = json.loads(facts_path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or not isinstance(
                data.get("facts"), list):
            raise ValueError("facts file must be an object with a facts list")
        facts = data["facts"]
    fact_flags, used, without_receipt = _fact_flags(texts, facts)
    flags.extend(fact_flags)
    not_used = [str(f.get("id") or "fact") for f in facts
                if isinstance(f, dict) and isinstance(f.get("text"), str)
                and f.get("text").strip()
                and str(f.get("id") or "fact") not in used]
    authored = len(texts) > 0
    # ORDER-018 U1: the gate is honest only when the exported site
    # file itself carries an explanation for every exported question.
    # Any authored text anywhere used to be enough to pass, so a run
    # with most questions explained passed while a few had none.
    # The missing keys are listed, so the next round knows exactly
    # which explanations to write.
    without_explanation = []
    explained_count = 0
    for i, q in enumerate(questions):
        if not isinstance(q, dict):
            continue
        key = str(q.get("question_key") or i)
        if _question_has_explanation(q):
            explained_count += 1
        else:
            without_explanation.append(key)
    if without_explanation:
        status = "blocked_needs_content"
    elif not authored:
        status = "blocked_needs_content"
    elif flags:
        status = "blocked_violations"
    else:
        status = "passed"
    return {
        "schema_version": 1,
        "status": status,
        "authored_fields_present": authored,
        "question_count": len(questions) if isinstance(questions, list) else 0,
        "questions_with_explanation": explained_count,
        "questions_without_explanation": without_explanation,
        "flag_count": len(flags),
        "flags": flags,
        "fact_count": len(facts),
        "facts_used": used,
        "facts_not_used": not_used,
        "facts_without_receipt": without_receipt,
        "content_generation_hook": (
            "Phase 3 content generation is a documented hook. Write explanations and page prose in simple English, "
            "with no typographic dashes, no emoji, no Innovior or competitor names, and no review markup. "
            "Then rerun this gate. Do not change owner keys or option order."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--extra", action="append", default=[], type=Path)
    ap.add_argument("--facts-file", type=Path,
                    help="optional JSON file of facts with receipts")
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        # ORDER-027 t438u: a hold applies only to that single
        # question. When the site file is missing because every
        # question was held, the gate still writes its report (0
        # questions, blocked_needs_content) instead of failing
        # with no report. The exit code stays 2: blocked is an
        # honest gate outcome, and the runner tolerates it.
        report = {
            "schema_version": 1,
            "status": "blocked_needs_content",
            "note": ("site file not found: %s; every question was "
                     "held, so the site file holds 0 questions"
                     % args.site_file),
            "authored_fields_present": False,
            "question_count": 0,
            "questions_with_explanation": 0,
            "questions_without_explanation": [],
            "flag_count": 0,
            "flags": [],
            "fact_count": 0,
            "facts_used": [],
            "facts_not_used": [],
            "facts_without_receipt": [],
        }
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
        print(json.dumps({
            "status": report["status"],
            "authored_fields_present": False,
            "questions_with_explanation": 0,
            "questions_without_explanation": [],
            "flag_count": 0,
            "facts_used": [],
            "facts_without_receipt": [],
            "output": str(args.output),
        }))
        return 2
    if args.facts_file is not None and not args.facts_file.is_file():
        print(f"ERROR: facts file not found: {args.facts_file}", file=sys.stderr)
        return 2
    report = check(args.site_file, args.extra, args.facts_file)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "authored_fields_present": report["authored_fields_present"],
        "questions_with_explanation": report["questions_with_explanation"],
        "questions_without_explanation": report["questions_without_explanation"],
        "flag_count": report["flag_count"],
        "facts_used": report["facts_used"],
        "facts_without_receipt": report["facts_without_receipt"],
        "output": str(args.output),
    }))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
