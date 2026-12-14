from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import dedupe

def test_near_pass_preserves_exact_group_anchor(monkeypatch):
    def item(k): return {"question_key": k, "stem_content_norm": "A substantial example question stem", "options": [1, 2, 3]}
    rows = [item(k) for k in ("q014", "q063", "q231")]
    monkeypatch.setattr(dedupe, "pass_0a", lambda rows: [{"held": "q231", "kept": "q063", "kind": "exact_text"}])
    for name, result in (("stem_similarity", 1.0), ("option_similarity", 1.0), ("image_distance", None),
                         ("same_key", True), ("same_key_answer", True)):
        monkeypatch.setattr(dedupe, name, lambda *a, _v=result: _v)
    monkeypatch.setattr(dedupe, "site_rule_check", lambda rows: ([], []))
    monkeypatch.setattr(dedupe, "stem_similarity", lambda a,b: 0.5 if b["question_key"]=="q231" else 1.0)
    report = dedupe.dedupe_exam(rows, {}, "DEMO")
    assert report["held_keys"] == ["q231"]
    assert report["kept_keys"] == ["q014","q063"]
    assert report["near_duplicate_deferred"] == [
        dict(candidate_kept="q014", protected_anchor="q063", reason="direct_evidence_required_for_exact_group")]
    assert all(p["kept"] in report["kept_keys"] for p in report["duplicates"])

def test_near_pass_does_not_chain_two_fuzzy_matches(monkeypatch):
    def item(k):return {"question_key": k, "stem_content_norm": "A substantial example stem"+k, "options":[1,2,3]}
    rows=[item(k) for k in ["q001","q002","q003"]]
    monkeypatch.setattr(dedupe,"stem_similarity",lambda a,b:0.5 if (a["question_key"],b["question_key"])==("q001","q003") else 1.0)
    for name, result in (("option_similarity", 1.0), ("image_distance",None), ("same_key",True), ("same_key_answer",True)):
        monkeypatch.setattr(dedupe,name,lambda *a,_v=result:_v)
    got,_=dedupe.pass_0b(rows,0.9,0.9,3)
    assert [(x["kept"],x["held"]) for x in got]==[("q001","q002")]


def test_exact_member_requires_direct_proof_to_new_anchor(monkeypatch):
    rows = [{"question_key": k,"stem_content_norm":"Substantial example text", "options":[1,2,3]}
            for k in ("q014","q063","q231")]
    monkeypatch.setattr(dedupe,"pass_0a",lambda _: [{"held":"q231","kept":"q063","kind":"exact_text"}])
    for name, value in (("stem_similarity",1.0),("option_similarity",1.0),("image_distance",None),
                        ("same_key",True),("same_key_answer",True)):
        monkeypatch.setattr(dedupe,name,lambda *a,_v=value:_v)
    monkeypatch.setattr(dedupe,"site_rule_check",lambda _: ([],[]))
    r=dedupe.dedupe_exam(rows,{},"DEMO")
    assert r["kept_keys"]==["q014"]
    assert all(x["kept"]=="q014" for x in r["duplicates"])
    proof=next(x for x in r["duplicates"] if x["held"]=="q231")
    assert proof["prior_exact"]["kept"]=="q063" and proof["same_key_answer"] is True
    assert r["counts"]["near_duplicate"]==2
