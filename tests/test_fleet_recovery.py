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


def test_layout_requires_all_numbered_occurrences(monkeypatch):
    from types import SimpleNamespace
    native = [{"page": 1, "status": "native", "text": "QUESTION 1\nQUESTION 2\nAnswer: A"}]
    output = SimpleNamespace(stdout=BASIC.encode())
    monkeypatch.setattr(fr.subprocess, "run", lambda *a, **kw: output)
    assert fr.layout_pages(b"pdf", native) is native
    output.stdout += BASIC.replace("QUESTION 1", "QUESTION 2").encode()
    pages = fr.layout_pages(b"pdf", native)
    assert pages[0]["reading_order"] == "layout"
    assert [fr.parse_occurrence(o)["answer_key"] for o in fr.split_questions(pages)] == [[1], [1]]
    output.stdout = output.stdout.replace(b"Answer: B", b"Answer: ")
    assert fr.layout_pages(b"pdf", native) is native


def reverify_fixture(tmp_path, text, question, pages=None):
    import pre_ai_gatekeeper as gate
    mp, src = fixture(tmp_path, text)
    path = tmp_path / "existing.json"
    path.write_text(json.dumps({"exam": {"exam_code": "SYN-100"}, "questions": [question]}))
    old = path.read_bytes()
    cache = None
    if pages:
        cache = {0: {"sha256": fr.digest((src / "input.pdf").read_bytes()), "pages": pages}}
    out = tmp_path / "review"
    fr.recover(mp, src, out, SCHEMA, existing=path, ocr=False, reverify=True, cached_pages=cache)
    assert path.read_bytes() == old
    draft, verification, _ = gate.load_recovery("SYN-100", out)
    assert len(draft["questions"]) == len(verification) == 1
    return draft["questions"][0], verification[0], gate.check_directory("SYN-100", out)


def sample(key, stem, choices, answer, kind="single_choice"):
    return {"question_key": key, "type": kind, "version": 1,
            "learner": {"stem": fr.rich(stem), "choices": [fr.rich(c) for c in choices]},
            "answer": {"status": "owner_key", "answer_key": answer}}


@pytest.mark.parametrize("option,stored", [("2021-10-11", 2), ("ip route 0 0 0", 1), ("12345", 2)])
def test_q202_labelled_option_restoration(tmp_path, option, stored):
    stem = "Which synthetic value is valid?"
    text = f"QUESTION 202\n{stem}\nA. one\nB. {option}\nC. two\nD. three\nAnswer: C"
    q = sample("q202", stem, ["one", "two", "three"], [stored])
    result, v, _ = reverify_fixture(tmp_path, text, q)
    assert v["status"] == "source_match"
    assert result["answer"]["answer_key"] == [2]
    assert list(map(fr.flat, result["learner"]["choices"])) == ["one", option, "two", "three"]
    assert result["version"] == 2
    overlays = json.loads((tmp_path / "review/overlays.json").read_bytes())
    assert any(o["field"] == "answer.answer_key" for o in overlays) == (stored == 1)


def test_q264_case_study_across_pages(tmp_path):
    first = "QUESTION 264\nScenario: Synthetic context"
    second = "continued.\nWhich signal is active?\nA. Red\nB. Blue\nAnswer: A"
    pages = [{"page": n, "text": s, "native": s, "status": "native"} for n, s in [(75, first), (76, second)]]
    q = sample("q264", "Which signal is active?", ["Red", "Blue"], [0], "scenario_standalone")
    q["learner"]["content_blocks"] = [{"type": "case_study", "content": fr.rich("Synthetic context continued.")}]
    result, v, gate = reverify_fixture(tmp_path, first + "\n" + second, q, pages)
    assert result == q and v["status"] == "source_match"
    assert "unsupported_question_type" in gate["pre_quarantined"]["q264"]
    assert json.loads((tmp_path / "review/source-evidence.json").read_bytes())[0]["pages"] == [75, 76]


@pytest.mark.parametrize("prompt,key,status", [
    ("", "B", "unmatched"),
    ("Which synthetic signal is active?", "A", "source_answer_conflict"),
])
def test_missing_prompt_and_conflicting_key_remain_held(tmp_path, prompt, key, status):
    q = sample("q001", "Which synthetic signal is active?", ["Red", "Blue"], [1])
    text = f"QUESTION 1\n{prompt}\nA. Red\nB. Blue\nAnswer: {key}"
    result, v, gate = reverify_fixture(tmp_path, text, q)
    assert result == q and v["status"] == status
    assert gate["gatekeeper_status"] == "exam_held_pre_ai" and not gate["eligible_question_keys"]


def test_exact_native_line_and_glyph_boundaries():
    assert fr.native_field("First last", ["First", "contact@example.invalid", "last"])
    assert fr.native_field("route", ["route", "10.0.0.0/8"])
    assert not fr.native_field("First last", ["First missing last"])
    assert fr.native_field("host.flaws.test (flint)", ["host.aws.test (int)"])
    assert not fr.native_field("Define", ["De ne"])
    assert not fr.native_field("fire", ["firewall"])
    assert not fr.native_field("A", ["B"])


@pytest.mark.parametrize("kind,interaction,choices,key,body,printed", [
    ("yes_no_matrix", {"matrix": {"columns": [{"id": "y", "text": "Yes"}, {"id": "n", "text": "No"}],
                                  "rows": [{"id": "a", "text": "First"}, {"id": "b", "text": "Second"}]}},
     [], {"a": "y", "b": "n"}, "Yes | No\nFirst\nSecond", "Yes; No"),
    ("multi_blank_dropdown", {"cloze": {
        "segments": [{"blank": "a"}, {"text": " and "}, {"blank": "b"}],
        "blanks": [{"id": i, "kind": "dropdown", "options": [{"id": "x", "text": "X"},
                                                               {"id": "y", "text": "Y"}]} for i in "ab"]}},
     [], {"a": "y", "b": "x"}, "[X | Y] and [X | Y]", "Y; X"),
    ("drag_drop", {"drag_slots": ["Left", "Right"]}, ["X", "Y"], {"0": "1", "1": "0"},
     "A. X\nB. Y\n1. Left\n2. Right", "A=2; B=1"),
])
def test_explicit_structured_text_requires_complete_key(kind, interaction, choices, key, body, printed):
    q = sample("q001", "Complete this exercise.", choices, key, kind)
    q["learner"]["interaction"] = interaction
    text = f"QUESTION 1\nComplete this exercise.\n{body}\nAnswer: {printed}"
    assert fr.structured_matches(q, parsed(text))[1] == "source_match"
    assert fr.structured_matches(q, parsed(text + "\nAnswer: other"))[1] == "source_answer_conflict"
    assert fr.structured_matches(q, parsed(text.replace(printed, "")))[1] == "source_answer_conflict"
    assert fr.structured_matches(q, parsed(text.replace(body, "A.\nB.")))[1] == "unmatched"


@pytest.mark.parametrize("kind", ["inline_dropdown", "image_based_choice"])
@pytest.mark.parametrize("visible", [True, False])
def test_labelled_text_required_for_visual_choices(tmp_path, kind, visible):
    q = sample("q001", "Complete the sentence ____.", ["Red", "Blue"], [0], kind)
    choices = "A. Red\nB. Blue" if visible else "A.\nB."
    text = f"QUESTION 1\nComplete the sentence ____.\n{choices}\nAnswer: A"
    _, v, gate = reverify_fixture(tmp_path, text, q)
    assert v["status"] == ("source_match" if visible else "unmatched")
    assert not gate["eligible_question_keys"]


def test_previous_boundaries_require_identical_source_and_transcript():
    row = dict(parsed(BASIC)[0], source_sha256="a" * 64)
    prior = dict(row, choices=["Blue", "Green C. Red"], prior_keys=["q001"])
    retained = fr.retain_parse(dict(row), prior)
    assert retained["choices"] == prior["choices"]
    assert retained["reparsed_choices"] == row["choices"]
    assert "option_boundary_review" in retained["holds"]
    for changes in ({"choices": ["Blue", "Green"]}, {"raw": "different"}, {"answer_key": [0]}):
        with pytest.raises(ValueError):
            fr.retain_parse(dict(row), dict(prior, **changes))
