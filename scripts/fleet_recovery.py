#!/usr/bin/env python3
"""Private, deterministic recovery of source-bound exam drafts.

This is a diagnostic recovery tool. It never signs, promotes, imports or
publishes an exam. Existing signed Phase 2-4 gates remain mandatory.

Usage:
  python scripts/fleet_recovery.py --manifest MANIFEST --source-dir DIR \
      --output PRIVATE_NEW_DIR --schema QUESTION_SCHEMA [--existing SITE_JSON]

Exit codes: 0 private draft written; 2 input rejected or extraction failed.
The output directory must not exist and must be outside this public repository.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import hashlib
import html
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
from canonical_package import canonical_site, canonical_text, strict_loads

START = re.compile(r"^\s*QUESTION\s+(\d+)\s*(?:[:.)-]\s*(.*))?$", re.I)
ANSWER = re.compile(r"^\s*(?:Correct\s+Answers?|Answer)\s*:\s*(.*)$", re.I)
OPTION = re.compile(r"^\s*(?:([A-L])[.)](?!\d)|\(([A-L])\))\s*(.*)$")
SECTION = re.compile(r"^\s*Section\s*:\s*(.*)$", re.I)
HTML = re.compile(r"</?(?:a|abbr|b|body|br|button|div|embed|form|h[1-6]|head|hr|html|i|iframe|img|input|link|meta|object|p|script|select|span|strong|style|svg|table|textarea|u|video|audio|math)\b[^<>]*>|<!--|<\?", re.I)
VISUAL = re.compile(r"\b(?:exhibit|diagram|screenshot|image shown|shown below|shown above|following figure|figure below|case study)\b", re.I)
INTERACTION = re.compile(r"\b(?:HOTSPOT|DRAG DROP|SIMULATION|drop-down menus?|move .* to the answer area)\b", re.I)
NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "seven": 7, "eight": 8, **{str(i): i for i in range(1, 9)}}
CHOOSE = re.compile(r"\b(?:choose|select)\s+(one|two|three|four|five|six|seven|eight|[1-8])\b", re.I)


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def encoded(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2) + "\n").encode("utf-8")


def clean(text: str) -> str:
    return " ".join(unicodedata.normalize("NFC", text).split())


def norm(text: str) -> str:
    # Preserve punctuation, signs and numeric distinctions.
    return clean(text).casefold()


def rich(text: str):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def flat(node) -> str:
    if isinstance(node, str):
        return node
    if isinstance(node, list):
        return clean(" ".join(flat(x) for x in node))
    if isinstance(node, dict):
        if "text" in node:
            return str(node["text"])
        return clean(" ".join(flat(node[k]) for k in ("content", "items") if k in node))
    return ""


def is_cka(*values) -> bool:
    for value in values:
        s = str(value or "")
        if re.search(r"(?i)(?:^|[^a-z0-9])CKA(?:$|[^a-z0-9])|certified\s+kubernetes\s+administrator", s):
            return True
    return False


def parse_key(raw: str):
    s = raw.strip()
    if not s:
        return None
    if re.fullmatch(r"[A-L]+", s):
        letters = list(s)
    elif re.fullmatch(r"[A-L](?:\s*(?:,|;|/|&|and)\s*[A-L])+", s):
        letters = re.findall(r"[A-L]", re.sub(r"\band\b", "", s))
    elif re.fullmatch(r"[A-L](?:\s+[A-L])+", s):
        letters = s.split()
    else:
        return None
    if len(set(letters)) != len(letters):
        return None
    return letters


def split_questions(pages):
    """Return every occurrence; never discard repeated question numbers."""
    occurrences = []
    current = None
    for page in pages:
        for line in page["text"].splitlines():
            m = START.match(line)
            if m:
                current = {"number": int(m.group(1)), "occurrence": len(occurrences) + 1,
                           "pages": [page["page"]], "lines": []}
                occurrences.append(current)
                if m.group(2):
                    current["lines"].append(m.group(2))
                continue
            if current is not None:
                current["lines"].append(line)
                if line.strip() and page["page"] not in current["pages"]:
                    current["pages"].append(page["page"])
    return occurrences


def parse_occurrence(occ):
    lines = occ["lines"]
    holds = []
    answer_positions = [i for i, line in enumerate(lines) if ANSWER.match(line)]
    # Only the first answer label ends the learner-visible question.
    end = answer_positions[0] if answer_positions else len(lines)
    before = lines[:end]
    stem, options, labels = [], [], []
    expanded = []
    for line in before:
        # Some PDFs join the ninth option directly to the end of option H.
        parts = re.split(r"(?<=[.!?])(?=I[.)]\s+\S)", line, maxsplit=1) if line.lstrip().startswith("H") else [line]
        expanded.extend(parts)
    for line in expanded:
        m = OPTION.match(line)
        if m:
            label = m.group(1) or m.group(2)
            # Require sequential labels. Unexpected labels remain visible and hold.
            expected = chr(ord("A") + len(labels))
            if label == expected:
                labels.append(label)
                options.append([m.group(3)])
                continue
            if labels or label != "A":
                holds.append("nonsequential_or_repeated_option")
        if options:
            options[-1].append(line)
        else:
            stem.append(line)
    stem_text = clean(" ".join(stem))
    choices = [clean(" ".join(o)) for o in options]
    raw_answer = ""
    tail = []
    if answer_positions:
        raw_answer = ANSWER.match(lines[end]).group(1).strip()
        tail = lines[end + 1:]
        if not raw_answer:
            for i, line in enumerate(tail):
                if line.strip():
                    if parse_key(line.strip()) is not None:
                        raw_answer = line.strip()
                        tail = tail[:i] + tail[i + 1:]
                    break
    keys = parse_key(raw_answer)
    section = ""
    explanation = []
    in_explanation = False
    for line in tail:
        s = line.strip()
        sm = SECTION.match(s)
        if sm and not in_explanation:
            section = sm.group(1).strip()
            continue
        if re.match(r"(?i)^(?:Explanation(?:\s*/\s*Reference)?|References?)\s*:", s) or s.casefold() == "explanation":
            in_explanation = True
            s = re.sub(r"(?i)^(?:Explanation(?:\s*/\s*Reference)?|References?)\s*:\s*", "", s)
            if s.casefold() == "explanation":
                s = ""
            if s:
                explanation.append(s)
            continue
        if in_explanation and s:
            explanation.append(s)

    # Additional answer labels before the explanation are ambiguous.
    boundary = next((i for i, l in enumerate(lines[end + 1:]) if SECTION.match(l.strip())
                     or re.match(r"(?i)^Explanation", l.strip())), len(lines) - end - 1)
    for line in lines[end + 1:end + 1 + boundary]:
        m = ANSWER.match(line)
        if m and parse_key(m.group(1)) != keys:
            holds.append("conflicting_answer_labels")

    if not stem_text:
        holds.append("empty_stem")
    if len(choices) < 2 or any(not c for c in choices):
        holds.append("incomplete_choices")
    if len(set(norm(c) for c in choices)) != len(choices):
        holds.append("duplicate_choices")
    if keys is None:
        holds.append("answer_missing_or_unsupported")
        indexes = []
    else:
        indexes = [ord(k) - ord("A") for k in keys]
        if any(i >= len(choices) for i in indexes):
            holds.append("answer_out_of_range")
    if len(indexes) > 1 and len(choices) < 3:
        holds.append("multiple_select_too_few_choices")
    requested = {NUMBERS[m.group(1).lower()] for m in CHOOSE.finditer(stem_text)}
    if len(requested) > 1 or (requested and indexes and len(indexes) not in requested):
        holds.append("answer_count_mismatch")
    # Narrative mentions of copying screenshots or simulating a business process
    # do not themselves require an image or an interactive answer.
    visual_text = re.sub(r"(?i)\bscreenshot\s+copies\b", "", stem_text)
    if VISUAL.search(visual_text):
        holds.append("visual_or_case_context_requires_review")
    interaction_text = re.sub(r"\bsimulation\s+of\b", "", "\n".join(before))
    if INTERACTION.search(interaction_text):
        holds.append("unsupported_interaction")
    if any(HTML.search(t) for t in [stem_text, *choices]):
        holds.append("raw_html_in_source")
    return {
        "number": occ["number"], "occurrence": occ["occurrence"], "pages": occ["pages"],
        "stem": stem_text, "choices": choices, "answer_raw": raw_answer,
        "answer_key": indexes, "section": section,
        "source_explanation": clean(" ".join(explanation)),
        "raw": "\n".join(lines), "holds": sorted(set(holds)),
    }


def fingerprint(stem, choices):
    return digest(encoded([norm(stem), [norm(c) for c in choices]]))


def reconcile(rows):
    """Keep every occurrence and identify exact duplicates and conflicts."""
    groups = defaultdict(list)
    stems = defaultdict(list)
    for r in rows:
        groups[fingerprint(r["stem"], r["choices"])].append(r)
        stems[norm(r["stem"])].append(r)
    for group in groups.values():
        answers = {tuple(sorted(norm(r["choices"][i]) for i in r["answer_key"]
                                if 0 <= i < len(r["choices"]))) for r in group}
        for i, r in enumerate(group):
            if len(answers) > 1:
                r["holds"] = sorted(set(r["holds"] + ["conflicting_duplicate_answers"]))
            if i:
                r["duplicate_of"] = group[0]["id"]
    # Same stem with reordered choices: compare answer text, not letter positions.
    # A repeated stem with different choices is contradictory only when a choice
    # is correct in one occurrence and incorrect in another.
    for group in stems.values():
        if len(group) < 2:
            continue
        parsed = []
        for r in group:
            if r["answer_key"] and all(0 <= i < len(r["choices"]) for i in r["answer_key"]):
                choices = {norm(c) for c in r["choices"]}
                answers = {norm(r["choices"][i]) for i in r["answer_key"]}
                parsed.append((r, choices, answers))
        for i, (a, ac, aa) in enumerate(parsed):
            for b, bc, ba in parsed[i + 1:]:
                if aa == ba:
                    continue
                shared = ac & bc
                if ac == bc or (aa & shared) != (ba & shared):
                    for r in (a, b):
                        r["holds"] = sorted(set(r["holds"] + ["conflicting_duplicate_answers"]))
    return rows


def classify_image(gray):
    """Distinguish a uniformly white rendered page from a visual page."""
    import numpy as np
    a = np.asarray(gray)
    if a.size == 0:
        raise ValueError("empty rendered page")
    return "blank" if int(a.min()) >= 250 else "visual"


def enhance_ocr(page):
    """Bounded OCR recovery. Preserve diagrams even when OCR returns no text."""
    import cv2
    import numpy as np
    import pymupdf

    dpi = 300
    area = page.rect.width * page.rect.height * (dpi / 72) ** 2
    if area > 25_000_000:
        raise ValueError("page exceeds raster budget")
    pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csGRAY, alpha=False)
    a = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width).copy()
    if classify_image(a) == "blank":
        return {"status": "blank", "text": "", "dpi": dpi, "attempts": []}
    # Crop only the OCR input; the original page remains intact.
    ys, xs = np.where(a < 245)
    if len(xs):
        pad = 20
        a = a[max(0, int(ys.min()) - pad):min(a.shape[0], int(ys.max()) + pad + 1),
              max(0, int(xs.min()) - pad):min(a.shape[1], int(xs.max()) + pad + 1)]
    a = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(a)
    # Estimate small text-line skew from long horizontal components only.
    binary = cv2.threshold(a, 0, 255, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)[1]
    lines = cv2.HoughLinesP(binary, 1, np.pi / 180, threshold=100,
                            minLineLength=max(80, a.shape[1] // 3), maxLineGap=10)
    angles = []
    if lines is not None:
        for x1, y1, x2, y2 in np.asarray(lines).reshape(-1, 4):
            angle = float(np.degrees(np.arctan2(y2 - y1, x2 - x1)))
            if abs(angle) <= 10:
                angles.append(angle)
    angle = float(np.median(angles)) if angles else 0.0
    if abs(angle) >= 0.5:
        h, w = a.shape
        a = cv2.warpAffine(a, cv2.getRotationMatrix2D((w / 2, h / 2), angle, 1),
                           (w, h), flags=cv2.INTER_CUBIC, borderValue=255)
    if a.shape[1] < 1200 and a.size < 6_000_000:
        a = cv2.resize(a, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    a = cv2.copyMakeBorder(a, 25, 25, 25, 25, cv2.BORDER_CONSTANT, value=255)
    ok, png = cv2.imencode(".png", a)
    if not ok:
        raise ValueError("OCR image encoding failed")
    attempts = []
    best = ""
    best_score = -1.0
    for mode in ("11", "6"):
        try:
            p = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", "eng", "--psm", mode, "tsv"],
                input=png.tobytes(), capture_output=True, timeout=30,
                env={**os.environ, "OMP_THREAD_LIMIT": "1"})
        except subprocess.TimeoutExpired:
            attempts.append({"psm": mode, "status": "timeout"})
            continue
        if p.returncode:
            attempts.append({"psm": mode, "status": "failed", "exit": p.returncode})
            continue
        grouped = defaultdict(list)
        confidences = []
        for line in p.stdout.decode("utf-8", "replace").splitlines()[1:]:
            cols = line.split("\t")
            if len(cols) >= 12 and cols[11].strip():
                conf = float(cols[10])
                grouped[tuple(cols[2:5])].append(cols[11])
                confidences.append(conf)
        text = "\n".join(" ".join(v) for v in grouped.values())
        high = sum(c >= 80 for c in confidences)
        mean = sum(confidences) / len(confidences) if confidences else 0.0
        attempts.append({"psm": mode, "status": "ok", "words": len(confidences),
                         "high_confidence_words": high, "mean_confidence": round(mean, 2)})
        score = high + mean / 100
        if score > best_score:
            best, best_score = text, score
        if high >= 10 and mean >= 80:
            break
    return {"status": "ocr_visual_review" if best.strip() else "visual_unresolved",
            "text": best, "dpi": dpi, "deskew_degrees": angle, "attempts": attempts}


def extract_pdf(data: bytes, ocr=True):
    import pymupdf
    pages = []
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass or len(doc) == 0:
            raise ValueError("encrypted or empty PDF")
        for i, page in enumerate(doc):
            native = page.get_text("text")
            images = page.get_image_info()
            rec = {"page": i + 1, "native": native, "text": native, "ocr": None,
                   "images": [{"bbox": list(im["bbox"]), "width": im["width"], "height": im["height"]}
                              for im in images], "status": "native"}
            if len(native.strip()) < 20:
                if not native.strip() and not images:
                    # A white vector rectangle does not make a rendered page nonblank.
                    import numpy as np
                    pix = page.get_pixmap(dpi=72, colorspace=pymupdf.csGRAY, alpha=False)
                    arr = np.frombuffer(pix.samples, dtype=np.uint8)
                    if classify_image(arr) == "blank":
                        rec["status"] = "blank"
                        pages.append(rec)
                        continue
                if ocr:
                    result = enhance_ocr(page)
                    rec["ocr"] = result
                    rec["status"] = result["status"]
                    if result["text"].strip():
                        rec["text"] = result["text"]
                else:
                    rec["status"] = "ocr_required"
            pages.append(rec)
    return pages


def header_metadata(pages):
    first = []
    for p in pages[:2]:
        for line in p["native"].splitlines():
            if START.match(line):
                return _headers(first)
            first.append(line)
    return _headers(first)


def _headers(lines):
    out = {}
    for line in lines:
        m = re.match(r"^\s*(Exam Code|Exam Name|Vendor)\s*:\s*(.+?)\s*$", line, re.I)
        if m:
            key = m.group(1).lower()
            out.setdefault(key, [])
            if m.group(2) not in out[key]:
                out[key].append(m.group(2))
    return out


def identity_holds(code, headers, source_name=None, vendor=None):
    """Check source identity without mapping different exam versions."""
    found = headers.get("exam code", [])
    if not found:
        return []

    def ident(value):
        return re.sub(r"[\s_-]+", "-", value.strip().casefold())

    def words(value):
        return re.findall(r"[a-z0-9]+", value.casefold())

    def salesforce_title(value):
        value = re.sub(r"\s*\(\d+\s+Questions\)\.pdf$", "", value, flags=re.I)
        value = re.sub(r"\.pdf$", "", value, flags=re.I)
        value = re.sub(r"^Salesforce\s+", "", value.strip(), flags=re.I)
        value = re.sub(r"^Certified\s+", "", value.strip(), flags=re.I)
        return words(value)

    aliases = {ident(code)}
    alternate = re.fullmatch(r"(.+)-ALT-[A-Z0-9_]+", code)
    if alternate:
        aliases.add(ident(alternate.group(1)))

    def matches(value):
        if ident(value) in aliases:
            return True
        # A descriptive header may end with the exact catalog code.
        m = re.fullmatch(r".+?\s*\(([^()]+)\)", value.strip())
        if m and ident(m.group(1)) in aliases:
            return True
        names = headers.get("exam name", [])
        if len(found) == 1 and len(names) == 1:
            m = re.search(r"\(([^()]+)\)\s*$", names[0])
            if m and ident(m.group(1)) in aliases:
                return True
        # Salesforce collection folders use catalog identifiers. Bind them to
        # the manifest filename and require the PDF itself to name that credential.
        if vendor == "salesforce" and code.startswith("SF-SALESFORCE-") and source_name:
            title = salesforce_title(source_name)
            if not title or len(found) != 1 or len(names) != 1:
                return False
            name = salesforce_title(names[0])
            if title != name:
                return False
            catalog = words(code[len("SF-SALESFORCE-"):])
            ignored = {"salesforce", "certified", "the", "and", "for", "of"}
            shared = (set(catalog) & set(title)) - ignored
            return bool(shared)
        return False

    return [] if all(matches(v) for v in found) else ["source_exam_code_mismatch"]


LIGATURES = ("ffi", "ffl", "fi", "fl", "ff")


def ligature_restoration(old_text, source_text):
    """True only if every change reverses a leading ligature insertion."""
    a, b = old_text.split(), source_text.split()
    if len(a) != len(b):
        return False
    changed = False
    for x, y in zip(a, b):
        if x == y:
            continue
        if not any(x == lig + y for lig in LIGATURES):
            return False
        changed = True
    return changed


def restore_ligature_learner(learner, source):
    """Create a separate corrected learner object, preserving rich-text structure."""
    old_choices = learner.get("choices", [])
    if len(old_choices) != len(source["choices"]):
        return None
    old_parts = [flat(learner.get("stem", [])), *[flat(c) for c in old_choices]]
    new_parts = [source["stem"], *source["choices"]]
    changed = False
    replacements = {}
    for old, new in zip(old_parts, new_parts):
        if norm(old) == norm(new):
            continue
        if not ligature_restoration(old, new):
            return None
        changed = True
        for x, y in zip(old.split(), new.split()):
            if x != y:
                if x in replacements and replacements[x] != y:
                    return None
                replacements[x] = y
    if not changed:
        return None
    result = copy.deepcopy(learner)

    def visit(node):
        if isinstance(node, list):
            for item in node:
                visit(item)
        elif isinstance(node, dict):
            if isinstance(node.get("text"), str):
                node["text"] = re.sub(r"\S+", lambda m: replacements.get(m.group(0), m.group(0)), node["text"])
            for k in ("content", "items"):
                if k in node:
                    visit(node[k])

    visit(result.get("stem", []))
    visit(result.get("choices", []))
    actual = [flat(result.get("stem", [])), *[flat(c) for c in result.get("choices", [])]]
    if [norm(v) for v in actual] != [norm(v) for v in new_parts]:
        return None
    return result


def layout_pages(data, pages):
    """Use physical order only for detached headings, retaining every occurrence."""
    native = split_questions(pages)
    if not native or any(p["status"] not in ("native", "blank") for p in pages):
        return pages
    parsed = [parse_occurrence(o) for o in native]
    if sum(not r["stem"] for r in parsed) * 2 <= len(parsed):
        return pages
    result = subprocess.run(["pdftotext", "-layout", "-enc", "UTF-8", "-", "-"],
                            input=data, stdout=subprocess.PIPE, check=True, timeout=120)
    texts = result.stdout.decode().split("\f")
    if texts and not texts[-1].strip():
        texts.pop()
    if len(texts) != len(pages):
        return pages
    ordered = [dict(p, text=t, reading_order="layout") for p, t in zip(pages, texts)]
    blocks = split_questions(ordered)
    if Counter(o["number"] for o in blocks) != Counter(o["number"] for o in native):
        return pages
    rebuilt = [parse_occurrence(o) for o in blocks]
    if any(not r["stem"] or not r["answer_key"] or not all(r["choices"])
           or len(r["choices"]) < 2 for r in rebuilt):
        return pages
    # A readable native question (including a blank key) cannot disappear.
    def signatures(rows):
        return Counter((r["number"], fingerprint(r["stem"], r["choices"]), r["answer_raw"])
                       for r in rows if r["stem"] and len(r["choices"]) >= 2
                       and all(r["choices"]) and "nonsequential_or_repeated_option" not in r["holds"])
    if signatures(parsed) - signatures(rebuilt):
        return pages
    return ordered


def scenario_stems(learner):
    blocks = learner.get("content_blocks", [])
    stem = flat(learner.get("stem"))
    if not blocks:
        return [stem]
    if (len(blocks) != 1 or blocks[0].get("type") != "case_study"
            or not flat(blocks) or not stem):
        return []
    # Labels must occur verbatim at the boundary in the source fingerprint.
    return [clean("Scenario: " + flat(blocks) + label + stem)
            for label in (" ", " Question: ")]


def structured_text(q):
    """Return the complete, explicitly labelled text and printed key, or fail closed.

    A matrix has a pipe-delimited column header and one statement per line.
    A cloze prints each option list in brackets at its blank. A drag list
    prints labelled items followed by numbered slots. No image inference.
    """
    learner = q["learner"]
    kind = q["type"]
    if set(learner) - {"stem", "interaction", "choices"}:
        return None
    stem = flat(learner["stem"])
    answer = q["answer"]["answer_key"]
    interaction = learner.get("interaction", {})
    if not stem or not isinstance(answer, dict):
        return None
    lines = [stem]
    values = []
    ids = []
    if kind == "yes_no_matrix" and set(interaction) == {"matrix"} and not learner.get("choices"):
        matrix = interaction["matrix"]
        columns = matrix["columns"]
        if [c["text"] for c in columns] != ["Yes", "No"] or len({c["id"] for c in columns}) != 2:
            return None
        labels = {c["id"]: c["text"] for c in columns}
        lines.append("Yes | No")
        for row in matrix["rows"]:
            ids.append(row["id"])
            lines.append(flat(row["text"]))
            values.append(labels[answer[row["id"]]])
    elif kind == "multi_blank_dropdown" and set(interaction) == {"cloze"} and not learner.get("choices"):
        cloze = interaction["cloze"]
        blanks = iter(cloze["blanks"])
        sentence = []
        for segment in cloze["segments"]:
            if set(segment) == {"text"}:
                sentence.append(segment["text"])
                continue
            blank = next(blanks, None)
            if (not blank or segment != {"blank": blank["id"]} or blank["kind"] != "dropdown"):
                return None
            ids.append(blank["id"])
            options = blank["options"]
            labels = {o["id"]: o["text"] for o in options}
            if (len(labels) != len(options) or len(labels) < 2 or len(set(labels.values())) != len(labels)
                    or any(not clean(v) or re.search(r"[\[\]|;]", v) for v in labels.values())):
                return None
            sentence.append("[" + " | ".join(labels.values()) + "]")
            values.append(labels[answer[blank["id"]]])
        if next(blanks, None) is not None:
            return None
        lines.append(clean("".join(sentence)))
    elif kind == "drag_drop" and set(interaction) == {"drag_slots"}:
        slots = interaction["drag_slots"]
        choices = [flat(v) for v in learner["choices"]]
        if (not isinstance(slots, list) or not all(isinstance(v, str) for v in slots)
                or len(set(slots)) != len(slots) or len(set(choices)) != len(choices)
                or not all(choices + slots) or not 2 <= len(choices) <= 12):
            return None
        for i, choice in enumerate(choices):
            ids.append(str(i))
            label = chr(65 + i)
            lines.append(f"{label}. {choice}")
            slot = answer[str(i)]
            if slot not in [str(j) for j in range(len(slots))]:
                return None
            values.append(f"{label}={int(slot) + 1}")
        lines.extend(f"{j}. {v}" for j, v in enumerate(slots, 1))
    else:
        return None
    if len(ids) < 2 or len(set(ids)) != len(ids) or set(ids) != set(answer) or not all(lines):
        return None
    return tuple(map(clean, lines)), "; ".join(values)


def structured_matches(q, rows):
    try:
        expected = structured_text(q)
    except (KeyError, TypeError, AttributeError, ValueError):
        return [], "unmatched"
    if not expected:
        return [], "unmatched"
    body, key = expected
    matches = []
    for row in rows:
        lines = [clean(s) for s in row["raw"].splitlines() if s.strip()]
        end = next((i for i, line in enumerate(lines) if ANSWER.match(line)), len(lines))
        if tuple(lines[:end]) == body:
            matches.append(row)
    if not matches:
        return [], "unmatched"
    valid = all(r["answer_raw"] == key
                and sum(bool(ANSWER.match(line)) for line in r["raw"].splitlines()) == 1
                and "ocr_or_visual_page_requires_review" not in r["holds"] for r in matches)
    return matches, "source_match" if valid else "source_answer_conflict"


def missing_lines(old, lines):
    """Only whole physical lines may have disappeared from a draft field."""
    if not old:
        return False
    # Keep all possible boundaries for repeated lines. No partial-token edits.
    offsets = {0}
    target = old + " "
    for line in lines:
        part = clean(line) + " "
        offsets |= {i + len(part) for i in offsets if target.startswith(part, i)}
    return len(target) in offsets


def native_field(old, lines):
    source = clean(" ".join(lines))
    if old == source or missing_lines(old, lines):
        return True
    # Compare each token at its own position, including code/hostname components.
    # Only reverse an extra ligature prefix, never infer a missing source glyph.
    a, b = old.split(), source.split()
    if len(a) != len(b):
        return False
    for x, y in zip(a, b):
        if x == y:
            continue
        spans = list(re.finditer(r"(?<!\w)(?:ffi|ffl|fi|fl|ff)(?=\w)", x))
        if not any(x[:m.start()] + x[m.end():] == y for m in spans):
            return False
    return True


def native_overlay(learner, row):
    """Rebuild plain fields from one numbered native block, never from OCR."""
    if set(learner) - {"stem", "choices", "interaction"} or set(learner.get("interaction", {})) - {"choose_n"}:
        return None
    parts = [learner["stem"], *learner.get("choices", [])]
    def plain(v):
        try:
            return bool(flat(v)) and v == rich(v[0]["content"][0]["text"])
        except (IndexError, KeyError, TypeError):
            return False

    if len(parts) < 3 or not all(map(plain, parts)):
        return None
    fields = [[]]
    for line in row["raw"].splitlines():
        if ANSWER.match(line):
            break
        m = OPTION.match(line)
        if m:
            fields.append([m[3]])
        elif line.strip():
            fields[-1].append(line)
    source = [row["stem"], *row["choices"]]
    if [clean(" ".join(f)) for f in fields] != source or not native_field(flat(parts[0]), fields[0]):
        return None
    if len(fields) == len(parts):
        if not all(native_field(flat(v), f) for v, f in zip(parts[1:], fields[1:])):
            return None
    elif len(fields) == len(parts) + 1:
        # Exactly one labelled option was lost. Every surviving option must
        # match in order, and the caller separately verifies the printed key.
        old = [flat(v) for v in parts[1:]]
        if sum(old == source[1:i] + source[i+1:] for i in range(1, len(source))) != 1:
            return None
    else:
        return None
    return dict(learner, stem=rich(source[0]), choices=[rich(t) for t in source[1:]])


def preserved_occurrences(root, code, existing):
    """Pin already matched interpretations to the receipt and identical raw blocks."""
    import pre_ai_gatekeeper as gate
    draft, verification, receipt = gate.load_recovery(code, root)
    name = "phase1/occurrences.json"
    if name not in receipt["artifacts"] or draft != strict_loads(Path(existing).read_text()):
        raise ValueError("unbound prior recovery")
    rows = strict_loads((gate.recovery_root(root) / name).read_text())
    matched = defaultdict(list)
    for v in verification:
        if v["status"] == "source_match":
            for oid in v["source_occurrences"]:
                matched[oid].append(v["question_key"])
    return {r["id"]: dict(r, prior_keys=matched[r["id"]]) for r in rows if r["id"] in matched}


def retain_parse(row, previous):
    if not previous:
        return row
    for field in ("source_sha256", "pages", "raw", "number", "answer_raw", "answer_key"):
        if row[field] != previous[field]:
            raise ValueError("previously matched source changed")
    if previous["stem"] != row["stem"] or previous["choices"] != row["choices"]:
        # Keep the prior parser's option boundaries only on identical source
        # bytes and identical raw text. Never transfer a match to a new key.
        def transcript(record):
            return clean(" ".join([record["stem"], *[
                f"{chr(65 + i)}. {text}" for i, text in enumerate(record["choices"])]]))

        if previous["stem"] != row["stem"] or transcript(previous) != transcript(row):
            raise ValueError("previously matched content changed")
        row["reparsed_choices"] = row["choices"]
        row["prior_keys"] = previous["prior_keys"]
        row["choices"] = previous["choices"]
        row["holds"] = sorted(set(row["holds"] + previous["holds"] + ["option_boundary_review"]))
    return row


def safe_write(path: Path, data: bytes):
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(path, "xb") as f:
        f.write(data)
    os.chmod(path, 0o600)
    if path.read_bytes() != data:
        raise ValueError("readback mismatch")
    return digest(data)


def recover(manifest_path, source_dir, output, schema_path, existing=None,
            holds=(), domain_mapping=None, ocr=True, cached_pages=None, protected_keys=(),
            identity_alias=None, visual_reviews=None, reverify=False, prior_recovery=None):
    from jsonschema import Draft202012Validator

    manifest_path, source_dir, output = Path(manifest_path), Path(source_dir), Path(output)
    if prior_recovery and not reverify:
        raise ValueError("prior recovery requires reverification")
    if reverify and not existing:
        raise ValueError("reverification requires an existing draft")
    if output.exists() or output.is_symlink():
        raise ValueError("output already exists")
    resolved = output.resolve()
    if resolved == ROOT or ROOT in resolved.parents:
        raise ValueError("private output must be outside the public builder")
    if manifest_path.is_symlink():
        raise ValueError("manifest symlink rejected")
    mb = manifest_path.read_bytes()
    manifest = strict_loads(mb.decode("utf-8"))
    code = manifest.get("exam_code")
    if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9._-]+", code) or code in (".", ".."):
        raise ValueError("invalid exam code")
    if is_cka(code):
        raise ValueError("CKA is excluded")
    from automation_common import policy_reason
    blocked = policy_reason(code)
    if blocked:
        raise ValueError(blocked)
    if not isinstance(manifest.get("owner_rights_statement"), str) or not manifest["owner_rights_statement"].strip():
        raise ValueError("owner rights statement missing")
    files = manifest.get("pdf_files")
    if not isinstance(files, list) or not files:
        raise ValueError("manifest has no PDFs")
    schema = json.loads(Path(schema_path).read_text())
    validator = Draft202012Validator(schema)
    question_validator = Draft202012Validator({"$schema": schema.get("$schema", "https://json-schema.org/draft/2020-12/schema"),
                                               "$defs": schema.get("$defs", {}), "$ref": "#/$defs/question"})
    pinned = preserved_occurrences(prior_recovery, code, existing) if prior_recovery and reverify else {}
    sources, rows, source_bytes = [], [], []
    package_holds = list(holds)
    seen_names = set()
    headers_all = {}
    for fi, f in enumerate(files):
        name = f["name"]
        if not isinstance(name, str) or Path(name).name != name or "\\" in name or name in seen_names:
            raise ValueError("unsafe or duplicate source name")
        seen_names.add(name)
        p = source_dir / name
        if p.is_symlink():
            raise ValueError("source symlink rejected")
        b = p.read_bytes()
        h = digest(b)
        if len(b) != f.get("bytes") or h != f.get("sha256"):
            raise ValueError("source bytes differ from manifest")
        if cached_pages is not None and fi in cached_pages:
            cache = cached_pages[fi]
            if cache.get("sha256") != h:
                raise ValueError("cached extraction hash differs")
            pages = cache["pages"]
        else:
            pages = extract_pdf(b, ocr=ocr)
        if visual_reviews is not None:
            from visual_review import validate_transcription
            pages = copy.deepcopy(pages)
            for pg in pages:
                for review in visual_reviews:
                    if review.get("source_sha256") == h and review.get("page") == pg["page"]:
                        validate_transcription(review, h, pg["page"])
                        if pg["status"] in ("visual_unresolved", "ocr_visual_review", "ocr_required"):
                            pg["visual_review"] = copy.deepcopy(review)
                            if review["status"] == "reviewed":
                                pg["status"] = "visual_reviewed"
                                # Preserve the original OCR separately; use the reviewed text only
                                # when the page itself contains a complete standard question.
                                if any(START.match(line) for line in review["transcription"].splitlines()):
                                    pg["text"] = review["transcription"]
        if reverify:
            pages = layout_pages(b, pages)
        headers = header_metadata(pages)
        identity = identity_holds(code, headers, source_name=name, vendor=manifest.get("vendor_slug"))
        if identity_alias is not None:
            from smart_intake import alias_matches
            if not alias_matches(identity_alias, code, h, headers):
                raise ValueError("identity alias does not match source")
            identity = []
        package_holds.extend(identity)
        for k, vs in headers.items():
            headers_all.setdefault(k, [])
            headers_all[k].extend(v for v in vs if v not in headers_all[k])
        occ = split_questions(pages)
        custom_rows = None
        if not occ and code == "FMVA":
            from fmva_parser import parse_fmva
            custom_rows = parse_fmva(b, pages)
            occ = custom_rows
        page_map = {p["page"]: p for p in pages}
        for o in occ:
            r = copy.deepcopy(o) if custom_rows is not None else parse_occurrence(o)
            r["id"] = f"{code}-f{fi + 1}-o{o['occurrence']:05d}"
            r["source_file"] = name
            r["source_sha256"] = h
            r["file_index"] = fi
            # Preserve visual dependencies. An image anywhere on a shared page is
            # conservatively flagged only when the question itself refers to it.
            if any(page_map[n]["status"] not in ("native", "blank", "visual_reviewed") for n in r["pages"]):
                r["holds"] = sorted(set(r["holds"] + ["ocr_or_visual_page_requires_review"]))
            rows.append(retain_parse(r, pinned.get(r["id"])))
        if not occ:
            package_holds.append("source_layout_not_parsed")
        sources.append({"name": name, "bytes": len(b), "sha256": h, "pages": len(pages),
                        "page_status": dict(Counter(p["status"] for p in pages)),
                        "headers": headers, "occurrences": len(occ)})
        source_bytes.append((name, b, pages))
    if pinned.keys() - {r["id"] for r in rows}:
        raise ValueError("missing previously verified occurrence")
    reconcile(rows)

    vendors = json.loads((ROOT / "config/vendor_display_names.json").read_text())["vendors"]
    vendor = vendors.get(manifest.get("vendor_slug"), {}).get("display_name", "")
    old = None
    old_bytes = None
    if existing:
        old_bytes = Path(existing).read_bytes()
        old = strict_loads(old_bytes.decode("utf-8"))
        if not isinstance(old, dict) or not isinstance(old.get("questions"), list):
            raise ValueError("invalid existing package")
        if old.get("exam", {}).get("exam_code") != code:
            raise ValueError("existing package exam mismatch")
    if old:
        exam = copy.deepcopy(old["exam"])
    else:
        names = headers_all.get("exam name", [])
        name = names[0] if len(names) == 1 else code
        exam = {"vendor": vendor, "certification": code, "exam_code": code, "name": name}
    if is_cka(exam.get("name"), exam.get("certification")):
        raise ValueError("CKA is excluded")

    # Diagnostic metadata only: source covers are not official vendor facts.
    overlays = []
    if old:
        for field in ("vendor",):
            if not canonical_text(exam.get(field), field) and vendor:
                overlays.append({"field": "exam." + field, "before": exam.get(field),
                                 "after": vendor, "reason": "configured vendor display name"})
                exam[field] = vendor

    mapping = domain_mapping or {}
    by_fp = defaultdict(list)
    for r in rows:
        by_fp[fingerprint(r["stem"], r["choices"])].append(r)

    questions = []
    used = set()
    verification = []
    source_evidence = []

    def mapped_domain(key, qhash):
        entry = mapping.get(key)
        if (isinstance(entry, dict) and entry.get("reviewed") is True
                and entry.get("content_sha256") == qhash
                and canonical_text(entry.get("domain"))):
            return entry["domain"]
        return None

    if old:
        for original in old["questions"]:
            q = copy.deepcopy(original)
            key = q.get("question_key")
            if key in used:
                raise ValueError("duplicate existing question key")
            used.add(key)
            learner = q.get("learner", {})
            fp = fingerprint(flat(learner.get("stem", [])), [flat(c) for c in learner.get("choices", [])])
            matches = by_fp.get(fp, [])
            structured_status = None
            if reverify and q.get("type") in ("yes_no_matrix", "multi_blank_dropdown", "drag_drop"):
                matches, structured_status = structured_matches(q, rows)
            elif reverify and learner.get("content_blocks"):
                matches = [r for stem in scenario_stems(learner)
                           for r in by_fp.get(fingerprint(stem, [flat(c) for c in learner.get("choices", [])]), [])]
                if matches:
                    fp = fingerprint(matches[0]["stem"], matches[0]["choices"])
            matches = [r for r in matches if "prior_keys" not in r or key in r["prior_keys"]]
            if reverify and not structured_status and (not flat(learner.get("stem"))
                    or not learner.get("choices") or not all(map(flat, learner["choices"]))):
                # Incomplete historical records keep only their original exact
                # bindings. Structural quarantine still applies independently.
                matches = [r for r in matches if key in pinned.get(r["id"], {}).get("prior_keys", [])]
            if (not matches and not structured_status and key not in set(protected_keys)
                    and q.get("version") == 1):
                same_number = [r for r in rows if r["file_index"] == 0
                               and (f"{code}-q{r['number']:03d}" == key
                                    or (reverify and key == f"q{r['number']:03d}"))]
                if len(same_number) == 1:
                    source_row = same_number[0]
                    answer = q.get("answer", {})
                    native_pages = {pg["page"]: pg for pg in source_bytes[0][2]}
                    printed = source_row["answer_key"]
                    stored = answer.get("answer_key")
                    old_choices = [flat(v) for v in learner.get("choices", [])]
                    # With one lost label the stored index can shift. Require
                    # exact selected text AND the unique printed label. The
                    # original key remains in the immutable input and overlay.
                    shifted = (reverify and not source_row["holds"]
                               and len(source_row["choices"]) == len(old_choices) + 1
                               and isinstance(stored, list) and len(stored) == len(printed) == 1
                               and type(stored[0]) is int and 0 <= stored[0] < len(old_choices)
                               and old_choices[stored[0]] == source_row["choices"][printed[0]]
                               and stored != printed)
                    if (answer.get("status") == "owner_key"
                            and (stored == printed or shifted)
                            and all(native_pages[n]["status"] == "native" for n in source_row["pages"])
                            and (not source_row["holds"] or (reverify and set(source_row["holds"]) <=
                                 {"visual_or_case_context_requires_review", "duplicate_choices"}))):
                        if reverify:
                            restored = native_overlay(learner, source_row)
                        else:
                            restored = restore_ligature_learner(learner, source_row)
                        if restored is not None and shifted:
                            siblings = by_fp[fingerprint(source_row["stem"], source_row["choices"])]
                            if any(r["answer_key"] != printed or r["holds"] for r in siblings):
                                restored = None
                            else:
                                overlays.append({"question_key": key, "field": "answer.answer_key",
                                                 "before": stored, "after": printed,
                                                 "reason": "same selected text at verified printed index",
                                                 "source_sha256": source_row["source_sha256"],
                                                 "pages": source_row["pages"]})
                                answer["answer_key"] = printed
                        if restored is not None:
                            overlays.append({"question_key": key, "field": "learner",
                                             "before": copy.deepcopy(learner), "after": copy.deepcopy(restored),
                                             "reason": ("restored exact numbered native fields" if reverify else
                                                        "restored native source words changed by leading ligature insertion"),
                                             "source_sha256": source_row["source_sha256"],
                                             "pages": source_row["pages"]})
                            q["learner"] = learner = restored
                            q["version"] += 1
                            fp = fingerprint(flat(learner.get("stem", [])),
                                             [flat(c) for c in learner.get("choices", [])])
                            matches = [r for r in by_fp.get(fp, [])
                                       if "prior_keys" not in r or key in r["prior_keys"]]
            status = "unmatched"
            if matches:
                source_answers = {tuple(sorted(r["answer_key"])) for r in matches}
                answer = q.get("answer", {}).get("answer_key")
                if structured_status:
                    status = structured_status
                elif isinstance(answer, list) and all(type(i) is int for i in answer):
                    status = "source_match" if source_answers == {tuple(sorted(answer))} else "source_answer_conflict"
                else:
                    status = "source_text_match_answer_requires_review"
                for r in matches:
                    r.setdefault("existing_keys", []).append(key)
            domain = None if structured_status else mapped_domain(key, fp)
            if domain and q.get("domain") != domain:
                overlays.append({"question_key": key, "field": "domain", "before": q.get("domain"),
                                 "after": domain, "reason": "reviewed content-bound domain mapping"})
                q["domain"] = domain
                q["version"] = q.get("version", 1) + 1
            if matches:
                r = matches[0]
                evidence = {"question_key": key, "source_sha256": r["source_sha256"],
                            "source_file": r["source_file"], "pages": r["pages"],
                            "occurrence_id": r["id"], "status": status,
                            "source_explanation": r["source_explanation"]}
                source_evidence.append(evidence)
            verification.append({"question_key": key, "status": status,
                                 "source_occurrences": [r["id"] for r in matches]})
            questions.append(q)

    recovered = 0
    dispositions = []
    for r in rows:
        if r.get("existing_keys"):
            dispositions.append({"id": r["id"], "state": "existing", "question_keys": r["existing_keys"]})
            continue
        reasons = list(r["holds"])
        if reverify:
            reasons.append("outside_existing_draft")
        if r.get("duplicate_of"):
            dispositions.append({"id": r["id"], "state": "duplicate", "retained_id": r["duplicate_of"],
                                 "holds": reasons})
            continue
        # Do not add a second copy of an existing question merely because its
        # text differs slightly. Hold same-number collisions for review.
        candidate_key = f"{code}-q{r['number']:03d}"
        if candidate_key in used or r["file_index"] > 0:
            candidate_key = f"{code}-recovered-f{r['file_index'] + 1}-o{r['occurrence']:05d}"
        if old and any(q.get("question_key") == f"{code}-q{r['number']:03d}" for q in old["questions"]):
            reasons.append("existing_question_number_differs")
        if reasons:
            dispositions.append({"id": r["id"], "state": "held", "holds": sorted(set(reasons))})
            continue
        fp = fingerprint(r["stem"], r["choices"])
        q = {"question_key": candidate_key, "version": 1,
             "type": "single_choice" if len(r["answer_key"]) == 1 else "multiple_select",
             "domain": mapped_domain(candidate_key, fp) or "Unassigned",
             "learner": {"stem": rich(r["stem"]), "choices": [rich(c) for c in r["choices"]]},
             "answer": {"answer_key": r["answer_key"], "status": "owner_key",
                        "scoring_excluded": True, "reviewer_needed": True}}
        errors = list(question_validator.iter_errors(q))
        if errors:
            dispositions.append({"id": r["id"], "state": "held", "holds": ["schema_invalid"]})
            continue
        if candidate_key in used:
            raise ValueError("recovered question key collision")
        used.add(candidate_key)
        questions.append(q)
        recovered += 1
        dispositions.append({"id": r["id"], "state": "recovered_private_draft", "question_key": candidate_key})
        verification.append({"question_key": candidate_key, "status": "source_match",
                             "source_occurrences": [r["id"]]})
        source_evidence.append({"question_key": candidate_key, "source_sha256": r["source_sha256"],
                                "source_file": r["source_file"], "pages": r["pages"],
                                "occurrence_id": r["id"], "status": "source_match",
                                "source_explanation": r["source_explanation"]})

    if len(dispositions) != len(rows):
        raise ValueError("source occurrence reconciliation failed")

    # Correct only the technical exported count. Preserve an official count
    # when the existing exam carries official details.
    if questions and exam.get("question_count") != len(questions):
        official = bool(exam.get("official_details") or exam.get("score_source_url") or exam.get("duration") or exam.get("passing_score") is not None or exam.get("last_verified_on"))
        if not official:
            overlays.append({"field": "exam.question_count", "before": exam.get("question_count"),
                             "after": len(questions), "reason": "technical draft count reconciled to exported questions"})
            exam["question_count"] = len(questions)

    draft = {"exam": exam, "questions": questions}
    schema_errors = [f"{'.'.join(str(v) for v in e.absolute_path)}:{e.validator}" for e in validator.iter_errors(draft)]
    unmapped = sum(not canonical_text(q.get("domain")) for q in questions)
    missing_explanations = sum(not q.get("answer", {}).get("explanation") for q in questions)
    conflicts = sum(v["status"] == "source_answer_conflict" for v in verification)
    unmatched = sum(v["status"] not in ("source_match", "source_answer_conflict") for v in verification)
    held_count = sum(d["state"] == "held" for d in dispositions)
    package_holds = sorted(set(package_holds))

    output.mkdir(parents=True, mode=0o700)
    os.chmod(output, 0o700)
    artifacts = {}

    def put(name, data):
        artifacts[name] = safe_write(output / name, data if isinstance(data, bytes) else encoded(data))

    put("original/manifest.json", mb)
    if old_bytes is not None:
        put("original/existing.site-format.v2.json", old_bytes)
    for i, (name, b, pages) in enumerate(source_bytes):
        put(f"backup/source-{i + 1}.pdf", b)
        put(f"phase1/source-{i + 1}.pages.json", {"name": name, "sha256": digest(b), "pages": pages})
    put("phase1/occurrences.json", rows)
    put("phase1/dispositions.json", dispositions)
    put("private-draft.site-format.v2.json", draft)
    put("overlays.json", overlays)
    put("source-evidence.json", source_evidence)
    put("phase3/source-verification.json", verification)

    p1 = []
    if not rows:
        p1.append("no_source_questions_parsed")
    p1.extend(package_holds)
    unresolved_pages = sum(s["page_status"].get(k, 0) for s in sources
                           for k in ("visual_unresolved", "ocr_visual_review", "ocr_required"))
    if unresolved_pages:
        p1.append("visual_pages_require_review")
    if held_count:
        p1.append("source_occurrences_held")
    p2 = []
    if not canonical_site(draft, code):
        p2.append("canonical_admission_failed")
    if schema_errors:
        p2.append("schema_invalid")
    if unmapped:
        p2.append("domain_unmapped")
    p2.append("authenticated_phase2_handoff_missing")
    p3 = ["independent_signed_verification_missing"]
    if conflicts:
        p3.append("source_answer_conflict")
    if unmatched:
        p3.append("source_verification_unresolved")
    p4 = ["signed_final_acceptance_missing", "isolated_signed_release_canary_missing"]
    if missing_explanations:
        p4.append("authored_explanations_missing")

    phases = {}
    previous = digest(mb)
    for n, reasons in enumerate((p1, p2, p3, p4), 1):
        reasons = sorted(set(reasons))
        record = {"phase": n, "status": "held" if reasons else "pass", "reasons": reasons,
                  "previous_sha256": previous, "draft_sha256": artifacts["private-draft.site-format.v2.json"]}
        put(f"lineage/phase{n}.json", record)
        previous = artifacts[f"lineage/phase{n}.json"]
        phases[f"phase{n}"] = record

    report = {
        "exam_code": code, "private": True, "promoted": False, "importable": False,
        "manifest_sha256": digest(mb), "sources": sources,
        "counts": {"source_occurrences": len(rows), "existing_questions": len(old["questions"]) if old else 0,
                   "recovered_questions": recovered, "draft_questions": len(questions),
                   "held_occurrences": held_count,
                   "duplicate_occurrences": sum(d["state"] == "duplicate" for d in dispositions),
                   "unmapped_domains": unmapped, "missing_explanations": missing_explanations,
                   "source_matches": sum(v["status"] == "source_match" for v in verification),
                   "source_answer_conflicts": conflicts, "source_unresolved": unmatched,
                   "source_explanations_preserved": sum(bool(e["source_explanation"]) for e in source_evidence),
                   "overlays": len(overlays)},
        "hold_reasons": dict(Counter(h for r in rows for h in r["holds"])),
        "schema_errors": schema_errors, "phases": phases, "artifacts": artifacts,
    }
    safe_write(output / "receipt.json", encoded(report))
    for name, h in artifacts.items():
        if digest((output / name).read_bytes()) != h:
            raise ValueError("final artifact readback failed")
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--manifest", required=True)
    ap.add_argument("--source-dir", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--schema", required=True)
    ap.add_argument("--existing")
    ap.add_argument("--reverify", action="store_true", help="Reparse existing draft keys only, retaining other occurrences as held")
    ap.add_argument("--hold", action="append", default=[])
    ap.add_argument("--domain-mapping")
    ap.add_argument("--prior-recovery", help="Pin previously matched raw blocks during --reverify")
    ap.add_argument("--protect-question", action="append", default=[],
                    help="Preserve a previously reviewed question without text restoration")
    ap.add_argument("--no-ocr", action="store_true", help="Record sparse pages as unresolved instead of running OCR")
    ap.add_argument("--identity-alias", help="Hash-bound identity alias JSON")
    ap.add_argument("--visual-reviews", help="JSON list of hash-bound visual transcriptions")
    args = ap.parse_args(argv)
    os.umask(0o077)
    try:
        mapping = json.loads(Path(args.domain_mapping).read_text()) if args.domain_mapping else None
        report = recover(args.manifest, args.source_dir, args.output, args.schema, args.existing,
                         args.hold, mapping, ocr=not args.no_ocr, reverify=args.reverify,
                         prior_recovery=args.prior_recovery, protected_keys=args.protect_question,
                         identity_alias=strict_loads(Path(args.identity_alias).read_text()) if args.identity_alias else None,
                         visual_reviews=strict_loads(Path(args.visual_reviews).read_text()) if args.visual_reviews else None)
    except Exception as e:
        print(json.dumps({"status": "failed", "error_type": type(e).__name__}), file=sys.stderr)
        return 2
    print(json.dumps({"status": "private_draft", "counts": report["counts"],
                      "phases": {k: v["status"] for k, v in report["phases"].items()}}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
