"""Review-only regression for the numbered Tableau Architect HTML outline.

Synthetic objective labels deliberately avoid copying actual issuer task text.
The separate actual-capture replay is recorded in the review evidence, not
committed as a test fixture.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import official_snapshots as osnap
import vendor_syllabus as vs

TITLE = "Salesforce Certified Tableau Architect"
URL = "https://help.salesforce.com/s/articleView?id=005298985&type=1"
GROUPS = (
    ("Design a Tableau Infrastructure", 22, 33),
    ("Deploy Tableau Server", 37, 47),
    ("Monitor and Maintain a Tableau Deployment", 41, 36),
)


def fixture(have_end=False):
    items = [
        f"<h1>{TITLE} Exam Guide</h1>", "<h2>About the Exam</h2>",
        "<p>Product Version: Currently testing on 2024.2</p>",
        "<h2>Exam Outline</h2>",
        "<p>As a reference, this exam guide includes test domains, coverage percentages, and objectives only. The following table lists the main content domains and their weightings.</p>",
        "<p>Domain Objectives</p>",
        "<p>Note: This is not a comprehensive listing of the content on this exam.</p>",
    ]
    expected = []
    for i, (name, weight, count) in enumerate(GROUPS, 1):
        items.append(f"<p><strong>{name}: {weight}%</strong></p>")
        objs = []
        for j in range(1, count + 1):
            ordinal = f"{i}.1" if j == 1 else f"{i}.1.{j-1}"
            text = f"Synthetic domain {i} objective {j}"
            items.append(f"<ul><li>{ordinal} {text}</li></ul>")
            objs.append(text)
        expected.append((name, weight, objs))
    if have_end:
        items.extend(["<h2>Recommended Training and Resources</h2>",
                      "<p>Unrelated training advertisement</p>"])
    return "\n".join(items).encode(), expected


def projection(rows):
    return [(r["name"], r["weight"], r["objectives"]) for r in rows]


def manifest(tmp, blob):
    p = tmp / "issuer.html"
    p.write_bytes(blob)
    m = {
        "schema": "official-snapshots-v1",
        "snapshots": [{
            "exam_code": "TABLEAU-ARCHITECT-ORIGINAL",
            "vendor": "salesforce",
            "official_title": TITLE,
            "official_code": TITLE,
            "url": URL,
            "final_url": URL,
            "path": p.name,
            "sha256": hashlib.sha256(blob).hexdigest(),
            "content_type": "text/html",
            "captured_at": datetime.now(timezone.utc).isoformat(),
            "collector": "synthetic regression only; no issuer capture claimed",
        }],
    }
    dest = tmp / "manifest.json"
    dest.write_text(json.dumps(m))
    return dest


@pytest.mark.parametrize("have_end", [False, True])
def test_all_ordered_objectives_across_native_paths(tmp_path, have_end):
    blob, expected = fixture(have_end)
    assert len(osnap.parse_domains(osnap.text_of(blob, "text/html"))[1]["objectives"]) == 40
    assert projection(vs.snapshot_domains(blob, "text/html", "salesforce", TITLE)) == expected
    assert projection(vs.extract(blob, "text/html", "salesforce", TITLE)["domains"]) == expected
    store = tmp_path / "store"
    result = osnap.ingest(manifest(tmp_path, blob), store)
    code = "TABLEAU-ARCHITECT-ORIGINAL"
    assert projection(result["exams"][code]["domains"]) == expected
    assert projection(osnap.verify_store(store, code)["domains"]) == expected
    assert projection(vs.from_store(store, code)["domains"]) == expected


@pytest.mark.parametrize("old,new", [
    (b"Product Version: Currently testing on 2024.2", b"Product Version: Currently testing on 2025.1"),
    (b"<h1>Salesforce Certified Tableau Architect Exam Guide</h1>", b"<h1>Salesforce Certified Tableau Analyst Exam Guide</h1>"),
    (b"Deploy Tableau Server: 37%", b"Deploy Tableau Server: 36%"),
    (b"2.1.46 Synthetic domain 2 objective 47", b"2.1.45 Synthetic domain 2 objective 47"),
    (b"<ul><li>2.1.46 Synthetic domain 2 objective 47</li></ul>", b""),
    (b"2.1.40 Synthetic domain 2 objective 41", b"3.1.40 Synthetic domain 2 objective 41"),
    (b"2.1.40 Synthetic domain 2 objective 41", b"2.1.41.1 Synthetic domain 2 objective 41"),
    (b"2.1.40 Synthetic domain 2 objective 41", b"2.1.41 Synthetic domain 2 objective 41"),
    (b"<ul><li>2.1.46 Synthetic domain 2 objective 47</li></ul>",
     b"<ul><li>2.1.46 Synthetic domain 2 objective 47</li></ul><ul><li>2.1.47 Unapproved extra objective</li></ul>"),
    (b"2.1.46 Synthetic domain 2 objective 47", b"Unknown unnumbered content"),
    (b"<h2>Exam Outline</h2>", b"<h2>Exam Outline</h2><h2>Exam Outline</h2>"),
    (b"Domain Objectives", b"Unknown syllabus prelude"),
])
def test_tableau_scope_rejects_missing_or_ambiguous_lines(tmp_path, old, new):
    blob, _ = fixture()
    assert old in blob
    bad = blob.replace(old, new, 1)
    with pytest.raises(ValueError, match="Tableau Architect"):
        vs.snapshot_domains(bad, "text/html", "salesforce", TITLE)
    with pytest.raises(ValueError, match="Tableau Architect|official exam title"):
        osnap.ingest(manifest(tmp_path, bad), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_other_salesforce_scope_keeps_existing_generic_parser():
    blob = b"<h1>Other Salesforce Credential</h1><h2>Exam Outline</h2><p>Domain A: 60%</p><ul><li>Other objective</li></ul><p>Domain B: 40%</p><ul><li>Other objective two</li></ul>"
    expected = osnap.parse_domains(osnap.text_of(blob, "text/html"))
    assert vs.snapshot_domains(blob, "text/html", "salesforce", "Other Salesforce Credential") == expected
