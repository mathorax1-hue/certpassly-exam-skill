#!/usr/bin/env python3
"""Check the skill registry and schema copy against the site truth.

Compares our question_types.json and question.schema.json against the site
at a pinned commit (04ff67b84, docs/plan/SITE-TYPES-AND-SIMULATOR.md).
Fails (exit 1) when our copy drifts from the site. Writes a drift report
with the site commit, the sha256 of config/question_types.php and of
question.schema.json, and the type counts only. No site code is copied
into any report or repository.

Modes:
  Embedded truth (default). No site files needed. Our registry is compared
  against the site truth recorded in SITE_TRUTH below (32 types, 28
  publishable, 1 enabled but not publishable, 3 held). Our schema is
  checked for the fields the site added (media.kind, media.captions,
  interaction.child_type, interaction.testlet_group, answer.unscored).
  This is the mode public CI runs.

  Live site (--site-config and --site-schema). Parses the live site
  config/question_types.php and compares the embedded truth against it,
  so a site change is reported too. Compares our registry against the
  live site. Compares our schema sha256 with the live site schema
  sha256 and reports both. Exam runs this on his box against the
  read only site worktree.

  Registry hash (--check-registry-hash REPORT). Public Actions mode.
  Reads a sync report JSON and checks that our registry file sha256
  equals the hash recorded in the report. No site files needed.

Exit codes: 0 in sync, 1 drift found, 2 usage or file error.
Standard library only. No network. No site code is written anywhere.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

SITE_COMMIT = "04ff67b845bb747fb87cb1cb4b75321076eb3a80"
SITE_COMMIT_SHORT = "04ff67b84"
# ORDER-007 item 7: the second site tree. ad73ca751 is the full checkout
# (branch fix/single-20261123, 29 Nov 2026 13:40 PKT). It is NOT what port
# 8330 serves; live 8330 is still 04ff67b84. Do not replace the pin with
# ad73ca751 as "the live site". inline_dropdown.json and drag_drop.json
# are the same bytes at both commits. The 29 per-type JSON files live in
# the site reference/site-format/v2/types; they are vendored into this
# skill under vendor/.../reference/site-format/v2/types/ (ORDER-008
# Phase A), so they are hashed by default from the vendored copy, and
# --site-types-dir only overrides the dir (Exam's box).
SITE_COMMIT_AD73CA751 = "ad73ca751"
SITE_COMMIT_AD73CA751_SHORT = "ad73ca751"
# 10d5f2794 is the same bytes as 04ff67b84 for the 29 type files.
SITE_COMMIT_10D5F2794_SHORT = "10d5f2794"
# Main question.schema.json file hashes (ORDER-008 addendum). Live 8330
# matches the 04ff67b84 file. The ad73ca751 file is NOT the live file;
# it only adds optional fields, none required. The skill pin
# working-tree schema (sha256 da9331c562a0e08cd156cc5efe6181cb8910ec19c523ff83dc43687190dc728e)
# is neither site file: never hash a patched working-tree schema and
# call it the site copy. Gate the file against the 04ff67b84 main schema
# and the 29 type files; a pass on only the ad73ca751 main schema is not
# a pass for live 8330.
SITE_MAIN_SCHEMA_SHA256_04FF = "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d"
SITE_MAIN_SCHEMA_SHA256_AD73 = "09eec887eec5633bead3843152e007369d4facc2316522e4172a6c6d9685ce86"
PIN_SCHEMA_SHA256 = "da9331c562a0e08cd156cc5efe6181cb8910ec19c523ff83dc43687190dc728e"
# ORDER-011 item 6: the default --schema is the vendored live 04ff file,
# not the vendor working-tree copy (the patched pin schema). A run with
# no --schema passes only for that file and fails for the pin schema.
VENDORED_04FF_SCHEMA_REL = "docs/musi/site-types/04ff67b84/question.schema.json"

# Site truth at commit 04ff67b84, from docs/plan/SITE-TYPES-AND-SIMULATOR.md
# Table 1A (Exam read the real site code, config/question_types.php).
# Only the flags Exam verified are listed. A field set to None is not
# checked, because the site document does not give its value.
# enabled: the type is enabled on the site.
# publishable: the type is publishable on the site.
# reviewer_graded: a human grades it, no auto score.
# requires_sandbox: the type needs a sandbox (false for the 4 lab types).
# auto_grade: the site grader scores it automatically.
SITE_TRUTH = {
    "single_choice": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "multiple_select": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "true_false": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "image_based_choice": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "scenario_standalone": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": None},
    "yes_no_matrix": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "single_choice_matrix": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "multi_select_matrix": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "inline_dropdown": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "multi_blank_dropdown": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "text_cloze": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "ordering": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "matching": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "categorization": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "drag_drop": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "hotspot_single": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "hotspot_multi": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "case_study_group": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": None},
    "active_screen": {"enabled": True, "publishable": True, "reviewer_graded": None, "requires_sandbox": None, "auto_grade": True},
    "short_text": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "numeric": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "multimedia_stimulus": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "sectioned_delivery": {"enabled": False, "publishable": False, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": False},
    "unscored_pretest": {"enabled": False, "publishable": False, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": False},
    "adaptive_delivery": {"enabled": False, "publishable": False, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": False},
    "simulation_ui": {"enabled": True, "publishable": True, "reviewer_graded": True, "requires_sandbox": False, "auto_grade": False},
    "terminal_task": {"enabled": True, "publishable": True, "reviewer_graded": True, "requires_sandbox": False, "auto_grade": False},
    "lab_task": {"enabled": True, "publishable": True, "reviewer_graded": True, "requires_sandbox": False, "auto_grade": False},
    "code_answer": {"enabled": True, "publishable": True, "reviewer_graded": True, "requires_sandbox": False, "auto_grade": False},
    "audio_response": {"enabled": True, "publishable": True, "reviewer_graded": True, "requires_sandbox": None, "auto_grade": False},
    "testlet": {"enabled": True, "publishable": True, "reviewer_graded": False, "requires_sandbox": None, "auto_grade": True},
    "long_answer": {"enabled": True, "publishable": False, "reviewer_graded": True, "requires_sandbox": None, "auto_grade": False},
}

# Top level blocks the site registry has that our old copy lacks
# (SITE-TYPES-AND-SIMULATOR.md section 1, fix 5). Exact site values
# from config/question_types.php at 04ff67b84 (Exam, step 2 fix reply).
# The sync check compares these values, not just their presence.
SITE_BLOCKS = {
    "adaptive": {"levels": ["easy", "medium", "hard", "expert"],
                 "start": "medium"},
    "reveal": {
        "sealed_feedback_modes": ["timed_exam"],
        "answer_fields": ["correct_option_ids", "correct_options",
                          "answer_key", "answer",
                          "server_only_answer_key", "correct_pairs",
                          "pairs", "pair_map", "correct_order",
                          "slot_keys", "correct_slots", "correct_regions",
                          "region_ids", "correct_values", "expected"],
    },
    "choose_n_words": {"two": 2, "three": 3, "four": 4, "five": 5,
                       "six": 6},
    "audio_capture": {
        "mimes": ["webm", "weba", "ogg", "oga", "mp4", "m4a", "mp3",
                  "wav"],
        "max_kb": 10240,
        "dir": "audio-responses",
    },
}
EXPECTED_TOP_BLOCKS = list(SITE_BLOCKS.keys())

# Schema fields the site added (fix 9). Each is a path of keys into the
# schema JSON. The check only reports presence, it never copies values.
EXPECTED_SCHEMA_FIELDS = [
    ("$defs", "media", "properties", "kind"),
    ("$defs", "media", "properties", "captions"),
    ("$defs", "interaction", "properties", "child_type"),
    ("$defs", "interaction", "properties", "testlet_group"),
    ("$defs", "answer", "properties", "unscored"),
]

EXPECTED_COUNTS = {"types": 32, "publishable": 28, "staging": 1, "blocked": 3}


def sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def count_types(types: dict) -> dict:
    publishable = [k for k, t in types.items() if t.get("enabled") and t.get("publishable")]
    staging = [k for k, t in types.items() if t.get("enabled") and not t.get("publishable")]
    blocked = [k for k, t in types.items() if not t.get("enabled")]
    return {"types": len(types), "publishable": len(publishable),
            "staging": len(staging), "blocked": len(blocked)}


def _php_bool(value: str):
    value = value.strip()
    if value == "true":
        return True
    if value == "false":
        return False
    return None


def _extract_php_array(text: str, key: str) -> str:
    """Return the body of a top-level PHP array named key.

    Finds `'key' => [` then scans forward counting brackets, so nested
    arrays and later top-level blocks (reveal, choose_n_words, adaptive,
    audio_capture, answer_fields) are not included. A greedy regex would
    swallow those helper blocks and count them as types.
    """
    start = re.search(r"'" + re.escape(key) + r"'\s*=>\s*\[", text)
    if not start:
        raise ValueError("could not find '" + key + "' array")
    depth = 0
    in_string = False
    escape = False
    i = start.end() - 1
    body_start = i + 1
    while i < len(text):
        ch = text[i]
        if in_string:
            if escape:
                escape = False
            elif ch == "\\":
                escape = True
            elif ch == "'":
                in_string = False
        else:
            if ch == "'":
                in_string = True
            elif ch == "[":
                depth += 1
            elif ch == "]":
                depth -= 1
                if depth == 0:
                    return text[body_start:i]
        i += 1
    raise ValueError("could not find the end of '" + key + "' array")


def parse_site_config(text: str) -> dict:
    """Parse config/question_types.php into a type to flags map.

    Same parsing rules as vendor parse_question_types_php.py, but this
    copy only reads the 'types' array (balanced brackets), so helper
    blocks after it are never counted as types. It also does not
    hardcode a type count, so a site change is reported as drift
    instead of raising.
    """
    if "schema_version" not in text:
        raise ValueError("question_types.php has no schema_version")
    body = _extract_php_array(text, "types")
    types = {}
    for m in re.finditer(r"'([a-z0-9_]+)'\s*=>\s*\[(.*?)\]\s*,", body, re.S):
        key, block = m.group(1), m.group(2)
        rec = {"key": key}
        for fk, fv in re.findall(r"'([a-z_]+)'\s*=>\s*([^\n,]+)", block):
            raw = fv.strip().rstrip(",")
            if raw.startswith("'") and raw.endswith("'"):
                rec[fk] = raw[1:-1]
            elif raw == "null":
                rec[fk] = None
            else:
                b = _php_bool(raw)
                rec[fk] = b if b is not None else raw
        types[key] = rec
    return types


def compare_registry(ours: dict, expected: dict, label: str) -> list:
    """Return drift records (type name and field name only, no values)."""
    drift = []
    our_types = ours.get("types", {})
    for name in sorted(set(list(our_types) + list(expected))):
        if name not in our_types:
            drift.append({"type": name, "field": "missing_type", "where": label})
            continue
        if name not in expected:
            drift.append({"type": name, "field": "extra_type", "where": label})
            continue
        for field, want in expected[name].items():
            if want is None:
                continue
            got = our_types[name].get(field)
            if field in ("reviewer_graded", "requires_sandbox") and got is None:
                # A missing field means false (no reviewer grading, no
                # sandbox). Only a real value that differs is drift.
                got = False
            if got != want:
                drift.append({"type": name, "field": field, "where": label})
    return drift


def check_top_blocks(ours: dict) -> list:
    drift = []
    for block, want in SITE_BLOCKS.items():
        if block not in ours:
            drift.append({"type": "(registry)", "field": "missing_top_block:" + block, "where": "ours"})
        elif ours[block] != want:
            drift.append({"type": "(registry)", "field": "top_block_value:" + block, "where": "ours"})
    return drift


def check_schema_fields(schema: dict) -> list:
    drift = []
    for path in EXPECTED_SCHEMA_FIELDS:
        node = schema
        ok = True
        for key in path:
            if isinstance(node, dict) and key in node:
                node = node[key]
            else:
                ok = False
                break
        if not ok:
            drift.append({"type": "(schema)", "field": "missing_field:" + ".".join(path), "where": "ours"})
    return drift


def check_schema_is_04ff(path, expected_sha256=SITE_MAIN_SCHEMA_SHA256_04FF) -> dict | None:
    """Drift record when the schema file is not the live 04ff file.

    ORDER-009 Phase A item 2: our schema must be the live 04ff67b84
    main question.schema.json (sha256 a946be9d...). Returns None when
    the file at path hashes to expected_sha256, else a drift record
    naming the schema with both hashes. The expected hash is a
    parameter so a test can pass a fixture file's own hash; the CLI
    always passes the live 04ff hash.
    """
    actual = sha256_file(Path(path))
    if actual == expected_sha256:
        return None
    return {"type": "(schema)", "field": "schema_not_04ff_live_8330",
            "where": "ours", "expected": expected_sha256, "actual": actual}


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def hash_type_files(types_dir: Path | None) -> dict:
    """sha256 of each per-type JSON file, or a not-vendored note.

    The 29 type files come from the site reference/site-format/v2/types
    (live 8330 commit 04ff67b84; the same bytes at ad73ca751 and
    10d5f2794; never 1b153a2b6). They are vendored into this skill under
    vendor/.../reference/site-format/v2/types/, so the vendored copy is
    hashed by default. --site-types-dir overrides the dir (Exam's box).
    """
    if types_dir is None or not types_dir.is_dir():
        return {"vendored": False, "files": {}}
    files = {}
    for f in sorted(types_dir.glob("*.json")):
        files[f.name] = sha256_file(f)
    return {"vendored": True, "files": files, "count": len(files)}


def run_sync(registry_path: Path, schema_path: Path, site_config: Path | None,
             site_schema: Path | None, site_commit: str,
             site_types_dir: Path | None = None) -> dict:
    """Run the full check. Returns a report dict with a drift list."""
    ours = load_json(registry_path)
    schema = load_json(schema_path)
    report = {
        "site_commit": site_commit,
        "site_commit_live_8330": SITE_COMMIT_SHORT,
        "site_commit_full_checkout": SITE_COMMIT_AD73CA751_SHORT,
        "site_commit_10d5f2794": SITE_COMMIT_10D5F2794_SHORT,
        "site_main_schema_sha256_04ff_live_8330": SITE_MAIN_SCHEMA_SHA256_04FF,
        "site_main_schema_sha256_ad73_not_live": SITE_MAIN_SCHEMA_SHA256_AD73,
        "pin_working_tree_schema_sha256_not_site": PIN_SCHEMA_SHA256,
        "site_question_types_sha256": None,
        "site_schema_sha256": None,
        "type_files": hash_type_files(site_types_dir),
        "our_registry_sha256": sha256_file(registry_path),
        "our_schema_sha256": sha256_file(schema_path),
        "our_schema_is_pin_working_tree_not_site": sha256_file(schema_path) == PIN_SCHEMA_SHA256,
        "counts_site": dict(EXPECTED_COUNTS),
        "counts_ours": count_types(ours.get("types", {})),
        "drift": [],
    }
    # Our registry against the embedded site truth.
    report["drift"] += compare_registry(ours, SITE_TRUTH, "ours")
    report["drift"] += check_top_blocks(ours)
    report["drift"] += check_schema_fields(schema)
    # Live site files, when given: verify the embedded truth against the
    # live site, and our registry against the live site.
    if site_config is not None:
        text = site_config.read_text(encoding="utf-8")
        report["site_question_types_sha256"] = sha256_file(site_config)
        live = parse_site_config(text)
        live_truth = {}
        for name, rec in live.items():
            live_truth[name] = {
                "enabled": rec.get("enabled"),
                "publishable": rec.get("publishable"),
                "reviewer_graded": rec.get("reviewer_graded"),
                "requires_sandbox": rec.get("requires_sandbox"),
                "auto_grade": rec.get("auto_grade"),
            }
        # Only compare the fields the embedded truth sets.
        trimmed = {}
        for name, want in SITE_TRUTH.items():
            trimmed[name] = {k: v for k, v in want.items() if v is not None}
        for name in sorted(set(list(live_truth) + list(trimmed))):
            if name not in live_truth:
                report["drift"].append({"type": name, "field": "missing_type", "where": "site"})
            elif name not in trimmed:
                report["drift"].append({"type": name, "field": "extra_type", "where": "site"})
            else:
                for field, want in trimmed[name].items():
                    got = live_truth[name].get(field)
                    if field in ("reviewer_graded", "requires_sandbox") and got is None:
                        # A missing field means false, same as our registry.
                        got = False
                    if got != want:
                        report["drift"].append({"type": name, "field": field, "where": "site"})
        report["counts_site"] = count_types(live)
        report["drift"] += compare_registry(ours, live_truth, "ours_vs_live")
    if site_schema is not None:
        report["site_schema_sha256"] = sha256_file(site_schema)
    report["in_sync"] = not report["drift"]
    return report


def check_registry_hash(registry_path: Path, report_path: Path) -> dict:
    """Public Actions mode: our registry hash must equal the last report."""
    report = load_json(report_path)
    want = report.get("our_registry_sha256")
    got = sha256_file(registry_path)
    return {"registry": str(registry_path), "recorded": want, "actual": got,
            "match": want == got}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check the skill registry and schema copy against the site truth.")
    ap.add_argument("--registry", default=None,
                    help="Our question_types.json (default: vendor copy under the skill root).")
    ap.add_argument("--schema", default=None,
                    help="Our question.schema.json (default: vendored 04ff copy at "
                         "docs/musi/site-types/04ff67b84/question.schema.json).")
    ap.add_argument("--site-config", default=None,
                    help="Live site config/question_types.php (Exam's box only).")
    ap.add_argument("--site-schema", default=None,
                    help="Live site question.schema.json (Exam's box only).")
    ap.add_argument("--site-types-dir", default=None,
                    help="Site reference/site-format/v2/types dir (Exam's box only). Hashes the 29 type files.")
    ap.add_argument("--site-commit", default=SITE_COMMIT_SHORT,
                    help="Pinned site commit (default: 04ff67b84).")
    ap.add_argument("--report", default=None,
                    help="Write the drift report JSON here.")
    ap.add_argument("--check-registry-hash", default=None, metavar="REPORT",
                    help="Public Actions mode: check our registry hash against REPORT.")
    args = ap.parse_args(argv)

    root = Path(__file__).resolve().parents[1]
    vendor = root / "vendor" / "certpassly-exam-pipeline" / "reference" / "site-format" / "v2"
    registry_path = Path(args.registry) if args.registry else vendor / "question_types.json"
    # ORDER-011 item 6: the default schema is the vendored live 04ff
    # file. The vendor working-tree copy is the patched pin schema, not
    # the site copy, so it must never be the default again.
    schema_path = Path(args.schema) if args.schema else root / VENDORED_04FF_SCHEMA_REL

    if args.check_registry_hash:
        try:
            result = check_registry_hash(registry_path, Path(args.check_registry_hash))
        except (OSError, ValueError, KeyError) as exc:
            print("ERROR: " + str(exc), file=sys.stderr)
            return 2
        if result["match"]:
            print("OK: registry hash matches the last sync report.")
            return 0
        print("DRIFT: registry hash does not match the last sync report.")
        print("recorded: " + str(result["recorded"]))
        print("actual:   " + str(result["actual"]))
        return 1

    try:
        # The type files are vendored under the skill; hash the vendored
        # copy by default, and only use --site-types-dir when given.
        types_dir = Path(args.site_types_dir) if args.site_types_dir else vendor / "types"
        report = run_sync(
            registry_path, schema_path,
            Path(args.site_config) if args.site_config else None,
            Path(args.site_schema) if args.site_schema else None,
            args.site_commit,
            types_dir,
        )
    except (OSError, ValueError, KeyError) as exc:
        print("ERROR: " + str(exc), file=sys.stderr)
        return 2

    # ORDER-009 Phase A item 2, ORDER-010: the CLI run fails when our
    # schema is not the live 04ff file, whether the schema came from
    # the default path or from an explicit --schema. The gate lives
    # here, not in run_sync(), so run_sync() on synthetic test inputs
    # is unchanged. The --site-schema file is the live site file for
    # comparison only; it is hashed and recorded, never gated here.
    schema_drift = check_schema_is_04ff(schema_path)
    if schema_drift is not None:
        report["drift"].append(schema_drift)
        report["in_sync"] = False

    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print("site commit: " + report["site_commit"])
    print("site commit live 8330: " + report["site_commit_live_8330"])
    print("site commit full checkout: " + report["site_commit_full_checkout"])
    print("site main schema sha256 (04ff, live 8330): " + report["site_main_schema_sha256_04ff_live_8330"])
    print("site main schema sha256 (ad73, not live): " + report["site_main_schema_sha256_ad73_not_live"])
    print("pin working-tree schema sha256 (not a site file): " + report["pin_working_tree_schema_sha256_not_site"])
    tf = report["type_files"]
    print("type files vendored: " + str(tf["vendored"]) + " (" + str(len(tf["files"])) + " files)")
    print("site question_types.php sha256: " + str(report["site_question_types_sha256"]))
    print("site question.schema.json sha256: " + str(report["site_schema_sha256"]))
    print("our registry sha256: " + report["our_registry_sha256"])
    print("our schema sha256: " + report["our_schema_sha256"])
    print("counts site: " + str(report["counts_site"]))
    print("counts ours: " + str(report["counts_ours"]))
    if report["in_sync"]:
        print("OK: registry and schema copy match the site truth.")
        return 0
    print("DRIFT: " + str(len(report["drift"])) + " differences:")
    for item in report["drift"]:
        line = "  " + item["type"] + " " + item["field"] + " (" + item["where"] + ")"
        if "expected" in item:
            line += " expected=" + str(item["expected"]) + " actual=" + str(item["actual"])
        print(line)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
