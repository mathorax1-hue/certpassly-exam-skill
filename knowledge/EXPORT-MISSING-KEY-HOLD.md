# Missing export key kept under a specific hold code

An export hold with no detected text key or marked choices previously appeared
as generic `held`. The public reason normalizer split the exact producer phrase
at its semicolon, so the remaining words missed all known reason mappings.
The runner now recognizes that exact diagnosis before stripping detail and
emits `answer_key_not_detected`. No release gate, disposition, or answer changes.
Other key failures and arbitrary private detail still use the safe fallback.

Regression: `PYTHONPATH=src python -m pytest -q tests/test_export_missing_key_hold_reason.py`.
Fixtures are synthetic; the test requires Python and pytest only. No network
access or writes to exam data are needed. Review and exact-commit CI are required.
