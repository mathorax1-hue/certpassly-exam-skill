#!/usr/bin/env python3
"""Review confidence calculator (ORDER-022 Z7).

Reads config/review_confidence.yaml and one evidence-set JSON,
and writes the ai_suggestion block: suggested_key, per_option,
confidence_pct, confidence_basis, suggested_by and
not_owner_checked. No model call, no network. Pure arithmetic
over the evidence set plus the config, so the same config and
the same evidence set give the same percentage on every run,
on any machine. The percentage never reaches 100.

Evidence-set JSON:
  {
    "exam_version": "8.0",
    "stored_key": "AD",
    "band_text": "optional one-line band description; when absent
      the config band description is used",
    "options": [
      {"letter": "A", "verdict": "incorrect", "class": "direct",
       "reason": "one line, tied to the receipt quote",
       "receipt_id": "q033-three-zone-one-supervisor-8-0",
       "version_mismatch": false, "inference": false,
       "conflicting": false}
    ],
    "receipts": {
      "q033-three-zone-one-supervisor-8-0":
        {"version": "8.0", "source_url": "https://...",
         "sha256": "..."}
    }
  }

Rules, from config/review_confidence.yaml:
  - The band is set by the weakest evidence class across ALL
    options. Classes weakest first: direct, inference, partial,
    pdf_only.
  - confidence_pct = band start minus deductions, floored at the
    band bottom, hard-capped at 97, never 100.
  - Deductions: version_mismatch -3 per distinct receipt (cap
    -9), inference_step -2 per option (cap -8),
    conflicting_source -5 per distinct source (cap -10),
    unsure_option -4 per option (cap -16). One weakness is
    counted once, under the most specific deduction: a receipt
    flagged version_mismatch is not also counted as an inference
    step for the same option, and an unsure option is not also
    counted as an inference step.
  - suggested_key is the letters of the options marked correct,
    in order, with no spaces; when none is marked correct it is
    the stored key.

Validation, loud: a suggested key that does not match the
correct letters, a receipt_id that is not in the receipts map,
a correct or incorrect verdict with a null receipt_id, a
verdict or class outside the allowed sets, a version_mismatch
flag that disagrees with the receipt version against the exam
version, or a percentage outside its band or at or above 100
all exit non-zero with the reason, and no output file is
written.

Usage:
  python scripts/calc_review_confidence.py
    --config config/review_confidence.yaml
    --evidence <evidence.json> --out <suggestion.json>
Exit code 0 on success, 2 on a validation failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

CLASS_ORDER = ["direct", "inference", "partial", "pdf_only"]
VERDICTS = ("correct", "incorrect", "unsure")
DEDUCTION_ORDER = ("version_mismatch", "inference_step",
                   "conflicting_source", "unsure_option")


class ValidationError(ValueError):
    """An evidence set or a computed result that fails the rules."""


def _parse_scalar(text):
    """One YAML scalar: int, bool, null, or a plain/quoted string."""
    text = text.strip()
    if text in ("null", "~", ""):
        return None
    if text in ("true", "True"):
        return True
    if text in ("false", "False"):
        return False
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("\"", "'"):
        return text[1:-1]
    try:
        return int(text)
    except ValueError:
        return text


def _parse_flow_list(text):
    """A flow list such as [90, 97]."""
    text = text.strip()
    if not text.startswith("[") or not text.endswith("]"):
        raise ValidationError("unsupported YAML value: %r" % text)
    inner = text[1:-1].strip()
    if not inner:
        return []
    return [_parse_scalar(part) for part in inner.split(",")]


def load_config(path):
    """Load the rubric config.

    A small strict parser for the subset of YAML this config
    uses: nested maps by two-space indent, scalar values, flow
    lists, and full-line comments. Anything else fails loudly
    instead of being misread. No third-party YAML library is
    needed, so the script runs on a bare install.
    """
    text = Path(path).read_text(encoding="utf-8")
    root = {}
    stack = [(-1, root)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent % 2:
            raise ValidationError(
                "config %s: odd indent on line %r" % (path, raw_line))
        line = raw_line.strip()
        if ":" not in line:
            raise ValidationError(
                "config %s: no key on line %r" % (path, raw_line))
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        if not stack:
            raise ValidationError(
                "config %s: bad indent on line %r" % (path, raw_line))
        parent = stack[-1][1]
        if value == "":
            node = {}
            parent[key] = node
            stack.append((indent, node))
        elif value.startswith("["):
            parent[key] = _parse_flow_list(value)
        else:
            parent[key] = _parse_scalar(value)
    _check_config(root, path)
    return root


def _check_config(config, path):
    """The config must hold every band, deduction, and cap."""
    bands = config.get("bands")
    if not isinstance(bands, dict):
        raise ValidationError("config %s: bands missing" % path)
    for name in CLASS_ORDER:
        band = bands.get(name)
        if not isinstance(band, dict):
            raise ValidationError(
                "config %s: band %s missing" % (path, name))
        rng = band.get("range")
        if (not isinstance(rng, list) or len(rng) != 2
                or not all(isinstance(v, int) for v in rng)):
            raise ValidationError(
                "config %s: band %s range must be two ints"
                % (path, name))
        if not isinstance(band.get("start"), int):
            raise ValidationError(
                "config %s: band %s start must be an int" % (path, name))
        if not isinstance(band.get("description"), str):
            raise ValidationError(
                "config %s: band %s description must be text"
                % (path, name))
    deductions = config.get("deductions")
    if not isinstance(deductions, dict):
        raise ValidationError("config %s: deductions missing" % path)
    for name in DEDUCTION_ORDER:
        entry = deductions.get(name)
        if (not isinstance(entry, dict)
                or not isinstance(entry.get("points"), int)
                or not isinstance(entry.get("cap"), int)):
            raise ValidationError(
                "config %s: deduction %s needs points and cap ints"
                % (path, name))
    if not isinstance(config.get("hard_cap"), int):
        raise ValidationError("config %s: hard_cap must be an int" % path)
    if not isinstance(config.get("never"), int):
        raise ValidationError("config %s: never must be an int" % path)


def _bool_flag(option, name):
    value = option.get(name, False)
    if not isinstance(value, bool):
        raise ValidationError(
            "option %s: %s must be true or false"
            % (option.get("letter"), name))
    return value


def calculate(evidence, config):
    """Compute the ai_suggestion block for one evidence set.

    Returns the block dict. Raises ValidationError on any rule
    failure, before any output is written.
    """
    if not isinstance(evidence, dict):
        raise ValidationError("evidence set must be a JSON object")
    exam_version = evidence.get("exam_version")
    if not isinstance(exam_version, str) or not exam_version.strip():
        raise ValidationError("evidence set needs exam_version")
    stored_key = evidence.get("stored_key")
    if not isinstance(stored_key, str) or not stored_key.strip():
        raise ValidationError("evidence set needs stored_key")
    options = evidence.get("options")
    if not isinstance(options, list) or not options:
        raise ValidationError("evidence set needs a non-empty options list")
    receipts = evidence.get("receipts")
    if not isinstance(receipts, dict):
        raise ValidationError("evidence set needs a receipts map")
    for receipt_id, record in receipts.items():
        if not isinstance(record, dict):
            raise ValidationError(
                "receipt %s must be an object" % receipt_id)
        if not isinstance(record.get("version"), str):
            raise ValidationError(
                "receipt %s needs a version" % receipt_id)

    seen_letters = set()
    per_option = []
    for option in options:
        if not isinstance(option, dict):
            raise ValidationError("each option must be an object")
        letter = option.get("letter")
        if not isinstance(letter, str) or len(letter) != 1:
            raise ValidationError("each option needs a one-letter letter")
        if letter in seen_letters:
            raise ValidationError("duplicate option letter %s" % letter)
        seen_letters.add(letter)
        verdict = option.get("verdict")
        if verdict not in VERDICTS:
            raise ValidationError(
                "option %s: verdict %r is not correct, incorrect or "
                "unsure" % (letter, verdict))
        cls = option.get("class")
        if cls not in CLASS_ORDER:
            raise ValidationError(
                "option %s: class %r is not direct, inference, partial "
                "or pdf_only" % (letter, cls))
        reason = option.get("reason")
        if not isinstance(reason, str) or not reason.strip():
            raise ValidationError(
                "option %s: reason must be one non-empty line" % letter)
        receipt_id = option.get("receipt_id")
        if receipt_id is not None and not isinstance(receipt_id, str):
            raise ValidationError(
                "option %s: receipt_id must be text or null" % letter)
        if verdict in ("correct", "incorrect") and receipt_id is None:
            raise ValidationError(
                "option %s: a %s verdict needs a receipt_id"
                % (letter, verdict))
        if receipt_id is not None and receipt_id not in receipts:
            raise ValidationError(
                "option %s: receipt_id %s is not in the receipts map"
                % (letter, receipt_id))
        per_option.append({
            "letter": letter,
            "verdict": verdict,
            "reason": reason,
            "receipt_id": receipt_id,
        })

    # Version cross-check: the flag must agree with the receipt
    # version against the exam version, in both directions.
    for option in options:
        receipt_id = option.get("receipt_id")
        if receipt_id is None:
            if _bool_flag(option, "version_mismatch"):
                raise ValidationError(
                    "option %s: version_mismatch is set but there is "
                    "no receipt to check it against"
                    % option.get("letter"))
            continue
        receipt_version = receipts[receipt_id]["version"]
        mismatch = receipt_version != exam_version
        if _bool_flag(option, "version_mismatch") != mismatch:
            raise ValidationError(
                "option %s: version_mismatch flag disagrees with "
                "receipt %s version %s against exam version %s"
                % (option.get("letter"), receipt_id, receipt_version,
                   exam_version))

    # Band: the weakest class across all options.
    weakest = max(CLASS_ORDER.index(o["class"]) for o in options)
    band_name = CLASS_ORDER[weakest]
    band = config["bands"][band_name]
    bottom, top = band["range"]
    start = band["start"]
    if not bottom <= start <= top:
        raise ValidationError(
            "config band %s: start %d is outside %d to %d"
            % (band_name, start, bottom, top))

    # Deductions, each weakness counted once, under the most
    # specific deduction.
    deductions = config["deductions"]
    counts = {}

    vm_receipts = {o["receipt_id"] for o in options
                   if _bool_flag(o, "version_mismatch")}
    counts["version_mismatch"] = len(vm_receipts)

    counts["inference_step"] = sum(
        1 for o in options
        if _bool_flag(o, "inference")
        and o["verdict"] != "unsure"
        and not _bool_flag(o, "version_mismatch"))

    conflicting_receipts = set()
    conflicting_no_receipt = 0
    for o in options:
        if not _bool_flag(o, "conflicting"):
            continue
        if o["receipt_id"] is None:
            conflicting_no_receipt += 1
        else:
            conflicting_receipts.add(o["receipt_id"])
    counts["conflicting_source"] = (len(conflicting_receipts)
                                    + conflicting_no_receipt)

    counts["unsure_option"] = sum(
        1 for o in options if o["verdict"] == "unsure")

    applied = []
    total = 0
    for name in DEDUCTION_ORDER:
        entry = deductions[name]
        points = min(counts[name] * entry["points"], entry["cap"])
        if counts[name]:
            applied.append((name, counts[name], points))
            total += points

    raw = start - total
    pct = max(bottom, raw)
    pct = min(pct, config["hard_cap"])
    if not isinstance(pct, int):
        raise ValidationError("confidence_pct is not an integer")
    if pct < bottom or pct > config["hard_cap"]:
        raise ValidationError(
            "confidence_pct %d is outside its band %d to %d"
            % (pct, bottom, config["hard_cap"]))
    if pct >= config["never"]:
        raise ValidationError(
            "confidence_pct %d reaches %d; it must never reach 100"
            % (pct, config["never"]))

    # Suggested key: the correct letters in order, or the stored
    # key when none is marked correct.
    correct = "".join(o["letter"] for o in options
                      if o["verdict"] == "correct")
    suggested_key = correct if correct else stored_key

    band_text = evidence.get("band_text") or band["description"]
    if not isinstance(band_text, str) or not band_text.strip():
        raise ValidationError("band_text must be non-empty text")
    basis = "Band %d to %d (%s)." % (bottom, top, band_text)
    if applied:
        ded_text = "; ".join(
            "%s x%d -%d" % (name, count, points)
            for name, count, points in applied)
        if pct == raw:
            basis += " Deductions: %s. Start %d minus %d equals %d." % (
                ded_text, start, total, pct)
        else:
            # The deductions took the number below the band
            # bottom, so the floor holds it there. Say so: the
            # raw arithmetic and the floored result are both
            # shown, so any reader can recompute it.
            basis += (" Deductions: %s. Start %d minus %d equals %d, "
                      "floored at band bottom %d."
                      % (ded_text, start, total, raw, bottom))
    else:
        basis += " No deductions."

    return {
        "suggested_key": suggested_key,
        "per_option": per_option,
        "confidence_pct": pct,
        "confidence_basis": basis,
        "suggested_by": "musi",
        "not_owner_checked": True,
    }


def build_suggestion(evidence, config):
    """The ai_suggestion block for one evidence set."""
    return calculate(evidence, config)


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Compute the review confidence percentage for "
                    "one evidence set, from config/review_confidence.yaml. "
                    "Exit 0 on success, 2 on a validation failure.")
    ap.add_argument("--config", required=True,
                    help="Rubric config (config/review_confidence.yaml)")
    ap.add_argument("--evidence", required=True,
                    help="Evidence-set JSON file")
    ap.add_argument("--out", required=True,
                    help="Output ai_suggestion JSON file")
    args = ap.parse_args(argv)
    try:
        config = load_config(args.config)
        with open(args.evidence, encoding="utf-8") as fh:
            evidence = json.load(fh)
        block = calculate(evidence, config)
    except ValidationError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(block, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps({"suggested_key": block["suggested_key"],
                      "confidence_pct": block["confidence_pct"],
                      "out": str(out_path)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
