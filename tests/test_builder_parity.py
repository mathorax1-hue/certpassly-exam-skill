"""Harness exit propagation and canonical document gates, entirely synthetic."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import builder_parity
from canonical_package import canonical_site
from promote_ready_exam import exportable
from verify_site_schemas import check


def test_harness_records_every_code(monkeypatch, capsys):
    codes = iter([0, 5, -9, 1])
    monkeypatch.setattr(builder_parity.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=next(codes)))
    assert builder_parity.main() == 1
    rows = [json.loads(s) for s in capsys.readouterr().out.splitlines()]
    assert [r["exit_code"] for r in rows] == [0, 5, -9, 1]
    assert all(r["command"][1:3] == ["-m", "pytest"] for r in rows)


@pytest.fixture
def doc():
    return dict(exam=dict(exam_code="SYN", vendor="Fixture", certification="Demo", name="Demo"),
                questions=[dict(type="choice", question_key="q1", version=1, domain="Basics")])


@pytest.mark.parametrize("key", ["unknown", "pdf-review-1", "q:1", "", None])
def test_bad_key(doc, key):
    doc["questions"][0]["question_key"] = key
    assert not canonical_site(doc)


def test_export(doc, tmp_path):
    schema = tmp_path / "schema.json"
    schema.write_text("{}")
    (tmp_path / "choice.json").write_text('{"type":"object"}')
    site = tmp_path / "site.json"
    site.write_text(json.dumps(doc))
    assert check(site, schema, tmp_path)["status"] == "passed"
    doc["questions"].append(dict(doc["questions"][0], version=2))
    site.write_text(json.dumps(doc))
    assert check(site, schema, tmp_path)["status"] == "failed"
    assert not exportable(site.read_bytes(), "SYN")


def test_hold_before_destination(doc):
    doc["exam"]["name"] = "Certified Kubernetes Administrator"
    assert not exportable(json.dumps(doc).encode(), "SYN")
