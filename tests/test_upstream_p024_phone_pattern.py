"""Tests for ORDER-008 Phase B patch p024 (skill 0.2.46).

p024: the phone contact pattern in config/pipeline.example.yaml matched
IPv4 addresses, so the splitter stripped whole stem and option lines
that contained an IP address. In HPE6-A78 the old pattern removed 12
lines from 4 questions: q028 lost options B and D plus a stem line, q046
lost options A and B plus a stem line, q067 lost options A, B and C plus
a stem line, and q103 (exported) lost two stem lines. The new pattern
requires at least 10 digits and blocks any digit run that contains a
dotted quad, so IP addresses survive while real phone numbers are still
denied. The seller-contact rule is unchanged: phone numbers, emails,
social links and free-update lines are still removed.

All fixtures here are synthetic; no real exam text is used. IPs are
TEST-NET documentation addresses (192.0.2.0/24, 198.51.100.0/24) and
phone numbers use the fictional 555-01xx range. Skipped unless a
patched upstream checkout is available (CERTPASSLY_UPSTREAM or
skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "extract_owner_pdf.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "extract_owner_pdf.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name):
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


EOP = _load("extract_owner_pdf") if UP is not None else None
SS = _load("site_settings") if UP is not None else None

# The old phone pattern, kept as the regression anchor: it matched every
# IP line below, which is the bug p024 fixes.
OLD_PHONE = r"(?<![\w.])\+?\d[\d\s().\-]{8,}\d(?![\w.])"

IP_LINES = [
    "Route the packet to 192.0.2.10 and drop the packet to 198.51.100.5",
    "Send logs to a syslog server at 192.0.2.15 at the standard TCP port (514)",
    "Only stations in subnet 192.168.2.0/24 can access the switch",
    "The servers are on the other side of the firewall 192.0.2.10 198.51.100.5",
    "B. It permits the packet to 192.0.2.10 and drops the packet to 198.51.100.5",
]

SELLER_LINES = [
    "Call +1 555 010 1234 for support",
    "Reach us at 555-010-1234",
    "(555) 010-1234",
    "admin@example.com",
    "Visit facebook.com/example for details",
    "Get a free update now",
]


def _deny():
    cfg = UP / "config" / "pipeline.example.yaml"
    settings = SS.load(explicit=str(cfg))
    return EOP.compile_deny(settings)


@unittest.skipUnless(UP is not None, "upstream checkout not available")
class TestPhonePatternIp(unittest.TestCase):
    def test_old_pattern_matched_ip_lines(self):
        import re
        old = re.compile(OLD_PHONE)
        for line in IP_LINES:
            self.assertIsNotNone(old.search(line), line)

    def test_new_pattern_keeps_ip_lines(self):
        deny = _deny()
        for line in IP_LINES:
            self.assertIsNone(deny.search(line), line)

    def test_new_pattern_still_denies_seller_lines(self):
        deny = _deny()
        for line in SELLER_LINES:
            self.assertIsNotNone(deny.search(line), line)

    def test_split_keeps_ip_options(self):
        deny = _deny()
        layout = {"start": "QUESTION n", "answer": "Correct Answer:",
                  "profile": "question_n_correct_answer"}
        els = [
            {"k": "txt", "t": "QUESTION 1", "page": 1},
            {"k": "txt", "t": "Refer to the exhibit. A host is connected to a controller.", "page": 1},
            {"k": "txt", "t": "The exhibit shows firewall rules for two addresses, both of which are on the other side of the firewall 192.0.2.10 198.51.100.5", "page": 1},
            {"k": "txt", "t": "What correctly describes how the controller treats packets to these addresses?", "page": 1},
            {"k": "txt", "t": "A. It drops both of the packets", "page": 1},
            {"k": "txt", "t": "B. It permits the packet to 192.0.2.10 and drops the packet to 198.51.100.5", "page": 1},
            {"k": "txt", "t": "C. It permits both of the packets", "page": 1},
            {"k": "txt", "t": "D. It drops the packet to 192.0.2.10 and permits the packet to 198.51.100.5.", "page": 1},
            {"k": "txt", "t": "Correct Answer: C", "page": 1},
        ]
        split, cleanups, unparsed = EOP.split_items(els, layout, deny)
        q = split["q001"]
        self.assertEqual(sorted(q["options"]), ["a", "b", "c", "d"])
        self.assertIn("192.0.2.10", q["options"]["b"])
        self.assertIn("198.51.100.5", q["options"]["d"])
        self.assertIn("192.0.2.10", q["stem"])
        self.assertEqual(q["answer_raw"], "C")
        self.assertEqual(
            [c for c in cleanups
             if c.get("reason", "").startswith("branding or contact")], [])


if __name__ == "__main__":
    unittest.main()
