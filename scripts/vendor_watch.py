#!/usr/bin/env python3
"""Vendor watch (FULL-PLAN section 18.2): flag official exam page changes.

Reads config/vendor-watch.json, a list of {exam, url, objectives_url,
selector_hint}. Fetches each official page, extracts the main content
text only, and hashes that normalized text. A page is flagged only when
its real content changes. Raw HTML is never hashed: scripts, tokens,
timestamps and ads change on every fetch and are noise.

- Official sources only. No paid API, stdlib only (html.parser).
- --offline reads page content from a fixture file instead of the
  network (for tests): a JSON object mapping URL to content.
- A fetch failure is recorded as an error, not a change, and the run
  continues with the other exams.
- Migration: a state file that holds only the old raw url_sha256 is
  re-baselined on the first run with the new code. The new hash is
  written and no change is flagged; the report records one
  "baseline reset" entry.

Usage (weekly workflow):
  python scripts/vendor_watch.py --config config/vendor-watch.json \
    --state <raw-exam>/docs/watch/vendor-watch-state.json \
    --report <raw-exam>/docs/watch/vendor-watch-report.md
"""
from __future__ import annotations

import argparse
import difflib
import hashlib
import html as html_module
import json
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from html.parser import HTMLParser
from pathlib import Path

# Elements whose text is never content.
DROP_TAGS = {
    "script", "style", "noscript", "svg", "template", "iframe",
    "nav", "header", "footer", "aside", "form",
}
# Tags that start a new text block (a line in the extracted text).
BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "div", "section",
    "article", "main", "tr", "td", "th", "blockquote", "pre", "dt", "dd",
    "figcaption", "caption", "summary",
}
# Tags that count as the main content container.
MAIN_TAGS = {"main", "article"}
ISO_DATE_RE = re.compile(r"\b\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?(?:Z|[+-]\d{2}:?\d{2})?)?\b")
ISO_TIME_RE = re.compile(r"\b\d{2}:\d{2}(?::\d{2})?(?:\.\d+)?\b")
LAST_UPDATED_RE = re.compile(r"^\s*last updated\b.*$", re.IGNORECASE)
LONG_TOKEN_RE = re.compile(r"\b[0-9A-Za-z+/=_-]{24,}\b")
URL_QUERY_RE = re.compile(r"(https?://\S+?)\?\S+")
WS_RE = re.compile(r"\s+")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def fetch_url(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "CertPassly-vendor-watch/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


class MainTextParser(HTMLParser):
    """Extract the main content text of a page, line by line.

    Drops script, style, noscript, svg, template, iframe, nav, header,
    footer, aside, form and HTML comments. Text is collected into three
    buckets: the hinted element, the main element (main, role=main or
    article), and the body. At the end the hint bucket wins over main,
    and main wins over the body, so a hint that appears after the main
    element still wins.
    """

    def __init__(self, selector_hint: str = ""):
        super().__init__(convert_charrefs=True)
        self.selector_hint = (selector_hint or "").strip().lstrip("#")
        self.drop_depth = 0
        self.hint_lines: list[str] = []
        self.main_lines: list[str] = []
        self.body_lines: list[str] = []
        self.current: list[str] = []
        self.in_body = False
        self.hint_depth = 0
        self.main_depth = 0
        self.stack: list[tuple[str, dict]] = []

    def _is_main(self, tag: str, attrs: dict) -> bool:
        if tag in MAIN_TAGS:
            return True
        return (attrs.get("role") or "").strip().lower() == "main"

    def _is_hint(self, tag: str, attrs: dict) -> bool:
        if not self.selector_hint:
            return False
        if tag == self.selector_hint:
            return True
        return (attrs.get("id") or "").strip() == self.selector_hint

    def _bucket(self) -> list[str]:
        if self.hint_depth:
            return self.hint_lines
        if self.main_depth:
            return self.main_lines
        return self.body_lines

    def _flush(self) -> None:
        text = "".join(self.current).strip()
        if text:
            self._bucket().append(text)
        self.current = []

    def _accept(self) -> bool:
        if self.drop_depth:
            return False
        return self.in_body

    def handle_starttag(self, tag: str, attrs_list: list) -> None:
        tag = tag.lower()
        attrs = {k.lower(): (v or "") for k, v in attrs_list}
        self.stack.append((tag, attrs))
        if tag == "body":
            self.in_body = True
        if tag in DROP_TAGS:
            self.drop_depth += 1
            return
        if self._is_hint(tag, attrs):
            self._flush()
            self.hint_depth += 1
            return
        if self.hint_depth:
            self.hint_depth += 1
            if tag in BLOCK_TAGS:
                self._flush()
            return
        if self._is_main(tag, attrs):
            self._flush()
            self.main_depth += 1
            return
        if self.main_depth:
            self.main_depth += 1
            if tag in BLOCK_TAGS:
                self._flush()
            return
        if tag in BLOCK_TAGS:
            self._flush()

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag == "body":
            self.in_body = False
        if tag in DROP_TAGS:
            self.drop_depth = max(0, self.drop_depth - 1)
            return
        # Flush before decrementing, so the text lands in the bucket
        # it was collected in (hint or main), not in the body bucket.
        if self.hint_depth:
            self._flush()
            self.hint_depth -= 1
            return
        if self.main_depth:
            self._flush()
            self.main_depth -= 1
            return
        if tag in BLOCK_TAGS:
            self._flush()
        # Pop the stack to the matching open tag.
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data: str) -> None:
        if self._accept():
            self.current.append(data)

    def handle_comment(self, data: str) -> None:
        return

    def close(self) -> None:
        self._flush()
        super().close()

    def lines(self) -> list[str]:
        if self.hint_lines:
            return self.hint_lines
        if self.main_lines:
            return self.main_lines
        return self.body_lines


def normalize_line(line: str) -> str:
    """Normalize one extracted line: unescape, drop volatile tokens,
    collapse whitespace, strip. Returns "" for a line to drop."""
    text = html_module.unescape(line or "")
    text = URL_QUERY_RE.sub(r"\1", text)
    text = ISO_DATE_RE.sub("", text)
    text = ISO_TIME_RE.sub("", text)
    text = LONG_TOKEN_RE.sub("", text)
    text = WS_RE.sub(" ", text).strip()
    if not text:
        return ""
    if LAST_UPDATED_RE.match(text):
        return ""
    return text


def extract_main_text(html_text: str, selector_hint: str = "") -> list[str]:
    """Return the normalized main content lines of a page."""
    parser = MainTextParser(selector_hint)
    try:
        parser.feed(html_text or "")
        parser.close()
    except Exception:  # noqa: BLE001 - a malformed page still yields its text
        pass
    lines = []
    for raw in parser.lines():
        line = normalize_line(raw)
        if line:
            lines.append(line)
    return lines


def text_hash_and_len(lines: list[str]) -> tuple[str, int]:
    text = "\n".join(lines)
    return sha256_text(text), len(text)


def diff_summary(old_lines: list[str], new_lines: list[str]) -> dict:
    """Words added and removed, plus the first 3 changed lines."""
    old_words = set()
    for line in old_lines:
        old_words.update(line.split())
    new_words = set()
    for line in new_lines:
        new_words.update(line.split())
    added = sorted(new_words - old_words)
    removed = sorted(old_words - new_words)
    changed: list[str] = []
    matcher = difflib.SequenceMatcher(a=old_lines, b=new_lines, autojunk=False)
    for tag, _, _, j1, j2 in matcher.get_opcodes():
        if tag in ("replace", "insert"):
            for line in new_lines[j1:j2]:
                if len(changed) < 3:
                    changed.append(line[:200])
    return {
        "words_added": len(added),
        "words_removed": len(removed),
        "changed_lines": changed,
    }


def run(config_path: Path, state_path: Path, report_path: Path, offline: bool = False, fixture_file: Path | None = None) -> dict:
    config = load_json(config_path)
    entries = config.get("exams") or config if isinstance(config, dict) else []
    if isinstance(config, list):
        entries = config
    fixtures = {}
    if offline and fixture_file:
        fixtures = load_json(fixture_file) or {}
    state = load_json(state_path) or {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("exams", {})
    now = utc_now()
    changes: list[dict] = []
    resets: list[dict] = []
    errors: list[dict] = []
    checked = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        exam = str(entry.get("exam") or "").strip()
        url = str(entry.get("url") or "").strip()
        objectives_url = str(entry.get("objectives_url") or "").strip()
        selector_hint = str(entry.get("selector_hint") or "").strip()
        if not exam or not url:
            continue
        checked += 1
        prev = state["exams"].get(exam) or {}
        # Old state holds only the raw url_sha256. The first run with
        # the new code re-baselines: write the new hash, flag nothing.
        migrating = bool(prev.get("url_sha256")) and not prev.get("url_text_sha256")
        new_data: dict[str, dict] = {}
        for label, target in (("url", url), ("objectives_url", objectives_url)):
            if not target:
                continue
            try:
                if offline:
                    content = fixtures.get(target)
                    if content is None:
                        raise ValueError("no fixture for %s" % target)
                else:
                    content = fetch_url(target)
                lines = extract_main_text(content, selector_hint)
                text_hash, text_len = text_hash_and_len(lines)
                new_data[label] = {"hash": text_hash, "len": text_len, "lines": lines}
            except Exception as exc:  # noqa: BLE001 - a fetch failure is data, not a crash
                errors.append({"exam": exam, "url": target, "error": str(exc)[:200]})
                new_data[label] = {
                    "hash": prev.get(label + "_text_sha256") or "",
                    "len": prev.get(label + "_text_len") or 0,
                    "lines": prev.get(label + "_text_lines") or [],
                }
        changed_labels = []
        summaries: dict[str, dict] = {}
        for label in ("url", "objectives_url"):
            key = label + "_text_sha256"
            old = prev.get(key) or ""
            new = new_data.get(label, {}).get("hash") or ""
            if new and old and old != new:
                changed_labels.append(label)
                summaries[label] = diff_summary(
                    prev.get(label + "_text_lines") or [],
                    new_data[label]["lines"],
                )
        record = {
            "exam": exam,
            "url": url,
            "objectives_url": objectives_url,
            "selector_hint": selector_hint,
            "url_text_sha256": new_data.get("url", {}).get("hash") or prev.get("url_text_sha256") or "",
            "url_text_len": new_data.get("url", {}).get("len") or prev.get("url_text_len") or 0,
            "url_text_lines": new_data.get("url", {}).get("lines") or prev.get("url_text_lines") or [],
            "objectives_url_text_sha256": new_data.get("objectives_url", {}).get("hash") or prev.get("objectives_url_text_sha256") or "",
            "objectives_url_text_len": new_data.get("objectives_url", {}).get("len") or prev.get("objectives_url_text_len") or 0,
            "objectives_url_text_lines": new_data.get("objectives_url", {}).get("lines") or prev.get("objectives_url_text_lines") or [],
            "checked_at": now,
            "last_changed_at": prev.get("last_changed_at") or "",
        }
        if migrating:
            resets.append({"exam": exam, "checked_at": now})
            record["baseline_reset_at"] = now
        elif changed_labels:
            record["last_changed_at"] = now
            changes.append({
                "exam": exam,
                "changed": changed_labels,
                "url": url,
                "objectives_url": objectives_url,
                "checked_at": now,
                "diff": summaries,
            })
        state["exams"][exam] = record
    state["updated_at"] = now
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    if resets or changes:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        if not report_path.is_file():
            report_path.write_text("# Vendor watch report\n\nOfficial exam page changes. A flag opens a report entry for Exam. This file never changes the site or the bank.\n", encoding="utf-8")
        with report_path.open("a", encoding="utf-8") as fh:
            for rst in resets:
                fh.write("\n## %s: %s\n\n" % (now, rst["exam"]))
                fh.write("- Baseline reset: the watch now hashes normalized main content text instead of raw HTML. No change flagged.\n")
                fh.write("- Checked at: %s\n" % rst["checked_at"])
            for ch in changes:
                fh.write("\n## %s: %s\n\n" % (now, ch["exam"]))
                fh.write("- Changed: %s\n" % ", ".join(ch["changed"]))
                fh.write("- Official page: %s\n" % ch["url"])
                if ch.get("objectives_url"):
                    fh.write("- Objectives: %s\n" % ch["objectives_url"])
                for label, summary in (ch.get("diff") or {}).items():
                    fh.write("- %s: %d words added, %d words removed\n" % (
                        label, summary.get("words_added", 0), summary.get("words_removed", 0)))
                    for line in summary.get("changed_lines") or []:
                        fh.write("  - %s\n" % line)
                fh.write("- Checked at: %s\n" % ch["checked_at"])
    return {
        "checked": checked,
        "changed": len(changes),
        "changed_exams": [c["exam"] for c in changes],
        "baseline_resets": len(resets),
        "reset_exams": [r["exam"] for r in resets],
        "errors": errors,
        "error_count": len(errors),
        "state": str(state_path),
        "report": str(report_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "vendor-watch.json")
    ap.add_argument("--state", required=True, type=Path, help="State file (raw-exam docs/watch/vendor-watch-state.json)")
    ap.add_argument("--report", required=True, type=Path, help="Report file (raw-exam docs/watch/vendor-watch-report.md)")
    ap.add_argument("--offline", action="store_true", help="Read page content from --fixture-file instead of the network")
    ap.add_argument("--fixture-file", type=Path, help="JSON mapping URL to content, for --offline")
    args = ap.parse_args(argv)
    if args.offline and not args.fixture_file:
        ap.error("--offline needs --fixture-file")
    result = run(args.config, args.state, args.report, offline=args.offline, fixture_file=args.fixture_file)
    print(json.dumps({k: v for k, v in result.items() if k not in {"state", "report"}}, indent=2))
    print("state: %s" % result["state"])
    print("report: %s" % result["report"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
