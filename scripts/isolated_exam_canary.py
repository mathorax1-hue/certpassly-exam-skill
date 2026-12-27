#!/usr/bin/env python3
"""Run Content Pack and question checks against a disposable isolated SQLite site."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import child_env, load, new_dir, write


def seed_draft(conn, code, domains):
    vendor = conn.execute("insert into vendors(slug,name,status,is_active,catalog_enabled) "
                          "values ('canary','Canary','draft',0,0)").lastrowid
    cert = conn.execute("insert into certifications(vendor_id,slug,code,name,status,is_active) "
                        "values (?,'canary','CANARY','Canary','draft',0)", (vendor,)).lastrowid
    exam = conn.execute("insert into exams(vendor_id,certification_id,slug,code,exam_code,name,status,is_active) "
                        "values (?,?,'canary',?,?,?,'draft',0)", (vendor, cert, code, code, code)).lastrowid
    version = conn.execute("insert into exam_versions(exam_id,version_code,effective_date,is_current,status) "
                           "values (?,'canary',date('now'),0,'draft')", (exam,)).lastrowid
    for i, domain in enumerate(domains, 1):
        conn.execute("insert into exam_domains(exam_id,exam_version_id,domain_number,name,weight_percentage,status) "
                     "values (?,?,?,?,?,'draft')", (exam, version, i, domain["title"],
                                                    domain["weight"] if domain["weight"] is not None else domain["weight_min"]))


def run_canary(package, work, site_root, artisan_template, template_root, template_db):
    package = Path(package).resolve()
    work = new_dir(work)
    site_root = Path(site_root)
    if any(ord(c) < 32 or c in ("'", chr(92)) for c in str(work)):
        raise ValueError("unsafe isolated template path")
    db = work / "site.sqlite"
    src = sqlite3.connect(f"file:{template_db}?mode=ro", uri=True)
    dst = sqlite3.connect(db)
    try:
        src.backup(dst)
    finally:
        src.close()
        dst.close()
    php = Path(artisan_template).read_text()
    if str(template_root) not in php:
        raise ValueError("isolated artisan template does not contain expected root")
    php = php.replace(str(template_root), str(work))
    if str(db) not in php or "Refusing to run: database is not isolated" not in php:
        raise ValueError("isolated artisan database binding missing")
    artisan = work / "isolated-artisan.php"
    write(artisan, php.encode())
    env = child_env()
    code = load(package / "package.json")["exam_code"]
    pack = package / "content-pack"
    details = {}

    def counts():
        c = sqlite3.connect(db)
        try:
            out = {}
            for (t,) in c.execute("select name from sqlite_master where type='table' and "
                                  "(name like '%catalog%' or name in ('questions','exams','vendors'))"):
                out[t] = c.execute('select count(*) from "' + t + '"').fetchone()[0]
            return out
        finally:
            c.close()

    def run(name, args, report=True):
        rp = work / (name + ".json")
        cmd = ["php", "-d", "memory_limit=1G", str(artisan), *args]
        if report:
            cmd.append("--report=" + str(rp))
        p = subprocess.run(cmd, cwd=site_root, env=env, capture_output=True, text=True, timeout=180)
        write(work / (name + ".stdout"), p.stdout.encode())
        write(work / (name + ".stderr"), p.stderr.encode())
        d = json.loads(rp.read_text()) if report and rp.exists() else {}
        if isinstance(d, list):
            d = d[0] if len(d) == 1 else {}
        if not isinstance(d, dict):
            raise ValueError("invalid site report")
        result = {"exit_code": p.returncode, "valid": d.get("valid"), "status": d.get("status"),
                  "batch_uuid": d.get("batch_uuid"), "errors": d.get("errors", []),
                  "would_publish": d.get("would_publish"), "row_count": d.get("row_count")}
        if not report:
            result["output"] = p.stdout[-2000:]
        details[name] = result
        return result

    before = counts()
    dry = run("dry-run", ["content-pack:import", str(pack), "--dry-run"])
    dry_counts = counts()
    stage = run("stage", ["content-pack:import", str(pack)])
    staged_counts = counts()
    repeat = run("repeat", ["content-pack:import", str(pack)])
    repeated_counts = counts()

    bad = work / "contaminated"
    shutil.copytree(pack, bad)
    v = json.loads((bad / "vendor.json").read_text())
    v["overview"] = "These are real exam dumps."
    (bad / "vendor.json").write_text(json.dumps(v))
    contamination = run("contamination-test", ["content-pack:import", str(bad), "--dry-run"])

    seo = work / "duplicate-seo"
    shutil.copytree(pack, seo)
    cert = json.loads((seo / "certifications.json").read_text())
    v = json.loads((seo / "vendor.json").read_text())
    cert[0]["seo"]["title"] = v["seo"]["title"]
    (seo / "certifications.json").write_text(json.dumps(cert))
    duplicate = run("seo-test", ["content-pack:import", str(seo), "--dry-run"])

    rollback = again = {}
    if stage["batch_uuid"]:
        rollback = run("rollback", ["content-pack:import", "--rollback=" + stage["batch_uuid"]])
        again = run("after-rollback", ["content-pack:import", str(pack)])

    global_results = {}
    for name, args in [
        ("contamination", ["exams:contamination-audit"]),
        ("preflight", ["certpassly:publication-preflight", "--json", "--no-persist"]),
        ("seo", ["seo:launch-check", "--json"])]:
        global_results[name] = run(name, args, report=False)
    after = counts()

    # Keep the content-pack checks on the original empty clone. Only the
    # question importer needs an existing exam with unambiguous domains.
    page, = load(pack / "exam-pages.json")
    document = load(pack / "questions" / (code + ".json"))
    if page["exam_code"] != code or document["exam"]["exam_code"] != code:
        raise ValueError("canary exam identity mismatch")
    conn = sqlite3.connect(db)
    try:
        conn.execute("pragma foreign_keys=on")
        with conn:
            seed_draft(conn, code, page["domains"])
    finally:
        conn.close()

    def fingerprint():
        with db.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()

    seeded = fingerprint()
    questions = run("questions-dry-run", ["site-format:import", str(pack / "questions" / (code + ".json")), "--dry-run"])

    report, = load(work / "questions-dry-run.json")
    expected = [(q["question_key"], q["version"], "would_save") for q in document["questions"]]
    actual = [(q["question_key"], q["version"], q["result"]) for q in report["questions"]]

    def ok(r):
        return r.get("exit_code") == 0 and r.get("valid") is True

    def rejected(r, text=None):
        return (r.get("exit_code") not in (None, 0) and r.get("valid") is False
                and (text is None or any(text in str(e) for e in r.get("errors", []))))

    checks = {
        "dry_run": ok(dry) and before == dry_counts,
        "stage": ok(stage) and stage["status"] == "staged",
        "repeat": ok(repeat) and bool(stage["batch_uuid"]) and stage["batch_uuid"] == repeat["batch_uuid"]
                  and staged_counts == repeated_counts,
        "contamination_rejection": rejected(contamination, "Forbidden claim or held exam"),
        "duplicate_seo_rejection": rejected(duplicate, "Duplicate title"),
        "rollback": ok(rollback) and rollback.get("status") == "rolled_back",
        "reimport_after_rollback": rejected(again, "previously rolled back"),
        "questions_dry_run": ok(questions) and report["dry_run"] is True and report["errors"] == []
            and bool(expected) and actual == expected and seeded == fingerprint(),
        "contamination": global_results["contamination"]["exit_code"] == 0,
        "preflight": global_results["preflight"]["exit_code"] == 0,
        "seo": global_results["seo"]["exit_code"] == 0,
        "no_live_publication": all(k in before and before[k] == snapshot.get(k)
                for k in ("questions", "exams", "vendors") for snapshot in (staged_counts, repeated_counts, after))
            and all(r.get("would_publish") in (None, False) for r in details.values()),
    }
    result = {"exam_code": code, "status": "pass" if all(checks.values()) else "held",
              "isolated": True, "checks": checks, "details": details, "before": before, "after": after}
    write(work / "result.json", result)
    return result
