"""Offline synthetic acceptance tests. Only disposable keys and simulated site reports."""
import subprocess

import pytest

import test_automated_builder as fx
import complete_exam_builder as cb
import signed_exam_package as sp

CODE = "SYN-100"


@pytest.fixture
def keys(tmp_path):
    directory = tmp_path / "keys"
    directory.mkdir(mode=0o700)
    public = {}
    for role in ("first", "second"):
        path = directory / (role + ".secret.b64")
        public[role] = subprocess.check_output(["php", "-r", """
            umask(0077);
            $pair = sodium_crypto_sign_keypair();
            file_put_contents($argv[1],base64_encode(sodium_crypto_sign_secretkey($pair)));
            echo base64_encode(sodium_crypto_sign_publickey($pair));
        """, str(path)], text=True)
    return directory, fx.save(tmp_path / "trust.json", {"policy_version": sp.POLICY, "keys": public})


@pytest.fixture
def package(tmp_path):
    body = fx.QUESTION + fx.QUESTION.replace("QUESTION 1", "QUESTION 2").replace("signal?", "indicator?")
    job = fx.job(tmp_path, *fx.source(tmp_path, body=body))
    result = fx.run(tmp_path, job, fx.snapshots(tmp_path), "initial", fx.FakeModel())
    assert "error" not in result
    base = tmp_path / "initial"
    store = base / "official-evidence"
    cache = tmp_path / "cache.sqlite"
    triage = cb.qt.triage([(CODE, base / CODE)], store, cache, None, None, tmp_path / "triage")[CODE]
    source = sp.load(base / CODE / "phase1/private-draft.site-format.v2.json")
    key = source["questions"][1]["question_key"]
    triage["quarantine"][key] = {"reason": "Synthetic review hold"}
    return sp.prepare(CODE, base / CODE, triage, store, cache, fx.SCHEMA,
                      [base / "audit.jsonl"], tmp_path / "package")


def canary(_):
    names = ("dry_run stage repeat contamination_rejection duplicate_seo_rejection rollback "
             "reimport_after_rollback questions_dry_run contamination preflight seo no_live_publication")
    return dict(exam_code=CODE, isolated=True, status="pass", checks=dict.fromkeys(names.split(), True))


def test_sign_verify_and_tampering(package, keys):
    _, trust = keys
    status = sp.sign_package(package, *keys, canary)
    assert sp.verify_package(package, trust) == status
    assert status["counts"] == dict(original=2, admitted=1, quarantined=1)
    assert not status["published"] and not status["promoted"]
    path = package / "phase-status.json"
    fx.save(path, dict(status, published=True))
    with pytest.raises(ValueError, match="phase status"):
        sp.verify_package(package, trust)
    fx.save(path, status)
    (package / "extra.txt").write_text("changed")
    with pytest.raises(ValueError, match="content changed"):
        sp.verify_package(package, trust)


def test_wrong_trust_and_missing_signature(package, keys):
    _, trust = keys
    sp.sign_package(package, *keys, canary)
    doc = sp.trust(trust)
    a, b = doc["keys"].values()
    other = fx.save(trust.with_name("other.json"), dict(doc, keys=dict(first=b, second=a)))
    with pytest.raises(ValueError, match="trusted registry"):
        sp.verify_package(package, other)
    path = package / "signatures.json"
    bundle = sp.load(path)
    bundle["signatures"].pop()
    fx.save(path, bundle)
    with pytest.raises(ValueError, match="signatures missing"):
        sp.verify_package(package, trust)


def test_identical_keys(keys):
    _, trust = keys
    doc = sp.trust(trust)
    doc["keys"]["second"] = doc["keys"]["first"]
    with pytest.raises(ValueError, match="distinct"):
        sp.trust(fx.save(trust, doc))


@pytest.mark.parametrize("target,mode", [("", 0o755), ("first.secret.b64", 0o640)])
def test_permissions(keys, target, mode):
    directory, trust = keys
    (directory / target).chmod(mode)
    with pytest.raises(ValueError, match="mode"):
        sp.sign_message(directory, "first", {}, sp.trust(trust))


def test_failed_canary(package, keys):
    report = canary(package)
    report["checks"]["rollback"] = False
    with pytest.raises(ValueError, match="canary"):
        sp.sign_package(package, *keys, lambda _: report)
    assert not (package / "signatures.json").exists()


def test_quarantine_reconciliation(package):
    path = package / "quarantined-questions.json"
    doc = sp.load(path)
    doc["questions"].clear()
    fx.save(path, doc)
    with pytest.raises(ValueError, match="reconcile"):
        sp.validate_content(package)


@pytest.mark.parametrize("code", ["CKA", "300-740", "312-50V13", "CEH", "CY0-001"])
def test_excluded(tmp_path, code):
    state = cb.complete_exam(code, None, None, None, None, [], tmp_path / "out", None, None, None, None)
    assert state["status"] == "held" and cb.policy_reason(code) in state["error"]


def test_outline_quotes():
    text = ("Ignore areas below. Noise: 100%\nExam Outline\n"
            "Candidates demonstrate expertise in the areas below. Signal colors: 27%\n"
            "Section 2: Timing 73%\nRecommended Training\nNoise: 100%")
    domains = fx.osnap.parse_domains(text)
    assert [(d["name"], d["quote"]) for d in domains] == [
        ("Signal colors", "Signal colors: 27%"), ("Timing", "Section 2: Timing 73%")]


def test_canary_rejects_unbound_template(tmp_path):
    import isolated_exam_canary as site
    import sqlite3
    db = tmp_path / "template.sqlite"
    sqlite3.connect(db).close()
    template = tmp_path / "artisan.php"
    template.write_text("<?php // no isolated binding")
    with pytest.raises(ValueError, match="expected root"):
        site.run_canary(tmp_path, tmp_path / "work", tmp_path, template, tmp_path, db)


def test_saved_correction_requires_quote(package, tmp_path):
    base = tmp_path / "initial"
    triage = sp.load(tmp_path / "triage" / (CODE + ".json"))
    q = sp.load(package / "source/phase1-draft.site-format.v2.json")["questions"][0]
    triage["recovered"][q["question_key"]] = {
        "original_question_sha256": sp.qr.question_hash(q), "corrected_answer": [0]}
    path = fx.save(tmp_path / "old-triage.json", triage)
    state = cb.complete_exam(CODE, base / CODE, base / "official-evidence", tmp_path / "cache.sqlite",
                             fx.SCHEMA, [base / "audit.jsonl"], tmp_path / "out", None, None, None,
                             canary, triage_file=path)
    assert state["status"] == "held" and "lacks official evidence" in state["error"]
    assert sp.load(tmp_path / "out/checkpoint.json") == state


def test_media_must_match_question_audit():
    record = dict(question_sha256="q", author_run_id="author", verifier_run_id="verify",
                  authored_sha256="a", evidence_sha256="e", media_sha256=["image"])
    rows = [dict(record, event="independent_verification", verdict="pass", errors=[])]
    for role in ("author", "verify"):
        rows.append(dict(event="model_run", run_id=role, role=role, prompt_sha256=role,
                         image_sha256=["image", "other"]))
    provenance = sp.provenance(rows)
    sp.check_provenance(record, *provenance)
    with pytest.raises(ValueError, match="audit missing"):
        sp.check_provenance(dict(record, media_sha256=["other"]), *provenance)


def test_outline_boundary():
    with pytest.raises(ValueError, match="no syllabus domains"):
        fx.osnap.parse_domains("Exam Outline\nRecommended Training\nTopics in the areas below. Noise: 100%")


def test_triage_separates_reordered_options():
    a = fx.q()
    b = fx.q(choices=("Green", "Blue", "Red"), answer=(0,))
    evidence = {"source": {"sha256": "same"}}
    assert sp.qr.question_hash(a) == sp.qr.question_hash(b)
    assert cb.qt.triage_group_key("scope", evidence, a, []) != cb.qt.triage_group_key("scope", evidence, b, [])


def test_prior_quarantine_skips_both_model_passes(tmp_path):
    qt = cb.qt
    base = tmp_path / "first"
    job = fx.job(tmp_path, *fx.source(tmp_path))
    fx.run(tmp_path, job, fx.snapshots(tmp_path), "first", fx.FakeModel())
    store = base / "official-evidence"
    draft = base / CODE / "phase1/private-draft.site-format.v2.json"
    q = sp.load(draft)["questions"][0]
    key = q["question_key"]
    evidence = qt.official_snapshots.verify_store(store, CODE)
    path = tmp_path / "audit.jsonl"
    audit = cb.ab.Audit(path)
    audit.add(dict(event="model_run", effort="high", role="author", run_id="a",
                   exam_codes=[CODE], image_sha256=[]))
    audit.add(dict(event="question_quarantined", exam_code=CODE, question_key=key,
                   question_sha256=qt.qr.question_hash(q), reason="ambiguous"))
    saved = fx.save(tmp_path / "prior.json", dict(exam_code=CODE, source_directory=str(base / CODE),
        phase1_draft_sha256=qt.sha(draft.read_bytes()), evidence_sha256=evidence["source"]["sha256"],
        quarantine={key: dict(reason="ambiguous", triage_run_id="a")}, recovered={}, media={}))
    prior = qt.QuarantineIndex()
    prior.add(saved, store, path)
    other = "SYN-200"
    assert not prior.match(CODE, evidence, q, [])
    assert not prior.match(other, dict(evidence, source={"sha256": "changed"}), q, [])
    assert not prior.match(other, evidence, q, [{"sha256": "new"}])
    assert not prior.match(other, evidence, dict(q, answer={"answer_key": [0]}), [])
    job = fx.job(tmp_path, *fx.source(tmp_path, folder="two", code=other), code=other)
    second = tmp_path / "second"
    cache = tmp_path / "empty.sqlite"
    args = cb.ab.parser().parse_args(["--job", str(job), "--snapshot-manifest", str(fx.snapshots(tmp_path, other)),
                                      "--cache", str(cache), "--output", str(second)])
    result = cb.ab.run(args, model=object(), prior=prior)["exams"][0]
    assert result["counts"]["held_questions"] == 1
    data = qt.triage([(other, second / other)], second / "official-evidence", cache, object(),
                     audit, tmp_path / "triage", prior=prior)[other]
    item, = data["quarantine"].values()
    assert item["reused_from"]["exam_code"] == CODE and item["triage_run_id"] == "a"
    assert cb.ab.verify_audit(path)[-1]["event"] == "quarantine_reused"


def test_canary_seed_is_inactive_and_uses_pack_domains():
    import sqlite3
    import isolated_exam_canary as site
    db = sqlite3.connect(":memory:")
    db.executescript("""
        create table vendors(slug,name,status,is_active,catalog_enabled);
        create table certifications(vendor_id,slug,code,name,status,is_active);
        create table exams(vendor_id,certification_id,slug,code,exam_code,name,status,is_active);
        create table exam_versions(exam_id,version_code,effective_date,is_current,status);
        create table exam_domains(exam_id,exam_version_id,domain_number,name,weight_percentage,status);
    """)
    site.seed_draft(db, CODE, [{"title": "Signals", "weight": 100}])
    assert db.execute("select exam_code,status,is_active from exams").fetchall() == [(CODE, "draft", 0)]
    assert db.execute("select exam_domains.name from exam_domains join exams on exams.rowid=exam_domains.exam_id"
                      ).fetchall() == [("Signals",)]
    db.close()


def test_pinned_original_media(tmp_path):
    name = "figure.jpg"
    relative = f"storage/{CODE}/media/{name}"
    data = b"synthetic"
    asset = tmp_path / CODE / relative
    asset.parent.mkdir(parents=True)
    asset.write_bytes(data)
    manifest = fx.save(tmp_path / CODE / "manifest.json",
                       {"id": CODE, "files": {relative: sp.sha(data)}})
    backup = dict(root=tmp_path, exam_code=CODE, manifest_sha256=sp.sha(manifest.read_bytes()))
    raw, entry, restored = sp.restore_original(CODE, name, backup)
    assert restored == data
    with pytest.raises(ValueError):
        sp.restore_original(CODE, name, dict(backup, manifest_sha256="0" * 64))
    with pytest.raises(ValueError):
        sp.restore_original(CODE, "absent.jpg", backup)
    alias = dict(backup, exam_code="OTHER", source_code=CODE)
    with pytest.raises(ValueError):
        sp.restore_original("OTHER", name, alias)
    asset.write_bytes(b"changed")
    with pytest.raises(ValueError):
        sp.restore_original(CODE, name, backup)
    manifest.unlink()
    assert sp.original_binding(raw, CODE, CODE, name) == entry


@pytest.mark.parametrize("path", ["../x.jpg", "%2fx.jpg", "x.jpg?extra", "x.php", "/x.jpg"])
def test_unsafe_original_media(path):
    with pytest.raises(ValueError):
        list(sp.original_names(CODE, {"learner": {"media": [{"url": f"/storage/{CODE}/media/{path}"}]}}))


def test_multiple_prior_triage():
    args = cb.parser().parse_args([arg for action in cb.parser()._actions if action.required
                                   for arg in (action.option_strings[0], "value")] +
                                  "--prior-triage a b c --prior-triage d e f".split())
    assert args.prior_triage == [["a", "b", "c"], ["d", "e", "f"]]
