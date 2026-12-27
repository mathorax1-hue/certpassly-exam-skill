"""Offline synthetic tests only. Emit one JSON record per suite on stdout."""
import json
from pathlib import Path
import subprocess
import sys

SUITES = {
    "CONT-001": ["phase2_admit", "phase2_translate_saved", "phase2_emit_saved", "phase2_worker"],
    "CONT-002": ["phase3_verifier", "phase3_return"],
    "CONT-003": ["phase4_writer"],
    "OD-11": ["site_import_gate", "run_site_import_gate_commands"],
}


def main():
    failed = False
    for name, tests in SUITES.items():
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
                   "--tb=short", *(f"tests/test_{test}.py" for test in tests)]
        code = subprocess.run(command, cwd=Path(__file__).resolve().parents[1], stdout=sys.stderr).returncode
        print(json.dumps(dict(suite=name, command=command, exit_code=code)), flush=True)
        failed |= code != 0
    return int(failed)


if __name__ == "__main__":
    sys.exit(main())
