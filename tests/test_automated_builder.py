"""Synthetic regression tests for automated exam preparation."""
import copy
import json
from pathlib import Path
import socket
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import automation_common as ac
import automated_builder as ab
import content_pack
import fleet_recovery as fr
import fmva_parser
import official_snapshots as osnap
import question_reuse as qr
import smart_intake as si
import visual_review as vr

pymupdf = pytest.importorskip("pymupdf")
SCHEMA = ROOT / "docs/musi/site-types/04ff67b84/question.schema.json"
QUESTION = """QUESTION 1
Which color represents the synthetic signal?
A. Blue
B. Green
C. Red
Correct Answer: B
"""
EXPLANATION = ("Green represents the synthetic signal in this scenario. "
               "Blue and red represent different signals, so neither matches the requested color.")


def save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data))
    return path


def fixture_pdf(header, body, multipage=False):
    doc = pymupdf.open()
    if multipage:
        import re
        questions = re.split(r"(?=^QUESTION [0-9]+$)", body, flags=re.M)
        questions = [q for q in questions if q.strip()]
        for i in range(0, len(questions), 5):
            p = doc.new_page()
            p.insert_text((40, 40), (header if i == 0 else "") + "".join(questions[i:i + 5]))
    else:
        p = doc.new_page()
        p.insert_text((40, 40), header + body)
    data = doc.tobytes()
    doc.close()
    return data


def source(tmp, folder="one", code="SYN-100", header=None, name="Synthetic Signals", body=QUESTION, filename="input.pdf", multipage=False):
    base = tmp / folder
    src = base / "source"
    src.mkdir(parents=True)
    data = fixture_pdf(f"Exam Code: {header or code}\nExam Name: {name}\nVendor: Microsoft\n", body, multipage)
    (src / filename).write_bytes(data)
    m = {"exam_code": code, "vendor_slug": "microsoft",
         "owner_rights_statement": "Synthetic fixture created for this test.",
         "pdf_files": [{"name": filename, "bytes": len(data), "sha256": ac.sha(data)}]}
    return save(base / "manifest.json", m), src


def snapshots(tmp, code="SYN-100", **changes):
    base = tmp / "official"
    base.mkdir(exist_ok=True)
    text = ("Synthetic Signals\nExam outline\nSignal colors: 60%\nIdentify signal colors.\n"
            "Signal timing: 40%\nMeasure signal duration.\nRecommended training\n")
    (base / "page.txt").write_text(text)
    url = "https://learn.microsoft.com/en-us/synthetic-signals"
    e = {"exam_code": code, "vendor": "microsoft", "official_title": "Synthetic Signals",
         "official_code": code, "url": url, "final_url": url, "path": "page.txt",
         "sha256": ac.sha(text.encode()), "content_type": "text/plain",
         "captured_at": ac.now(), "collector": "synthetic test collector"}
    e.update(changes)
    return save(base / "manifest.json", {"schema": "official-snapshots-v1", "snapshots": [e]})


def q(stem="Which color represents the synthetic signal?", choices=("Blue", "Green", "Red"), answer=(1,)):
    return {"question_key": "SYN-100-q001", "version": 1, "type": "single_choice", "domain": "Unassigned",
            "learner": {"stem": fr.rich(stem), "choices": [fr.rich(c) for c in choices]},
            "answer": {"answer_key": list(answer), "status": "owner_key"}}


def audit(question, domain="Signal colors", explanation=EXPLANATION):
    return {"verdict": "pass", "author_run_id": "author-1", "verifier_run_id": "verify-1",
            "question_sha256": qr.question_hash(question),
            "authored_sha256": ac.objhash({"domain": domain, "explanation": explanation}),
            "evidence_sha256": "a" * 64}


def test_canonical_hash_normalizes_whitespace_and_choice_order():
    a = q()
    b = q("  WHICH color represents the synthetic   signal? ", ("Green", "Red", "Blue"), (0,))
    assert qr.question_hash(a) == qr.question_hash(b)
    assert qr.question_hash(a) != qr.question_hash(q(answer=(0,)))
    assert qr.question_hash(q("Is the synthetic value 1.5?")) != qr.question_hash(q("Is the synthetic value 15?"))


def test_cache_requires_independent_audit_and_detects_tampering(tmp_path):
    question = q()
    with qr.ReuseCache(tmp_path / "cache.sqlite") as c:
        bad = audit(question)
        bad["verifier_run_id"] = bad["author_run_id"]
        with pytest.raises(ValueError):
            c.put(question, "scope", "Signal colors", EXPLANATION, bad)
        assert c.put(question, "scope", "Signal colors", EXPLANATION, audit(question))
        assert c.get(question, "scope")["domain"] == "Signal colors"
        assert c.get(question, "other") is None
        draft = {"questions": [copy.deepcopy(question)]}
        out, result = c.apply(draft, "scope")
        assert result["hits"] == [question["question_key"]]
        assert draft["questions"][0]["domain"] == "Unassigned"
        assert out["questions"][0]["domain"] == "Signal colors"
        draft["questions"][0]["domain"] = "Different domain"
        _, result = c.apply(draft, "scope")
        assert result["conflicts"] == [question["question_key"]]
        c.db.execute("UPDATE verified SET record_sha256='bad'")
        c.db.commit()
        with pytest.raises(ValueError, match="integrity"):
            c.get(question, "scope")


def test_fleet_report_separates_catalog_duplicates_and_overlap():
    a, b, c = q(), q("Which timing applies to the synthetic pulse?"), q("Which unit measures the synthetic signal?")
    drafts = {
        "A": {"questions": [a, b]},
        "A-ALT": {"questions": [a, b]},
        "B": {"questions": [a, c]},
        "OLD": {"questions": [c]},
    }
    meta = {k: {"name": n, "vendor": "Microsoft", "source_hashes": [h]}
            for k, n, h in [("A", "Alpha", "1"), ("A-ALT", "Alpha", "1"),
                            ("B", "Beta", "2"), ("OLD", "Old", "3")]}
    report = qr.fleet_report(drafts, meta, retired={"OLD": "Synthetic retirement notice"})
    assert report["summary"]["total_questions"] == 7
    classes = {frozenset((p["exam_a"], p["exam_b"])): p["classification"] for p in report["pairs"]}
    assert classes[frozenset(("A", "A-ALT"))] == "duplicate_catalog_entry"
    assert classes[frozenset(("A", "B"))] == "cross_certification_overlap"
    assert report["retired_catalog_entries"]


def test_snapshot_ingestion_and_tamper_detection(tmp_path):
    m = snapshots(tmp_path)
    store = tmp_path / "store"
    result = osnap.ingest(m, store, expected_manifest_sha256=ac.sha(m.read_bytes()))
    assert [d["name"] for d in result["exams"]["SYN-100"]["domains"]] == ["Signal colors", "Signal timing"]
    assert osnap.verify_store(store)["signed"] is False
    blob = next((store / "snapshots").iterdir())
    blob.chmod(0o600)
    blob.write_bytes(blob.read_bytes() + b"changed")
    with pytest.raises(ValueError, match="hash"):
        osnap.verify_store(store)


@pytest.mark.parametrize("changes", [
    {"url": "http://learn.microsoft.com/en-us/synthetic-signals"},
    {"url": "https://learn.microsoft.com.evil.test/page"},
    {"final_url": "https://127.0.0.1/page"},
    {"sha256": "0" * 64},
    {"captured_at": "2026-01-01"},
    {"captured_at": "2020-01-01T00:00:00Z"},
    {"captured_at": "2999-01-01T00:00:00Z"},
    {"path": "../page.txt"},
    {"official_title": "Another Credential"},
    {"exam_code": "CKA"},
])
def test_snapshot_rejects_invalid_evidence(tmp_path, changes):
    m = snapshots(tmp_path, **changes)
    with pytest.raises(ValueError):
        osnap.ingest(m, tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_snapshot_rejects_missing_syllabus_and_live_guard_remains(tmp_path, monkeypatch):
    m = snapshots(tmp_path)
    p = m.parent / "page.txt"
    p.write_text("Synthetic Signals\nNo syllabus here.")
    d = json.loads(m.read_text())
    d["snapshots"][0]["sha256"] = ac.sha(p.read_bytes())
    save(m, d)
    with pytest.raises(ValueError, match="no syllabus"):
        osnap.ingest(m, tmp_path / "store")
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **k: [
        (socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 443))])
    with pytest.raises(ValueError, match="non-public"):
        content_pack.connect("learn.microsoft.com")


def mapping(mp, declared, target, header, name="Synthetic Signals", kind="swap"):
    m = json.loads(mp.read_text())
    return {"declared_exam": declared, "target_exam": target, "kind": kind,
            "source_sha256": [f["sha256"] for f in m["pdf_files"]],
            "header_code": header, "header_name": name,
            "reason": "Synthetic reconciliation", "evidence": "Synthetic PDF header"}


def test_intake_detects_and_reconciles_swaps_without_changing_originals(tmp_path):
    a, sa = source(tmp_path, "a", "SYN-100", "SYN-200")
    b, sb = source(tmp_path, "b", "SYN-200", "SYN-100")
    original = [a.read_bytes(), b.read_bytes(), (sa / "input.pdf").read_bytes(), (sb / "input.pdf").read_bytes()]
    assert si.check(a, sa, catalog=["SYN-100", "SYN-200"])["findings"][0]["kind"] == "matches_another_catalog_exam"
    catalog = [{"exam_code": "SYN-100", "manifest": str(a), "source_dir": str(sa)},
               {"exam_code": "SYN-200", "manifest": str(b), "source_dir": str(sb)}]
    doc = {"schema": "intake-mapping-v1", "entries": [
        mapping(a, "SYN-100", "SYN-200", "SYN-200"),
        mapping(b, "SYN-200", "SYN-100", "SYN-100")]}
    result = si.prepare(catalog, doc, tmp_path / "prepared")
    for e in result["entries"]:
        r = fr.recover(e["manifest"], e["source_dir"], tmp_path / ("recovered-" + e["exam_code"]), SCHEMA, ocr=False)
        assert r["phases"]["phase1"]["status"] == "pass"
    assert original == [a.read_bytes(), b.read_bytes(), (sa / "input.pdf").read_bytes(), (sb / "input.pdf").read_bytes()]
    doc["entries"][0]["source_sha256"] = ["0" * 64]
    with pytest.raises(ValueError, match="hash"):
        si.prepare(catalog, doc, tmp_path / "bad")
    assert not (tmp_path / "bad").exists()


def test_version_mismatch_and_policy_holds(tmp_path):
    mp, src = source(tmp_path, code="SYN-1.24", header="SYN-1.25")
    assert si.check(mp, src)["findings"][0]["kind"] == "version_mismatch"
    for held in ("CKA", "300-740", "312-50V13", "CEH", "CY0-001"):
        assert ac.policy_reason(held)
        doc = {"schema": "intake-mapping-v1", "entries": [mapping(mp, "SYN-1.24", held, held)]}
        with pytest.raises(ValueError):
            si.validate_mapping(doc)


def parse(text):
    return [fr.parse_occurrence(o) for o in fr.split_questions([{"page": 1, "text": text}])]


def test_parser_supports_extended_choices_and_clause_references():
    choices = "\n".join(f"{chr(65+i)}. Synthetic choice {i}" for i in range(10))
    r = parse("QUESTION 1\nReview clause\nA.8.4.\nWhich synthetic choices apply? (Choose two.)\n"
              + choices + "\nCorrect Answer: IJ\n")[0]
    # The first line beginning with a clause reference is not an option.
    assert len(r["choices"]) == 10
    assert r["answer_key"] == [8, 9]
    assert not r["holds"]
    r = parse(QUESTION.replace("A. Blue", "A. Blue\nA.8.4."))[0]
    assert "nonsequential_or_repeated_option" not in r["holds"]


def test_parser_distinguishes_narrative_from_interactions():
    narrative = QUESTION.replace("Which color", "The auditor took screenshot copies after the simulation of a process. Which color")
    assert not parse(narrative)[0]["holds"]
    for marker in ("SIMULATION - ", "DRAG DROP - ", "HOTSPOT - "):
        r = parse(QUESTION.replace("Which color", marker + "Which color"))[0]
        assert "unsupported_interaction" in r["holds"]
    r = parse(QUESTION.replace("Which color", "Refer to the screenshot. Which color"))[0]
    assert "visual_or_case_context_requires_review" in r["holds"]


def test_same_stem_conflicts_only_when_choices_contradict():
    first = QUESTION
    different = """QUESTION 2
Which color represents the synthetic signal?
A. Purple
B. Orange
C. Yellow
Correct Answer: A
"""
    rows = parse(first + different)
    for i, r in enumerate(rows):
        r["id"] = str(i)
    fr.reconcile(rows)
    assert all("conflicting_duplicate_answers" not in r["holds"] for r in rows)
    contradictory = different.replace("A. Purple", "A. Green").replace("Correct Answer: A", "Correct Answer: B")
    rows = parse(first + contradictory)
    for i, r in enumerate(rows):
        r["id"] = str(i)
    fr.reconcile(rows)
    assert all("conflicting_duplicate_answers" in r["holds"] for r in rows)


def fmva_events(answer="Green"):
    def e(text, kind="text", radio=False):
        return {"kind": kind, "text": text, "page": 1, "x": 50, "y": 0, "x1": 100, "y1": 10, "radio": radio}
    return [e("1", "marker"), e("Which color represents the synthetic signal?"), e("Review Later"),
            e("Blue", radio=True), e("Green", radio=True), e("Scores by category"),
            e("1", "marker"), e("Which color represents the synthetic signal?"),
            e("Your answer"), e("Blue"), e("Correct answer"), e(answer), e("Explanation"), e("None.")]


def test_fmva_binds_only_explicit_matching_answers(monkeypatch):
    rows = fmva_parser.separated(fmva_events())
    assert len(rows) == 1 and rows[0]["answer_key"] == [1] and not rows[0]["holds"]
    rows = fmva_parser.separated(fmva_events("Purple"))
    assert rows[0]["holds"] and not rows[0]["answer_key"]
    pages = [{"page": 1, "text": "1 out of 2\nWhich synthetic value is used?\nA. One\nB. Two", "status": "native"}]
    assert fmva_parser.parse_fmva(b"", pages)[0]["holds"]
    pages = [{"page": 1, "text": "", "native": "", "status": "visual_unresolved"}]
    assert "ocr_or_visual_page_requires_review" in fmva_parser.parse_fmva(b"", pages)[0]["holds"]


def test_visual_review_is_hash_bound_and_partial_stays_held(tmp_path, monkeypatch):
    pytest.importorskip("cv2")
    mp, src = source(tmp_path)
    data = (src / "input.pdf").read_bytes()
    monkeypatch.setattr(vr, "ocr", lambda image, mode=11: {
        "status": "ok", "text": "Synthetic", "mean_confidence": 90, "words": 1})
    result = vr.inspect_page(data, 1, tmp_path / "visual", dpi=150)
    assert result["status"] == "visual_review_required"
    assert result["source_sha256"] == ac.sha(data)
    assert (tmp_path / "visual/page.png").is_file()
    pages = fr.extract_pdf(data, ocr=False)
    pages[0]["status"] = "ocr_visual_review"
    cache = {0: {"sha256": ac.sha(data), "pages": pages}}
    review = {"source_sha256": ac.sha(data), "page": 1, "status": "partial",
              "transcription": "Partially readable synthetic diagram.", "reviewer": "Synthetic reviewer",
              "reviewed_at": ac.now(), "legibility": "partial"}
    r = fr.recover(mp, src, tmp_path / "partial", SCHEMA, ocr=False, cached_pages=cache, visual_reviews=[review])
    assert "visual_pages_require_review" in r["phases"]["phase1"]["reasons"]
    complete = {**review, "status": "reviewed", "legibility": "complete", "transcription": "Synthetic diagram of three signals."}
    r = fr.recover(mp, src, tmp_path / "complete", SCHEMA, ocr=False, cached_pages=cache, visual_reviews=[complete])
    assert r["phases"]["phase1"]["status"] == "pass"
    with pytest.raises(ValueError):
        vr.validate_transcription({**complete, "source_sha256": "0" * 64}, ac.sha(data), 1)
    with pytest.raises(ValueError):
        vr.validate_transcription({**complete, "legibility": "partial"}, ac.sha(data), 1)


class FakeModel:
    def __init__(self, disagree=False, unavailable=False):
        self.calls = []
        self.disagree = disagree
        self.unavailable = unavailable

    def __call__(self, role, prompt, effort):
        self.calls.append((role, effort))
        if self.unavailable:
            raise ab.ModelUnavailable("codex usage limit reached")
        payload = json.loads(prompt.splitlines()[-1])
        items = []
        for item in payload["questions"]:
            if role == "author":
                items.append({"id": item["id"], "domain_id": "domain-1", "explanation": EXPLANATION,
                              "needs_review": False, "reason": ""})
            else:
                assert "recorded_answers" not in item
                items.append({"id": item["id"], "selected_answers": [0] if self.disagree else [1],
                              "domain_ok": True, "explanation_ok": True, "reason": ""})
        return {"items": items}, {}


def job(tmp, mp, src, code="SYN-100"):
    return save(tmp / "job.json", {"schema": "automated-builder-job-v1", "question_schema": str(SCHEMA),
                                  "ocr": False, "exams": [{"exam_code": code, "manifest": str(mp), "source_dir": str(src)}]})


def run(tmp, jp, sm, name, model, author="codex"):
    args = ab.parser().parse_args(["--job", str(jp), "--snapshot-manifest", str(sm),
                                  "--cache", str(tmp / "cache.sqlite"), "--output", str(tmp / name),
                                  "--author", author])
    return ab.run(args, model=model)["exams"][0]


def test_orchestrator_authors_verifies_generates_and_reuses(tmp_path):
    mp, src = source(tmp_path)
    jp, sm = job(tmp_path, mp, src), snapshots(tmp_path)
    model = FakeModel()
    r = run(tmp_path, jp, sm, "first", model)
    assert "error" not in r, r
    assert model.calls == [("author", "low"), ("verify", "low")]
    assert r["counts"]["verified_questions"] == 1
    assert r["status"] == "held_for_signed_acceptance"
    assert not r["promoted"] and not r["importable"]
    assert all(r["phases"][f"phase{i}"]["status"] == "held" for i in (2, 3, 4))
    pack = tmp_path / "first/SYN-100/content-pack"
    assert content_pack.validate(pack)["status"] == "valid_draft"
    assert all((pack / f"{n}.json").is_file() for n in ("vendor", "certifications", "exam-pages", "study-guides", "facts"))
    assert "Which color represents" not in "".join(p.read_text() for p in pack.glob("*.json"))
    ab.verify_audit(tmp_path / "first/audit.jsonl")
    second = FakeModel(unavailable=True)
    r2 = run(tmp_path, jp, sm, "second", second)
    assert second.calls == []
    assert r2["counts"]["cache_hits"] == 1
    assert r2["counts"]["verified_questions"] == 1


def test_orchestrator_holds_disagreement_after_one_escalation(tmp_path):
    mp, src = source(tmp_path)
    model = FakeModel(disagree=True)
    r = run(tmp_path, job(tmp_path, mp, src), snapshots(tmp_path), "run", model)
    assert model.calls == [("author", "low"), ("verify", "low"), ("author", "high"), ("verify", "high")]
    assert r["counts"]["held_questions"] == 1
    assert not (tmp_path / "run/SYN-100/content-pack").exists()
    with qr.ReuseCache(tmp_path / "cache.sqlite") as c:
        assert c.count() == 0


def test_orchestrator_stops_on_usage_limit_and_phase1_failure(tmp_path):
    mp, src = source(tmp_path)
    model = FakeModel(unavailable=True)
    r = run(tmp_path, job(tmp_path, mp, src), snapshots(tmp_path), "run", model)
    assert model.calls == [("author", "low")]
    assert r["status"] == "held"
    bad, bs = source(tmp_path, "bad", "SYN-100", "SYN-999")
    model = FakeModel()
    r = run(tmp_path, job(tmp_path, bad, bs), tmp_path / "official/manifest.json", "badrun", model)
    assert r["status"] == "held" and model.calls == []


def test_audit_tampering_and_child_environment(tmp_path, monkeypatch):
    a = ab.Audit(tmp_path / "audit.jsonl")
    a.add({"event": "one"})
    a.add({"event": "two"})
    assert len(ab.verify_audit(a.path)) == 2
    a.path.write_text(a.path.read_text().replace('"one"', '"changed"'))
    with pytest.raises(ValueError, match="audit"):
        ab.verify_audit(a.path)
    monkeypatch.setenv("GH_PAT", "synthetic")
    monkeypatch.setenv("PATH", "/usr/bin")
    env = ac.child_env()
    assert "GH_PAT" not in env and env["PATH"] == "/usr/bin"
