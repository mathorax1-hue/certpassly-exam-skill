"""Unified strict package gate (t183 Builder).

Every section is mandatory: manifest, receipts, reconciliation,
writing, media. Missing input is a failure, never a skip, and all
section failures are reported together without masking. Sections are
injected callables returning failure lists, so existing helpers plug
in without duplication. No destination output is produced here.
"""
from __future__ import annotations

SECTIONS = ("manifest", "receipts", "reconciliation", "writing", "media")


def run_strict_gate(sections):
    """sections: {name: callable() -> list of failure strings}.

    Returns {"pass": bool, "failures": {section: [failures]}}.
    A missing or non-callable section fails by name. A section that
    raises fails with its error named, other sections still run.
    """
    failures = {}
    for name in SECTIONS:
        fn = (sections or {}).get(name)
        if not callable(fn):
            failures[name] = ["missing mandatory section: %s" % name]
            continue
        try:
            result = fn() or []
        except Exception as exc:  # section failure, never a skip
            failures[name] = ["section raised: %s" % exc]
            continue
        if result:
            failures[name] = [str(item) for item in result]
    unknown = sorted(set(sections or {}) - set(SECTIONS))
    if unknown:
        failures["unknown"] = ["unknown sections: %s" % ", ".join(unknown)]
    return {"pass": not failures, "failures": failures}
