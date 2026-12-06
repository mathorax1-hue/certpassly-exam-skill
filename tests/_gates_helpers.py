"""Shared helpers for the site-gates test files.

Loads scripts/check_site_gates.py once and gives every test file one
way to run all gates and read one gate's row. All fixtures are
synthetic; no real exam content, no question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_site_gates.py"
spec = importlib.util.spec_from_file_location("check_site_gates", SCRIPT)
gates = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gates)

CFG = gates.load_config()


def load_script(name: str):
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    module_spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(module_spec)
    module_spec.loader.exec_module(module)
    return module


def run(inputs: dict) -> dict:
    return gates.check_all(dict(inputs), CFG)


def gate(inputs: dict, gate_id: str) -> dict:
    for row in run(inputs)["gates"]:
        if row["gate"] == gate_id:
            return row
    raise AssertionError(f"gate {gate_id} missing from the report")


def vendor(**overrides) -> dict:
    record = {
        "slug": "synthetic-vendor",
        "name": "Synthetic Vendor",
        "status": "active",
        "sources": [{"url": "https://www.vendor-official.example/",
                     "verified_at": "2026-12-01"}],
    }
    record.update(overrides)
    return record


def certification(**overrides) -> dict:
    record = {
        "name": "Synthetic Certification",
        "code": "SYN-100",
        "level": "associate",
        "status": "active",
        "sources": [{"url": "https://www.vendor-official.example/cert",
                     "verified_at": "2026-12-01"}],
    }
    record.update(overrides)
    return record


def exam(**overrides) -> dict:
    record = {
        "code": "SYN-100",
        "name": "Synthetic Exam 100",
        "slug": "syn-100",
        "status": "draft",
        "format_description": "A synthetic exam description that is "
                              "long enough to pass the gate.",
        "seo_title": "Synthetic Exam 100 Practice",
        "seo_description": "A synthetic practice exam description "
                           "that is long enough to pass the gate.",
        "reviewed_at": "2026-12-01",
        "reviewer": "reviewer@example.invalid",
        "official_reference": "https://www.vendor-official.example/syn-100",
    }
    record.update(overrides)
    return record


def version(**overrides) -> dict:
    record = {
        "version_code": "2026-01-01",
        "effective_date": "2026-01-01",
        "is_current": True,
        "source_url": "https://www.vendor-official.example/syn-100",
    }
    record.update(overrides)
    return record


def domains() -> list:
    return [{"number": 1, "name": "Synthetic Domain One",
             "weight_percentage": 100,
             "topics": [{"key": "synthetic-domain-one",
                         "name": "Synthetic Topic One"}]}]


def template_question(key="q001", prompt=None, options=4) -> dict:
    return {
        "key": key,
        "topic": "Synthetic Domain One",
        "type": "single_choice",
        "difficulty": "medium",
        "prompt": prompt or ("A synthetic question prompt that is long "
                             "enough to pass every length gate."),
        "options": [
            {"letter": chr(65 + i), "text": f"Synthetic option {i}",
             "is_correct": i == 0,
             "rationale": "A synthetic option rationale that is long "
                          "enough to pass the gate."}
            for i in range(options)
        ],
        "explanation": "A synthetic core explanation that is long "
                       "enough to pass the fifty character gate.",
        "references": [{"title": "Synthetic Guide",
                        "url": "https://www.vendor-official.example/guide",
                        "verified_at": "2026-12-01"}],
    }


def template_v1(**overrides) -> dict:
    record = {
        "template_version": "certpassly.exam.v1",
        "vendor": {"slug": "synthetic-vendor",
                   "name": "Synthetic Vendor"},
        "certification": {"name": "Synthetic Certification",
                          "code": "SYN-100", "level": "associate"},
        "exam": {"code": "SYN-100", "name": "Synthetic Exam 100",
                 "slug": "syn-100",
                 "facts": {"duration_minutes": 90,
                           "official_question_count": 10,
                           "passing_score": 700,
                           "source_url": "https://www.vendor-official.example/syn-100",
                           "verified_at": "2026-12-01"}},
        "version": {"version_code": "2026-01-01",
                    "effective_date": "2026-01-01",
                    "source_url": "https://www.vendor-official.example/syn-100"},
        "sections": [{"number": 1, "name": "Synthetic Domain One",
                      "weight_percentage": 100,
                      "topics": [{"key": "Synthetic Domain One",
                                  "name": "Synthetic Topic One"}]}],
        "questions": [template_question()],
    }
    record.update(overrides)
    return record


def explanation(key="q001", **overrides) -> dict:
    record = {
        "question_key": key,
        "topic": "Synthetic Domain One",
        "explanation": "A synthetic core explanation that is long "
                       "enough to pass the fifty character gate.",
        "rationales": {
            "A": "A synthetic option rationale that is long enough.",
            "B": "A synthetic option rationale that is long enough.",
            "C": "A synthetic option rationale that is long enough.",
            "D": "A synthetic option rationale that is long enough.",
        },
        "references": [{"title": "Synthetic Guide",
                        "url": "https://www.vendor-official.example/guide",
                        "verified_at": "2026-12-01"}],
        "reviewer": "reviewer@example.invalid",
        "author": "author@example.invalid",
        "content_hash": "a" * 64,
        "last_review_hash": "a" * 64,
    }
    record.update(overrides)
    return record
