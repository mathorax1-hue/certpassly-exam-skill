"""Real runtime entrypoint tests for checkpoint-only OCR and per-question holds."""
import copy
import json
import os
from pathlib import Path
import subprocess
import zipfile

import pytest

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = Path(os.environ.get("CERTPASSLY_UPSTREAM") or ROOT / "vendor/certpassly-exam-pipeline").resolve()
SCRIPTS = RUNTIME / "scripts"
HEADER = b"level\tpage_num\tblock_num\tpar_num\tline_num\tword_num\tleft\ttop\twidth\theight\tconf\ttext\n"
GOOD = HEADER + b"5\t1\t1\t1\t1\t1\t12\t10\t24\t8\t99.000000\tSynthetic\n"


@pytest.fixture
def tools(monkeypatch):
    if not (SCRIPTS / "vision_util.py").is_file():
        pytest.skip("no patched pinned runtime available")
    monkeypatch.syspath_prepend(str(SCRIPTS))
    import exact_ocr_tsv_cache
    import vision_util
    import build_technical_export
    import package_guard

    return exact_ocr_tsv_cache, vision_util, build_technical_export, package_guard


def test_exact_ocr_replays_and_changes_with_source_or_pixels(tools, tmp_path, monkeypatch):
    cache, vision, _, _ = tools
    private = tmp_path / "cache"
    private.mkdir(mode=0o700)
    monkeypatch.setenv("CERTPASSLY_OCR_TSV_CACHE", str(private))
    monkeypatch.setenv("CERTPASSLY_OCR_SOURCE_SHA256", "a" * 64)
    monkeypatch.setattr(cache, "_engine", lambda *a: {"binary": "test", "config": "test"})
    args = ["/synthetic/tesseract", "stdin", "-", "--psm", "3", "tsv"]
    calls = []
    def run(args, **kwargs):
        calls.append(bytes(kwargs["input"]))
        return subprocess.CompletedProcess(args, 0, GOOD, None)
    monkeypatch.setattr(cache.subprocess, "run", run)
    call = lambda raw: cache.run_stdin_tsv(args, memoryview(raw), 5, vision._read_tesseract_rows)
    assert call(b"fixture-one").stdout == GOOD
    assert call(b"fixture-one").stdout == GOOD
    assert calls == [b"fixture-one"]
    assert call(b"fixture-two").stdout == GOOD
    monkeypatch.setenv("CERTPASSLY_OCR_SOURCE_SHA256", "b" * 64)
    assert call(b"fixture-one").stdout == GOOD
    assert len(calls) == 3
    assert len(list(private.glob("*.json"))) == 3
    for file in private.glob("*.json"):
        assert file.stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("state", ["absent", "public-folder", "failed-engine", "invalid-tsv"])
def test_invalid_or_insecure_ocr_is_never_checkpointed(tools, tmp_path, monkeypatch, state):
    cache, vision, _, _ = tools
    private = tmp_path / "cache"
    private.mkdir(mode=0o700)
    monkeypatch.delenv("CERTPASSLY_OCR_TSV_CACHE", raising=False)
    if state != "absent":
        monkeypatch.setenv("CERTPASSLY_OCR_TSV_CACHE", str(private))
    if state == "public-folder":
        private.chmod(0o755)
    monkeypatch.setenv("CERTPASSLY_OCR_SOURCE_SHA256", "a" * 64)
    monkeypatch.setattr(cache, "_engine", lambda *a: {"binary": "test"})
    args = ["/synthetic/tesseract", "stdin", "-", "--psm", "3", "tsv"]
    result = subprocess.CompletedProcess(args, 17 if state == "failed-engine" else 0,
                                         b"broken" if state == "invalid-tsv" else GOOD, None)
    monkeypatch.setattr(cache.subprocess, "run", lambda *a, **kw: result)
    assert cache.run_stdin_tsv(args, memoryview(b"fixture"), 5, vision._read_tesseract_rows) is result
    assert not list(private.iterdir())


@pytest.mark.parametrize("stem,expected", [("clean fixture", False), ("demo@example.invalid", True), ("\n@config.isReady", False)])
def test_question_hold_matches_final_json_scan_without_mutating_question(tools, tmp_path, stem, expected):
    _, _, export, scanner = tools
    settings = {"policy": {"contact_patterns": {"email": r"[\w.+-]+@[\w.-]+\.[A-Za-z]+"}}}
    question = {"type": "multiple_choice", "learner": {"stem": stem}}
    copy_before = copy.deepcopy(question)
    hold = export._package_text_hold(question, "SY-001-q001", scanner.rules(settings))
    assert hold == ({"question_key": "SY-001-q001", "type": "multiple_choice",
                     "reason": "package_text_policy_match"} if expected else None)
    assert question == copy_before
    with zipfile.ZipFile(tmp_path / "synthetic.zip", "w") as z:
        z.writestr("site.json", json.dumps({"questions": [question]}))
    assert bool(scanner.scan_zip(tmp_path / "synthetic.zip", settings)["hits"]) == expected
