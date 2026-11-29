"""Tests for scripts/researched_keys.py.

A researched key is an answer settled by research against official
vendor documentation (source URL + quoted line + confidence), accepted
by the reviewer, and marked "researched, not owner-confirmed". The
loader returns only complete, accepted records; anything else is
skipped, never guessed. All fixtures here are synthetic; no real exam
text or key is used.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import researched_keys as RK


def _record(key, status="researched, not owner-confirmed",
            typ="yes_no_matrix", sources=None):
    if sources is None:
        sources = [{"statement": 1,
                    "url": "https://learn.example.com/docs/page",
                    "quote": "The official page states the answer."}]
    return {"question_key": "TEST-q001", "key": key, "type": typ,
            "status": status, "sources": sources,
            "confidence": "High"}


class ResearchedKeysTests(unittest.TestCase):
    def _load(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "researched-keys.json"
            path.write_text(json.dumps({"exam": "TEST", "keys": rows}),
                            encoding="utf-8")
            return RK.load_researched_keys(None, "TEST", explicit=str(path))

    def test_complete_record_loads(self):
        out = self._load([_record(["yes", "no", "yes"])])
        self.assertEqual(sorted(out), ["q001"])
        self.assertEqual(out["q001"]["key"], ["yes", "no", "yes"])
        self.assertEqual(out["q001"]["status"],
                         "researched, not owner-confirmed")

    def test_needs_owner_status_is_skipped(self):
        out = self._load([_record(["yes", "no", "yes"],
                                  status="needs owner")])
        self.assertEqual(out, {})

    def test_missing_sources_are_skipped(self):
        out = self._load([_record(["yes", "no", "yes"], sources=[])])
        self.assertEqual(out, {})

    def test_source_without_quote_is_skipped(self):
        bad = [{"statement": 1,
                "url": "https://learn.example.com/docs/page",
                "quote": ""}]
        out = self._load([_record(["yes", "no", "yes"], sources=bad)])
        self.assertEqual(out, {})

    def test_source_without_url_is_skipped(self):
        bad = [{"statement": 1, "url": "",
                "quote": "The official page states the answer."}]
        out = self._load([_record(["yes", "no", "yes"], sources=bad)])
        self.assertEqual(out, {})

    def test_non_yes_no_type_is_skipped(self):
        out = self._load([_record(["yes", "no", "yes"],
                                  typ="single_choice")])
        self.assertEqual(out, {})

    def test_non_yes_no_key_value_is_skipped(self):
        out = self._load([_record(["yes", "maybe", "yes"])])
        self.assertEqual(out, {})

    def test_empty_key_is_skipped(self):
        out = self._load([_record([])])
        self.assertEqual(out, {})

    def test_incomplete_records_are_skipped_but_complete_kept(self):
        rows = [_record(["yes", "no", "yes"]),
                _record(["no", "no", "yes"], status="needs owner"),
                _record(["yes", "yes", "yes"], sources=[])]
        rows[0]["question_key"] = "TEST-q001"
        rows[1]["question_key"] = "TEST-q002"
        rows[2]["question_key"] = "TEST-q003"
        out = self._load(rows)
        self.assertEqual(sorted(out), ["q001"])

    def test_missing_file_loads_empty(self):
        self.assertEqual(RK.load_researched_keys(None, "TEST",
                                                  explicit="/no/such/file.json"),
                         {})

    def test_long_form_key_is_normalized_to_split_key(self):
        # The overlay may write "TEST-q001"; the loader keys it by
        # the split key "q001", matching the owner-corrections
        # convention, so the export finds it.
        row = _record(["yes", "no", "yes"])
        row["question_key"] = "TEST-q001"
        out = self._load([row])
        self.assertEqual(sorted(out), ["q001"])

    def test_docs_candidate_path_is_found(self):
        # The overlay lives under docs/ in raw-exam (pushes there may
        # only add files under docs/); the loader finds
        # docs/musi/researched-keys/<exam>.json without an explicit path.
        row = _record(["yes", "no", "yes"])
        row["question_key"] = "TEST-q001"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "docs" / "musi" / "researched-keys" / "TEST.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"exam": "TEST", "keys": [row]}),
                            encoding="utf-8")
            self.assertEqual(RK.find_researched_keys_path(tmp, "TEST"),
                             str(path))
            out = RK.load_researched_keys(tmp, "TEST")
            self.assertEqual(sorted(out), ["q001"])


if __name__ == "__main__":
    unittest.main()
