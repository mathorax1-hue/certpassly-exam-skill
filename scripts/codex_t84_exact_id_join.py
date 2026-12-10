"""Exact, exam-scoped joins for historical question evidence."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
import re

_BARE_ID = re.compile(r"q[0-9]+", re.ASCII)
_FULL_ID = re.compile(r"(.+)-(q[0-9]+)", re.ASCII)


@dataclass(frozen=True)
class Resolution:
    source_id: str
    question_id: str | None
    status: str
    candidates: tuple[str, ...] = ()


class QuestionIds:
    """Build from the trusted site and disposition ledgers for one run."""

    def __init__(self, trusted_ids: Iterable[str], *, exam: str):
        if not exam:
            raise ValueError("exam is required")
        self._exam = exam
        self._ids = frozenset(trusted_ids)
        aliases = defaultdict(set)
        for question_id in self._ids:
            match = _FULL_ID.fullmatch(question_id)
            if match:
                aliases[match[2]].add(question_id)
        self._aliases = {key: tuple(sorted(ids)) for key, ids in aliases.items()}

    def resolve(self, source_id: str) -> Resolution:
        if not _BARE_ID.fullmatch(source_id):
            if source_id in self._ids:
                return Resolution(source_id, source_id, "exact")
            return Resolution(source_id, None, "unknown")

        candidates = self._aliases.get(source_id, ())
        if not candidates and source_id in self._ids:
            return Resolution(source_id, source_id, "exact")
        if len(candidates) > 1:
            return Resolution(source_id, None, "ambiguous", candidates)
        if candidates == (f"{self._exam}-{source_id}",):
            return Resolution(source_id, candidates[0], "legacy", candidates)
        return Resolution(source_id, None, "unknown", candidates)

    def join(self, source_ids: Iterable[str]) -> tuple[Resolution, ...]:
        """Sort for reproducibility. Preserve one result per input occurrence."""
        return tuple(self.resolve(source_id) for source_id in sorted(source_ids))


def split_flag_membership(
    rows: Iterable[Resolution], shipped_ids: Iterable[str],
) -> tuple[tuple[Resolution, ...], tuple[Resolution, ...]]:
    shipped = frozenset(shipped_ids)
    on_site, quarantine = [], []
    for row in rows:
        (on_site if row.question_id in shipped else quarantine).append(row)
    return tuple(on_site), tuple(quarantine)


def disposition_difference(expected: Iterable[str], actual: Iterable[str]):
    """Return missing and extra occurrences, including same-count substitutions."""
    expected_counts, actual_counts = Counter(expected), Counter(actual)
    return (
        tuple(sorted((expected_counts - actual_counts).elements())),
        tuple(sorted((actual_counts - expected_counts).elements())),
    )
