"""P24 doctor tests (ORDER-026, FULL-PLAN 21.14).

The doctor runs offline in check mode and never prints a secret
value. Synthetic fixtures only. No network.
"""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"
VENV_PY = Path("/home/hatch/workspace/projects/certpassly/"
               "certpassly-exam-skill/.venv/bin/python")
PY = str(VENV_PY) if VENV_PY.is_file() else sys.executable

SECRET_VALUE = "ghp_sentinel_value_never_print_this"


class TestDoctorFreshStart(unittest.TestCase):
    def run_doctor(self, env_extra: dict) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.pop("GITHUB_TOKEN", None)
        env.update(env_extra)
        return subprocess.run(
            [PY, str(SCRIPTS / "doctor_fresh_start.py"), "--check"],
            capture_output=True, text=True, env=env, cwd=str(ROOT))

    def test_doctor_runs_offline_and_passes_with_token_set(self):
        result = self.run_doctor({"GITHUB_TOKEN": SECRET_VALUE})
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS python version", result.stdout)
        self.assertIn("PASS doc docs/START-HERE.md", result.stdout)
        self.assertIn("PASS golden tests/golden/2V0-21.23/counts.json",
                      result.stdout)
        self.assertIn("All checks passed", result.stdout)

    def test_doctor_never_prints_secret_values(self):
        result = self.run_doctor({"GITHUB_TOKEN": SECRET_VALUE})
        self.assertNotIn(SECRET_VALUE, result.stdout)
        self.assertNotIn(SECRET_VALUE, result.stderr)

    def test_doctor_fails_only_the_secret_check_without_token(self):
        result = self.run_doctor({})
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL secret GITHUB_TOKEN", result.stdout)
        self.assertNotIn("FAIL python version", result.stdout)
        self.assertNotIn("FAIL doc docs/START-HERE.md", result.stdout)

    def test_start_here_links_every_role_doc_and_rule_file(self):
        text = (ROOT / "docs" / "START-HERE.md").read_text(encoding="utf-8")
        for rel in ("docs/ROLE-SUPERVISOR.md", "docs/ROLE-WORKER.md",
                    "docs/WORKER-PLAYBOOK.md", "docs/SELF-SCHEDULE.md"):
            self.assertIn(rel, text, f"START-HERE must link {rel}")
        for rel in ("config/worker_rules/W-RES-01.md",
                    "config/worker_rules/W-HOLD-01.md",
                    "config/worker_rules/W-CLAIM-01.md",
                    "config/worker_rules/W-STYLE-01.md",
                    "config/worker_rules/training-drill.md",
                    "config/supervisor_rules/S-APPROVE-01.md",
                    "config/supervisor_rules/S-VERIFY-01.md"):
            self.assertIn(rel, text, f"START-HERE must link {rel}")

    def test_group_c_files_are_pure_ascii(self):
        paths = [
            ROOT / "docs" / "START-HERE.md",
            ROOT / "docs" / "ROLE-SUPERVISOR.md",
            ROOT / "docs" / "ROLE-WORKER.md",
            ROOT / "docs" / "SELF-SCHEDULE.md",
            ROOT / "docs" / "RULES-CHANGELOG.md",
            ROOT / "docs" / "certified-workers.json",
            ROOT / "docs" / "RAW-EXAM-README-OPENER.md",
            ROOT / "scripts" / "doctor_fresh_start.py",
            ROOT / "scripts" / "onboarding_drill.py",
            ROOT / "scripts" / "generate_self_schedule.py",
            ROOT / "scripts" / "worker_state.py",
        ]
        for path in paths:
            raw = path.read_bytes()
            non_ascii = [b for b in raw if b > 127]
            self.assertEqual(non_ascii, [], f"{path} has non-ASCII bytes")


if __name__ == "__main__":
    unittest.main()
