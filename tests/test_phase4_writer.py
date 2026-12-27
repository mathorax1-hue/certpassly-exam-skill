"""Phase 4 tests using disposable Ed25519 keys and real private coordinator calls.

Fixture setup ports files/sandbox/verdict/signed from the pinned Phase 2/3 tests.
Only synthetic questions and local files are used. Standard-library test runner.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, decode, sha
from phase2_translate_saved import canonical, translate
from phase2_worker import claim_job, review, submit
from phase3_verifier import prepare_review, record_verdict, verification_message
from phase4_writer import (prepare_draft, submit_draft, record_review, read_draft,
                           draft_message, review_message, REVIEW_CHECKS, plan_batch)

def files(site_id="Q1", package="pass", ledger=None):
    expected = dict(vendor="test", exam="DEMO-X", version="v1", run_id="1",
                    builder_sha="a"*40, runner_sha="b"*40, source_sha256="c"*64)
    recon = dict(exam_code="DEMO-X", status="pass", failures=[], incoming=["Q1", "Q2", "Q3"],
                 exported=["Q1"], site_question_ids=["Q1"], held=["Q2"],
                 held_reasons={"Q2": {"reason": "diagram_unreadable", "stage": "ocr"}},
                 duplicates=[{"removed_id": "Q3", "kept_id": "Q1"}])
    recon.update(ledger or {})
    captured = {"phase-reports/reconciliation.json": canonical(recon),
                "DEMO-X.site-format.v2.json": canonical({"exam": dict(vendor="test", name="Demo", certification="Demo Cert", exam_code="DEMO-X"), "questions": [{"question_key": site_id, "version": 1, "domain": "Basics",
                                                                        "learner": "synthetic"}]})}
    receipt = {**expected, "exam_code": expected["exam"], "promote": False, "technical_pass": True,
               "native_package_safety": {"status": package, "runner_sha": expected["runner_sha"]}, "exact_handoff_safety": {"status": "pass"},
               "incoming": ["Q1", "Q2", "Q3"], "files": {k: sha(v) for k, v in captured.items()}}
    captured["receipt.json"] = canonical(receipt)
    return captured, expected, sha(captured["receipt.json"])

def openssl(*arguments):
    return subprocess.check_output(["/usr/bin/openssl", *map(str, arguments)],
                                   stderr=subprocess.DEVNULL, timeout=10)

def sandbox(tmp, *, owner=(0,), gap=False, kind="answer_and_explanation",
            research_review=True, signed_pin=True, multiple=False, choose_n=None, visual=False, mixed_media=False, answer_fields=None, two_refs=False, shared=False):
    tmp.mkdir(mode=0o700)
    capture, expected, _ = files()
    question = {
        "question_key": "Q1", "version": 1, "domain": "Basics",
        "learner": {"choices": [[{"type": "text", "content": x}] for x in (("Alpha", "Beta", "Gamma") if multiple else ("Alpha", "Beta"))]},
        "type": "multiple_select" if multiple else "single_choice",
        "answer": {"answer_key": list(owner), "status": "owner_key", **(answer_fields or {})},
    }
    if visual:
        question["learner"]["media"] = [{"url": "https://vendor.example/synthetic.png",
                                           "alt": "Example figure", "kind": "image"}]
    if choose_n is not None:
        question["learner"]["interaction"] = {"choose_n": choose_n}
    site = "DEMO-X.site-format.v2.json"
    questions = [question]
    if shared:
        questions.append({
            "question_key": "Q4", "version": 1, "domain": "Basics",
            "learner": {"choices": [[{"type": "text", "content": x}]
                                    for x in ("Delta", "Epsilon", "Zeta")],
                        "interaction": {"choose_n": 2}},
            "type": "multiple_select",
            "answer": {"answer_key": [0, 1], "status": "owner_key"},
        })
        recon_file = "phase-reports/reconciliation.json"
        recon = decode(capture[recon_file])
        for key in ("incoming", "exported", "site_question_ids"):
            recon[key].append("Q4")
        capture[recon_file] = canonical(recon)
    capture[site] = canonical({"exam": dict(vendor="test", name="Demo", certification="Demo Cert", exam_code="DEMO-X"), "questions": questions})
    receipt = decode(capture["receipt.json"])
    receipt["incoming"] = decode(capture["phase-reports/reconciliation.json"])["incoming"]
    receipt["files"] = {k: sha(v) for k, v in capture.items() if k != "receipt.json"}
    capture["receipt.json"] = canonical(receipt)
    handoff, digest = translate(capture, expected, sha(capture["receipt.json"]))
    media = {}
    if mixed_media:
        name = "media/src/synthetic-other-question.png"
        data = b"Synthetic attachment for another item, never exposed."
        capture[name] = data
        receipt["files"][name] = sha(data)
        capture["receipt.json"] = canonical(receipt)
        handoff, digest = translate(capture, expected, sha(capture["receipt.json"]))
        media[name] = sha(data)
    if not signed_pin:
        manifest = decode(handoff["handoff.json"])
        del manifest["saved_receipt_sha256"]
        handoff["handoff.json"] = canonical(manifest)
        digest = sha(handoff["handoff.json"])
    for name, data in handoff.items():
        (tmp / name).write_bytes(data)
    queue = tmp / "queue.sqlite"
    admit(tmp, digest, queue)
    scope = ("test", "DEMO-X", "v1", "1", kind, "Q1")
    msg = b"Official synthetic context and a fixture rule for Alpha and Beta."
    (tmp / "receipt.txt").write_bytes(msg)
    receipts = {"source": dict(exam="DEMO-X", version="v1", evidence_state="current_verified",
                              source_url="https://vendor.example/reference", content_type="text/plain",
                              size=len(msg), sha256=sha(msg), private_path="receipt.txt")}
    kwargs = (queue, scope, question, media, receipts, tmp, ["vendor.example"])
    registry, private = {}, {}
    for principal in ("reviewer-a", "reviewer-b", "reviewer-c", "researcher", "scope-reviewer"):
        p = tmp / (principal + ".key")
        openssl("genpkey", "-algorithm", "Ed25519", "-out", p)
        registry[principal] = openssl("pkey", "-in", p, "-pubout", "-outform", "DER")
        private[principal] = p
    if not signed_pin:
        return kwargs, registry, private
    seed_research(kwargs, msg, gap, research_review, two_refs)
    if shared:
        second = (queue, (*scope[:-1], "Q4"), questions[1], media, receipts, tmp, ["vendor.example"])
        seed_research(second, msg, False, True, False)
        return kwargs, registry, private, second, digest
    return kwargs, registry, private


def seed_research(kwargs, msg, gap, research_review, two_refs):
    queue, scope, question, media, receipts, tmp, hosts = kwargs
    assigned = claim_job(queue, scope, "researcher", question, media)
    task = assigned["task"]
    proposal = {k: task[k] for k in ("job_id", "vendor", "exam", "version", "run_id", "kind",
                 "item", "revision", "handoff_sha256", "saved_receipt_sha256", "binding_sha256")}
    ref = dict(receipt_id="source", passage=msg.decode(), locator="First paragraph", relation="context")
    proposal.update(status="proposed", question_evidence={"references": [ref], "gaps": []},
                    option_evidence=[{
                        "option_id": row["option_id"], "option_sha256": row["option_sha256"],
                        "references": [dict(ref, locator="Option - " + row["option_id"])], "gaps": ["version_unclear"] if gap else [],
                    } for row in task["choices"]])
    if two_refs:
        for group in [proposal["question_evidence"], *proposal["option_evidence"]]:
            old=group["references"][0]
            group["references"].append(dict(old, locator=old["locator"] + " duplicate citation anchor"))
    answer = submit(queue, scope, "researcher", assigned["assignment_token"], proposal,
                    receipts, tmp, ["vendor.example"])
    if research_review:
        review(queue, scope, "scope-reviewer", "verified_scope", "Synthetic preflight",
               proposal_sha256=answer["proposal_sha256"])


def audit(actor, subject):
    run = sha((actor + subject).encode())
    log = f"Synthetic independent assessment by {actor} for {subject}"
    return dict(run_id=run, model_version="synthetic-v1", policy_version="decision30-2026-12-25",
                evidence_log=log, evidence_sha256=sha(log.encode()), executed_at=1700000000)


def verdict(task, reviewer="reviewer-a", selected=(0,), outcome="verified"):
    ids = sorted(task["choices"][i]["option_id"] for i in selected)
    ref = lambda x: sorted(sha(canonical(y)) for y in x["references"])
    return dict(task_sha256=task["task_sha256"], reviewer=reviewer, outcome=outcome,
                audit=audit(reviewer, task["task_sha256"]),
                selected_options=ids, rationale="Private, synthetic review rationale.",
                question_references=ref(task["question_evidence"]), assessments=[
        dict(option_id=x["option_id"], option_sha256=x["option_sha256"],
             assessment=("supported" if x["option_id"] in ids else "ruled_out")
             if outcome == "verified" else "uncertain", rationale="Synthetic option rationale.",
             references=ref(next(i for i in task["option_evidence"]
                                 if i["option_id"] == x["option_id"]))) for x in task["choices"]])

def signed(private, d, signer=None):
    with TemporaryDirectory() as tmp:
        doc = Path(tmp) / "document"
        doc.write_bytes(verification_message(d))
        return openssl("pkeyutl", "-sign", "-rawin", "-inkey", private[signer or d["reviewer"]],
                       "-in", doc)

def _sign(key, data):
    with TemporaryDirectory() as tmp:
        path = Path(tmp) / "data"
        path.write_bytes(data)
        return openssl("pkeyutl", "-sign", "-rawin", "-inkey", key, "-in", path)


class Phase4Tests(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = Path(t.name)
        self.rules = sha((Path(__file__).resolve().parents[1] / "config/worker_rules/writing-rules.md").read_bytes())

    def create(self, name="job", *, decision="verified", selected=(0,), count=2, **kwargs):
        args, keys, private = sandbox(self.root / name, **kwargs)
        if decision:
            task = prepare_review(*args)
            for person in ("reviewer-a", "reviewer-b")[:count]:
                d = verdict(task, person, selected=selected, outcome=decision)
                record_verdict(*args, keys, d, signed(private, d))
        author = self.root / (name + "-author.key")
        editor = self.root / (name + "-editor.key")
        for p in (author, editor, editor.with_suffix(".second")):
            openssl("genpkey", "-algorithm", "Ed25519", "-out", p)
        pub = lambda p: openssl("pkey", "-in", p, "-pubout", "-outform", "DER")
        return (*args, keys, {"writer": pub(author)}, {"editor": pub(editor), "second": pub(editor.with_suffix(".second"))}, self.rules), author, editor

    def payload(self, args, previous=None):
        s = prepare_draft(*args)
        r = s["endorsed_references"]
        return dict(schema=1, binding_sha256=s["binding_sha256"], author="writer",
                    previous_draft_sha256=previous,
                    rationale=[dict(text="I start by checking which fixture rule applies.",
                                    reference_sha256=r["question"][0])],
                    options=[
                        dict(option_id=c["option_id"], option_sha256=c["option_sha256"],
                             claims=[dict(text=phrase, reference_sha256=r["options"][c["option_id"]][0])])
                        for c, phrase in zip(s["handoff"]["choices"], (
                            "Alpha follows the first condition.",
                            "Beta changes the group under review.",
                            "Gamma follows the other condition."))])

    def save(self,args,author,d):
        return submit_draft(*args,d,_sign(author,draft_message(d)))

    def editing(self,args,editor,d, *, reason=None):
        digest = sha(canonical(d))
        v = dict(schema=1, binding_sha256=d["binding_sha256"], draft_sha256=digest,
                 reviewer="editor", outcome="returned" if reason else "accepted_private",
                 checks={k: reason is None for k in REVIEW_CHECKS}, reason=reason)
        v["audit"] = audit("editor", digest)
        first = record_review(*args,digest,v,_sign(editor,review_message(v)))
        if reason:
            return first
        self.assertEqual(first["status"], "awaiting_independent_ai_pass")
        v.update(reviewer="second", audit=audit("second", digest))
        return record_review(*args,digest,v,_sign(editor.with_suffix(".second"),review_message(v)))

    def test_signed_current_single_choice_with_exact_saved_readback(self):
        args, author, editor = self.create()
        key_before = deepcopy(args[2])
        brief=prepare_draft(*args)["writing_rules"]
        self.assertEqual(sha(brief.encode()), self.rules)
        d = self.payload(args)
        saved = self.save(args,author,d)
        reviewed = self.editing(args,editor,d)
        after = read_draft(*args,saved["draft_sha256"])
        self.assertEqual((saved["status"],reviewed["status"]),("draft_saved_private","accepted_private"))
        self.assertEqual(after["draft"],d)
        self.assertEqual(after["draft_sha256"],sha(canonical(d)))
        self.assertFalse(after["promotion"])
        self.assertFalse(after["publish"])
        self.assertEqual(args[2],key_before)

    def test_corrected_multiple_select_requires_two_and_keeps_original_key(self):
        a,_,_=self.create("only-one",count=1,multiple=True,choose_n=2,owner=(0,1),selected=(0,2))
        with self.assertRaisesRegex(Blocked,"phase4_requires_verified_phase3"):prepare_draft(*a)
        a,w,e=self.create("two",multiple=True,choose_n=2,owner=(0,1),selected=(0,2),count=2)
        s=prepare_draft(*a)
        d=self.payload(a)
        self.save(a,w,d)
        self.editing(a,e,d)
        self.assertEqual(set(s["handoff"]["approved_option_ids"]),
                         {d["options"][0]["option_id"], d["options"][2]["option_id"]})
        self.assertEqual(a[2]["answer"]["answer_key"],[0,1])

    def test_mixed_batch_only_eligible_items_have_drafts(self):
        results=[]
        for name, opts in [("one",{}),("two",dict(multiple=True,choose_n=2,owner=(0,1),selected=(0,2),count=2)),
                           ("held",dict(decision="needs_evidence",selected=(),gap=True))]:
            a,w,e=self.create(name,**opts)
            try:
                d=self.payload(a)
            except Blocked as exc:
                self.assertEqual(str(exc),"phase4_requires_verified_phase3")
                results.append("held")
                with sqlite3.connect(a[0]) as db:
                    self.assertIsNone(db.execute("SELECT name FROM sqlite_master WHERE name='phase4_drafts'").fetchone())
                continue
            saved=self.save(a,w,d)
            self.assertEqual(read_draft(*a,saved["draft_sha256"])["draft"],d)
            results.append("saved")
        self.assertEqual(results,["saved","saved","held"])

    def shared_setup(self):
        a, keys, private, b, digest = sandbox(self.root / "shared", shared=True)
        w, e = self.root / "writer.key", self.root / "editor.key"
        for key in (w, e, e.with_suffix(".second")):
            openssl("genpkey", "-algorithm", "Ed25519", "-out", key)
        pub = lambda k: openssl("pkey", "-in", k, "-pubout", "-outform", "DER")
        creds = (keys, {"writer": pub(w)}, {"editor": pub(e), "second": pub(e.with_suffix(".second"))}, self.rules)
        for params, selected, persons in ((a, (0,), ("reviewer-a", "reviewer-b")),
                                            (b, (0, 2), ("reviewer-a", "reviewer-b"))):
            task = prepare_review(*params)
            for person in persons:
                d = verdict(task, person, selected=selected)
                record_verdict(*params, keys, d, signed(private, d))
        questions = {q["question_key"]: q for q in (a[2], b[2])}
        batch = (a[0], a[5], digest, questions, *a[3:7], *creds)
        return batch, (*a, *creds), (*b, *creds), w, e

    def test_one_admission_full_exam_counts_and_exact_resume(self):
        batch, a, b, writer, editor = self.shared_setup()
        first = plan_batch(*batch)
        self.assertEqual(first["input_count"], 4)
        self.assertEqual(first["counts"], {"ready_for_private_draft": 2, "hold": 1, "duplicate": 1})
        self.assertEqual({r["id"] for r in first["items"]}, {"Q1", "Q2", "Q3", "Q4"})
        self.assertFalse(first["promotion"] or first["publish"])
        for args in (a, b):
            draft = self.payload(args)
            saved = self.save(args, writer, draft)
            self.assertEqual(read_draft(*args, saved["draft_sha256"])["draft"], draft)
        review = self.payload(b)
        self.editing(b, editor, review)
        self.assertEqual(b[2]["answer"]["answer_key"], [0, 1])
        final = plan_batch(*batch)
        self.assertEqual(final["counts"],
                         {"draft_saved_private": 1, "accepted_private": 1, "hold": 1, "duplicate": 1})
        self.assertEqual(next(r for r in final["items"] if r["id"] == "Q3")["retained_id"], "Q1")

    def test_exact_section_keeps_the_rest_accounted_for(self):
        batch, *_ = self.shared_setup()
        result = plan_batch(*batch, question_ids=["Q4"])
        self.assertEqual(result["counts"],
                         {"not_requested": 1, "ready_for_private_draft": 1, "hold": 1, "duplicate": 1})
        for selection in ([], ["Q2"], ["Q3"], ["Q4", "Q4"], ["missing"]):
            with self.subTest(selection=selection), self.assertRaisesRegex(Blocked, "invalid_section"):
                plan_batch(*batch, question_ids=selection)

    def test_worklist_rejects_broken_bundle_and_receipt_pin(self):
        batch, *_ = self.shared_setup()
        with self.assertRaisesRegex(Blocked, "missing_admission"):
            plan_batch(self.root / "new.sqlite", *batch[1:])
        with self.assertRaisesRegex(Blocked, "handoff_digest_mismatch"):
            plan_batch(*batch[:2], "f"*64, *batch[3:])
        with sqlite3.connect(batch[0]) as db:
            db.execute("UPDATE admission_receipt_pins SET receipt_sha256=?", ("f"*64,))
        with self.assertRaisesRegex(Blocked, "receipt_pin_mismatch"):
            plan_batch(*batch)

    def test_worklist_does_not_advance_missing_or_unreviewed_inputs(self):
        batch, *_ = self.shared_setup()
        with sqlite3.connect(batch[0]) as db:
            db.execute("UPDATE research_jobs SET state='pending' WHERE item='Q4'")
        result = plan_batch(*batch[:3], {}, *batch[4:])
        self.assertEqual(result["counts"], {"missing_question_input": 1,
                         "research_pending_or_held": 1, "hold": 1, "duplicate": 1})
        foreign = dict(batch[3], Q5=deepcopy(batch[3]["Q1"]))
        with self.assertRaisesRegex(Blocked, "unknown_question_input"):
            plan_batch(*batch[:3], foreign, *batch[4:])

    def test_worklist_blocks_tampered_saved_draft_and_changed_question(self):
        batch, a, *_rest, writer, _editor = self.shared_setup()
        self.save(a, writer, self.payload(a))
        with sqlite3.connect(batch[0]) as db:
            db.execute("UPDATE phase4_drafts SET signature=?", (b"x" * 64,))
        inputs = deepcopy(batch[3])
        inputs["Q4"]["learner"]["choices"][0][0]["content"] = "Different question text"
        by_id = {r["id"]: r for r in plan_batch(*batch[:3], inputs, *batch[4:])["items"]}
        self.assertEqual(by_id["Q1"]["state"], "verification_or_draft_blocked")
        self.assertEqual(by_id["Q4"]["state"], "question_revision_mismatch")

    def test_reviewers_must_share_an_endorsed_reference_for_each_subject(self):
        a,w,e=self.create(decision=None,two_refs=True)
        task=prepare_review(*a[:7])
        for idx, principal in enumerate(("reviewer-a","reviewer-b")):
            d=verdict(task,principal)
            d["question_references"]=d["question_references"][idx:idx+1]
            for option in d["assessments"]:
                option["references"]=option["references"][idx:idx+1]
            sig=_sign(a[5]/(principal+".key"),verification_message(d))
            result=record_verdict(*a[:8],d,sig)
        self.assertEqual(result["status"],"verified")
        with self.assertRaisesRegex(Blocked,"phase4_no_jointly_verified_citation"):prepare_draft(*a)

    def test_no_phase3_verdict(self):
        a,_,_=self.create(decision=None)
        with self.assertRaisesRegex(Blocked,"phase4_requires_verified_phase3"):prepare_draft(*a)

    def test_cross_option_citation_and_missing_option(self):
        a,w,_=self.create()
        d=self.payload(a)
        d["options"][0]["claims"][0]["reference_sha256"]=d["options"][1]["claims"][0]["reference_sha256"]
        with self.assertRaisesRegex(Blocked,"cross_option_reference"):self.save(a,w,d)
        d=self.payload(a)
        d["options"].pop()
        with self.assertRaisesRegex(Blocked,"phase4_option_set"):self.save(a,w,d)

    def test_wrong_option_hash_and_reorder(self):
        a,w,_=self.create()
        d=self.payload(a)
        d["options"][0]["option_sha256"]="0"*64
        with self.assertRaisesRegex(Blocked,"phase4_option_binding"):self.save(a,w,d)
        d=self.payload(a)
        d["options"].reverse()
        with self.assertRaisesRegex(Blocked,"phase4_option_binding"):self.save(a,w,d)

    def test_no_recycled_markup_or_non_ascii_prose(self):
        a,w,_=self.create()
        for phrase in ("Wrong —- punctuation.", "<i>Example</i>.", "Link https://invalid.example.",
                       "Alpha follows the first condition."):
            with self.subTest(phrase=phrase):
                d=self.payload(a)
                d["rationale"][0]["text"]=phrase
                with self.assertRaisesRegex(Blocked,"plain_ascii_prose|repeated_rationale"):self.save(a,w,d)

    def test_wrong_stage_custody_and_alias(self):
        a,w,e=self.create()
        d=self.payload(a)
        with self.assertRaisesRegex(Blocked,"phase4_bad_signature"):self.save(a,e,d)
        alias=(*a[:-2],{"editor":a[-3]["writer"]},a[-1])
        with self.assertRaisesRegex(Blocked,"distinct_principal_or_key"):prepare_draft(*alias)
        author_registered_as_editor=(*a[:-2],{"writer":a[-2]["editor"]},a[-1])
        with self.assertRaisesRegex(Blocked,"distinct_principal_or_key"):prepare_draft(*author_registered_as_editor)

    def test_changed_source_or_rules_pin_invalidates_old_draft(self):
        a,w,e=self.create()
        d=self.payload(a)
        self.save(a,w,d)
        with self.assertRaisesRegex(Blocked,"unpinned_writing_rules"):
            read_draft(*a[:-1],"f"*64,sha(canonical(d)))
        (a[5]/"receipt.txt").write_bytes(b"Changed bytes.")
        with self.assertRaisesRegex(Blocked,"receipt_bytes_mismatch"):
            read_draft(*a,sha(canonical(d)))

    def test_added_signed_phase3_decision_invalidates_exact_draft_binding(self):
        a,w,e=self.create()
        d=self.payload(a)
        digest=self.save(a,w,d)["draft_sha256"]
        task=prepare_review(*a[:7])
        decision=verdict(task,"reviewer-c")
        sig=_sign(a[5]/"reviewer-c.key",verification_message(decision))
        record_verdict(*a[:8],decision,sig)
        with self.assertRaisesRegex(Blocked,"stale_or_missing_draft"):read_draft(*a,digest)
        self.assertNotEqual(self.payload(a)["binding_sha256"],d["binding_sha256"])
        with sqlite3.connect(a[0]) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM phase4_drafts").fetchone()[0],1)

    def test_unsigned_owner_phrase_is_never_a_review(self):
        a,w,e=self.create()
        d=self.payload(a)
        digest=self.save(a,w,d)["draft_sha256"]
        v=dict(schema=1,binding_sha256=d["binding_sha256"],draft_sha256=digest,reviewer="editor",
               audit=audit("editor",digest),outcome="accepted_private",checks=dict.fromkeys(REVIEW_CHECKS,True),reason=None)
        with self.assertRaisesRegex(Blocked,"phase4_bad_signature"):
            record_review(*a,digest,v,_sign(w,review_message(v)))

    def test_missing_audit_and_tampered_readback_hold(self):
        args, author, editor = self.create()
        draft = self.payload(args)
        digest = self.save(args, author, draft)["draft_sha256"]
        v = dict(schema=1, binding_sha256=draft["binding_sha256"], draft_sha256=digest,
                 reviewer="editor", outcome="accepted_private", checks=dict.fromkeys(REVIEW_CHECKS, True),
                 reason=None, audit={})
        with self.assertRaisesRegex(Blocked, "missing_ai_audit"):
            record_review(*args, digest, v, _sign(editor, review_message(v)))
        self.editing(args, editor, draft)
        with sqlite3.connect(args[0]) as db:
            db.execute("UPDATE phase4_passes SET recorded_at='' WHERE reviewer='second'")
        with self.assertRaisesRegex(Blocked, "invalid_audit_timestamp"):
            read_draft(*args, digest)

    def test_tampered_persisted_draft_fails_readback(self):
        a,w,_=self.create()
        d=self.payload(a)
        self.save(a,w,d)
        changed=deepcopy(d)
        changed["rationale"][0]["text"]="Changed against the approved bytes."
        with sqlite3.connect(a[0]) as db:db.execute("UPDATE phase4_drafts SET body=?",(canonical(changed),))
        with self.assertRaisesRegex(Blocked,"phase4_draft_readback"):read_draft(*a,sha(canonical(d)))

    def test_immutable_concurrent_drafts_idempotent_only_for_same_content(self):
        a,w,_=self.create()
        d=self.payload(a)
        with ThreadPoolExecutor(max_workers=2) as pool:
            rows=list(pool.map(lambda _: self.save(a,w,d),range(2)))
        self.assertEqual(rows[0],rows[1])
        changed=deepcopy(d)
        changed["rationale"][0]["text"]="I review the fixture rule first."
        with self.assertRaisesRegex(Blocked,"parent_or_concurrency_conflict"):self.save(a,w,changed)

    def test_editorial_return_can_revise_and_approve_without_overwrite(self):
        a,w,e=self.create()
        d=self.payload(a)
        prior=self.save(a,w,d)["draft_sha256"]
        r=self.editing(a,e,d,reason="editorial_rewrite")
        self.assertEqual(r["return_to"],"phase4")
        nd=self.payload(a,previous=prior)
        nd["rationale"][0]["text"]="I check the deciding fixture rule first."
        new=self.save(a,w,nd)["draft_sha256"]
        self.assertNotEqual(prior,new)
        self.editing(a,e,nd)
        with self.assertRaisesRegex(Blocked,"stale_or_missing_draft"):read_draft(*a,prior)
        with sqlite3.connect(a[0]) as db:self.assertEqual(db.execute("SELECT COUNT(*) FROM phase4_drafts").fetchone()[0],2)

    def test_evidence_return_cannot_rewrite_under_same_handoff(self):
        a,w,e=self.create()
        d=self.payload(a)
        prior=self.save(a,w,d)["draft_sha256"]
        self.assertEqual(self.editing(a,e,d,reason="missing_evidence")["return_to"],"phase2")
        nd=self.payload(a,previous=prior)
        with self.assertRaisesRegex(Blocked,"revision_not_authorized"):self.save(a,w,nd)

    def test_editor_cannot_approve_failed_semantic_check(self):
        a,w,e=self.create()
        d=self.payload(a)
        digest=self.save(a,w,d)["draft_sha256"]
        checks={k:k!="claim_support" for k in REVIEW_CHECKS}
        v=dict(schema=1,binding_sha256=d["binding_sha256"],draft_sha256=digest,reviewer="editor",
               audit=audit("editor",digest),outcome="accepted_private",checks=checks,reason=None)
        with self.assertRaisesRegex(Blocked,"cannot_clear_failed_checks"):
            record_review(*a,digest,v,_sign(e,review_message(v)))

    def test_no_key_or_publish_field_in_draft_input(self):
        a,w,_=self.create()
        for field in ("answer_key","promote","publish","site_json"):
            d=self.payload(a)|{field:True}
            with self.assertRaisesRegex(Blocked,"draft_shape"):self.save(a,w,d)


if __name__=="__main__":
    unittest.main()
