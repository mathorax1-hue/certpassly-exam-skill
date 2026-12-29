"""Synthetic adversarial checks for the exact current issuer numbered-outline profile."""
from datetime import date, datetime, timezone
import hashlib
import json
from pathlib import Path
import socket
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import official_snapshots as osnap
import vendor_syllabus as vs

P = vs.PROFILES["isc2"]["qualified_numbered_html"]
CURRENT = date(2026, 12, 29)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network is forbidden")
    monkeypatch.setattr(socket.socket, "connect", blocked)


def fixture():
    parts = [f"<html><body><p>{P['effective_marker']}</p><h1>{P['h1']}</h1>",
             f"<p>{P['future_marker']}</p><p>{P['official_title']}</p>",
             f"<h2>{P['weights_heading']}</h2><table>",
             "<thead><tr><td>Domains</td><td>Average Weight</td></tr></thead><tbody>"]
    for i,(name,w,n) in enumerate(P["domains"],1):
        parts.append(f"<tr><td>{i}. {name}</td><td>{w}%</td></tr>")
    parts.append("</tbody><tfoot><tr><td>Total</td><td>100%</td></tr></tfoot></table><h2>Domains</h2>")
    for i,(name,w,n) in enumerate(P["domains"],1):
        parts.append(f"<button>Domain {i}: {name}</button>")
        for j in range(1,n+1):
            parts.append(f"<h2>{i}.{j} - Synthetic objective {i}-{j}</h2><ul><li>Illustrative subtask</li></ul>")
    parts.extend([f"<h2>{P['end_heading']}</h2>", "<button>Domain 1: Security and Risk Management</button>",
                  "<p>Supplementary guidance deliberately not a numbered objective.</p></body></html>"])
    return "".join(parts)


def parse(text, **kwargs):
    return vs.snapshot_domains(text.encode(), "text/html", "isc2", P["official_title"], current=kwargs.get("current",CURRENT))


def test_complete_current_outline_and_no_later_commentary():
    rows = parse(fixture())
    assert [r["name"] for r in rows] == [x[0] for x in P["domains"]]
    assert [r["weight"] for r in rows] == [16,10,13,13,13,12,13,10]
    assert [len(r["objectives"]) for r in rows] == [12,6,10,3,6,5,15,5]
    assert sum(len(r["objectives"]) for r in rows) == 62
    assert all("Synthetic objective" in o for r in rows for o in r["objectives"])
    assert all(r["weight_min"] == r["weight_max"] == r["weight"] for r in rows)


@pytest.mark.parametrize("mutator", [
    lambda s:s.replace(P["effective_marker"],"Effective Date: April 15, 2027"),
    lambda s:s.replace(P["future_marker"],"Other notice"),
    lambda s:s.replace(P["h1"],"Unrelated exam outline"),
    lambda s:s.replace(P["weights_heading"],"Other weights"),
    lambda s:s.replace("<td>16%</td>","<td>15%</td>",1),
    lambda s:s.replace("<td>10%</td>","<td>11%</td>",1),
    lambda s:s.replace("<td>16%</td>","<td>15%</td>",1).replace("<td>10%</td>","<td>11%</td>",1),
    lambda s:s.replace("<td>100%</td>","<td>99%</td>"),
    lambda s:s.replace("1. Security and Risk Management</td>","2. Security and Risk Management</td>",1),
    lambda s:s.replace("Domain 4: Communication and Network Security","Domain 5: Communication and Network Security",1),
    lambda s:s.replace("Domain 5: Identity and Access Management (IAM)","Domain 5: Identity and Access Management",1),
    lambda s:s.replace("<h2>1.2 - Synthetic objective 1-2</h2>","<h2>1.1 - Synthetic objective 1-2</h2>"),
    lambda s:s.replace("<h2>2.1 - Synthetic objective 2-1</h2>","<h2>3.1 - Synthetic objective 2-1</h2>"),
    lambda s:s.replace("<h2>8.5 - Synthetic objective 8-5</h2>",""),
    lambda s:s.replace("<h2>8.5 - Synthetic objective 8-5</h2>","<h2>8.5 - Synthetic objective 8-5</h2><h2>8.6 - Added objective</h2>"),
    lambda s:s.replace(P["end_heading"],"Unrecognized commentary boundary"),
    lambda s:s.replace("<h2>Domains</h2>","<h2>Domains</h2><h2>Domains</h2>"),
    lambda s:s.replace("<button>Domain 1: Security and Risk Management</button>","<button>Domain 1: Security and Risk Management</button><p>Effective Date: April 15, 2027</p>",1),
    lambda s:s.replace("<button>Domain 1: Security and Risk Management</button>","<button>Domain 1: Security and Risk Management</button><p>Unexpected unlabeled heading</p>",1),
])
def test_malformed_current_outline_fails_closed(mutator):
    with pytest.raises(ValueError,match="qualified numbered outline"):
        parse(mutator(fixture()))


@pytest.mark.parametrize("when",[date(2024,4,14),date(2027,4,15),date(2027,12,1)])
def test_outside_effective_period_rejected(when):
    with pytest.raises(ValueError,match="outside its effective period"):
        parse(fixture(),current=when)


def test_mismatched_title_does_not_fall_back():
    with pytest.raises(ValueError,match="identity mismatch"):
        vs.snapshot_domains(fixture().encode(),"text/html","isc2","Unrelated title",current=CURRENT)


def manifest(tmp_path, **changes):
    blob=fixture().encode()
    (tmp_path/"source.html").write_bytes(blob)
    row={"exam_code":"CISSP-ORIGINAL-20261230","official_code":P["official_code"],
         "official_title":P["official_title"],"vendor":"isc2","url":P["official_url"],
         "final_url":P["official_url"],"path":"source.html","sha256":hashlib.sha256(blob).hexdigest(),
         "content_type":"text/html","captured_at":"2026-12-28T00:00:00+00:00",
         "collector":"Synthetic test fixture"}
    row.update(changes)
    return row


@pytest.mark.parametrize("changes,match",[
    ({"official_code":"OTHER"},"identity mismatch"),
    ({"url":"https://www.isc2.org/wrong-path"},"URL mismatch"),
    ({"final_url":"https://isc2.org/wrong-path"},"URL mismatch"),
    ({"url":"https://other.example/current"},"official"),
])
def test_native_manifest_identity_host_path(tmp_path,changes,match):
    with pytest.raises(ValueError,match=match):
        osnap.validate_entry(manifest(tmp_path,**changes),tmp_path,current=datetime(2026,12,29,tzinfo=timezone.utc))

def test_native_valid_entry_and_exact_objective_quotes(tmp_path):
    blob,_,rows=osnap.validate_entry(manifest(tmp_path),tmp_path,current=datetime(2026,12,29,tzinfo=timezone.utc))
    assert len(rows)==8 and sum(len(row["objectives"]) for row in rows)==62
    assert [row["quote"] for row in rows]==[f"{i}. {n} {w}%" for i,(n,w,_) in enumerate(P["domains"],1)]
