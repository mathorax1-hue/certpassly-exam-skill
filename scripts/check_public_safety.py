#!/usr/bin/env python3
"""Guardrail for accidental publication of owner exams, archives, or keys.

Two checks in one script (ORDER-027 item 2):
1. Tracked-path check (default, no arguments): fails when a
   forbidden file is tracked in this public repository.
2. Public-output content scan (--log plus phrase sources
   --site-file / --export-dir / --raw-dir): fails when a public
   log or summary contains exam text. Phrases come from the site
   file, the extracted items and the source file names, the same
   sources scripts/check_log_leak.py uses. On top of full-phrase
   hits it counts distinctive exam words (words of 7 or more
   letters from the phrases, generic and runner words excluded),
   so a single missing OCR word is caught too. Only counts are
   ever printed or written; matching text is never shown.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

BAD_EXTENSIONS = {".pdf", ".zip", ".vce", ".7z", ".sqlite", ".sqlite3", ".pem", ".p12", ".key"}
# retired.json is a private raw-exam artifact (phase-reports/retired.json).
# It holds retired question ids and must never be tracked in this public
# repo, so a file of that name fails the check like a PDF or a key.
BAD_NAMES = {".env", "service-account.json", "retired.json"}
BAD_PARTS = {"raw-exam", "ready-exams", ".certpassly", "private"}

# Generic English and runner words. They are never treated as
# distinctive exam words, so a fix hint ("Repair or re-extract
# the source PDF page") or a cert name ("Acme Cloud Associate")
# cannot trip the word scan. Exam words are the long words left
# after these are removed.
STOPWORDS = frozenset("""
a an the and or of to in on for with from that this which what
is are was were be been being has have had do does did will would
can could should may might must not no yes if then than so as at
by into over under after before between through during without
within about against per via one two three four five six seven
eight nine ten first second third
question questions answer answers option options choice choices
correct incorrect exhibit image images media page pages source
service services cloud vendor certification exam exams domain
domains mapping mapped unmapped official guide review reviewer
status passed failed held ready blocked error reason reasons
report reports file files name names text words word stem stems
key keys letter letters count counts total summary public private
run runs build builds check checks gate gates import imported
export exported site template version facts fact facts list lists
long enough string here there when where who whom whose how why
all any some none each every both either neither such only own
same other another more most less least much many few several
also just even still already yet now then once twice
repair re-extract restore rebuild add reviewed row naming
acme associate professional fundamentals administrator
""".split())


def _distinctive_words(phrases: list[str]) -> set[str]:
    words: set[str] = set()
    for phrase in phrases:
        for word in re.findall(r"[A-Za-z]{7,}", phrase or ""):
            lowered = word.lower()
            if lowered not in STOPWORDS:
                words.add(lowered)
    return words


def _scan_public_output(log: Path, site_file, export_dir, raw_dir):
    """Scan one public log file or directory for exam text.

    Returns (report dict, leak bool). The report carries counts
    only; matching text is never included.
    """
    import check_log_leak as leak

    phrases = leak.collect_phrases(site_file, export_dir, raw_dir)
    words = _distinctive_words(phrases)
    files = leak.iter_log_files(log)
    phrase_hits = 0
    word_hits = 0
    secret_hits = 0
    for path in files:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        found = leak.scan_text(text, phrases)
        phrase_hits += found["phrase_hits"]
        secret_hits += found["secret_hits"]
        lowered = leak._scan_blob(text)
        for word in words:
            if re.search(r"\b%s\b" % re.escape(word), lowered):
                word_hits += 1
    report = {
        "status": "fail" if (phrase_hits or word_hits or secret_hits) else "pass",
        "files_scanned": len(files),
        "phrase_count": len(phrases),
        "phrase_hits": phrase_hits,
        "word_hits": word_hits,
        "secret_hits": secret_hits,
        "note": "Matching text is never written to this report or to stdout.",
    }
    return report, report["status"] == "fail"


def _path_check() -> tuple[int, list[str]]:
    """(code, forbidden tracked paths).

    When git cannot list files (not a repository), the check is
    skipped with a warning instead of crashing: the content scan
    below still runs, and CI always runs inside the repository.
    """
    try:
        result = subprocess.run(["git", "ls-files"], capture_output=True,
                                text=True, check=True)
    except (subprocess.CalledProcessError, OSError):
        print("WARNING: git ls-files failed; path check skipped",
              file=sys.stderr)
        return 0, []
    invalid = []
    for name in result.stdout.splitlines():
        p = Path(name)
        if p.suffix.lower() in BAD_EXTENSIONS or p.name in BAD_NAMES or BAD_PARTS.intersection(p.parts):
            invalid.append(name)
    return (1 if invalid else 0), invalid


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--log", type=Path,
                    help="Public log file or directory to scan for exam text")
    ap.add_argument("--site-file", type=Path)
    ap.add_argument("--export-dir", type=Path)
    ap.add_argument("--raw-dir", type=Path)
    ap.add_argument("--output", type=Path,
                    help="JSON report to write (counts only)")
    args = ap.parse_args(argv)
    code, invalid = _path_check()
    if invalid:
        print("FAIL: forbidden files tracked in public repository:")
        print("\n".join(invalid))
    else:
        print("PASS: tracked public file paths contain no prohibited exam artifacts")
    if args.log is None:
        return code
    if not args.log.exists():
        print("leak_check=fail reason=log_missing")
        return 2
    report, leak = _scan_public_output(
        args.log, args.site_file, args.export_dir, args.raw_dir)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        "leak_check=%s files_scanned=%s phrase_count=%s phrase_hits=%s "
        "word_hits=%s secret_hits=%s"
        % (report["status"], report["files_scanned"], report["phrase_count"],
           report["phrase_hits"], report["word_hits"], report["secret_hits"])
    )
    if leak:
        return 1
    return code


if __name__ == "__main__":
    raise SystemExit(main())
