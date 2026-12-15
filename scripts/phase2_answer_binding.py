"""Bind research tasks and reviewed answers without changing source answers."""
from phase2_admit import SHA64, fields, matches, require, sha
from phase2_translate_saved import canonical


def bind_question(scope, revision, handoff_sha, receipt_sha, question):
    """Build an ordered contract from a coordinator-validated question revision."""
    require(matches(SHA64, revision) and matches(SHA64, handoff_sha)
            and matches(SHA64, receipt_sha), "invalid_binding_pins")
    vendor, exam, version, run_id, kind, item = scope
    identity = dict(vendor=vendor, exam=exam, version=version, run_id=run_id,
                    kind=kind, item=item, revision=revision, handoff_sha256=handoff_sha,
                    saved_receipt_sha256=receipt_sha)
    contract = dict(identity=identity, type=question["type"], choices=[])
    if kind == "answer_and_explanation":
        require(question["type"] in ("single_choice", "multiple_select"),
                "unsupported_answer_binding_type")
        learner = question["learner"]
        choices = learner.get("choices") if isinstance(learner, dict) else None
        require(type(choices) is list and 2 <= len(choices) <= 512
                and all(type(choice) is list and bool(choice) for choice in choices),
                "invalid_choice_payload")
        for position, choice in enumerate(choices):
            option_id = "choice-" + sha(canonical(dict(
                namespace="certpassly-phase2-choice-id-v1", identity=identity, position=position)))
            digest = sha(canonical(dict(namespace="certpassly-phase2-choice-v1",
                   identity=identity, position=position, option_id=option_id, option=choice)))
            contract["choices"].append(dict(option_id=option_id, option_sha256=digest,
                                            position=position))
        interaction = learner.get("interaction", {})
        require(isinstance(interaction, dict), "invalid_choice_interaction")
        choose_n = interaction.get("choose_n")
        if choose_n is not None:
            require(type(choose_n) is int and 1 <= choose_n <= len(choices)
                    and (question["type"] != "single_choice" or choose_n == 1),
                    "invalid_choice_count")
        contract["choose_n"] = 1 if question["type"] == "single_choice" else choose_n
    contract["binding_sha256"] = sha(canonical(
        dict(namespace="certpassly-phase2-question-binding-v1", contract=contract)))
    return contract


def check_answer(answer, contract):
    """Return exact zero-based source positions, never match by text or suffix."""
    fields(answer, "choices", "invalid_answer_shape")
    choices = answer["choices"]
    require(type(choices) is list and 1 <= len(choices) <= len(contract["choices"]),
            "invalid_answer_selection_count")
    count = contract["choose_n"]
    require(count is None or len(choices) == count, "invalid_answer_selection_count")
    expected = {row["option_id"]: row for row in contract["choices"]}
    seen, positions = set(), []
    for row in choices:
        fields(row, "option_id option_sha256", "invalid_answer_choice_fields")
        ident, digest = row["option_id"], row["option_sha256"]
        require(type(ident) is str and ident in expected and ident not in seen
                and digest == expected[ident]["option_sha256"], "answer_choice_binding_mismatch")
        seen.add(ident)
        positions.append(expected[ident]["position"])
    return tuple(sorted(positions))
