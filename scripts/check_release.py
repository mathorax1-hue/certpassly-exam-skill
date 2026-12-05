#!/usr/bin/env python3
"""One release check that runs all gates before anything is marked publish_ready.

Runs scripts/check_site_gates.py (G1 to G122 and OWN-1 to OWN-4) over
the built files for one exam and writes a release report
(release-report.json and release-report.md) with one row per gate:
gate id, status (pass, fail, hold, handoff, not_used, uncertain),
the item id when it fails, and the reason.

publish_ready in the release report is true only when every builder
gate passes, no retired or held item is in the set, EXAM-001 to
EXAM-004 are closed, exam_v2 is on, and every handoff item is listed
with its owner and status. While EXAM-001 to EXAM-004 are open or
exam_v2 is off, publish_ready stays false (gate G121) and the report
says so plainly. A handoff item is not a failure: it is listed with
its owner (owner or Head team) and the release report stays open
until the owner or Head team confirms it. A gate with status
uncertain also blocks publish_ready: an unchecked rule is not a
passed rule.

The release check never publishes anything and never writes to the
site. It only reports.

Inputs: either an assembled inputs JSON (--inputs, the same shape
scripts/check_site_gates.py takes) or a run folder plus an exam
folder (--run-dir and --exam-dir), from which the inputs are
assembled from the conventional paths (Template v1 file, v2 site
file, facts, domains, weights, workbook, page copy, media manifest,
exam_facts payload, review hashes). Anything not found is left
missing, and its gates return uncertain; nothing is guessed.

Site flags (--site-flags JSON) default to the current site truth:
exam_v2 off, faithful_layouts off, EXAM-001 to EXAM-004 open. Pass
a flags file when the site truth changes; the report records the
flags it used.

Standard library only. No question text, no answer keys, no secrets.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import check_no_retired
import check_site_gates

DEFAULT_SITE_FLAGS = {
    "exam_v2": False,
    "faithful_layouts": False,
    "defects_open": ["EXAM-001", "EXAM-002", "EXAM-003", "EXAM-004"],
}


def _load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _first_file(directory: Path, patterns: list[str]) -> Path | None:
    if not directory.is_dir():
        return None
    for pattern in patterns:
        matches = sorted(directory.glob(pattern))
        if matches:
            return matches[0]
    return None


def assemble_inputs(exam_code: str, exam_dir: Path | None,
                    run_dir: Path | None,
                    site_flags: dict) -> dict:
    """Assemble gate inputs from the conventional exam and run paths."""
    inputs: dict = {
        "exam_code": exam_code,
        "site_flags": dict(site_flags),
        "scan_paths": [],
    }
    if exam_dir is not None and exam_dir.is_dir():
        facts = _load_json(exam_dir / "research" / "facts.json")
        if isinstance(facts, dict):
            inputs["facts"] = facts.get("facts") or []
        domains = _load_json(exam_dir / "research" / "domains.json")
        if isinstance(domains, dict):
            inputs["domains"] = domains.get("domains") \
                or domains.get("sections") or []
            version = domains.get("version")
            if isinstance(version, dict):
                inputs["version"] = version
        status = _load_json(exam_dir / "status.json")
        if isinstance(status, dict):
            exam = inputs.setdefault("exam", {})
            exam["status"] = status.get("status")
        page_copy = _load_json(exam_dir / "pages" / "page-copy.json")
        if isinstance(page_copy, dict):
            inputs["page_copy"] = page_copy
        inputs["scan_paths"].append(str(exam_dir))
    if run_dir is not None and run_dir.is_dir():
        v2_path = _first_file(run_dir, ["*.site-format.v2.json"])
        v2 = _load_json(v2_path) if v2_path else None
        if isinstance(v2, dict):
            inputs["v2"] = v2
            exam_block = v2.get("exam") or {}
            if isinstance(exam_block, dict):
                exam = inputs.setdefault("exam", {})
                exam.setdefault("code", exam_block.get("exam_code"))
                exam.setdefault("name", exam_block.get("name"))
                exam.setdefault("vendor", exam_block.get("vendor"))
                exam.setdefault("certification",
                              exam_block.get("certification"))
            counts = inputs.setdefault("counts", {})
            counts["published_questions"] = len(v2.get("questions") or [])
        template_path = _first_file(run_dir, ["*.template-v1.json"])
        template = _load_json(template_path) if template_path else None
        if isinstance(template, dict):
            inputs["template_v1"] = template
            sections = template.get("sections") or []
            if sections and "domains" not in inputs:
                inputs["domains"] = sections
            version = template.get("version") or {}
            if isinstance(version, dict) and version:
                inputs.setdefault("version", version)
        left_out = _first_file(run_dir, ["*.template-v1.left-out.json"])
        left_out_data = _load_json(left_out) if left_out else None
        if isinstance(left_out_data, dict):
            inputs["template_blocked"] = \
                left_out_data.get("status") == "blocked"
        publish_ready = _first_file(
            run_dir, ["publish-ready.json", "check-publish-ready.json"])
        ready_data = _load_json(publish_ready) if publish_ready else None
        if isinstance(ready_data, dict):
            counts = inputs.setdefault("counts", {})
            counts.setdefault(
                "published_questions",
                ready_data.get("ready_count",
                               ready_data.get("exported_count")))
        workbook_manifest = run_dir / "manifest.json"
        workbook = _load_json(workbook_manifest) \
            if workbook_manifest.is_file() else None
        if isinstance(workbook, dict):
            sheets: dict = {}
            for name in workbook.get("sheets") or {}:
                csv_path = run_dir / f"{name}.csv"
                headers = None
                if csv_path.is_file():
                    import csv
                    try:
                        with csv_path.open(newline="",
                                           encoding="utf-8") as handle:
                            headers = next(csv.reader(handle), None)
                    except (OSError, csv.Error):
                        headers = None
                sheets[name] = {"headers": headers}
            workbook["sheets"] = sheets
            inputs["workbook"] = workbook
        inputs["scan_paths"].append(str(run_dir))
    return inputs


def compute_verdict(report: dict, retired_in_set: list,
                    site_flags: dict) -> dict:
    """Decide publish_ready and list every blocker, honestly."""
    gates = report["gates"]
    blockers: list[str] = []
    for gate in gates:
        if gate["status"] == "fail":
            blockers.append(f"{gate['gate']} failed: {gate['reason']}")
        elif gate["status"] == "hold":
            blockers.append(f"{gate['gate']} holds {gate['item'] or ''}: "
                            f"{gate['reason']}")
        elif gate["status"] == "uncertain":
            blockers.append(f"{gate['gate']} uncertain: {gate['reason']}")
    if retired_in_set:
        blockers.append("retired items in the push set: "
                        + ", ".join(retired_in_set[:5]))
    defects = site_flags.get("defects_open") or []
    open_defects = [d for d in check_site_gates.load_config()[
        "site_defects"] if d in defects]
    if open_defects:
        blockers.append("blocked_by_site: "
                        + ", ".join(open_defects) + " are open")
    if not site_flags.get("exam_v2"):
        blockers.append("blocked_by_site: exam_v2 is off")
    handoffs = [gate for gate in gates if gate["status"] == "handoff"]
    publish_ready = not blockers
    return {
        "publish_ready": publish_ready,
        "blockers": blockers,
        "handoff_count": len(handoffs),
        "handoffs": [
            {"gate": gate["gate"], "owner": gate.get("owner", "Head team"),
             "reason": gate["reason"]} for gate in handoffs
        ],
    }


def render_markdown(report: dict, verdict: dict) -> str:
    lines = [
        f"# Release report: {report['exam_code']}",
        "",
        f"publish_ready: {'true' if verdict['publish_ready'] else 'false'}",
        "",
    ]
    if verdict["blockers"]:
        lines.append("## Blockers")
        lines.append("")
        for blocker in verdict["blockers"]:
            lines.append(f"- {blocker}")
        lines.append("")
    if verdict["handoffs"]:
        lines.append("## Handoff items (owner or Head team steps)")
        lines.append("")
        for handoff in verdict["handoffs"]:
            lines.append(f"- {handoff['gate']} ({handoff['owner']}): "
                         f"{handoff['reason']}")
        lines.append("")
    lines.append("## Gates")
    lines.append("")
    lines.append("| gate | family | status | item | reason |")
    lines.append("| --- | --- | --- | --- | --- |")
    for gate in report["gates"]:
        reason = gate["reason"].replace("|", "/").replace("\n", " ")
        lines.append(f"| {gate['gate']} | {gate['family']} | "
                     f"{gate['status']} | {gate['item']} | {reason} |")
    lines.append("")
    return "\n".join(lines)


def run_release_check(exam_code: str, inputs: dict,
                      output_dir: Path,
                      run_id: str = "") -> dict:
    """Run every gate, sweep the push set for retired items, and write
    the release report. Returns the report dict."""
    cfg = check_site_gates.load_config()
    report = check_site_gates.check_all(inputs, cfg)
    scan_paths = inputs.get("scan_paths") or []
    retired_ids: set[str] = set()
    retired_file = inputs.get("retired_file")
    change_report = inputs.get("change_report")
    if retired_file or change_report:
        retired_ids = check_no_retired.retired_ids(
            Path(retired_file) if retired_file else None,
            Path(change_report) if change_report else None,
            exam_code)
    push_files: list[str] = []
    for path in scan_paths:
        found = Path(path)
        if found.is_file():
            push_files.append(str(found))
        elif found.is_dir():
            push_files.extend(str(child) for child in sorted(
                found.rglob("*")) if child.is_file()
                and child.suffix in (".json", ".csv", ".md"))
    retired_in_set = sorted(
        check_no_retired.check_push_set(push_files, retired_ids,
                                        exam_code))
    inputs["retired_in_set"] = retired_in_set
    report = check_site_gates.check_all(inputs, cfg)
    # G68 to G74 (bulk CSV, ZIP package) are not used by the builder:
    # the release check records them as not_used, whatever the
    # engine said about a supplied bulk or ZIP input.
    for gate_row in report["gates"]:
        if gate_row["gate"] in ("G68", "G69", "G70", "G71", "G72",
                                "G73", "G74"):
            gate_row["status"] = "not_used"
            gate_row["reason"] = ("bulk CSV and ZIP package import are "
                                  "not used by the builder")
    report["counts"] = {}
    for gate_row in report["gates"]:
        status = gate_row["status"]
        report["counts"][status] = report["counts"].get(status, 0) + 1
    site_flags = inputs.get("site_flags") or dict(DEFAULT_SITE_FLAGS)
    verdict = compute_verdict(report, retired_in_set, site_flags)
    full = {
        "schema_version": 1,
        "exam_code": exam_code,
        "run_id": run_id,
        "gate_count": report["gate_count"],
        "counts": report["counts"],
        "site_flags": site_flags,
        "publish_ready": verdict["publish_ready"],
        "blockers": verdict["blockers"],
        "handoffs": verdict["handoffs"],
        "gates": report["gates"],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "release-report.json").write_text(
        json.dumps(full, indent=2) + "\n", encoding="utf-8")
    (output_dir / "release-report.md").write_text(
        render_markdown(full, verdict), encoding="utf-8")
    return full


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--run-id", default="")
    ap.add_argument("--run-dir", type=Path, default=None)
    ap.add_argument("--exam-dir", type=Path, default=None)
    ap.add_argument("--inputs", type=Path, default=None,
                    help="assembled gate inputs JSON (wins over "
                    "--run-dir/--exam-dir assembly)")
    ap.add_argument("--output-dir", type=Path, required=True)
    ap.add_argument("--site-flags", type=Path, default=None,
                    help="JSON file with exam_v2, faithful_layouts "
                    "and defects_open (default: exam_v2 off, "
                    "EXAM-001 to EXAM-004 open)")
    ap.add_argument("--kit-schema", type=Path, default=None,
                    help="real exam.schema.json from the site kit "
                    "(read only, never copied into the skill repo)")
    ap.add_argument("--contract", type=Path, default=None,
                    help="real STAGING_IMPORT_CONTRACT.json from the "
                    "site repo (read only)")
    ap.add_argument("--publication-hold", type=Path, default=None,
                    help="PUBLICATION-HOLD.json from the site repo "
                    "(read only)")
    ap.add_argument("--retired-file", type=Path, default=None)
    ap.add_argument("--change-report", type=Path, default=None)
    args = ap.parse_args(argv)

    site_flags = dict(DEFAULT_SITE_FLAGS)
    if args.site_flags is not None:
        flags = _load_json(args.site_flags)
        if not isinstance(flags, dict):
            print("ERROR: site flags file is not a JSON object",
                  file=sys.stderr)
            return 2
        site_flags.update(flags)

    if args.inputs is not None:
        inputs = _load_json(args.inputs)
        if not isinstance(inputs, dict):
            print("ERROR: inputs file is not a JSON object",
                  file=sys.stderr)
            return 2
    else:
        inputs = assemble_inputs(args.exam, args.exam_dir,
                                 args.run_dir, site_flags)
    inputs.setdefault("exam_code", args.exam)
    inputs.setdefault("site_flags", site_flags)
    if args.kit_schema is not None:
        kit = _load_json(args.kit_schema)
        if kit is not None:
            inputs["kit_schema"] = kit
    if args.contract is not None:
        contract = _load_json(args.contract)
        if contract is not None:
            inputs["contract"] = contract
            inputs["contract_available"] = True
        else:
            inputs["contract_available"] = False
    if args.publication_hold is not None:
        hold = _load_json(args.publication_hold)
        if hold is not None:
            inputs["publication_hold"] = hold
    if args.retired_file is not None:
        inputs["retired_file"] = str(args.retired_file)
    if args.change_report is not None:
        inputs["change_report"] = str(args.change_report)
    if args.run_dir is not None:
        inputs.setdefault("scan_paths", []).append(str(args.run_dir))
    if args.exam_dir is not None:
        inputs.setdefault("scan_paths", []).append(str(args.exam_dir))

    report = run_release_check(args.exam, inputs, args.output_dir,
                               args.run_id)
    print(json.dumps({
        "exam_code": report["exam_code"],
        "gate_count": report["gate_count"],
        "counts": report["counts"],
        "publish_ready": report["publish_ready"],
        "blocker_count": len(report["blockers"]),
        "handoff_count": len(report["handoffs"]),
        "output_dir": str(args.output_dir),
    }))
    failed = [g for g in report["gates"] if g["status"] == "fail"]
    if failed:
        print("FAIL: hard gate failed: "
              + ", ".join(g["gate"] for g in failed), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
