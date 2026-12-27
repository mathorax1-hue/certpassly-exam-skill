"""Synthetic end-to-end tests for the four-phase v2 builder. No live model or network."""
import copy
import json
from pathlib import Path
import socket
import sqlite3
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_automated_builder as fx
from test_signed_exam_package import keys, canary
import automation_common as ac
import automated_builder as ab
import canonical_aliases as ca
import content_pack
import exam_builder_v2 as v2
import official_snapshots as osnap
import prompt_router as pr
import question_reuse as qr
import signed_exam_package as sp


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access is forbidden in offline tests")
    monkeypatch.setattr(socket.socket, "connect", blocked)


class Model:
    def __init__(self, stop_at=None, ambiguous=False):
        self.calls = []
        self.stop_at = stop_at
        self.ambiguous = ambiguous

    def __call__(self, role, prompt, effort):
        parsed, static, payload = pr.split_prompt(prompt)
        assert parsed == role
        self.calls.append({"role": role, "effort": effort, "prompt": prompt, "payload": payload})
        if self.stop_at is not None and len(self.calls) == self.stop_at:
            raise ab.ModelUnavailable("usage limit reached")
        items = []
        for item in payload["questions"]:
            ambiguous = self.ambiguous and "ambiguous" in json.dumps(item)
            if role == "author":
                items.append({"id": item["id"], "domain_id": "domain-1", "explanation": fx.EXPLANATION,
                              "needs_review": ambiguous, "reason": "Ambiguous synthetic question" if ambiguous else ""})
            else:
                assert "recorded_answers" not in item
                items.append({"id": item["id"], "selected_answers": [1], "domain_ok": True,
                              "explanation_ok": True, "reason": ""})
        return {"items": items}, {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 10}

    def custom(self, schema, prompt, effort, images=()):
        role, _, payload = pr.split_prompt(prompt)
        self.calls.append({"role": role, "effort": effort, "prompt": prompt, "payload": payload})
        assert role in ("triage", "triage_verify")
        assert effort == "high"
        if role == "triage":
            return {"items": [{"id": q["id"], "decision": "quarantine", "domain_id": "",
                               "explanation": "", "selected_answers": [], "official_quote": "",
                               "reason": "Synthetic question remains ambiguous"}
                              for q in payload["questions"]]}, {}
        raise AssertionError("no recovered triage item should need verification")


def questions(n=3):
    return "".join(
        f"QUESTION {i}\nWhich color represents synthetic signal number {i}?\n"
        "A. Blue\nB. Green\nC. Red\nCorrect Answer: B\n"
        for i in range(1, n + 1))


def setup(tmp, n=3, alias=True, extra=()):
    body = questions(n)
    specs = []
    codes = ["SYN-100", "SYN-100-ALT-ABC123"] if alias else ["SYN-100"]
    for i, code in enumerate(codes):
        mp, src = fx.source(tmp, f"source-{i}", code, header="SYN-100", body=body)
        specs.append({"exam_code": code, "manifest": str(mp), "source_dir": str(src)})
    for code in extra:
        specs.append({"exam_code": code, "manifest": str(tmp / "unread.json"),
                      "source_dir": str(tmp / "unread")})
    job = fx.save(tmp / "job.json", {"schema": "automated-builder-job-v1",
                                    "question_schema": str(fx.SCHEMA), "ocr": False, "exams": specs})
    manifest = fx.snapshots(tmp)
    store = tmp / "evidence"
    osnap.ingest(manifest, store)
    return job, store


def run(tmp, keys, setup_data, name, model=None, *extra):
    job, store = setup_data
    args = ["--job", str(job), "--evidence-store", str(store), "--cache", str(tmp / "cache.sqlite"),
            "--output", str(tmp / name), "--keys", str(keys[0]), "--trust", str(keys[1]),
            "--site-root", str(tmp), "--site-artisan-template", str(tmp / "unused"),
            "--site-template-root", str(tmp), "--site-template-db", str(tmp / "unused.sqlite")]
    if model is None:
        args.append("--offline")
    args.extend(extra)

    def factory(directory):
        def check(package):
            report = canary(package)
            report["exam_code"] = Path(directory).name
            return report
        return check

    return v2.run(v2.parser().parse_args(args), model=model, canary_factory=factory)


def test_aliases_author_and_verify_once_and_sign_separate_packages(tmp_path, keys):
    data = setup(tmp_path, n=5)
    model = Model()
    result = run(tmp_path, keys, data, "first", model, "--batch-size", "3")
    assert [r["status"] for r in result] == ["complete", "complete"], result
    assert [(c["role"], c["effort"]) for c in model.calls] == [
        ("author", "low"), ("verify", "low"), ("author", "low"), ("verify", "low")]
    assert [len(c["payload"]["questions"]) for c in model.calls] == [3, 3, 2, 2]
    packages = [Path(r["package"]) for r in result]
    assert packages[0] != packages[1]
    for r, package in zip(result, packages):
        assert sp.verify_package(package, keys[1])["counts"] == {
            "original": 5, "admitted": 5, "quarantined": 0}
        assert r["secret_scan"] == {"before_signing": "pass", "after_signing": "pass"}
    telemetry = ac.load(tmp_path / "first/telemetry.json")
    assert telemetry["model_calls"] == 4
    assert telemetry["catalog"]["canonical_exams"] == 1
    assert telemetry["catalog"]["alias_entries_saved"] == 1
    assert telemetry["cached_input_token_ratio"] == 0.4
    assert telemetry["published"] is False and telemetry["promoted"] is False

    cached = Model(stop_at=1)
    again = run(tmp_path, keys, data, "cached", cached)
    assert cached.calls == []
    assert [r["status"] for r in again] == ["complete", "complete"], again
    offline = run(tmp_path, keys, data, "offline")
    assert [r["status"] for r in offline] == ["complete", "complete"], offline


def test_usage_limit_stops_without_retry_and_resume_reuses_responses(tmp_path, keys):
    data = setup(tmp_path, n=2)
    model = Model(stop_at=2)
    result = run(tmp_path, keys, data, "paused", model)
    assert [c["role"] for c in model.calls] == ["author", "verify"]
    assert {r["status"] for r in result} == {"paused"}, result
    checkpoint = ac.load(tmp_path / "paused/checkpoint.json")
    assert checkpoint["stopped"]
    resumed = Model()
    result = run(tmp_path, keys, data, "resumed", resumed, "--resume", str(tmp_path / "paused"))
    assert [r["status"] for r in result] == ["complete", "complete"], result
    assert [(c["role"], c["effort"]) for c in resumed.calls] == [("verify", "low")]
    assert ac.load(tmp_path / "resumed/telemetry.json")["checkpoint_responses_reused"] == 1


@pytest.mark.parametrize("code", ["CKA", "300-740", "312-50V13", "CEH", "CY0-001",
                                  "CISCO-300-740", "SF-SALESFORCE-CKA-ABC1234"])
def test_policy_holds_never_reach_model(tmp_path, keys, code):
    data = setup(tmp_path, n=1, alias=False, extra=[code])
    if not ac.policy_reason(code):
        pytest.fail("policy hold was not recognized: " + code)
    model = Model()
    result = run(tmp_path, keys, data, "run", model, "--select", code)
    assert result == [{"exam_code": code, "status": "excluded", "error": ac.policy_reason(code)}]
    assert model.calls == []


def test_only_flagged_questions_use_high_reasoning(tmp_path, keys):
    data = setup(tmp_path, n=3)
    # Rebuild the synthetic sources with one ambiguous question.
    for spec in ac.load(data[0])["exams"]:
        manifest = ac.load(spec["manifest"])
        pdf = Path(spec["source_dir"]) / manifest["pdf_files"][0]["name"]
        doc = fx.pymupdf.open()
        page = doc.new_page()
        body = questions(3).replace("synthetic signal number 2", "ambiguous synthetic signal number 2")
        page.insert_text((40, 40), "Exam Code: SYN-100\nExam Name: Synthetic Signals\nVendor: Microsoft\n" + body)
        blob = doc.tobytes()
        doc.close()
        pdf.write_bytes(blob)
        manifest["pdf_files"][0].update(bytes=len(blob), sha256=ac.sha(blob))
        fx.save(Path(spec["manifest"]), manifest)
    model = Model(ambiguous=True)
    result = run(tmp_path, keys, data, "run", model)
    assert [r["status"] for r in result] == ["complete", "complete"], result
    high = [c for c in model.calls if c["effort"] == "high"]
    assert high
    for c in high:
        assert len(c["payload"]["questions"]) == 1
        assert "ambiguous" in json.dumps(c["payload"]["questions"])
    assert all(r["counts"] == {"original": 3, "admitted": 2, "quarantined": 1} for r in result), result

    prior = []
    for r in result:
        prior += ["--prior-package", r["package"]]
    offline = run(tmp_path, keys, data, "prior", None, *prior)
    assert [r["status"] for r in offline] == ["complete", "complete"], offline
    assert all(r["counts"] == {"original": 3, "admitted": 2, "quarantined": 1} for r in offline)


def entry(code, title="Synthetic Signals", vendor="Salesforce", hashes=None, **kw):
    hashes = hashes if hashes is not None else [ac.sha(f"question-{i}".encode()) for i in range(6)]
    return {"exam_code": code, "vendor": vendor, "title": title, "question_hashes": hashes,
            "question_count": len(hashes), "source_hashes": [], **kw}


def test_alias_resolution_is_deterministic_and_preserves_distinct_exams():
    entries = [
        entry("SYN-100"),
        entry("SYN-100-ALT-W__6N9I"),
        entry("SF-SALESFORCE-SYNTHETIC-SIGNALS-KQYU8Z7", "Salesforce Certified Synthetic Signals", "SF"),
        entry("SYN-200", "Different Credential", hashes=["b" * 64]),
        entry("SYN-100-MS", vendor="Microsoft"),
        entry("REL-1", "Synthetic Release (SU18)", hashes=["c" * 64]),
        entry("REL-2", "Synthetic Release (SP22)", hashes=["c" * 64]),
        entry("CKA", "Kubernetes", "Linux Foundation"),
        entry("CEH", "Ethical hacking", "EC-Council"),
        entry("HELD-ALIAS", "Ethical hacking", "EC-Council"),
    ]
    a = ca.resolve(entries)
    b = ca.resolve(list(reversed(entries)))
    assert a == b
    assert a["mapping"]["SYN-100-ALT-W__6N9I"] == "SYN-100"
    assert a["mapping"]["SF-SALESFORCE-SYNTHETIC-SIGNALS-KQYU8Z7"] == "SYN-100"
    assert a["mapping"]["SYN-200"] == "SYN-200"
    assert a["mapping"]["SYN-100-MS"] == "SYN-100-MS"
    assert a["mapping"]["REL-1"] != a["mapping"]["REL-2"]
    assert {e["exam_code"] for e in a["excluded"]} == {"CKA", "CEH", "HELD-ALIAS"}


def test_alias_cache_is_read_only_and_tampering_fails(tmp_path):
    path = tmp_path / "cache.sqlite"
    question = fx.q()
    with qr.ReuseCache(path) as cache:
        cache.put(question, "scope", "Signal colors", fx.EXPLANATION, fx.audit(question))
    before = path.read_bytes()
    h = qr.question_hash(question)
    result = ca.resolve([entry("SYN-100", hashes=[h]), entry("SYN-100-ALT", hashes=[h])], cache=path)
    assert result["summary"]["cached_verified_questions"] == 1
    assert path.read_bytes() == before
    with sqlite3.connect(path) as db:
        db.execute("UPDATE verified SET record_sha256='bad'")
    with pytest.raises(ValueError, match="integrity"):
        ca.resolve([entry("SYN-100")], cache=path)


@pytest.mark.parametrize("role", ["author", "verify", "triage", "triage_verify"])
def test_static_prefix_is_byte_stable(role):
    first = pr.build(role, {"exam": "First", "questions": [{"id": "q1"}]})
    second = pr.build(role, {"exam": "Second exam", "questions": [{"id": "q2", "text": "é"}]})
    prefix = pr.PREFIXES[role].encode("utf-8")
    assert first.encode("utf-8")[:len(prefix)] == prefix
    assert second.encode("utf-8")[:len(prefix)] == prefix
    assert json.loads(first.encode()[len(prefix):])["exam"] == "First"
    assert "Output contract:" in pr.PREFIXES[role]
    assert pr.build(role, {"exam": "First", "questions": [{"id": "q1"}]}) == first


def test_builder_prompts_share_prefix_across_exams():
    a = {"official_title": "One", "source": {"url": "https://learn.microsoft.com/one"}, "domains": []}
    b = {"official_title": "Two", "source": {"url": "https://learn.microsoft.com/two"}, "domains": []}
    for role in ("author", "verify"):
        p = ab.make_prompt(role, a, [{"id": "q1"}])
        q = ab.make_prompt(role, b, [{"id": "q2"}], {"q2": "disputed"})
        assert p.startswith(pr.PREFIXES[role]) and q.startswith(pr.PREFIXES[role])
        assert pr.split_prompt(q)[2]["previous_review_feedback"] == {"q2": "disputed"}


def test_deterministic_batches_and_reasoning_router():
    items = list(range(47))
    batches = pr.split_batches(items, 20, 1000, overhead=10, size=lambda _: 10)
    assert [len(b) for b in batches] == [20, 20, 7]
    assert sum(batches, []) == items
    assert batches == pr.split_batches(items, 20, 1000, overhead=10, size=lambda _: 10)
    small = pr.split_batches(items, 25, 100, overhead=10, size=lambda _: 30)
    assert all(len(b) <= 3 for b in small) and sum(small, []) == items
    with pytest.raises(ValueError, match="token budget"):
        pr.split_batches([1], 20, 10, overhead=5, size=lambda _: 6)
    assert pr.route([]) == "low"
    assert pr.route(["", ""]) == "low"
    assert pr.route(["ambiguous"]) == "high"
    with pytest.raises(ValueError):
        pr.route(["ambiguous", ""])
    with pytest.raises(ValueError):
        pr.check_route("high", [""])
