"""Reference oracle for ambiguous answer keys in identical learner content."""

from collections import defaultdict
from dataclasses import dataclass
import json
import re


def _json(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False)


def _normalise_content(value):
    if isinstance(value, str):
        return re.sub(r"\s+", " ", value).strip()
    if isinstance(value, list):
        return [_normalise_content(item) for item in value]
    if isinstance(value, dict):
        return {key: _normalise_content(item) for key, item in value.items()}
    return value


def _answer_signature(question_type, answer):
    if answer is None or answer == "" or answer == [] or answer == {}:
        return None
    if question_type == "multiple_select" and isinstance(answer, list):
        return _json(sorted(_json(item) for item in answer))
    if question_type in {"match", "matching"} and isinstance(answer, list):
        return _json(sorted(_json(item) for item in answer))
    return _json(answer)


@dataclass(frozen=True)
class Conflict:
    question_id: str
    reason: str
    conflicting_ids: tuple[str, ...]


def group_conflicts(questions):
    """Return a reason for every usable key in each conflicting group."""
    groups = defaultdict(list)
    for question in questions:
        typ = question["type"]
        signature = _answer_signature(
            typ, (question.get("answer") or {}).get("answer_key"))
        if signature is not None:
            group = (typ, _json(_normalise_content(question["learner"])))
            groups[group].append((question["question_key"], signature))

    result = []
    for members in groups.values():
        for question_id, signature in members:
            others = tuple(sorted({
                other_id for other_id, other_signature in members
                if other_id != question_id and other_signature != signature
            }))
            if others:
                result.append(Conflict(question_id, "conflicting_key", others))
    return tuple(sorted(result, key=lambda row: (row.question_id, row.conflicting_ids)))
