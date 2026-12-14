"""Exercise the same fingerprint CLI reached by the runner, using synthetic rows."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

FINGERPRINT = Path(__file__).resolve().parents[1] / "scripts/question_fingerprint.py"


def cli(exam, root):
    run = root / "run"
    raw = root / "raw"
    run.mkdir()
    raw.mkdir()
    result = subprocess.run(
        [sys.executable, str(FINGERPRINT), f"--exam={exam}", "--run-dir", str(run),
         "--raw-dir", str(raw), "--reports-dir", str(run / "phase-reports"),
         "--first-import"],
        capture_output=True, text=True, check=False,
    )
    return result, run, raw


@pytest.mark.parametrize("n", [2, 40, 41, 68, 80])
def test_real_cli_retains_complete_exam_namespace_at_admitted_lengths(n, tmp_path):
    exam = ("TEST-" + "A" * 80)[:n]
    run = tmp_path / "run"
    raw = tmp_path / "raw"
    # Pre-initialize one exported scoped question, then run against the
    # same raw-directory and reports flags used by the coordinator.
    key = f"{exam}-q007"
    question = {
        "question_key": key, "type": "single_choice",
        "learner": {
            "stem": [{"type": "paragraph", "content": [{"text": "Synthetic test stem"}]}],
            "choices": [[{"type": "paragraph", "content": [{"text": b}]}]
                        for b in ("First answer", "Second answer")],
        },
        "answer": {"answer_key": [0]},
    }
    fixture_site = {"questions": [question]}
    run.mkdir()
    raw.mkdir()
    site = run / f"{exam}.site-format.v2.json"
    site.write_text(json.dumps(fixture_site), encoding="utf-8")
    result = subprocess.run(
        [sys.executable, str(FINGERPRINT), "--exam", exam, "--run-dir", str(run),
         "--raw-dir", str(raw), "--reports-dir", str(run / "phase-reports"),
         "--first-import"],
        capture_output=True, text=True, check=False,
    )
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout)["exam_code"] == exam
    for root in (run, raw):
        index = json.loads((root / "questions-index.json").read_text(encoding="utf-8"))
        assert index["exam_code"] == exam
        assert [q["question_id"] for q in index["questions"]] == [key]
    assert json.loads(site.read_text(encoding="utf-8"))["questions"] == [question]


@pytest.mark.parametrize("exam", [
    "", "A", "A" * 81, "../TEST", "AA/BB", "AA\\BB", "-ABC", "ÄBC", "ABC\n", "A B",
])
def test_real_cli_rejects_bad_raw_identifiers_before_writing(exam, tmp_path):
    result, run, raw = cli(exam, tmp_path)
    assert result.returncode == 1
    assert result.stderr.strip() == "Invalid exam code"
    assert list(run.iterdir()) == []
    assert list(raw.iterdir()) == []
