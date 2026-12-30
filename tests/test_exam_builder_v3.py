"""Synthetic unit and end-to-end tests for Exam Builder v3. No network or model calls."""
import copy
import json
from pathlib import Path
import shutil
import socket
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_automated_builder as fx
from test_signed_exam_package import keys, canary
import automation_common as ac
import automated_builder as ab
import bundle_ingest_v3 as ingest
import bundle_protocol_v3 as bp
import exam_builder_v2 as v2
import exam_builder_v3 as v3
import fleet_recovery as fr
import global_dedup as gd
import official_snapshots as osnap
import pre_ai_gatekeeper as gate
import quality_linter as ql
import question_reuse as qr
import signed_exam_package as sp


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access is forbidden in offline tests")
    monkeypatch.setattr(socket.socket, "connect", blocked)


def draft(*questions, code="SYN-100"):
    return {"exam": {"exam_code": code}, "questions": list(questions)}


def question(n=1, stem=None, **kwargs):
    q = fx.q(stem or f"Which color represents synthetic signal number {n}?", **kwargs)
    q["question_key"] = f"q{n:03d}"
    return q


def sources(*questions):
    return [{"question_key": q["question_key"], "status": "source_match"} for q in questions]


def test_gatekeeper_ready_and_partial():
    a, b = question(1), question(2, "Is this synthetic product affiliated with another organization?")
    original = copy.deepcopy([a, b])
    assert gate.check("SYN-100", draft(a), sources(a))["gatekeeper_status"] == "ready_for_ai"
    result = gate.check("SYN-100", draft(a, b), sources(a, b))
    assert result["gatekeeper_status"] == "partial_pre_quarantined"
    assert result["eligible_question_keys"] == ["q001"]
    assert "forbidden_or_held_content" in result["pre_quarantined"]["q002"][0]
    assert [a, b] == original
    assert result["new_model_calls"] == 0


@pytest.mark.parametrize("change", ["missing", "unmatched", "duplicate", "extra"])
def test_source_gate_holds_entire_exam(change):
    a, b = question(1), question(2)
    rows = sources(a, b)
    if change == "missing":
        rows.pop()
    elif change == "unmatched":
        rows[1]["status"] = "unmatched"
    elif change == "duplicate":
        rows.append(dict(rows[1]))
    else:
        rows.append({"question_key": "q999", "status": "source_match"})
    result = gate.check("SYN-100", draft(a, b), rows)
    assert result["gatekeeper_status"] == "exam_held_pre_ai"
    assert result["eligible_question_keys"] == []
    assert result["hold_reasons"]


@pytest.mark.parametrize("code", ["CKA", "300-740", "312-50V13", "CEH", "CY0-001"])
def test_policy_exclusions(code):
    q = question()
    result = gate.check(code, draft(q, code=code), sources(q))
    assert result["excluded"] and result["gatekeeper_status"] == "exam_held_pre_ai"
    assert not result["eligible_question_keys"]


@pytest.mark.parametrize("mutation,reason", [
    (lambda q: q["learner"].update(stem=fr.rich("")), "empty_stem"),
    (lambda q: q["learner"].update(choices=[fr.rich("Blue"), fr.rich("Blue"), fr.rich("Red")]), "duplicate_options"),
    (lambda q: q["answer"].update(answer_key=[9]), "invalid_answer_key"),
    (lambda q: q.update(type="essay"), "unsupported_question_type"),
    (lambda q: q["learner"].update(stem=fr.rich("Which color is shown in the exhibit?")), "visual_verification_required"),
])
def test_structural_quarantine(mutation, reason):
    a, b = question(1), question(2)
    mutation(b)
    result = gate.check("SYN-100", draft(a, b), sources(a, b))
    assert reason in result["pre_quarantined"]["q002"]
    assert result["eligible_question_keys"] == ["q001"]


def test_gatekeeper_conflicts_and_forbidden_normalization():
    a = question(1)
    b = copy.deepcopy(a)
    b["question_key"] = "q002"
    b["answer"]["answer_key"] = [0]
    c = question(3)
    result = gate.check("SYN-100", draft(a, b, c), sources(a, b, c))
    assert "conflicting_answers" in result["pre_quarantined"]["q001"]
    assert "conflicting_answers" in result["pre_quarantined"]["q002"]
    assert gate.forbidden_matches({"nested": ["affiliated_with"]})
    assert gate.forbidden_matches("ａｆｆｉｌｉａｔｅｄ with")
    assert not gate.forbidden_matches("An independent educational explanation.")


def test_normalized_fingerprint_preserves_original_and_exact_hash():
    a = question(1, "Which color represents the synthetic signal?")
    b = question(2, "Question 12: Which color represents the synthetic\u00a0signal ?",
                 choices=("Red", "Blue", "Green"), answer=(2,))
    before = copy.deepcopy(b)
    exact = qr.question_hash(b)
    assert gd.fingerprint(a) == gd.fingerprint(b)
    assert b == before and qr.question_hash(b) == exact
    assert gd.answer_fingerprint(a) == gd.answer_fingerprint(b)
    full = question(3, "Ｗｈｉｃｈ color represents the synthetic signal?")
    assert gd.fingerprint(full) == gd.fingerprint(a)


def test_normalization_keeps_meaningful_numbers_and_symbols():
    assert gd.normalize_stem("3 servers must remain available.") == "3 servers must remain available."
    assert gd.normalize_stem("1.5 percent of requests fail.") == "1.5 percent of requests fail."
    a = question(1, "Which value is greater than 5 in this calculation?")
    b = question(2, "Which value is less than 5 in this calculation?")
    assert gd.fingerprint(a) != gd.fingerprint(b)
    c = question(3, fr.flat(a["learner"]["stem"]), choices=("Blue", "Green", "Black"))
    assert gd.fingerprint(a) != gd.fingerprint(c)
    d = question(4, fr.flat(a["learner"]["stem"]), choices=("A. Blue", "B. Green", "C. Red"))
    assert gd.fingerprint(d) == gd.fingerprint(a)


def test_global_dedup_cache_and_conflicts(tmp_path):
    a = question(1)
    b = question(2, "Q7. " + fr.flat(a["learner"]["stem"]))
    c = question(3)
    d = copy.deepcopy(c)
    d["question_key"] = "q004"
    path = tmp_path / "cache.sqlite"
    with qr.ReuseCache(path) as cache:
        cache.put(a, "scope", "Signal colors", fx.EXPLANATION, fx.audit(a))
    before = path.read_bytes()
    cache = gd.read_cache(path)
    dedup = gd.GlobalDedup(cache, [("SYN-100", a)])
    exact = dedup.route("SYN-100", a, "scope", "a" * 64, {"Signal colors"})
    normalized = dedup.route("SYN-200", b, "other", "b" * 64)
    first = dedup.route("SYN-200", c)
    second = dedup.route("SYN-300", d)
    assert exact["route"] == "exact_cache" and exact["transferable"]
    assert normalized["route"] == "normalized_cache" and not normalized["transferable"]
    assert first["route"] == "ai"
    assert second["route"] == "exact_duplicate" and second["cross_exam"]
    assert len(dedup.clusters()) == 2
    assert path.read_bytes() == before

    conflict = copy.deepcopy(c)
    conflict["answer"]["answer_key"] = [0]
    other = gd.GlobalDedup()
    other.detect_conflicts([("SYN-100", c), ("SYN-200", conflict)])
    assert other.route("SYN-100", c)["route"] == "answer_conflict"
    assert other.route("SYN-200", conflict)["route"] == "answer_conflict"


@pytest.mark.parametrize("explanation,expected", [
    (fx.EXPLANATION, None),
    ("", "explanation_rationale_missing"),
    ("Option B is correct because this color represents the requested synthetic signal.", None),
    ("Option A is correct because green represents the requested synthetic signal.", "explanation_answer_key_mismatch"),
    ("Green represents the signal, while option E describes a different synthetic signal.", "explanation_unknown_option: E"),
    ("Blue represents the synthetic signal, and red represents a different signal.", "explanation_does_not_address_answer: B"),
    ("Green represents the signal for a product affiliated with another organization.", "forbidden_or_held_content"),
    ("Green represents **the synthetic signal** in this particular scenario.", "explanation_markup"),
    ("Green represents the synthetic signal\nin this particular scenario.", "explanation_whitespace"),
    ("Green represents the synthetic signal in this particular scenario", "explanation_missing_terminal_punctuation"),
])
def test_explanation_linter(explanation, expected):
    errors = ql.lint(question(), explanation, "Signal colors", ["Signal colors", "Signal timing"])
    if expected is None:
        assert errors == []
    else:
        assert any(e.startswith(expected) for e in errors), errors


def test_linter_domain_is_exact_and_technical_underscores_are_allowed():
    q = question()
    assert "domain_not_official" in ql.lint(q, fx.EXPLANATION, "signal colors", ["Signal colors"])
    text = "Green represents the synthetic signal stored in the Signal__c field."
    assert ql.lint(q, text, "Signal colors", ["Signal colors"]) == []


@pytest.mark.parametrize("reason,tag", [
    ("source_verification_unresolved: unmatched", "source_match_gap"),
    ("domain_rejected", "domain_mismatch"),
    ("forbidden_or_held_content: matched 'affiliated with'", "forbidden_phrase"),
    ("author_flagged: insufficient information", "pass1_needs_review"),
    ("explanation_rejected", "pass2_rejected"),
    ("duplicate_options", "broken_source"),
    ("independent_answer_disagreement", "ambiguous_answer"),
    ("unspecified", "other"),
])
def test_quarantine_classifier(reason, tag):
    assert tag in ql.classify(reason)


def test_scorecard_escapes_cells(tmp_path):
    rows = [{"exam_code": "SYN-100", "status": "held", "blockers": ["=bad|value\nnext"]}]
    out = tmp_path / "score"
    ql.write_scorecard(out, rows)
    assert (out / "scorecard.tsv").is_file()
    assert "SYN-100" in (out / "SCORECARD.md").read_text()
    tsv, md = ql.render_scorecard([{"exam_code": "=1+1", "status": "held"}])
    assert "'=1+1" in tsv


def git(repo, *args):
    return subprocess.check_output(
        ["git", "-C", str(repo), "-c", "user.name=Muhammad Saqlain",
         "-c", "user.email=101262082+msaqlainhaneef1@users.noreply.github.com", *args],
        stderr=subprocess.STDOUT)


def commit(repo):
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", "Synthetic review fixture")
    return git(repo, "rev-parse", "HEAD").decode().strip()


@pytest.fixture
def environment(tmp_path, keys, monkeypatch, request):
    n = getattr(request, "param", 4)
    body = "".join(
        f"QUESTION {i}\nWhich color represents synthetic signal number {i}?\n"
        "A. Blue\nB. Green\nC. Red\nCorrect Answer: B\n" for i in range(1, n))
    body += (f"QUESTION {n}\nWhich color is affiliated with synthetic signal number {n}?\n"
             "A. Blue\nB. Green\nC. Red\nCorrect Answer: B\n")
    codes = ["SYN-100", "SYN-100-ALT-ABC123"]
    specs = []
    for i, code in enumerate(codes):
        mp, src = fx.source(tmp_path, f"source-{i}", code, header="SYN-100", body=body, multipage=True)
        specs.append({"exam_code": code, "manifest": str(mp), "source_dir": str(src)})
    job = fx.save(tmp_path / "job.json", {
        "schema": "automated-builder-job-v1", "question_schema": str(fx.SCHEMA),
        "ocr": False, "exams": specs})
    store = tmp_path / "evidence"
    osnap.ingest(fx.snapshots(tmp_path), store)
    cache = tmp_path / "cache.sqlite"
    with qr.ReuseCache(cache):
        pass
    args = ["--job", str(job), "--evidence-store", str(store), "--cache", str(cache),
            "--output", str(tmp_path / "preflight"), "--keys", str(keys[0]), "--trust", str(keys[1]),
            "--site-root", str(tmp_path), "--site-artisan-template", str(tmp_path / "unused"),
            "--site-template-root", str(tmp_path), "--site-template-db", str(tmp_path / "unused.sqlite"),
            "--offline"]
    v2.run(v2.parser().parse_args(args))
    catalog = fx.save(tmp_path / "catalog.json", {
        "groups": [{"canonical_exam": codes[0], "members": codes, "vendor": "microsoft",
                    "title": "Synthetic Signals"}], "excluded": []})
    repo = tmp_path / "review"
    repo.mkdir()
    git(repo, "init", "-q", "-b", "review-inbox")
    baseline = tmp_path / "baseline.json"
    baseline.write_text("synthetic baseline")
    monkeypatch.setattr(ingest, "BASELINE_SHA", ac.sha(baseline.read_bytes()))
    cfg = {
        "schema": v3.CONFIG_SCHEMA, "catalog": str(catalog), "cache": str(cache),
        "evidence_stores": [str(store)], "jobs": [str(job)],
        "preflights": {c: str(tmp_path / "preflight/phase1" / c) for c in codes},
        "expected_catalog_size": 2,
        "ingestion": {
            "repo": str(repo), "bundle_dir": str(tmp_path / "plan/bundles"),
            "input_dir": "reviews/input", "output_dir": "reviews/output",
            "delivery_root": "reviews/delivery", "state_dir": str(tmp_path / "state"),
            "keys": str(keys[0]), "trust": str(keys[1]), "site_root": str(tmp_path),
            "baseline": str(baseline)},
    }
    config = fx.save(tmp_path / "config.json", cfg)
    return {"tmp": tmp_path, "cfg": cfg, "config": config, "repo": repo,
            "codes": codes, "keys": keys}


def response(bundle, path, pn, items):
    v3_bundle = bundle["schema"] == bp.V3
    doc = {"schema": bp.RESPONSE_V3 if v3_bundle else bp.RESPONSE_V2,
           "bundle_id": bundle["bundle_id"], "pass": pn,
           "role": "author" if pn == "pass1" else "verify", "executor": "musi",
           "model_label": "synthetic", "reasoning_effort": "low",
           "response": {"items": items}}
    if v3_bundle:
        doc["bundle_sha256"] = ac.sha(path.read_bytes())
    return doc


def publish(env, legacy=False):
    tmp, repo = env["tmp"], env["repo"]
    assert v3.main(["plan", "--config", str(env["config"]), "--output", str(tmp / "plan")]) == 0
    bundle_dir = tmp / "plan/bundles"
    index = ac.load(bundle_dir / "INDEX.json")
    assert len(index["bundles"]) == 1
    entry = index["bundles"][0]
    path = bundle_dir / entry["json"]
    bundle = ac.load(path)
    if legacy:
        bundle["schema"] = bp.V2
        p1, p2 = bp.legacy_schemas(bundle["official_syllabus"])
        bundle["output"]["pass1_item_schema"] = p1
        bundle["output"]["pass2_item_schema"] = p2
        path.write_text(json.dumps(bundle))
        entry["json_sha256"] = ac.sha(path.read_bytes())
        (bundle_dir / "INDEX.json").write_text(json.dumps(index))
    first, second = [], []
    for n, item in enumerate(bundle["instructions"]["pass1_author"]["payload"]["questions"]):
        flagged = n == 1
        a = {"id": item["id"], "domain_id": "domain-1", "explanation": fx.EXPLANATION,
             "needs_review": flagged, "reason": "Ambiguous synthetic question" if flagged else ""}
        if not legacy:
            a["domain"] = "Signal colors"
        first.append(a)
        if legacy or not flagged:
            second.append({"id": item["id"], "selected_answers": [1],
                           "domain_ok": n != 2, "explanation_ok": True,
                           "reason": "" if n != 2 else "Domain does not match"})
    inp, out = repo / "reviews/input", repo / "reviews/output"
    inp.mkdir(parents=True)
    out.mkdir(parents=True)
    shutil.copy(path, inp / path.name)
    shutil.copy(bundle_dir / "INDEX.json", inp / "INDEX.json")
    for pn, items in (("pass1", first), ("pass2", second)):
        fx.save(out / f"{bundle['bundle_id']}.{pn}.json", response(bundle, path, pn, items))
    commit(repo)
    return bundle, path


def factory(directory):
    def check(package):
        report = canary(package)
        report["exam_code"] = Path(directory).name
        return report
    return check


def test_dry_run_and_scorecard_are_read_only(environment, capsys):
    env = environment
    tmp = env["tmp"]
    cache = Path(env["cfg"]["cache"])
    before = cache.read_bytes()
    assert v3.main(["plan", "--config", str(env["config"]), "--dry-run"]) == 0
    assert not (tmp / "plan").exists()
    assert v3.main(["plan", "--config", str(env["config"]), "--dry-run",
                    "--output", str(tmp / "dry")]) == 0
    assert not (tmp / "dry/bundles").exists()
    plan = ac.load(tmp / "dry/plan.json")
    assert plan["savings"]["naive_pass1"] == 8
    assert plan["savings"]["planned_pass1"] == 3
    assert plan["savings"]["saved_question_reviews"] == 10
    assert v3.main(["scorecard", "--config", str(env["config"]), "--output", str(tmp / "score")]) == 0
    assert ac.load(tmp / "score/scorecard.json")["catalog_exams"] == 2
    assert cache.read_bytes() == before


@pytest.mark.parametrize("environment", [13], indirect=True)
@pytest.mark.parametrize("legacy", [False, True])
def test_plan_ingest_sign_and_stage(environment, legacy):
    env = environment
    bundle, path = publish(env, legacy=legacy)
    assert len(bundle["id_map"]) == 12
    assert all(len(m["members"]) == 2 for m in bundle["id_map"].values())
    cfg = v3.read_config(env["config"])
    args = v3.parser().parse_args([
        "ingest", "--config", str(env["config"]), "--output", str(env["tmp"] / "ingested"),
        "--stage-delivery"])
    assert ingest.main(cfg, args, canary_factory=factory) == 0
    summary = ac.load(env["tmp"] / "ingested/summary.json")
    assert summary["new_model_calls"] == 0
    assert len(summary["exams"]) == 2
    for e in summary["exams"]:
        assert e["counts"] == {"original": 13, "admitted": 10, "quarantined": 3}
        assert e["quality_flags"] == ["LOW_YIELD"]
        assert e["signatures_verified"] == 4 and e["site_checks_passed"] == 12
        sp.verify_package(Path(e["package"]), env["keys"][1])
    assert summary["cache"] == {"before": 0, "after": 10}
    assert summary["bundles"][0]["pass2"] == (12 if legacy else 11)
    assert (env["repo"] / summary["delivery"] / "REPORT.md").is_file()


def test_strict_domain_and_pass2_protocol(environment):
    env = environment
    bundle, path = publish(env)
    repo = env["repo"]
    bid = bundle["bundle_id"]
    p1 = ac.load(repo / "reviews/output" / f"{bid}.pass1.json")
    p2 = ac.load(repo / "reviews/output" / f"{bid}.pass2.json")
    sources_by_id = {}
    for ident, mapping in bundle["id_map"].items():
        m = mapping["members"][0]
        d = gate.load_recovery(m["exam_code"], env["cfg"]["preflights"][m["exam_code"]])[0]
        sources_by_id[ident] = next(q for q in d["questions"] if q["question_key"] == m["question_key"])
    digest = ac.sha(path.read_bytes())
    generated = bp.pass2_payload(bundle, p1, sources_by_id, digest)
    assert [q["id"] for q in generated["payload"]["questions"]] == ["q1", "q3"]
    assert all("recorded_answers" not in q for q in generated["payload"]["questions"])

    bad = copy.deepcopy(p1)
    bad["response"]["items"][0]["domain"] = "Invented domain"
    with pytest.raises(ValueError, match="schema error"):
        bp.validate_responses(bundle, bad, p2, sources_by_id, digest)
    bad = copy.deepcopy(p1)
    bad["response"]["items"][0]["domain"] = "Signal timing"
    with pytest.raises(ValueError, match="schema error"):
        bp.validate_responses(bundle, bad, p2, sources_by_id, digest)

    extra = copy.deepcopy(p2)
    extra["response"]["items"].append({**extra["response"]["items"][0], "id": "q2"})
    with pytest.raises(ValueError, match="skipped or unknown"):
        bp.validate_responses(bundle, p1, extra, sources_by_id, digest)
    missing = copy.deepcopy(p2)
    missing["response"]["items"].pop()
    with pytest.raises(ValueError, match="missing required"):
        bp.validate_responses(bundle, p1, missing, sources_by_id, digest)
    with pytest.raises(ValueError, match="different bundle"):
        bp.validate_responses(bundle, p1, p2, sources_by_id, "0" * 64)

    altered = copy.deepcopy(bundle)
    altered["output"]["pass1_item_schema"]["properties"]["domain"] = {"type": "string"}
    with pytest.raises(ValueError, match="Pass 1 schema"):
        bp.validate_bundle_protocol(altered, bundle["official_syllabus"])


def test_ingest_rejects_changed_baseline_and_uncommitted_bundle(environment):
    env = environment
    bundle, path = publish(env)
    cfg = v3.read_config(env["config"])
    args = v3.parser().parse_args(["ingest", "--config", str(env["config"]), "--validate-only"])
    baseline = Path(cfg["ingestion"]["baseline"])
    original = baseline.read_bytes()
    baseline.write_text("changed")
    with pytest.raises(ValueError, match="hardcoding baseline"):
        ingest.run(cfg, args)
    baseline.write_bytes(original)
    path.write_bytes(path.read_bytes() + b" ")
    with pytest.raises(ValueError, match="input bundle hash mismatch"):
        ingest.run(cfg, args)


def test_held_exam_is_not_exported(environment):
    env = environment
    code = env["codes"][0]
    directory = Path(env["cfg"]["preflights"][code]) / "phase1"
    source_path = directory / "phase3/source-verification.json"
    rows = ac.load(source_path)
    rows[0]["status"] = "unmatched"
    source_path.write_text(json.dumps(rows))
    receipt_path = directory / "receipt.json"
    receipt = ac.load(receipt_path)
    receipt["artifacts"]["phase3/source-verification.json"] = ac.sha(source_path.read_bytes())
    receipt_path.write_text(json.dumps(receipt))
    plan = v3.build_plan(v3.read_config(env["config"]))
    assert plan["states"][code]["status"] == "held"
    assert all(code not in b["catalog_members"] for b in plan["bundles"])

    # Tampering without updating the receipt also fails closed.
    source_path.write_text(json.dumps([]))
    result = gate.check_directory(code, directory)
    assert result["gatekeeper_status"] == "exam_held_pre_ai"
    assert "phase1_unavailable_or_invalid" in result["hold_reasons"][0]["reason"]


def test_prepackage_hook_blocks_cached_or_linked_unverified_content(environment):
    env = environment
    code = env["codes"][0]
    directory = Path(env["cfg"]["preflights"][code])
    d = gate.load_recovery(code, directory)[0]
    evidence = osnap.verify_store(env["cfg"]["evidence_stores"][0], code)
    q = d["questions"][0]
    link = {"exam_code": code, "question_key": q["question_key"],
            "question_sha256": qr.question_hash(q), "normalized_sha256": gd.fingerprint(q, code),
            "route": "normalized_duplicate",
            "primary": {"question_sha256": "f" * 64}}
    c = {"drafts": {code: {x["question_key"]: x for x in d["questions"]}},
         "mapped": {}, "gates": {code: gate.check_directory(code, directory)},
         "linked": {(code, q["question_key"]): link}}
    audit = fx.audit(q)
    audit["evidence_sha256"] = evidence["source"]["sha256"]
    with qr.ReuseCache(env["cfg"]["cache"]) as cache:
        cache.put(q, ab.scope_for(evidence), "Signal colors", fx.EXPLANATION, audit)
    data = {"recovered": {}, "quarantine": {}, "media": {}}
    result = ingest.prepackage_hook(c, {}, {"runs": []})(
        code, directory, data, evidence, env["cfg"]["cache"])
    assert "linked_duplicate_requires_compatible_exact_verification" in result["quarantine"][q["question_key"]]["reason"]
