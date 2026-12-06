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

t436u (ORDER-027): a flagged ready item is not a gate hold. The
release check reads the ready-flags sidecar
(exams/<CODE>/review/ready-flags-<CODE>.json) when it can find it:
a gate with status hold or uncertain that names a flagged item
does not block publish_ready; the item is listed under
flagged_items with its flag, reason and confidence instead. The
report counts flagged ready items separately from clean ready
items, and a flagged item is never counted as clean and never
counted as held. A missing sidecar, or a sidecar that does not
name an item, means that item is unflagged: no flag is invented.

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


def _normalize_flag_key(key, exam_code=""):
    """A question key with the exam prefix stripped, for matching."""
    key = str(key or "").strip()
    prefix = (exam_code or "").strip() + "-"
    if prefix and key.startswith(prefix):
        return key[len(prefix):]
    return key


def _clean_flag_entry(entry, exam_code=""):
    """One normalized sidecar entry, or None when it names no flag.

    A malformed entry never invents a flag: no question key, or no
    flag name, means the entry is skipped. A confidence value that
    is not an integer from 0 to 100 is dropped, not guessed.
    """
    if not isinstance(entry, dict):
        return None
    key = str(entry.get("question_key") or "").strip()
    if not key:
        return None
    raw_flags = entry.get("flags")
    flags = []
    if isinstance(raw_flags, list):
        flags = [str(f).strip() for f in raw_flags if str(f).strip()]
    elif isinstance(raw_flags, str) and raw_flags.strip():
        flags = [raw_flags.strip()]
    if not flags:
        return None
    pct = entry.get("confidence_pct")
    if isinstance(pct, bool) or not isinstance(pct, int) \
            or not 0 <= pct <= 100:
        pct = None
    return {
        "question_key": key,
        "flags": flags,
        "flag_reason": str(entry.get("flag_reason") or "").strip(),
        "confidence_pct": pct,
        "confidence_source":
            str(entry.get("confidence_source") or "").strip() or None,
        "reviewer_needed": bool(entry.get("reviewer_needed", True)),
        "answer_status":
            str(entry.get("answer_status") or "").strip() or None,
        # ORDER-028 addendum A1 ruling 1: the official citation
        # travels with the flag. It is a plain string passthrough;
        # an absent citation stays "" and is never invented.
        "citation": str(entry.get("citation") or "").strip(),
    }


def _ready_flags_from_value(data, exam_code=""):
    """{bare question key: flag entry} from a loaded sidecar value.

    Accepts a list of entries, a dict with an "items" list, a
    single entry dict, or a dict keyed by question key. Anything
    else, or an entry that names no flag, yields nothing for it.
    """
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        if isinstance(data.get("items"), list):
            rows = data["items"]
        elif data.get("question_key") and data.get("flags") is not None:
            rows = [data]
        else:
            for key, value in data.items():
                if isinstance(value, dict):
                    row = dict(value)
                    row.setdefault("question_key", key)
                    rows.append(row)
    out = {}
    for row in rows:
        entry = _clean_flag_entry(row, exam_code)
        if entry is None:
            continue
        bare = _normalize_flag_key(entry["question_key"], exam_code)
        out.setdefault(bare, entry)
    return out


def _load_ready_flags_file(path, exam_code=""):
    """{bare question key: flag entry} from one sidecar file, or {}."""
    if not path:
        return {}
    return _ready_flags_from_value(_load_json(Path(path)), exam_code)


def find_ready_flags(exam_code, exam_dir=None, run_dir=None,
                     explicit=None):
    """{bare question key: flag entry} from the ready-flags sidecar.

    The sidecar lives at exams/<CODE>/review/ready-flags-<CODE>.json.
    An explicit path wins, then the exam dir, then the run dir and
    the exam dir above it. A missing sidecar, or one that names no
    usable flag, means no item is flagged: nothing is invented.
    """
    name = "ready-flags-%s.json" % exam_code
    candidates = []
    if explicit:
        candidates.append(Path(explicit))
    for base in (exam_dir, run_dir):
        if base:
            candidates.append(Path(base) / "review" / name)
            candidates.append(Path(base) / name)
    if run_dir:
        candidates.append(Path(run_dir).parent.parent / "review" / name)
    for path in candidates:
        if path.is_file():
            flags = _load_ready_flags_file(path, exam_code)
            if flags:
                return flags
    return {}


def _ready_flags_from_inputs(exam_code, inputs):
    """{bare key: entry} from the assembled inputs, or {}.

    Prefers an inline ready_flags value, then a ready_flags_file
    path, then a sidecar found under any scan path.
    """
    data = inputs.get("ready_flags")
    if data is not None:
        flags = _ready_flags_from_value(data, exam_code)
        if flags:
            return flags
    explicit = inputs.get("ready_flags_file")
    if explicit:
        flags = _load_ready_flags_file(explicit, exam_code)
        if flags:
            return flags
    for raw in inputs.get("scan_paths") or []:
        path = Path(raw)
        if path.is_dir():
            flags = find_ready_flags(exam_code, exam_dir=path,
                                     run_dir=path)
            if flags:
                return flags
    return {}


def _ready_counts(v2, ready_flags, exam_code=""):
    """Flagged vs clean counts for the ready set (the v2 questions).

    flagged_ready counts only sidecar items that are in the v2
    file: a sidecar entry naming a question outside the file is
    not in the ready set, so it is listed under
    flagged_not_in_ready and counted nowhere else. clean_ready is
    every v2 question the sidecar does not name.
    """
    questions = []
    if isinstance(v2, dict) and isinstance(v2.get("questions"), list):
        questions = [q for q in v2["questions"]
                     if isinstance(q, dict)]
    flagged_items = []
    seen: set[str] = set()
    for question in questions:
        bare = _normalize_flag_key(question.get("question_key"),
                                   exam_code)
        entry = ready_flags.get(bare)
        if entry is not None and bare not in seen:
            flagged_items.append(entry)
            seen.add(bare)
    flagged_not_in_ready = [entry for bare, entry in ready_flags.items()
                            if bare not in seen]
    return {
        "flagged_ready": len(flagged_items),
        "clean_ready": len(questions) - len(flagged_items),
        "ready_total": len(questions),
        "flagged_items": flagged_items,
        "flagged_not_in_ready": flagged_not_in_ready,
    }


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
    ready = find_ready_flags(exam_code, exam_dir=exam_dir,
                             run_dir=run_dir)
    if ready:
        inputs["ready_flags"] = ready
    return inputs


def _exported_count(inputs: dict):
    """Questions exported for this exam, or None when unknown.

    The assembled counts carry published_questions; a bare inputs
    dict may carry only the v2 file. Both are read. None means the
    inputs say nothing about the count, so the caller must not
    treat the exam as nothing-yet.
    """
    counts = inputs.get("counts") or {}
    if isinstance(counts, dict):
        value = counts.get("published_questions")
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    v2 = inputs.get("v2")
    if isinstance(v2, dict) and isinstance(v2.get("questions"), list):
        return len(v2["questions"])
    return None


def compute_verdict(report: dict, retired_in_set: list,
                    site_flags: dict, ready_flags: dict | None = None,
                    ready_counts: dict | None = None) -> dict:
    """Decide publish_ready and list every blocker, honestly.

    t436u: a gate with status hold or uncertain that names a
    flagged ready item is not a publish blocker. The item is
    listed under flagged_items with its flag, reason and
    confidence, and the gate ids set aside for it. A gate that
    fails, or a hold or uncertain gate naming an unflagged item,
    still blocks. A flagged item is never reported as unflagged:
    flagged_ready_count and clean_ready_count come from the
    sidecar counts, never from the gate rows.
    """
    gates = report["gates"]
    ready_flags = ready_flags or {}
    exam_code = report.get("exam_code", "")
    blockers: list[str] = []
    flagged_gates: dict[str, list[str]] = {}
    for gate in gates:
        if gate["status"] == "fail":
            blockers.append(f"{gate['gate']} failed: {gate['reason']}")
        elif gate["status"] in ("hold", "uncertain"):
            bare = _normalize_flag_key(gate.get("item"), exam_code)
            if bare and bare in ready_flags:
                flagged_gates.setdefault(bare, []).append(gate["gate"])
            elif gate["status"] == "hold":
                blockers.append(f"{gate['gate']} holds {gate['item'] or ''}: "
                                f"{gate['reason']}")
            else:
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
    flagged_items: list[dict] = []
    seen_flagged: set[str] = set()
    if ready_counts:
        for entry in ready_counts.get("flagged_items") or []:
            bare = _normalize_flag_key(entry.get("question_key"),
                                       exam_code)
            flagged_items.append({**entry,
                                  "gates": flagged_gates.get(bare, [])})
            seen_flagged.add(bare)
    for bare, gate_ids in flagged_gates.items():
        if bare not in seen_flagged:
            flagged_items.append({**ready_flags[bare],
                                  "gates": gate_ids})
            seen_flagged.add(bare)
    return {
        "publish_ready": publish_ready,
        "blockers": blockers,
        "handoff_count": len(handoffs),
        "handoffs": [
            {"gate": gate["gate"], "owner": gate.get("owner", "Head team"),
             "reason": gate["reason"]} for gate in handoffs
        ],
        "flagged_items": flagged_items,
        "flagged_ready_count":
            ready_counts["flagged_ready"] if ready_counts
            else len(flagged_items),
        "clean_ready_count":
            ready_counts["clean_ready"] if ready_counts else None,
    }


def render_markdown(report: dict, verdict: dict) -> str:
    lines = [
        f"# Release report: {report['exam_code']}",
        "",
        f"publish_ready: {'true' if verdict['publish_ready'] else 'false'}",
        f"flagged_ready: {verdict.get('flagged_ready_count')}",
        f"clean_ready: {verdict.get('clean_ready_count')}",
        "",
    ]
    if report.get("nothing_exportable_yet"):
        lines.append("nothing exportable yet: 0 questions exported, "
                     "nothing to release.")
    if verdict.get("flagged_items"):
        lines.append("## Flagged ready items (t436u: ready, not held)")
        lines.append("")
        for item in verdict["flagged_items"]:
            flags = ", ".join(item.get("flags") or [])
            pct = item.get("confidence_pct")
            pct_text = ("%s%%" % pct) if pct is not None else "no confidence"
            gates = item.get("gates") or []
            gate_text = ("; gates set aside: " + ", ".join(gates)) \
                if gates else ""
            lines.append(f"- {item.get('question_key')}: {flags} "
                         f"({pct_text}) {item.get('flag_reason') or ''}"
                         f"{gate_text}")
        lines.append("")
    if report.get("flagged_not_in_ready"):
        lines.append("## Flagged items not in the ready file")
        lines.append("")
        for item in report["flagged_not_in_ready"]:
            lines.append(f"- {item.get('question_key')}: "
                         f"{', '.join(item.get('flags') or [])}")
        lines.append("")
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
    ready_flags = _ready_flags_from_inputs(exam_code, inputs)
    ready_counts = _ready_counts(inputs.get("v2"), ready_flags, exam_code)
    verdict = compute_verdict(report, retired_in_set, site_flags,
                              ready_flags, ready_counts)
    # ORDER-027 item 4: a 0-exported exam has nothing to release,
    # which is a valid state, not an error. The gate rows are kept
    # as measured, but the verdict is nothing-yet (not publish
    # ready, since there is nothing to publish) and the blockers
    # list names only that state, not every gate that cannot pass
    # on an empty set. The flagged fields from compute_verdict are
    # kept (they are empty when nothing is exported).
    exported = _exported_count(inputs)
    nothing_yet = exported == 0
    if nothing_yet:
        verdict["publish_ready"] = False
        verdict["blockers"] = ["nothing_exportable_yet: 0 questions "
                               "exported, nothing to release"]
    full = {
        "schema_version": 1,
        "exam_code": exam_code,
        "run_id": run_id,
        "gate_count": report["gate_count"],
        "counts": report["counts"],
        "site_flags": site_flags,
        "nothing_exportable_yet": nothing_yet,
        "export_status": ("nothing_exportable_yet" if nothing_yet
                          else "exported" if exported is not None
                          else None),
        "publish_ready": verdict["publish_ready"],
        "blockers": verdict["blockers"],
        "handoffs": verdict["handoffs"],
        "flagged_ready": ready_counts["flagged_ready"],
        "clean_ready": ready_counts["clean_ready"],
        "flagged_items": verdict["flagged_items"],
        "flagged_not_in_ready": [
            {"question_key": entry["question_key"],
             "flags": entry["flags"],
             "flag_reason": entry["flag_reason"],
             "confidence_pct": entry["confidence_pct"]}
            for entry in ready_counts["flagged_not_in_ready"]],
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
    ap.add_argument("--ready-flags", type=Path, default=None,
                    help="ready-flags sidecar JSON "
                    "(default: exams/<exam>/review/"
                    "ready-flags-<exam>.json under the exam or run dir)")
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
    if args.ready_flags is not None:
        inputs["ready_flags_file"] = str(args.ready_flags)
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
        "flagged_ready": report["flagged_ready"],
        "clean_ready": report["clean_ready"],
        "blocker_count": len(report["blockers"]),
        "handoff_count": len(report["handoffs"]),
        "output_dir": str(args.output_dir),
    }))
    failed = [g for g in report["gates"] if g["status"] == "fail"]
    if report.get("nothing_exportable_yet"):
        # ORDER-027 item 4: nothing to release is a valid state,
        # not an error, so gate failures on the empty set do not
        # fail the release check.
        print("nothing exportable yet: 0 questions exported, "
              "nothing to release")
        return 0
    if failed:
        print("FAIL: hard gate failed: "
              + ", ".join(g["gate"] for g in failed), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
