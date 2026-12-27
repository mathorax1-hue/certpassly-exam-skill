#!/usr/bin/env python3
"""Conservative parser for FMVA mixed-layout PDFs.

Only explicit correct-answer text that matches exactly one source choice binds
a question. Scanned pages, unanswered exams and flashcards remain held.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import fleet_recovery as fr

EXTERNAL = re.compile(
    r"\b(?:control panel|attached|above|below|screenshot|following table|following figure|"
    r"image|exhibit|diagram|worksheet|given data|information provided)\b", re.I)
SORTING = re.compile(r"\b(?:sort the following|drag|match the following|arrange|rank the following)\b", re.I)


def key(s):
    return fr.norm(s).replace("’", "'").replace("‘", "'")


def join(lines):
    return fr.clean(" ".join(lines))


def events(data):
    import pymupdf
    out = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass:
            raise ValueError("encrypted PDF")
        for pi, page in enumerate(doc):
            local = []
            for b in page.get_text("dict")["blocks"]:
                if b.get("type") != 0:
                    continue
                for line in b["lines"]:
                    spans = [s for s in line["spans"] if s["text"].strip()]
                    if not spans:
                        continue
                    text = join(["".join(s["text"] for s in line["spans"])])
                    x0, y0, x1, y1 = line["bbox"]
                    marker = (bool(re.fullmatch(r"\d{1,3}", text))
                              and all("bold" in s["font"].lower() for s in spans)
                              and abs((x0 + x1) / 2 - page.rect.width / 2) < page.rect.width * 0.08)
                    local.append({"kind": "marker" if marker else "text", "text": text,
                                  "page": pi + 1, "x": x0, "y": y0, "x1": x1, "y1": y1})
            for im in page.get_image_info():
                x0, y0, x1, y1 = im["bbox"]
                w, h = x1 - x0, y1 - y0
                if 5 <= w <= 16 and 5 <= h <= 16 and abs(w - h) <= 3:
                    local.append({"kind": "radio", "text": "", "page": pi + 1,
                                  "x": x0, "y": y0, "x1": x1, "y1": y1})
                elif w > 16 and h > 16:
                    local.append({"kind": "image", "text": "", "page": pi + 1,
                                  "x": x0, "y": y0, "x1": x1, "y1": y1})
            # Radio icons and their text are vertically aligned. Put the icon
            # immediately before the corresponding text line.
            radios = [e for e in local if e["kind"] == "radio"]
            texts = [e for e in local if e["kind"] == "text"]
            for r in radios:
                candidates = [t for t in texts if t["x"] > r["x"] and
                              abs((t["y"] + t["y1"]) / 2 - (r["y"] + r["y1"]) / 2) <= 8]
                if candidates:
                    t = min(candidates, key=lambda t: abs(t["y"] - r["y"]))
                    t["radio"] = True
                    local.remove(r)
            local.sort(key=lambda e: (round(e["y"], 1), e["x"]))
            out.extend(local)
    return out


def row(number, occurrence, pages, stem, choices, answer="", indexes=None, holds=(), explanation="", layout=""):
    return {"number": number, "occurrence": occurrence, "pages": sorted(set(pages)),
            "stem": stem, "choices": choices, "answer_raw": answer,
            "answer_key": list(indexes or []), "section": "",
            "source_explanation": explanation, "raw": "", "holds": sorted(set(holds)),
            "layout": layout}


def separated(ev):
    boundary = next((i for i, e in enumerate(ev) if e["kind"] == "text"
                     and e["text"].casefold() in ("scores by category",)), None)
    first_answer = next((i for i, e in enumerate(ev) if e["kind"] == "text"
                         and e["text"].casefold() == "your answer"), None)
    if first_answer is None:
        return []
    if boundary is None or boundary > first_answer:
        # Find the last numbered marker before the first answer record.
        markers = [i for i, e in enumerate(ev[:first_answer]) if e["kind"] == "marker"]
        if not markers:
            return []
        boundary = markers[-1]

    questions = []
    current = None
    mode = "stem"

    def start(number, e, initial=None):
        nonlocal current, mode
        current = {"number": number, "stem": list(initial or []), "choices": [],
                   "pages": [e["page"]], "holds": [], "review": False}
        questions.append(current)
        mode = "stem"

    for e in ev[:boundary]:
        if e["kind"] == "marker":
            n = int(e["text"])
            if current and current["number"] == n and not current["stem"] and not current["choices"]:
                continue
            start(n, e)
            continue
        if e["kind"] == "image":
            if current:
                current["holds"].append("visual_or_case_context_requires_review")
            continue
        if e["kind"] != "text":
            continue
        t = e["text"]
        if t.casefold() == "questions:" and current and current["review"]:
            mode = "annotation"
            continue
        if mode == "annotation":
            continue
        m = re.match(r"^(\d{1,3})\.\s+(.+)$", t)
        if m and (current is None or current["review"]):
            start(int(m.group(1)), e, [m.group(2)])
            continue
        if current is None:
            continue
        current["pages"].append(e["page"])
        if t.casefold() == "review later":
            if current["review"]:
                # An unmarked next question starts after the preceding choices.
                trailing = current.get("trailing", [])
                if trailing and current["choices"]:
                    count = len(trailing)
                    last = current["choices"][-1]
                    if len(last) > count:
                        moved = last[-count:]
                        del last[-count:]
                        start(current["number"] + 1, e, moved)
                        current["holds"].append("unmarked_question_boundary")
                    else:
                        current["holds"].append("fmva_layout_requires_review")
                else:
                    current["holds"].append("fmva_layout_requires_review")
            current["review"] = True
            mode = "choices"
            continue
        if mode == "stem":
            if m:
                current["stem"].append(m.group(2) if int(m.group(1)) == current["number"] and not current["stem"] else t)
            else:
                current["stem"].append(t)
        elif e.get("radio"):
            current["choices"].append([t])
            current["trailing"] = []
        elif current["choices"]:
            current["choices"][-1].append(t)
            # A line starting left of the choice text can begin an unmarked question.
            if e["x"] < current.get("choice_x", e["x"]) - 4 or current.get("trailing"):
                current.setdefault("trailing", []).append(t)
        else:
            current["holds"].append("unsupported_interaction")
        if e.get("radio"):
            current["choice_x"] = e["x"]

    # Answer records are delimited by the same centered question markers.
    blocks = []
    block = []
    for e in ev[boundary:]:
        if e["kind"] == "marker":
            if block:
                blocks.append(block)
            block = [e]
        elif e["kind"] == "text":
            block.append(e)
    if block:
        blocks.append(block)

    answers = []
    for b in blocks:
        ts = [e["text"] for e in b if e["kind"] == "text"]
        low = [t.casefold() for t in ts]
        if "your answer" not in low:
            continue
        yi = low.index("your answer")
        ci = [i for i, t in enumerate(low) if t == "correct answer"]
        ei = [i for i, t in enumerate(low) if t == "explanation"]
        stem = join(ts[:yi])
        answer = ""
        explanation = ""
        valid = len(ci) == 1 and len(ei) == 1 and yi < ci[0] < ei[0]
        if valid:
            answer = join(ts[ci[0] + 1:ei[0]])
            end = len(ts)
            for j in range(ei[0] + 1, len(ts)):
                if ts[j].casefold() == "scores by category":
                    end = j
                    break
            explanation = join(ts[ei[0] + 1:end])
            if explanation.casefold() == "none.":
                explanation = ""
        answers.append({"stem": stem, "answer": answer, "valid": valid and bool(answer),
                        "explanation": explanation, "pages": sorted({e["page"] for e in b})})

    rows = []
    for q in questions:
        stem = join(q["stem"])
        choices = [join(c) for c in q["choices"]]
        holds = list(q["holds"])
        matches = [a for a in answers if key(a["stem"]) == key(stem)]
        values = {key(a["answer"]) for a in matches if a["valid"]}
        answer = ""
        indexes = []
        explanation = ""
        pages = list(q["pages"])
        if not matches:
            holds.append("answer_missing_or_unsupported")
        elif len(values) > 1:
            holds.append("conflicting_duplicate_answers")
        elif any(not a["valid"] for a in matches):
            holds.append("answer_missing_or_unsupported")
        else:
            answer = matches[0]["answer"]
            indexes = [i for i, c in enumerate(choices) if key(c) == key(answer)]
            if len(indexes) != 1:
                indexes = []
                holds.append("answer_missing_or_unsupported")
            explanation = matches[0]["explanation"]
            for a in matches:
                pages.extend(a["pages"])
        if "unmarked_question_boundary" in holds and indexes and len(matches) >= 1:
            holds.remove("unmarked_question_boundary")
        if not stem:
            holds.append("empty_stem")
        if len(choices) < 2 or any(not c for c in choices):
            holds.append("incomplete_choices")
        if len(choices) > 8:
            holds.append("unsupported_interaction")
        if len({key(c) for c in choices}) != len(choices):
            holds.append("duplicate_choices")
        if EXTERNAL.search(stem) or fr.VISUAL.search(stem):
            holds.append("visual_or_case_context_requires_review")
        if SORTING.search(stem) or fr.INTERACTION.search(stem):
            holds.append("unsupported_interaction")
        if any(fr.HTML.search(t) for t in [stem, *choices]):
            holds.append("raw_html_in_source")
        requested = {fr.NUMBERS[m.group(1).lower()] for m in fr.CHOOSE.finditer(stem)}
        if requested and requested != {len(indexes)}:
            holds.append("answer_count_mismatch")
        if re.search(r"\bselect\s+(?:all|two|three)\b", stem, re.I):
            holds.append("unsupported_interaction")
        r = row(q["number"], len(rows) + 1, pages, stem, choices, answer, indexes, holds,
                explanation, "separate_question_and_answer_sections")
        r["raw"] = stem + "\n" + "\n".join(choices)
        rows.append(r)
    return rows


def text_layout(pages):
    """Preserve other layouts as held records unless an explicit answer is present."""
    rows = []
    full = "\n".join(p["text"] for p in pages)
    if re.search(r"(?m)^\s*\d+\s+out of\s+\d+\s*$", full):
        current = None
        for p in pages:
            for raw in p["text"].splitlines():
                t = raw.strip()
                m = re.fullmatch(r"(\d+)\s+out of\s+\d+", t, re.I)
                if m:
                    current = {"number": int(m.group(1)), "pages": [p["page"]], "lines": []}
                    rows.append(current)
                    continue
                if current is not None and t and t not in ("Return to Questions", "Submit", "Scroll down for more", "Exit Exam"):
                    current["lines"].append(t)
                    if p["page"] not in current["pages"]:
                        current["pages"].append(p["page"])
        out = []
        for q in rows:
            # Only an explicit answer label can bind this layout.
            ls = q["lines"]
            ai = [i for i, t in enumerate(ls) if re.match(r"(?i)^Correct Answer\s*:", t)]
            parsed = None
            if len(ai) == 1:
                parsed = fr.parse_occurrence({"number": q["number"], "occurrence": len(out) + 1,
                                              "pages": q["pages"], "lines": ls})
            if parsed is not None and not parsed["holds"]:
                parsed["layout"] = "numbered_online_exam"
                out.append(parsed)
            else:
                r = row(q["number"], len(out) + 1, q["pages"], join(ls), [], holds=[
                    "answer_missing_or_unsupported", "fmva_layout_requires_review"],
                    layout="numbered_online_exam")
                r["raw"] = "\n".join(ls)
                out.append(r)
        return out

    if any(p["status"] not in ("native", "blank") for p in pages):
        for p in pages:
            if p["status"] == "blank":
                continue
            r = row(p["page"], len(rows) + 1, [p["page"]], "", [], holds=[
                "ocr_or_visual_page_requires_review", "answer_missing_or_unsupported"],
                layout="scanned_page")
            r["raw"] = p["text"]
            rows.append(r)
        return rows

    # Bilingual flashcard pages: preserve English question/answer pairs as
    # private notes. They have no choices, so they cannot become MCQs.
    for p in pages:
        pending = []
        for raw in p["text"].splitlines():
            t = raw.strip()
            if not t:
                continue
            if re.search(r"[\u0600-\u06ff]", t):
                break
            pending.append(t)
        if pending:
            r = row(p["page"], len(rows) + 1, [p["page"]], "", [], holds=[
                "flashcard_without_choices"], layout="flashcard_page")
            r["raw"] = "\n".join(pending)
            rows.append(r)
    return rows


def parse_fmva(data: bytes, pages):
    native = any(p.get("native", "").strip() for p in pages)
    if native:
        ev = events(data)
        if any(e["text"].casefold() == "review later" for e in ev) and any(
                e["text"].casefold() == "correct answer" for e in ev):
            return separated(ev)
    return text_layout(pages)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pdf", action="append", required=True)
    ap.add_argument("--output", required=True, help="New private JSON report")
    args = ap.parse_args(argv)
    from automation_common import write
    try:
        report = []
        for name in args.pdf:
            data = Path(name).read_bytes()
            pages = fr.extract_pdf(data, ocr=False)
            rows = parse_fmva(data, pages)
            report.append({"name": Path(name).name, "sha256": fr.digest(data),
                           "bound": sum(not r["holds"] for r in rows),
                           "held": sum(bool(r["holds"]) for r in rows), "rows": rows})
        write(args.output, report)
        print(json.dumps([{k: v for k, v in r.items() if k != "rows"} for r in report]))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"status": "failed", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
