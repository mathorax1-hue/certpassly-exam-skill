#!/usr/bin/env python3
"""Run the OCR ensemble on the golden set and score it (FULL-PLAN section 4).

Runs scripts/ocr_ensemble.py on the 10 golden bench images with the
real models, writes ensemble-golden.json and candidate.json already in
golden_compare shape, then calls scripts/golden_compare.py against
docs/golden/run8_baseline.json and writes the verdict to
golden-compare.json.

The 10 bench images live in raw-exam
exams/AZ-900/runs/46092989201/media/src/ (the AZ-900 exam run
46092989201 media directory). They are NOT committed in
docs/plan/bench/; the manifest's image_path field points there, but
the files were never committed. The ocr-bench workflow copies them
from the AZ-900 run media using the manifest's image names. This
script takes --images-dir, so the caller (the workflow) copies the
images there first, the same way.

Usage (on the runner, with the pinned models):
  python scripts/run_ensemble_golden.py \
    --manifest <raw-exam>/docs/golden/manifest.json \
    --images-dir <dir with the 10 bench images> \
    --out <dir> --config config/ensemble.json --cache <dir>/ocr-cache
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import golden_compare as GC
import ocr_ensemble as OE


def load_manifest(manifest_path: Path) -> list[dict]:
    data = json.loads(Path(manifest_path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data.get("images") or []
    if isinstance(data, list):
        return data
    return []


def bare_name(name: str) -> str:
    """The manifest image name (p-292_1.jpg) from a prefixed path."""
    match = re.search(r"(p-\d+_\d+\.(?:jpg|jpeg|png))$", name or "")
    return match.group(1) if match else Path(name or "").name


def run_golden(manifest_path: Path, images_dir: Path, out_dir: Path,
               config_path: Path | None = None, cache_dir: Path | None = None,
               baseline_path: Path | None = None, golden_dir: Path | None = None,
               adapters: dict | None = None) -> dict:
    manifest_path = Path(manifest_path)
    images_dir = Path(images_dir)
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    entries = load_manifest(manifest_path)
    if not entries:
        raise ValueError("no images in manifest: %s" % manifest_path)
    images = []
    missing = []
    for entry in entries:
        name = str(entry.get("image") or "")
        path = images_dir / name
        if not path.is_file():
            # Try the prefixed name from image_path.
            alt = images_dir / Path(str(entry.get("image_path") or "")).name
            if alt.is_file():
                path = alt
            else:
                missing.append(name)
                continue
        images.append(path)
    if missing:
        raise ValueError("missing %d of %d bench images in %s: %s" % (
            len(missing), len(entries), images_dir, ", ".join(missing)))
    config = OE.EnsembleConfig.from_file(config_path)
    if cache_dir:
        config.cache_dir = Path(cache_dir)
    ensemble = OE.Ensemble(adapters=adapters, config=config)
    report = ensemble.run(images)
    ensemble_path = out_dir / "ensemble-golden.json"
    ensemble_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    # Candidate in golden_compare shape: bare image names, text, time.
    candidate = {"images": []}
    for result in report["results"]:
        candidate["images"].append({
            "image": bare_name(result["image"]),
            "text": result["text"],
            "time_s": (result.get("timings") or {}).get("tier1", 0),
        })
    candidate_path = out_dir / "candidate.json"
    candidate_path.write_text(json.dumps(candidate, indent=2) + "\n", encoding="utf-8")
    if baseline_path is None:
        baseline_path = manifest_path.parent / "run8_baseline.json"
    if golden_dir is None:
        golden_dir = manifest_path.parent
    compare = GC.run_compare(str(golden_dir), str(baseline_path), str(candidate_path))
    compare_path = out_dir / "golden-compare.json"
    compare_path.write_text(json.dumps(compare, indent=2) + "\n", encoding="utf-8")
    return {
        "images": report["images"],
        "held": report["held"],
        "tier1_agree": report["tier1_agree"],
        "tier2": report["tier2"],
        "total_seconds": report["total_seconds"],
        "baseline": compare.get("baseline"),
        "candidate": compare.get("candidate"),
        "verdict": compare.get("verdict"),
        "ensemble_report": str(ensemble_path),
        "candidate_file": str(candidate_path),
        "compare_report": str(compare_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True, type=Path, help="docs/golden/manifest.json")
    ap.add_argument("--images-dir", required=True, type=Path, help="Directory holding the 10 bench images")
    ap.add_argument("--out", required=True, type=Path, help="Output directory")
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "ensemble.json")
    ap.add_argument("--cache", type=Path, help="Ensemble cache directory")
    ap.add_argument("--baseline", type=Path, help="Baseline result set (default: run8_baseline.json next to the manifest)")
    ap.add_argument("--golden-dir", type=Path, help="Golden set directory (default: the manifest's parent)")
    args = ap.parse_args(argv)
    try:
        result = run_golden(args.manifest, args.images_dir, args.out, config_path=args.config,
                            cache_dir=args.cache, baseline_path=args.baseline, golden_dir=args.golden_dir)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
