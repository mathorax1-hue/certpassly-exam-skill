import importlib.util
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]
SCANNER = ROOT / "scripts" / "check_log_leak.py"
if not SCANNER.exists():
    SCANNER = Path(__file__).with_name("check_log_leak.py")
spec = importlib.util.spec_from_file_location("check_log_leak", SCANNER)
scanner = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scanner)


class ReviewLogEchoTest(unittest.TestCase):
    def setUp(self):
        self.arg = '--out "$OUT/review/$GITHUB_RUN_ID/index.html" > /dev/null'
        self.command = (
            'python3 skill/scripts/render_review_page.py --pack-dir '
            '"$OUT/review/$GITHUB_RUN_ID" ' + chr(92)
        )

    def line(self, s):
        return "2026-01-01T00:00:00.0000000Z \x1b[36;1m" + s + "\x1b[0m"

    def scan(self, text, target="index.html"):
        return scanner.scan_text(text, [target])

    def echoed_pair(self):
        return self.line(self.command) + "\n" + self.line("  " + self.arg)

    def test_static_echo(self):
        self.assertFalse(self.scan(self.echoed_pair())["leak"])

    def test_same_name_in_runtime_output_remains_detected(self):
        self.assertEqual(self.scan(self.echoed_pair() + "\nRuntime output index.html")["phrase_hits"], 1)

    def test_isolated_or_changed_echo_remains_detected(self):
        for log in (self.line(self.arg), self.line(self.command) + "\n" + self.line(self.arg + " extra"),
                    self.line("other " + self.command) + "\n" + self.line(self.arg)):
            with self.subTest(log=log):
                self.assertEqual(self.scan(log)["phrase_hits"], 1)

    def test_secrets_and_other_phrases_remain_detected(self):
        self.assertEqual(self.scan(self.echoed_pair() + "\nBearer " + "x" * 24)["secret_hits"], 1)
        text = "Synthetic private training material stays in scope"
        self.assertEqual(self.scan(self.echoed_pair() + "\n" + text, text)["phrase_hits"], 1)


if __name__ == "__main__":
    unittest.main()
