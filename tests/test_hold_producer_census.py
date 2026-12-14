"""Producer diagnostics stay specific without relaxing any hold."""
from pathlib import Path
import runpy
normalize = runpy.run_path(str(Path(__file__).resolve().parents[1] /
    "scripts" / "run_three_phase.py"))["_public_reason"]

def test_producer_clauses_are_public_safe():
    for text,code in (
        ("HOTSPOT marker is present but regions were not read reliably", "hotspot_regions_unreadable"),
        ("text cloze item also has lettered options; PRIVATE_FRAGMENT", "text_cloze_conflicting_choices"),
        ("ordering needs at least two lettered steps", "ordering_too_few_steps"),
        ("ordering answer does not use every step exactly once (the site ordering type has no unused steps)", "ordering_steps_unresolved"),
        ("type rules not unique: PRIVATE_FRAGMENT", "type_rules_ambiguous"),
        ("case study: PRIVATE_FRAGMENT", "case_study_context_unresolved"),
        ("key must be a single index; no text key and no pixel marks; OCR words below 90: PRIVATE_FRAGMENT", "answer_key_not_detected"),
        ("key must be a single index; answer letter C has no matching option", "answer_option_not_found"),
    ):
        assert normalize(text)==code

def test_prefix_lookalikes_are_not_accepted():
    for text in ("case study:", "type rules not unique:", '"case study: private fragment"',
                 "more ordering needs at least two lettered steps", "key must be a single index maybe", "key must be a single index; conflicting owner key"):
        assert normalize(text)=="held"
