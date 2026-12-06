"""Synthetic tests for scripts/alt_text.py (P35).

All content is invented. No real exam content, no real answer keys,
no real images. The fictional vendor is Acme Cloud, exam ACM-100.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "alt_text.py"
spec = importlib.util.spec_from_file_location("alt_text", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

QUESTION = {
    "question_id": "ACM-100-q001",
    "stem": "Which component routes traffic to the servers?",
    "options": [
        {"label": "A", "text": "Firewall"},
        {"label": "B", "text": "Load balancer"},
        {"label": "C", "text": "Router"},
        {"label": "D", "text": "Switch"},
    ],
    "key": "B",
}

DESCRIPTION = ("A diagram of a cloud network with three servers "
               "connected to a central box with arrows.")


def _setup(root: Path, desc: dict) -> tuple[Path, Path, Path]:
    image = root / "q001.png"
    image.write_bytes(b"\x89PNG\r\n\x1a\n")
    (root / "q001.png.desc.json").write_text(json.dumps(desc),
                                             encoding="utf-8")
    question = root / "question.json"
    question.write_text(json.dumps(QUESTION), encoding="utf-8")
    return image, question, root / "alt.json"


class AltTextTests(unittest.TestCase):
    def test_fixture_image_gets_alt_text_matching_what_it_shows(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            image, question, out = _setup(root, {"description": DESCRIPTION})
            code = tool.main(["--image", str(image),
                              "--question", str(question),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            record = json.loads(out.read_text(encoding="utf-8"))
            self.assertTrue(record["passed"])
            self.assertEqual(record["source"], "composed")
            self.assertIn("three servers connected to a central box",
                          record["alt_text"])
            self.assertIn("Which component routes traffic to the servers?",
                          record["alt_text"])
            self.assertIn("P35-INVENTED", record["passed_rules"])
            self.assertIn("P35-ANSWER", record["passed_rules"])
            self.assertIn("P18-SENTENCE", record["passed_rules"])

    def test_fixture_with_invented_fact_fails_the_check(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            image, question, out = _setup(root, {
                "description": DESCRIPTION,
                "draft_alt_text": ("A diagram of a red database server "
                                   "with a backup tape drive."),
            })
            code = tool.main(["--image", str(image),
                              "--question", str(question),
                              "--out", str(out)])
            self.assertEqual(code, 1)
            record = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(record["passed"])
            self.assertIn("P35-INVENTED", record["failed_rules"])
            self.assertTrue(any("red" in r and "database" in r
                                for r in record["reasons"]))

    def test_alt_text_that_hints_the_answer_fails(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            image, question, out = _setup(root, {
                "description": DESCRIPTION,
                "draft_alt_text": ("A diagram of a cloud network with "
                                   "three servers. Option B is the "
                                   "load balancer."),
            })
            code = tool.main(["--image", str(image),
                              "--question", str(question),
                              "--out", str(out)])
            self.assertEqual(code, 1)
            record = json.loads(out.read_text(encoding="utf-8"))
            self.assertFalse(record["passed"])
            self.assertIn("P35-ANSWER", record["failed_rules"])

    def test_missing_description_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            image = root / "q001.png"
            image.write_bytes(b"\x89PNG\r\n\x1a\n")
            question = root / "question.json"
            question.write_text(json.dumps(QUESTION), encoding="utf-8")
            out = root / "alt.json"
            code = tool.main(["--image", str(image),
                              "--question", str(question),
                              "--out", str(out)])
            self.assertEqual(code, 2)
            self.assertFalse(out.is_file())


if __name__ == "__main__":
    unittest.main()
