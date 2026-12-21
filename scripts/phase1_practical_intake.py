#!/usr/bin/env python3
"""Build local, review-only practical task cards. Never execute PDF content."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re

import phase1_pdf_intake as pdf

HEADING = re.compile(r"Question\s*:\s*([1-9]\d{0,3})", re.I)
BOUNDARY = re.compile(r"(?:Answer|Solution|Explanation)\s*:(?:\s*.*)?", re.I)
HEADING_ONLY = re.compile(r"(?:solution|explanation)", re.I)
WORKBOOK = re.compile(r"\b(?:attached file|attached workbook|provided workbook|supplied workbook|download the file)\b", re.I)
SCHEMA = pdf.ROOT / "schemas/practical-task-review.schema.json"
# The only non-CKA input is a deterministic original defensive fixture
# produced inside this script, not a caller-provided offensive lab.
CKA_EXAM = "CKA"


def raw_rows(data):
    import pymupdf

    out=[]
    with pymupdf.open(stream=data, filetype="pdf") as d:
        for p in d:
            # Dict lines preserve source spelling and do not collapse command indentation.
            rows=[]
            for block in p.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]:
                for line in block.get("lines", []):
                    s="".join(x["text"] for x in line["spans"]).rstrip()
                    if s.strip():
                        rows.append({"page":p.number+1, "bbox":[round(v,3) for v in line["bbox"]], "text":s})
            out.extend(sorted(rows,key=lambda r:(round(r["bbox"][1],1),r["bbox"][0])))
    return out


def image_refs(page, lo, hi):
    for n, im in enumerate(page["images"],1):
        y0, y1 = im["bbox"][1], im["bbox"][3]
        if y1 > lo and y0 < hi:
            yield {"page":page["page"],"placement":n,"bbox":im["bbox"],
                   "crop_sha256":im.get("crop_sha256"),"role":"unclassified_private"}


def split(source_sha, rows, pages):
    marks=[]
    for i,row in enumerate(rows):
        n=HEADING.fullmatch(pdf.clean(row["text"]))
        if n:
            marks.append((i,int(n[1])))
    occurrences=Counter(num for _,num in marks)
    spans=[]
    for k,(index,num) in enumerate(marks):
        end_index=marks[k+1][0] if k+1<len(marks) else len(rows)
        heading=rows[index]
        body=rows[index+1:end_index]
        end=rows[end_index] if end_index<len(rows) else None
        stop=next((i for i,r in enumerate(body)
                   if BOUNDARY.fullmatch(pdf.clean(r["text"])) or HEADING_ONLY.fullmatch(pdf.clean(r["text"]))),None)
        # No guessed boundary: never expose an unbounded prompt in a task card.
        prompt=body[:stop] if stop is not None else []
        marker=body[stop] if stop is not None else None
        refs=[]
        last=end["page"] if end else len(pages)
        for p in pages[heading["page"]-1:last]:
            lo=heading["bbox"][1] if p["page"]==heading["page"] else 0
            hi=end["bbox"][1] if end and p["page"]==end["page"] else p["height"]
            refs.extend(image_refs(p,lo,hi))
        reasons=["human_review_required","rights_for_learner_use_unverified","rubric_not_approved"]
        if stop is None:
            reasons.append("solution_boundary_not_found")
        if not prompt:
            reasons.append("native_prompt_missing")
        if occurrences[num] > 1:
            reasons.append("repeated_source_number")
        if refs:
            reasons.append("media_roles_not_verified")
        if any(WORKBOOK.search(r["text"]) for r in prompt):
            reasons.append("referenced_asset_not_verified")
        ident=pdf.digest(pdf.payload([source_sha, heading["page"], heading["bbox"], num]))
        spans.append({"review_id":"practical-"+ident, "source_number":num, "source_sha256":source_sha,
                      "heading":{"page":heading["page"],"bbox":heading["bbox"]},
                      "prompt_lines":prompt, "private_boundary":{"page":marker["page"],"bbox":marker["bbox"]} if marker else None,
                      "image_evidence":refs,"submission_kind":"written_review_only",
                      "disposition":"bounded_prompt_draft" if prompt and occurrences[num]==1 else "unresolved_boundary",
                      "hold_reasons":reasons,"manual_review":True,"can_import":False,"can_execute":False})
    return spans


def write_packet(root,out,audit,documents, *, source_kind, generated=False):
    from jsonschema import Draft202012Validator

    cards=[]
    for _, name, sha, data in documents:
        page_doc=next((d for d in audit if d["name"]==name and d["sha256"]==sha),None)
        if page_doc is None:
            raise ValueError("source does not match captured evidence")
        cards.extend(split(sha,raw_rows(data),page_doc["pages"]))
    packet={"version":1,"source_kind":source_kind,"synthetic":generated,"cards":cards,
            "coverage":"recognized numbered source boundaries only; completeness not certified",
            "is_phase1_pass":False,"can_import":False,"can_execute":False,"can_publish":False}
    v=Draft202012Validator(json.loads(SCHEMA.read_bytes()))
    v.validate(packet)
    if len({c["review_id"] for c in cards}) != len(cards):
        raise ValueError("duplicate task identity")
    path=out/"private-practical-review.json"
    digest=pdf.atomic_json(path,packet)
    reread=path.read_bytes()
    v.validate(json.loads(reread))
    if pdf.digest(reread)!=digest or json.loads(reread)!=packet:
        raise ValueError("practical packet changed on readback")
    counts=Counter(c["disposition"] for c in cards)
    nums={c["source_number"] for c in cards}
    receipt={"stage":"phase1_practical_review","source_kind":source_kind,"synthetic":generated,
             "pdfs":len(audit),"pages":sum(len(d["pages"]) for d in audit),
             "ocr_pages":sum(p["ocr"] is not None for d in audit for p in d["pages"]),
             "image_crop_placements":sum("crop_sha256" in i for d in audit for p in d["pages"] for i in p["images"]),
             "numbered_sections":len(cards),"distinct_source_numbers":len(nums),
             "gaps_within_observed_number_range":len(set(range(min(nums),max(nums)+1))-nums) if nums else 0,
             "counts":dict(counts),"held_for_human_review":len(cards),
             "image_role_review":sum("media_roles_not_verified" in c["hold_reasons"] for c in cards),
             "cross_page_prompt_candidates":sum(len({t["page"] for t in c["prompt_lines"]})>1 for c in cards),
             "private_packet_sha256":digest,"is_phase1_pass":False,"can_import":False,"can_execute":False,"can_publish":False}
    pdf.atomic_json(out/"practical-receipt.json",receipt)
    return receipt


def capture(root, run, manifest, source, args, *, source_kind, generated=False):
    ex=argparse.Namespace(manifest=manifest,source_dir=source,private_root=root,run=run,
                          profile="audit",ocr=args.ocr,language="eng",dpi=270,
                          workers=args.workers,save_image_crops=True)
    pdf.run(ex)
    out=root/run
    p=out/"private-page-evidence.json"
    receipt=json.loads((out/"receipt.json").read_bytes())
    b=p.read_bytes()
    if pdf.digest(b)!=receipt["page_evidence_sha256"]:
        raise ValueError("page evidence changed on readback")
    return write_packet(root,out,json.loads(b),pdf.verify_sources(manifest,source),
                        source_kind=source_kind,generated=generated)


DEFENSIVE_SCENARIOS = {
    "signin-triage": (
        "Read the following fictional sign-in events. Write a short triage note.",
        "08:00  demo-user  failed sign-in",
        "08:01  demo-user  failed sign-in",
        "08:08  demo-user  successful sign-in from known office location",
        "Record what you can verify, what remains unknown, and one protective follow-up.",
        "Do not assume a compromise without other evidence.",
        "Answer: private reviewer notes, not a learner answer key.",
        "A good note separates observation, inference, and verification.",
    ),
    "access-review": (
        "Review this fictional shared-folder access snapshot. Write a short review note.",
        "Use the supplied access review exhibit and approved roster file.",
        "Access review exhibit",
        "Alex Rivera    Staff editor",
        "Jamie Park    External editor",
        "Morgan Lee    Staff reader",
        "Identify the access that needs review and what evidence is still missing.",
        "Recommend a least-privilege follow-up. Do not change any real permissions.",
        "Answer: private reviewer notes, not a learner answer key.",
        "Separate current access from approved need and ask the fictional owner to validate it.",
        "A safe recommendation is proportionate, documented, and reversible.",
    ),
}


def defensive_fixture(root, run, scenario="signin-triage"):
    import pymupdf

    d=root/(run+"-generated")
    d.mkdir(mode=0o700)
    with pymupdf.open() as f:
        page=f.new_page(width=612,height=792)
        data=("Question: 1", *DEFENSIVE_SCENARIOS[scenario])
        for j,line in enumerate(data):
            page.insert_text((72,74+18*j),line,fontsize=10)
        if scenario == "signin-triage":
            b=f.tobytes(deflate=True)
        else:
            b=f.tobytes(deflate=True, no_new_id=True)
    name={"signin-triage":"original-defensive-triage.pdf",
          "access-review":"original-defensive-access-review.pdf"}[scenario]
    (d/name).write_bytes(b)
    pdf.atomic_json(d/"manifest.json",{"exam_code":"SYNTHETIC-DEFENSIVE",
                   "pdf_files":[{"name":name,"bytes":len(b),"sha256":pdf.digest(b)}]})
    return d/"manifest.json",d


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--private-root",type=Path,required=True)
    parser.add_argument("--run",required=True)
    parser.add_argument("--profile", choices=("cka-numbered","synthetic-defensive"),required=True)
    parser.add_argument("--defensive-scenario",choices=tuple(DEFENSIVE_SCENARIOS),
                        help="Select an original fictional written exercise; synthetic capture only")
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--source-dir", type=Path)
    parser.add_argument("--review-spec", type=Path, help="Validate private P05/P06 proposal for an existing run (no admission)")
    parser.add_argument("--ocr",choices=("off","missing","all"),default="all")
    parser.add_argument("--workers",type=int,choices=range(1,9),default=1)
    args=parser.parse_args(argv)
    os.umask(0o077)
    try:
        pdf.private_dir(args.private_root)
        root=args.private_root.resolve()
        if root.is_relative_to(pdf.ROOT) or pdf.ROOT.is_relative_to(root):
            raise ValueError("use a private workspace outside the builder checkout")
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}",args.run):
            raise ValueError("invalid run label")
        generated=args.profile=="synthetic-defensive"
        if args.defensive_scenario is not None and (not generated or args.review_spec):
            raise ValueError("scenario selection is only allowed when generating an original defensive fixture")
        if generated:
            if args.manifest or args.source_dir:
                raise ValueError("this profile generates a defensive fixture, never accepts PDFs")
            source_kind="original_defensive_fixture"
            if args.review_spec:
                source=root/(args.run+"-generated")
                manifest=source/"manifest.json"
            else:
                manifest,source=defensive_fixture(root,args.run,args.defensive_scenario or "signin-triage")
        else:
            manifest,source=args.manifest,args.source_dir
            if not manifest or not source:
                raise ValueError("CKA source and manifest required")
            m=json.loads(manifest.read_bytes())
            if m.get("exam_code")!=CKA_EXAM:
                raise ValueError("unapproved source profile")
            # This pilot explicitly admits only the reviewed administrative source,
            # not arbitrary material relabelled as CKA.
            files=m.get("pdf_files")
            if not isinstance(files,list) or len(files)!=1 or files[0].get("sha256") != (
                    "b59580ddc1996f56e3f21e1d873fa93fa0fd66f77ea512e06ba2abc052e6f90d"):
                raise ValueError("unknown CKA source pin")
            source_kind="pinned_cka_administration"
        if args.review_spec:
            from practical_evidence_review import review_existing
            report=review_existing(root,args.run,args.review_spec,manifest,source,source_kind)
        else:
            report=capture(root,args.run,manifest,source,args,source_kind=source_kind,generated=generated)
        print(json.dumps(report,sort_keys=True))
        return 0
    except Exception as e:  # avoid echoing private validation or parser details
        print(json.dumps({"stage":"phase1_practical_review","status":"failed","error_type":type(e).__name__}))
        return 2


if __name__=="__main__":
    raise SystemExit(main())
