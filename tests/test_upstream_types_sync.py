"""Tests for rollout step 2 (skill 0.2.21): the 32-type site sync.

The registry matches the site truth at commit 04ff67b84
(docs/plan/SITE-TYPES-AND-SIMULATOR.md): 32 types, 28 publishable,
1 enabled but not publishable (long_answer), 3 held delivery modes.
Seven more types are publishable than in ORDER-005 (active_screen,
multimedia_stimulus, testlet, simulation_ui, terminal_task, lab_task,
code_answer). audio_response is publishable and reviewer graded.
long_answer is enabled but not publishable. The 5 reviewer-graded
publishable types plus long_answer are never auto-built from a PDF:
a stem carrying one of their markers is held with that reason before
any matching rule can assign a different type. The hold reason is
"reviewer graded", not "blocked". All fixtures here are synthetic;
no real exam text is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "fidelity.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "fidelity.py").is_file():
        return vend
    return None


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


UP = _upstream_dir()
QTYPES = _load("qtypes") if UP is not None else None
CHECK_BANK = _load("check_bank") if UP is not None else None
VALIDATE = _load("validate_question_v2") if UP is not None else None


def _registry():
    return json.loads((UP / "reference" / "site-format" / "v2" / "question_types.json").read_text())


class RegistrySyncTests(unittest.TestCase):
    def setUp(self):
        if UP is None:
            self.skipTest("no upstream checkout")

    def test_counts_are_32_28_1_3(self):
        reg = _registry()
        self.assertEqual(reg["counts"], {"types": 32, "publishable": 28, "staging": 1, "blocked": 3})
        self.assertEqual(len(reg["lists"]["all"]), 32)
        self.assertEqual(len(reg["lists"]["publishable"]), 28)
        self.assertEqual(len(reg["lists"]["staging"]), 1)
        self.assertEqual(len(reg["lists"]["blocked"]), 3)

    def test_eleven_types_are_publishable(self):
        reg = _registry()
        for typ in ("multi_select_matrix", "text_cloze", "short_text", "numeric",
                    "active_screen", "multimedia_stimulus", "testlet",
                    "simulation_ui", "terminal_task", "lab_task", "code_answer"):
            self.assertTrue(reg["types"][typ]["publishable"], typ)
            self.assertTrue(reg["types"][typ]["enabled"], typ)
            self.assertIn(typ, reg["lists"]["publishable"])
            self.assertNotIn(typ, reg["lists"]["staging"])

    def test_audio_response_is_publishable_reviewer_graded(self):
        reg = _registry()
        entry = reg["types"]["audio_response"]
        self.assertEqual(entry["family"], "constructed")
        self.assertTrue(entry["enabled"])
        self.assertTrue(entry["publishable"])
        self.assertTrue(entry.get("reviewer_graded"))
        self.assertFalse(entry["auto_grade"])
        self.assertFalse(entry["uses_options"])
        self.assertIn("audio_response", reg["lists"]["publishable"])
        self.assertIn("audio_response", reg["lists"]["all"])

    def test_long_answer_is_enabled_not_publishable(self):
        reg = _registry()
        entry = reg["types"]["long_answer"]
        self.assertEqual(entry["family"], "constructed")
        self.assertTrue(entry["enabled"])
        self.assertFalse(entry["publishable"])
        self.assertTrue(entry.get("reviewer_graded"))
        self.assertFalse(entry["auto_grade"])
        self.assertFalse(entry["uses_options"])
        self.assertIn("long_answer", reg["lists"]["staging"])
        self.assertIn("long_answer", reg["lists"]["all"])

    def test_staging_is_only_long_answer(self):
        reg = _registry()
        self.assertEqual(reg["lists"]["staging"], ["long_answer"])

    def test_blocked_are_only_the_three_delivery_modes(self):
        reg = _registry()
        self.assertEqual(sorted(reg["lists"]["blocked"]),
                         ["adaptive_delivery", "sectioned_delivery", "unscored_pretest"])

    def test_reviewer_graded_fields(self):
        reg = _registry()
        for typ in ("simulation_ui", "terminal_task", "lab_task", "code_answer",
                    "audio_response", "long_answer"):
            self.assertTrue(reg["types"][typ].get("reviewer_graded"), typ)

    def test_lab_types_need_no_sandbox(self):
        reg = _registry()
        for typ in ("simulation_ui", "terminal_task", "lab_task", "code_answer"):
            self.assertFalse(reg["types"][typ].get("requires_sandbox"), typ)

    def test_containers_are_auto_graded(self):
        reg = _registry()
        for typ in ("testlet", "multimedia_stimulus"):
            self.assertTrue(reg["types"][typ]["auto_grade"], typ)

    def test_top_blocks_present(self):
        reg = _registry()
        for block in ("reveal", "choose_n_words", "adaptive", "audio_capture"):
            self.assertIn(block, reg)

    def test_top_block_values_match_site(self):
        # Exact site values from config/question_types.php at 04ff67b84
        # (Exam, step 2 fix reply). The key is sealed_feedback_modes,
        # not sealed_modes.
        reg = _registry()
        self.assertEqual(reg["adaptive"],
                         {"levels": ["easy", "medium", "hard", "expert"],
                          "start": "medium"})
        self.assertEqual(reg["reveal"]["sealed_feedback_modes"],
                         ["timed_exam"])
        self.assertEqual(reg["reveal"]["answer_fields"],
                         ["correct_option_ids", "correct_options",
                          "answer_key", "answer",
                          "server_only_answer_key", "correct_pairs",
                          "pairs", "pair_map", "correct_order",
                          "slot_keys", "correct_slots", "correct_regions",
                          "region_ids", "correct_values", "expected"])
        self.assertEqual(reg["choose_n_words"],
                         {"two": 2, "three": 3, "four": 4, "five": 5,
                          "six": 6})
        self.assertEqual(reg["audio_capture"],
                         {"mimes": ["webm", "weba", "ogg", "oga", "mp4",
                                    "m4a", "mp3", "wav"],
                          "max_kb": 10240, "dir": "audio-responses"})

    def test_note_names_32_keys(self):
        reg = _registry()
        self.assertIn("32 keys", reg["source_path_note"])


class ReviewerHoldTests(unittest.TestCase):
    def setUp(self):
        if QTYPES is None:
            self.skipTest("no upstream checkout")
        self.rules = QTYPES.load_rules()

    def _item(self, stem, options=None):
        return {"question_key": "qtest", "stem": stem,
                "options": options or {}, "answer_raw": "A" if options else "",
                "source_text": stem}

    def test_lab_with_options_holds_instead_of_single_choice(self):
        item = self._item("LAB - Sign in to the lab and create a user account.",
                          {"a": "Create it", "b": "Delete it", "c": "Reset it"})
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "lab_task")
        self.assertIn("reviewer-graded type lab_task", r["reason"])

    def test_lab_without_options_holds(self):
        item = self._item("LAB - Simulation: sign in to the lab and set up the network.")
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "lab_task")

    def test_code_with_options_holds(self):
        item = self._item("Write the code that sorts the list.",
                          {"a": "Use sort()", "b": "Use reverse()"})
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "code_answer")
        self.assertIn("reviewer-graded type code_answer", r["reason"])

    def test_simulation_holds(self):
        item = self._item("SIMULATION - A sharing rule has been deleted. What should be done?")
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "simulation_ui")

    def test_terminal_holds(self):
        item = self._item("In the terminal, type the command that lists the files.",
                          {"a": "ls", "b": "cd"})
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "terminal_task")

    def test_audio_holds(self):
        item = self._item("Record your answer to the question.")
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "audio_response")

    def test_long_answer_holds(self):
        item = self._item("Write a long answer explaining the design.")
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertTrue(r["held"])
        self.assertEqual(r["type"], "long_answer")

    def test_plain_choice_question_still_exports(self):
        item = self._item("Which service stores objects in buckets?",
                          {"a": "Block storage", "b": "Object storage"})
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertFalse(r["held"])
        self.assertEqual(r["type"], "single_choice")

    def test_laboratory_word_is_not_a_lab_marker(self):
        item = self._item("Which laboratory result confirms the diagnosis?",
                          {"a": "Blood test", "b": "X-ray"})
        r = QTYPES.classify_detailed(item, rules=self.rules)
        self.assertNotEqual(r["type"], "lab_task")


class BankAndCheckerTests(unittest.TestCase):
    def setUp(self):
        if CHECK_BANK is None or VALIDATE is None:
            self.skipTest("no upstream checkout")

    def test_check_bank_knows_32_types(self):
        self.assertEqual(len(CHECK_BANK.DEFAULT_TYPES), 32)
        self.assertIn("audio_response", CHECK_BANK.DEFAULT_TYPES)
        self.assertIn("long_answer", CHECK_BANK.DEFAULT_TYPES)

    def test_checker_accepts_the_two_new_types(self):
        reg = _registry()
        for typ in ("audio_response", "long_answer"):
            errs = VALIDATE.check_registry(
                {"question_key": "qtest", "type": typ}, reg, "test.json")
            self.assertEqual(errs, [], typ)

    def test_checker_rejects_unknown_type_with_registry_count(self):
        reg = _registry()
        errs = VALIDATE.check_registry(
            {"question_key": "qtest", "type": "not_a_type"}, reg, "test.json")
        self.assertEqual(len(errs), 1)
        self.assertIn("32-key", errs[0])


if __name__ == "__main__":
    unittest.main()
