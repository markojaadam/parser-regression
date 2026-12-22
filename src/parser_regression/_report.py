from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from ._values import encode


@dataclass(frozen=True)
class ErrorRecord:
    """One parser side failing on one fixture. Messages are deliberately not kept."""

    fixture_index: int
    side: str
    error_type: str


@dataclass(frozen=True)
class FieldStats:
    """One field on one side, over the records of compared fixtures."""

    presence_rate: float | None
    fill_rate: float | None
    type_counts: dict[str, int]


@dataclass(frozen=True)
class FieldDelta:
    baseline: FieldStats
    candidate: FieldStats
    fill_rate_delta: float | None


@dataclass(frozen=True)
class Example:
    """A record key; ``key`` is the caller's value as returned by the parser."""

    fixture_index: int
    key: object


@dataclass(frozen=True)
class Examples:
    added: tuple[Example, ...]
    removed: tuple[Example, ...]
    changed: tuple[Example, ...]


@dataclass(frozen=True)
class KeyedDiff:
    matched: int
    added: int
    removed: int
    changed: int
    key_match_rate: float | None
    changed_by_field: dict[str, int]
    examples: Examples


@dataclass(frozen=True)
class SideCounts:
    baseline: int
    candidate: int


@dataclass(frozen=True)
class Violation:
    rule: str
    field: str | None
    observed: float | int | None
    limit: float | int | None


def _stats(stats: FieldStats) -> dict[str, Any]:
    return {
        "presence_rate": stats.presence_rate,
        "fill_rate": stats.fill_rate,
        "type_counts": dict(stats.type_counts),
    }


def _examples(items: tuple[Example, ...]) -> list[dict[str, Any]]:
    return [{"fixture_index": e.fixture_index, "key": encode(e.key)} for e in items]


@dataclass(frozen=True)
class ComparisonReport:
    """Result of :func:`parser_regression.compare`."""

    fixtures: int
    compared_fixtures: int
    errors: tuple[ErrorRecord, ...]
    new_errors: tuple[int, ...]
    baseline_records: int
    candidate_records: int
    record_count_delta: int
    fields: dict[str, FieldDelta]
    keyed: KeyedDiff
    missing_key: SideCounts
    duplicate_keys: SideCounts
    violations: tuple[Violation, ...]
    passed: bool

    def to_dict(self) -> dict[str, Any]:
        keyed = self.keyed
        return {
            "schema_version": 1,
            "tool": "parser-regression",
            "fixtures": self.fixtures,
            "compared_fixtures": self.compared_fixtures,
            "errors": [
                {"fixture_index": e.fixture_index, "side": e.side, "error_type": e.error_type}
                for e in self.errors
            ],
            "new_errors": list(self.new_errors),
            "baseline_records": self.baseline_records,
            "candidate_records": self.candidate_records,
            "record_count_delta": self.record_count_delta,
            "fields": {
                name: {
                    "baseline": _stats(delta.baseline),
                    "candidate": _stats(delta.candidate),
                    "fill_rate_delta": delta.fill_rate_delta,
                }
                for name, delta in self.fields.items()
            },
            "keyed": {
                "matched": keyed.matched,
                "added": keyed.added,
                "removed": keyed.removed,
                "changed": keyed.changed,
                "key_match_rate": keyed.key_match_rate,
                "changed_by_field": dict(keyed.changed_by_field),
                "examples": {
                    "added": _examples(keyed.examples.added),
                    "removed": _examples(keyed.examples.removed),
                    "changed": _examples(keyed.examples.changed),
                },
            },
            "missing_key": {
                "baseline": self.missing_key.baseline,
                "candidate": self.missing_key.candidate,
            },
            "duplicate_keys": {
                "baseline": self.duplicate_keys.baseline,
                "candidate": self.duplicate_keys.candidate,
            },
            "violations": [
                {"rule": v.rule, "field": v.field, "observed": v.observed, "limit": v.limit}
                for v in self.violations
            ],
            "passed": self.passed,
        }

    def to_json(self) -> str:
        return json.dumps(
            self.to_dict(), sort_keys=True, ensure_ascii=False, indent=2, allow_nan=False
        )
