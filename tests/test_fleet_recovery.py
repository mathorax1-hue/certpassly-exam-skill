"""Synthetic regression tests for private fleet recovery."""
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import fleet_recovery as fr

pymupdf = pytest.importorskip("pymupdf")
np = pytest.importorskip("numpy")


def parsed(text):
    return [fr.parse_occurrence(o) for o in fr.split_questions([{"page": 1, "text": text}])]


BASIC = """QUESTION 1
Which color represents the synthetic signal?
A. Blue
B. Green
C. Red
Correct Answer: B
Section: (none)
Explanation:
The synthetic signal is green.
"""


def fixture(tmp_path, text=BASIC, code="SYN-100"):
    src = tmp_path / "source"
    src.mkdir()
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 50), text)
    data = doc.tobytes()
    doc.close()
    (src / "input.pdf").write_bytes(data)
    manifest = {"exam_code": code, "vendor_slug": "microsoft",
                "owner_rights_statement": "Synthetic fixture created for this test.",
                "pdf_files": [{"name": "input.pdf", "bytes": len(data), "sha256": fr.digest(data)}]}
    mp = tmp_path / "manifest.json"
    mp.write_text(json.dumps(manifest))
    return mp, src


SCHEMA = ROOT / "docs/musi/site-types/04ff67b84/question.schema.json"


@pytest.mark.parametrize("raw,expected", [
    ("A", ["A"]), ("AC", ["A", "C"]), ("A, C", ["A", "C"]),
    ("A and C", ["A", "C"]), ("B D", ["B", "D"]),
    ("AA", None), ("", None), ("Because", None), ("A or B", None),
])
def test_answer_parser_is_strict(raw, expected):
    assert fr.parse_key(raw) == expected


def test_cross_page_question_and_explanation():
    lines = BASIC.splitlines()
    rows = fr.split_questions([{"page": 1, "text": "\n".join(lines[:3])},
                               {"page": 2, "text": "\n".join(lines[3:])}])
    r = fr.parse_occurrence(rows[0])
    assert r["pages"] == [1, 2]
    assert r["choices"] == ["Blue", "Green", "Red"]
    assert r["answer_key"] == [1]
    assert r["source_explanation"] == "The synthetic signal is green."
    assert not r["holds"]


def test_repeated_occurrences_and_conflicting_answers_are_retained():
    rows = parsed(BASIC + BASIC.replace("Correct Answer: B", "Correct Answer: C"))
    for i, r in enumerate(rows):
        r["id"] = str(i)
    fr.reconcile(rows)
    assert len(rows) == 2
    assert rows[1]["duplicate_of"] == "0"
    assert all("conflicting_duplicate_answers" in r["holds"] for r in rows)


def test_reordered_choices_compare_answer_text():
    other = """QUESTION 2
Which color represents the synthetic signal?
A. Green
B. Blue
C. Red
Correct Answer: A
"""
    rows = parsed(BASIC + other)
    for i, r in enumerate(rows):
        r["id"] = str(i)
    fr.reconcile(rows)
    assert all("conflicting_duplicate_answers" not in r["holds"] for r in rows)


@pytest.mark.parametrize("change,reason", [
    (("Correct Answer: B", "Correct Answer: H"), "answer_out_of_range"),
    (("Which color", "Choose two. Which color"), "answer_count_mismatch"),
    (("Which color", "Refer to the exhibit. Which color"), "visual_or_case_context_requires_review"),
    (("C. Red", "D. Red"), "nonsequential_or_repeated_option"),
    (("C. Red", "C. <b>Red</b>"), "raw_html_in_source"),
    (("Correct Answer: B", "Correct Answer:"), "answer_missing_or_unsupported"),
])
def test_unsafe_questions_remain_held(change, reason):
    r = parsed(BASIC.replace(*change))[0]
    assert reason in r["holds"]


def test_answer_on_following_line():
    r = parsed(BASIC.replace("Correct Answer: B", "Correct Answer:\nB"))[0]
    assert r["answer_key"] == [1]
    assert not r["holds"]


def test_version_mismatch_is_not_relabelled():
    h = fr.header_metadata([{"native": "Exam Code: SYN-100.2\nExam Name: Synthetic"}])
    assert fr.identity_holds("SYN-100.1", h) == ["source_exam_code_mismatch"]
    assert fr.identity_holds("SYN-100.2", h) == []


def test_blank_and_visual_pages_are_distinct():
    blank = np.full((20, 20), 255, dtype=np.uint8)
    assert fr.classify_image(blank) == "blank"
    visual = blank.copy()
    visual[5, 5] = 0
    assert fr.classify_image(visual) == "visual"
    doc = pymupdf.open()
    p = doc.new_page()
    p.draw_rect(pymupdf.Rect(10, 10, 100, 100), color=(1, 1, 1), fill=(1, 1, 1))
    pages = fr.extract_pdf(doc.tobytes(), ocr=False)
    assert pages[0]["status"] == "blank"
    doc.close()


@pytest.mark.parametrize("shape", [(1, 1, 4), (1, 4)])
def test_ocr_supports_both_opencv_line_shapes(monkeypatch, shape):
    import cv2
    doc = pymupdf.open()
    p = doc.new_page()
    p.draw_line((20, 20), (300, 20), color=(0, 0, 0))
    lines = np.array([20, 20, 300, 20], dtype=np.int32).reshape(shape)
    monkeypatch.setattr(cv2, "HoughLinesP", lambda *a, **k: lines)

    class Result:
        returncode = 0
        stdout = b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n5\t1\t1\t1\t1\t1\t0\t0\t10\t10\t95\tSynthetic\n"

    monkeypatch.setattr(fr.subprocess, "run", lambda *a, **k: Result())
    result = fr.enhance_ocr(p)
    assert result["text"] == "Synthetic"
    assert result["status"] == "ocr_visual_review"
    doc.close()


def test_private_recovery_preserves_sources_and_release_holds(tmp_path):
    mp, src = fixture(tmp_path)
    out = tmp_path / "out"
    report = fr.recover(mp, src, out, SCHEMA, ocr=False)
    draft = json.loads((out / "private-draft.site-format.v2.json").read_text())
    assert report["counts"]["recovered_questions"] == 1
    assert draft["questions"][0]["domain"] == "Unassigned"
    assert draft["questions"][0]["answer"]["reviewer_needed"] is True
    assert not report["promoted"] and not report["importable"]
    assert all(report["phases"][f"phase{i}"]["status"] == "held" for i in (2, 3, 4))
    assert (out / "backup/source-1.pdf").read_bytes() == (src / "input.pdf").read_bytes()
    for name, h in report["artifacts"].items():
        assert fr.digest((out / name).read_bytes()) == h
    with pytest.raises(ValueError, match="already exists"):
        fr.recover(mp, src, out, SCHEMA, ocr=False)


def test_existing_questions_are_preserved_and_mapping_is_content_bound(tmp_path):
    mp, src = fixture(tmp_path)
    first = tmp_path / "first"
    fr.recover(mp, src, first, SCHEMA, ocr=False)
    existing = first / "private-draft.site-format.v2.json"
    original = existing.read_bytes()
    q = json.loads(original)["questions"][0]
    fp = fr.fingerprint(fr.flat(q["learner"]["stem"]), [fr.flat(c) for c in q["learner"]["choices"]])
    mapping = {q["question_key"]: {"reviewed": True, "domain": "Synthetic domain", "content_sha256": fp}}
    second = tmp_path / "second"
    r = fr.recover(mp, src, second, SCHEMA, existing=existing, domain_mapping=mapping, ocr=False)
    d = json.loads((second / "private-draft.site-format.v2.json").read_text())
    assert d["questions"][0]["domain"] == "Synthetic domain"
    assert d["questions"][0]["version"] == 2
    assert r["counts"]["recovered_questions"] == 0
    assert existing.read_bytes() == original
    mapping[q["question_key"]]["content_sha256"] = "0" * 64
    third = tmp_path / "third"
    fr.recover(mp, src, third, SCHEMA, existing=existing, domain_mapping=mapping, ocr=False)
    d = json.loads((third / "private-draft.site-format.v2.json").read_text())
    assert d["questions"][0]["domain"] == "Unassigned"


@pytest.mark.parametrize("case", ["cka", "rights", "hash", "symlink", "path"])
def test_rejected_inputs_create_no_output(tmp_path, case):
    mp, src = fixture(tmp_path, code="CKA" if case == "cka" else "SYN-100")
    m = json.loads(mp.read_text())
    if case == "rights":
        m["owner_rights_statement"] = ""
    elif case == "hash":
        m["pdf_files"][0]["sha256"] = "0" * 64
    elif case == "symlink":
        (src / "input.pdf").rename(src / "real.pdf")
        (src / "input.pdf").symlink_to(src / "real.pdf")
    elif case == "path":
        m["pdf_files"][0]["name"] = "../input.pdf"
    mp.write_text(json.dumps(m))
    out = tmp_path / "out"
    with pytest.raises(ValueError):
        fr.recover(mp, src, out, SCHEMA, ocr=False)
    assert not out.exists()


@pytest.mark.parametrize("code,headers,source,vendor,expected", [
    ("AGILEPM-FOUNDATION", {"exam code": ["AgilePM Foundation"]}, None, None, []),
    ("SYN-100", {"exam code": ["Synthetic credential (SYN-100)"]}, None, None, []),
    ("SYN-100-ALT-ABC", {"exam code": ["SYN-100"]}, None, None, []),
    ("SYN-100", {"exam code": ["OLD-100"], "exam name": ["Synthetic credential (SYN-100)"]}, None, None, []),
    ("SYN-100.2-ALT-ABC", {"exam code": ["SYN-100.1"]}, None, None, ["source_exam_code_mismatch"]),
    ("SF-SALESFORCE-DATA-CLOUD-ABC",
     {"exam code": ["Data-Con-101"], "exam name": ["Salesforce Certified Data Cloud Consultant"]},
     "Salesforce Certified Data Cloud Consultant (10 Questions).pdf", "salesforce", []),
    ("SF-SALESFORCE-DATA-CLOUD-ABC",
     {"exam code": ["Data-Con-101"], "exam name": ["Salesforce Certified Data Cloud Consultant"]},
     "Salesforce Certified Sales Cloud Consultant (10 Questions).pdf", "salesforce", ["source_exam_code_mismatch"]),
    ("SF-SALESFORCE-MARKETING-ABC",
     {"exam code": ["Data-Con-101"], "exam name": ["Salesforce Certified Data Cloud Consultant"]},
     "Salesforce Certified Data Cloud Consultant (10 Questions).pdf", "salesforce", ["source_exam_code_mismatch"]),
    ("ISO-9001-LEAD-AUDITOR", {"exam code": ["ISO-IEC-27001-Lead-Auditor"]}, None, None,
     ["source_exam_code_mismatch"]),
])
def test_identity_aliases_preserve_real_mismatches(code, headers, source, vendor, expected):
    assert fr.identity_holds(code, headers, source_name=source, vendor=vendor) == expected


@pytest.mark.parametrize("case", ["restore", "protected", "reviewed_version", "answer_conflict", "other_difference"])
def test_restore_only_source_proven_ligature_corruption(tmp_path, case):
    text = BASIC.replace("B. Green", "B. Green reside")
    mp, src = fixture(tmp_path, text=text)
    first = tmp_path / "first"
    fr.recover(mp, src, first, SCHEMA, ocr=False)
    data = json.loads((first / "private-draft.site-format.v2.json").read_text())
    q = data["questions"][0]
    q["learner"]["choices"][1] = fr.rich("Green fireside")
    if case == "reviewed_version":
        q["version"] = 2
    elif case == "answer_conflict":
        q["answer"]["answer_key"] = [0]
    elif case == "other_difference":
        q["learner"]["choices"][1] = fr.rich("Green fireside changed")
    existing = tmp_path / "existing.json"
    existing.write_text(json.dumps(data))
    original = existing.read_bytes()
    out = tmp_path / "out"
    report = fr.recover(mp, src, out, SCHEMA, existing=existing, ocr=False,
                        protected_keys=[q["question_key"]] if case == "protected" else [])
    draft = json.loads((out / "private-draft.site-format.v2.json").read_text())
    overlays = [o for o in json.loads((out / "overlays.json").read_text()) if o["field"] == "learner"]
    assert existing.read_bytes() == original
    assert (out / "original/existing.site-format.v2.json").read_bytes() == original
    if case == "restore":
        assert fr.flat(draft["questions"][0]["learner"]["choices"][1]) == "Green reside"
        assert draft["questions"][0]["version"] == 2
        assert len(overlays) == 1
        assert overlays[0]["before"] == q["learner"]
        assert overlays[0]["source_sha256"] == report["sources"][0]["sha256"]
        assert report["counts"]["source_matches"] == 1
    else:
        assert draft["questions"][0]["learner"] == q["learner"]
        assert not overlays
    assert not report["promoted"]
