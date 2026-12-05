#!/usr/bin/env python3
"""Build a private pipeline workspace from one raw-exam folder.

Copies the owner PDF after checking it is not a Git LFS pointer, writes a
one-row catalog, and writes pipeline.yaml using the manifest rights statement.
Also copies the official domain list docs/musi/domains/<exam>.json from the
repo root to <workspace>/domains.json, which is the path the domain mapper
(scripts/map_exam_domains.py --domains) reads. Copying the list assigns no
question: a question gets a domain only from a reviewed mapping row.
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import importlib.util
import json
import shutil
import sys
from pathlib import Path

LFS_PREFIX = b"version https://git-lfs.github.com/spec/v1"

VENDOR_DISPLAY_NAME_MISSING = "vendor_display_name_missing"
CERTIFICATION_FACT = "fact-related_certification"
OFFICIAL_NAME_FACT = "fact-official_name"


def _load_vendor_display_names():
    """Load scripts/vendor_display_names.py from beside this file."""
    path = Path(__file__).resolve().parent / "vendor_display_names.py"
    spec = importlib.util.spec_from_file_location(
        "vendor_display_names", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_fact_texts(raw_dir: Path, exam: str) -> dict:
    """{fact id: text} from exams/<CODE>/research/facts.json.

    The raw dir is the exam folder in the normal run, so the file
    is <raw_dir>/research/facts.json; a repo-parent raw dir is
    also tried. A missing or unparsable file reads as no facts:
    the content gate owns the missing-facts block, so prepare
    records the gap instead of failing the run.
    """
    for cand in (Path(raw_dir) / "research" / "facts.json",
                 Path(raw_dir) / "exams" / exam / "research" / "facts.json"):
        if not cand.is_file():
            continue
        try:
            data = json.loads(cand.read_text(encoding="utf-8"))
        except ValueError:
            return {}
        texts = {}
        if isinstance(data, dict):
            for item in data.get("facts") or []:
                if isinstance(item, dict) and item.get("id"):
                    texts[str(item["id"])] = str(item.get("text") or "")
        return texts
    return {}


def is_catalog_exam(exam: str, links: Path | None) -> bool:
    """True when the exam-links catalog lists this exam code.

    The catalog is the authority for which slugs are real vendor
    slugs. A slug outside the catalog (a synthetic fixture) is
    not a catalog exam, so it never takes the vendor hold path.
    """
    if not links or not Path(links).is_file():
        return False
    try:
        with Path(links).open(newline="", encoding="utf-8") as fh:
            for cand in csv.DictReader(fh):
                if (cand.get("exam_code") or cand.get("code")) == exam:
                    return True
    except (OSError, ValueError):
        return False
    return False


def vendor_hold_for(exam: str, vendor_slug: str, mapping: dict,
                    links: Path | None) -> dict | None:
    """Hold record when a catalog exam slug has no map entry.

    A slug with no entry is never guessed. Only a catalog exam
    holds: a synthetic run with no catalog keeps the old path
    (vendor left empty, gap recorded in the prepare report).
    """
    loader = _load_vendor_display_names()
    if loader.display_name_for(vendor_slug, mapping) is not None:
        return None
    if not is_catalog_exam(exam, links):
        return None
    return {
        "exam": exam,
        "vendor_slug": vendor_slug,
        "reason": VENDOR_DISPLAY_NAME_MISSING,
        "fix_hint": ("Add an entry for this slug to "
                     "config/vendor_display_names.json with the official "
                     "brand spelling from the vendor official site."),
    }


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def is_lfs_pointer(path: Path) -> bool:
    with path.open("rb") as fh:
        head = fh.read(200)
    return head.startswith(LFS_PREFIX) or path.stat().st_size < 400 and b"oid sha256:" in head


def load_manifest(raw_dir: Path) -> dict:
    path = raw_dir / "manifest.json"
    if not path.is_file():
        raise SystemExit(f"ERROR: missing {path}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise SystemExit("ERROR: manifest is not a JSON object")
    return data


def catalog_row(exam: str, manifest: dict, links: Path | None,
                mapping: dict | None = None,
                facts: dict | None = None) -> dict:
    """One catalog row for an exam.

    ORDER-022 Z2: the vendor display name comes from the config
    map (config/vendor_display_names.json) by exact slug match,
    never from the site file value and never by title-casing the
    slug. A slug with no map entry leaves vendor empty; the hold
    itself is decided by vendor_hold_for(). certification and
    exam_name come from the research facts file when it holds
    them, else stay as today (empty, so the exporter falls back
    to the exam code) and the gap is recorded in the prepare
    report. The exam-links vendor column override is gone: the
    catalog has no vendor column, and a links file must never
    supply the display name.
    """
    loader = _load_vendor_display_names()
    if mapping is None:
        mapping = loader.load_map()
    facts = facts or {}
    vendor_slug = str(manifest.get("vendor_slug") or "unknown")
    row = {
        "vendor": loader.display_name_for(vendor_slug, mapping) or "",
        "vendor_slug": vendor_slug,
        "certification": str(facts.get(CERTIFICATION_FACT) or ""),
        "exam_code": exam,
        "exam_name": str(facts.get(OFFICIAL_NAME_FACT) or exam),
        "sheet_status": str(manifest.get("sheet_status") or ""),
        "drive_folder_url": "",
        "sheet_cell": str(manifest.get("source_sheet_row") or ""),
        "sheet_label": exam,
        "official_exam_url": "",
        "url_http": "",
        "page_names_exam": "",
        "url_sha256": "",
        "source_path": "",
        "empty_reason": "",
    }
    if links and links.is_file():
        with links.open(newline="", encoding="utf-8") as fh:
            for cand in csv.DictReader(fh):
                if (cand.get("exam_code") or cand.get("code")) == exam:
                    if cand.get("official_exam_url"):
                        row["official_exam_url"] = cand["official_exam_url"]
                    if cand.get("vendor_slug"):
                        row["vendor_slug"] = cand["vendor_slug"]
                    break
    # A links override can change the slug after the first lookup,
    # so resolve the display name once more from the final slug.
    row["vendor"] = loader.display_name_for(row["vendor_slug"], mapping) or ""
    if not row["official_exam_url"]:
        row["empty_reason"] = "Official exam page not located in this phase (no confirmed URL pattern; not guessed)."
    return row


def prepare(raw_dir: Path, workspace: Path, exam: str, links: Path | None, pipeline_example: Path | None = None) -> dict:
    manifest = load_manifest(raw_dir)
    code = str(manifest.get("exam_code") or exam)
    if code != exam:
        raise SystemExit(f"ERROR: manifest exam_code {code} does not match {exam}")
    source = raw_dir / "source"
    pdfs = sorted([p for p in source.glob("*.pdf") if p.is_file()]) if source.is_dir() else []
    if not pdfs:
        raise SystemExit(f"ERROR: no PDF in {source}")
    owner = workspace / "owner-files" / exam
    owner.mkdir(parents=True, exist_ok=True)
    copied = []
    expected = {f["name"]: f for f in manifest.get("pdf_files") or [] if isinstance(f, dict)}
    for pdf in pdfs:
        if is_lfs_pointer(pdf):
            raise SystemExit(f"ERROR: {pdf.name} is a Git LFS pointer; fetch the real PDF first")
        digest = sha256(pdf)
        meta = expected.get(pdf.name)
        if meta and meta.get("sha256") and meta["sha256"] != digest:
            raise SystemExit(f"ERROR: {pdf.name} sha256 {digest} does not match manifest {meta['sha256']}")
        dest = owner / pdf.name
        shutil.copy2(pdf, dest)
        copied.append({"name": pdf.name, "sha256": digest, "bytes": dest.stat().st_size})
    workspace.mkdir(parents=True, exist_ok=True)
    catalog = workspace / "catalog.csv"
    # ORDER-022 Z2: the display name comes from the config map and
    # the certification and exam name come from the research facts
    # file. A missing map file or bad JSON fails loudly (a script
    # fault); missing facts only record a gap, the content gate
    # owns that block.
    loader = _load_vendor_display_names()
    mapping = loader.load_map()
    fact_texts = load_fact_texts(raw_dir, exam)
    missing_facts = [fid for fid in (CERTIFICATION_FACT, OFFICIAL_NAME_FACT)
                     if fid not in fact_texts]
    row = catalog_row(exam, manifest, links, mapping, fact_texts)
    vendor_hold = vendor_hold_for(exam, row["vendor_slug"], mapping, links)
    if vendor_hold is not None:
        hold_path = workspace / "vendor-hold.json"
        hold_path.write_text(json.dumps(vendor_hold, indent=2) + "\n",
                             encoding="utf-8")
        print("vendor hold: slug %s has no display-name map entry "
              "(%s); the run will not build"
              % (row["vendor_slug"], VENDOR_DISPLAY_NAME_MISSING))
    with catalog.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row.keys()))
        w.writeheader()
        w.writerow(row)
    cfg = workspace / "config"
    cfg.mkdir(parents=True, exist_ok=True)
    rights = str(manifest.get("owner_rights_statement") or "").strip()
    if not rights:
        raise SystemExit("ERROR: manifest is missing owner_rights_statement")
    dest_yaml = cfg / "pipeline.yaml"
    if pipeline_example and pipeline_example.is_file():
        dest_yaml.write_text(pipeline_example.read_text(encoding="utf-8"), encoding="utf-8")
    elif not dest_yaml.is_file():
        dest_yaml.write_text(
            "brand: CertPassly\n"
            "disclaimer: \"CertPassly is an independent exam preparation platform. "
            "CertPassly is not sponsored, endorsed, run or approved by the vendors whose exams we cover.\"\n",
            encoding="utf-8",
        )
    text = dest_yaml.read_text(encoding="utf-8")
    escaped = rights.replace("\\", "\\\\").replace('"', '\\"')
    line = "owner_rights_statement: \"" + escaped + "\"\n"
    if "owner_rights_statement:" in text:
        lines = []
        for raw in text.splitlines(True):
            if raw.startswith("owner_rights_statement:"):
                lines.append(line)
            else:
                lines.append(raw)
        dest_yaml.write_text("".join(lines), encoding="utf-8")
    else:
        dest_yaml.write_text(text.rstrip() + "\n" + line, encoding="utf-8")

    review_files = []
    review_src = raw_dir / "review"
    if review_src.is_dir():
        dest_review = workspace / "review"
        dest_review.mkdir(parents=True, exist_ok=True)
        for src in sorted(review_src.glob("*.json")):
            shutil.copy2(src, dest_review / src.name)
            review_files.append(src.name)
        ai_dir = review_src / "ai-reads"
        if ai_dir.is_dir():
            dest_ai = dest_review / "ai-reads"
            dest_ai.mkdir(parents=True, exist_ok=True)
            for src in sorted(ai_dir.glob("*.json")):
                shutil.copy2(src, dest_ai / src.name)
                review_files.append("ai-reads/" + src.name)
        # ORDER-014 G2: a review pack committed under review/<run>/
        # (written by build_review_pack.py with --out-dir
        # review/<run>) must reach the next build. Copy each run
        # subdir's answers.json, preserving the run subdir, plus
        # its items/*.json: apply_review_answers.py reads the pack
        # items only from the pack dir, so answers without items
        # would all be rejected as having no item. Other files
        # under run subdirs are not copied.
        for run_dir in sorted(p for p in review_src.iterdir()
                              if p.is_dir() and p.name != "ai-reads"):
            answers = run_dir / "answers.json"
            items_dir = run_dir / "items"
            if not answers.is_file() and not items_dir.is_dir():
                continue
            dest_run = dest_review / run_dir.name
            dest_run.mkdir(parents=True, exist_ok=True)
            if answers.is_file():
                shutil.copy2(answers, dest_run / "answers.json")
                review_files.append(run_dir.name + "/answers.json")
            if items_dir.is_dir():
                item_files = sorted(items_dir.glob("*.json"))
                if item_files:
                    dest_items = dest_run / "items"
                    dest_items.mkdir(parents=True, exist_ok=True)
                    for src in item_files:
                        shutil.copy2(src, dest_items / src.name)
                        review_files.append(
                            run_dir.name + "/items/" + src.name)

    # Researched keys overlay (0.2.42b). The overlay lives under docs/
    # in raw-exam, never under exams/. Copy it from the repo root
    # (raw_dir.parent.parent when raw_dir is exams/<exam>) into the
    # workspace at the same docs/ path, so the pipeline loader finds it
    # under the workspace root. Nothing under exams/ is copied here.
    researched_keys = None
    repo_root = raw_dir.parent.parent
    rk_src = repo_root / "docs" / "musi" / "researched-keys" / (exam + ".json")
    if rk_src.is_file():
        dest_rk = workspace / "docs" / "musi" / "researched-keys" / (exam + ".json")
        dest_rk.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(rk_src, dest_rk)
        researched_keys = str(dest_rk)

    # Official domain list (0.2.53). The list lives under docs/ in
    # raw-exam, never under exams/. Copy it from the repo root into the
    # workspace at <workspace>/domains.json, the path the domain mapper
    # reads with --domains. Copying the list assigns no question: the
    # mapper writes a domain only from a reviewed mapping row.
    domain_list = None
    dom_src = repo_root / "docs" / "musi" / "domains" / (exam + ".json")
    if dom_src.is_file():
        dest_dom = workspace / "domains.json"
        shutil.copy2(dom_src, dest_dom)
        domain_list = str(dest_dom)

    # Reviewed reads (p055). The reads live under docs/ in raw-exam,
    # never under exams/. Copy them from the repo root into the
    # workspace at the same docs/ path, so the export loader finds
    # them under the workspace root. Copying a read assigns no alt
    # text by itself: the export uses a read only when the stored OCR
    # has no words for the image and the read sha256 matches the crop.
    reviewed_reads = []
    reads_src = repo_root / "docs" / "musi" / "reads" / exam
    if reads_src.is_dir():
        dest_reads = workspace / "docs" / "musi" / "reads" / exam
        dest_reads.mkdir(parents=True, exist_ok=True)
        for src in sorted(reads_src.glob("*.txt")):
            shutil.copy2(src, dest_reads / src.name)
            reviewed_reads.append(src.name)

    return {"exam_code": exam, "files": copied, "catalog": str(catalog), "workspace": str(workspace), "review_files": review_files, "researched_keys": researched_keys, "domain_list": domain_list, "reviewed_reads": reviewed_reads,
            "vendor_display_name": row["vendor"],
            "vendor_hold": vendor_hold,
            "certification_name_missing_facts": CERTIFICATION_FACT in missing_facts,
            "missing_facts": missing_facts}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--raw-dir", required=True, type=Path)
    ap.add_argument("--workspace", required=True, type=Path)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--exam-links", type=Path)
    ap.add_argument("--pipeline-example", type=Path, help="Upstream config/pipeline.example.yaml")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args(argv)
    report = prepare(args.raw_dir, args.workspace, args.exam, args.exam_links, args.pipeline_example)
    text = json.dumps(report, indent=2) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit as exc:
        if isinstance(exc.code, str):
            print(exc.code, file=sys.stderr)
            raise SystemExit(2)
        raise
