"""Real native dedupe checker and validation-stage routing with synthetic fixtures."""
import importlib.util
import io
import json
import os
from pathlib import Path
import subprocess
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("CERTPASSLY_UPSTREAM") or ROOT / "vendor/certpassly-exam-pipeline").resolve()
EXAM = "SY-001"


def question(n, tail, answer="o1", qtype="inline_dropdown"):
    return {"question_key": f"{EXAM}-q{n:03d}", "type": qtype,
            "learner": {"stem": "Complete the sentence for this fictional scenario.",
                        "interaction": {"cloze": {
                            "segments": [{"text": tail}],
                            "blanks": [{"id": "b1", "options": [
                                {"id": "o1", "text": "private endpoint"},
                                {"id": "o2", "text": "public endpoint"},
                                {"id": "o3", "text": "network group"},
                                {"id": "o4", "text": "public subnet"},
                            ]}],
                        }}},
            "answer": {"answer_key": {"b1": answer}, "reviewer_needed": True}}


def write(path, value):
    path.write_text(json.dumps(value), encoding="utf-8")


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


@pytest.mark.parametrize("case", ["happy", "disabled", "anchor", "different_selection", "invalid_confirm", "wrong_type", "foreign_id"])
def test_late_review_uses_unchanged_native_gate(tmp_path, monkeypatch, case):
    monkeypatch.syspath_prepend(str(RUNTIME / "scripts"))
    monkeypatch.setenv("CERTPASSLY_DEDUPE_SKILL_ROOT", str(ROOT))
    patched = (RUNTIME / "scripts" / "late_dropdown_review.py").is_file()
    if case == "disabled":
        monkeypatch.delenv("CERTPASSLY_LATE_DROPDOWN_REVIEW", raising=False)
    else:
        monkeypatch.setenv("CERTPASSLY_LATE_DROPDOWN_REVIEW", "1")
    spec = importlib.util.spec_from_file_location("isolated_pipeline", RUNTIME / "scripts/run_pipeline.py")
    pipeline = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(pipeline)
    out = tmp_path / "out" / EXAM
    phase_reports = out / "phase-reports"
    phase_reports.mkdir(parents=True)
    site = out / f"{EXAM}.site-format.v2.json"
    held = out / "validate-site-held.json"
    dedupe_report = phase_reports / "dedupe-report.json"
    a = question(1, "The fictional workload uses private network access for a storage endpoint alpha")
    b = question(2, "The fictional workload uses private network access for a storage endpoint beta")
    c = question(9, "Translate a warehouse inventory ledger with totals before noon")
    if case == "wrong_type":
        b["type"] = "multiple_choice"
    if case == "different_selection":
        b["learner"]["interaction"]["cloze"]["blanks"][0]["options"][0]["text"] = "private network endpoint"
    if case == "foreign_id":
        b["question_key"] = "XX-000-q002"
    original = {"exam": {"exam_code": EXAM, "question_count": 3},
                "questions": [a, b, c]}
    raw = {"exam_code": EXAM, "kept_keys": ["q001", "q002", "q009", "q030"],
           "duplicates": []}
    if case == "anchor":
        raw["duplicates"] = [{"kept": "q002", "held": "q031"}]
    prior = [{"id": f"{EXAM}-q030", "reason": "held_validate_site",
              "detail": ["independent earlier validator hold"]}]
    site.write_text(json.dumps(original, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    write(dedupe_report, raw)
    original_bytes, raw_bytes = site.read_bytes(), dedupe_report.read_bytes()
    checks = []
    def check(argv, _log, label):
        if "validate_question_v2.py" in label:
            write(held, prior)
            return 0
        rc = subprocess.run(argv, capture_output=True).returncode
        checks.append(rc)
        if case == "invalid_confirm" and len(checks) > 1:
            return 1
        return rc
    monkeypatch.setattr(pipeline, "_run_check", check)
    monkeypatch.setattr(pipeline, "_resolve_site_schema", lambda *_: "synthetic")
    monkeypatch.setattr(pipeline, "find_site_validator", lambda: None)
    pipeline.paths.set_root(str(tmp_path))
    pipeline.stage_validate_site(SimpleNamespace(), io.StringIO(), EXAM)
    result = read(out / "validate-site.json")
    assert checks[0] == 1 and dedupe_report.read_bytes() == raw_bytes
    if patched and case == "happy":
        assert checks == [1, 0] and result["pass"]
        assert read(site) == {"exam": {"exam_code": EXAM, "question_count": 2},
                              "questions": [a, c]}
        assert read(held)[0] == prior[0]
        assert result["held"] == read(held)
        assert read(held)[1]["id"] == f"{EXAM}-q002"
        assert "near_duplicate_inline_dropdown_review" in read(held)[1]["detail"][0]
    else:
        assert not result["pass"] and site.read_bytes() == original_bytes
        assert read(held) == prior and result["held"] == prior
