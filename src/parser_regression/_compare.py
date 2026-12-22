from __future__ import annotations

import copy
from collections import Counter
from collections.abc import Callable, Hashable, Iterable, Mapping
from fractions import Fraction
from typing import Any, TypeAlias, TypeVar

from ._report import (
    ComparisonReport,
    ErrorRecord,
    Example,
    Examples,
    FieldDelta,
    FieldStats,
    KeyedDiff,
    SideCounts,
    Violation,
)
from ._thresholds import Thresholds, non_negative_int
from ._values import equal, typed_key

F = TypeVar("F")

Parser: TypeAlias = Callable[[F], Iterable[Mapping[str, Any]] | Mapping[str, Any] | None]

_Record: TypeAlias = dict[str, Any]
_SIDES = ("baseline", "candidate")


class LimitExceeded(ValueError):
    """A documented hard limit was exceeded."""


def _record(item: object) -> _Record:
    if not isinstance(item, Mapping):
        raise TypeError("record is not a mapping")
    record: _Record = {}
    for name, value in item.items():
        if not isinstance(name, str):
            raise TypeError("field name is not a str")
        name.encode("utf-8")  # a lone surrogate could not be written to the report
        record[str.__str__(name)] = value
    return record


def _run(parser: Parser[F], fixture: F, budget: int) -> tuple[list[_Record], str | None, bool]:
    """Return ``(records, error_type, over_budget)`` for one parser call."""
    records: list[_Record] = []
    try:
        result: object = parser(fixture)
        if result is None:
            return records, None, False
        if isinstance(result, Mapping):
            items: Iterable[object] = (result,)
        elif isinstance(result, Iterable) and not isinstance(result, (str, bytes, bytearray)):
            items = result
        else:
            raise TypeError("unsupported parser return type")
        for item in items:
            if len(records) >= budget:
                return records, None, True
            records.append(_record(item))
    except Exception as exc:
        return records, type(exc).__name__, False
    return records, None, False


def _filled(value: object) -> bool:
    if value is None:
        return False
    return not (isinstance(value, (str, list, Mapping)) and len(value) == 0)


class _Side:
    def __init__(self) -> None:
        self.records = 0
        self.present: Counter[str] = Counter()
        self.filled: Counter[str] = Counter()
        self.types: dict[str, Counter[str]] = {}
        self.missing_key = 0
        self.duplicate_keys = 0

    def add(self, records: list[_Record]) -> None:
        self.records += len(records)
        for record in records:
            for name, value in record.items():
                self.present[name] += 1
                self.filled[name] += _filled(value)
                kind = "null" if value is None else type(value).__name__
                self.types.setdefault(name, Counter())[kind] += 1

    def rate(self, counts: Counter[str], name: str) -> Fraction | None:
        return Fraction(counts[name], self.records) if self.records else None

    def stats(self, name: str) -> FieldStats:
        return FieldStats(
            presence_rate=_float(self.rate(self.present, name)),
            fill_rate=_float(self.rate(self.filled, name)),
            type_counts=dict(sorted(self.types.get(name, Counter()).items())),
        )


def _float(value: Fraction | None) -> float | None:
    return None if value is None else float(value)


def _keys(records: list[_Record], record_key: str) -> list[tuple[Hashable, object, _Record] | None]:
    keyed: list[tuple[Hashable, object, _Record] | None] = []
    for record in records:
        entry = None
        if record_key in record:
            value = record[record_key]
            try:
                entry = (typed_key(value), value, record)
            except Exception:  # unhashable key
                entry = None
        keyed.append(entry)
    return keyed


class _Diff:
    def __init__(self, record_key: str, max_examples: int) -> None:
        self.record_key = record_key
        self.max_examples = max_examples
        self.matched = self.added = self.removed = self.changed = 0
        self.lost_to_duplicates = 0  # unique in the baseline, repeated by the candidate
        self.changed_by_field: Counter[str] = Counter()
        self.added_examples: list[Example] = []
        self.removed_examples: list[Example] = []
        self.changed_examples: list[Example] = []

    def _note(self, examples: list[Example], index: int, key: object) -> None:
        if len(examples) < self.max_examples:
            examples.append(Example(index, key))

    def add(self, index: int, sides: list[_Side], records: list[list[_Record]]) -> None:
        keyed = [_keys(side_records, self.record_key) for side_records in records]
        old_counts, new_counts = (
            Counter(entry[0] for entry in entries if entry is not None) for entries in keyed
        )
        duplicated = {k for counts in (old_counts, new_counts) for k, n in counts.items() if n > 1}
        self.lost_to_duplicates += sum(
            old_counts[key] == 1 for key, n in new_counts.items() if n > 1
        )
        unique: list[dict[Hashable, tuple[object, _Record]]] = []
        for side, entries in zip(sides, keyed, strict=True):
            usable: dict[Hashable, tuple[object, _Record]] = {}
            for entry in entries:
                if entry is None:
                    side.missing_key += 1
                elif entry[0] in duplicated:
                    side.duplicate_keys += 1
                else:
                    usable[entry[0]] = (entry[1], entry[2])
            unique.append(usable)
        before, after = unique
        for key, (value, old) in before.items():
            if key not in after:
                self.removed += 1
                self._note(self.removed_examples, index, value)
                continue
            self.matched += 1
            new = after[key][1]
            names = [*old, *(name for name in new if name not in old)]
            differing = [
                name
                for name in names
                if name not in old or name not in new or not equal(old[name], new[name])
            ]
            if differing:
                self.changed += 1
                self.changed_by_field.update(differing)
                self._note(self.changed_examples, index, value)
        for key, (value, _) in after.items():
            if key not in before:
                self.added += 1
                self._note(self.added_examples, index, value)

    def key_match_rate(self) -> Fraction | None:
        total = self.matched + self.removed
        return Fraction(self.matched, total) if total else None

    def gate_key_match_rate(self) -> Fraction | None:
        """The rate ``min_key_match_rate`` checks: repeating a key must not hide it."""
        total = self.matched + self.removed + self.lost_to_duplicates
        return Fraction(self.matched, total) if total else None

    def result(self) -> KeyedDiff:
        return KeyedDiff(
            matched=self.matched,
            added=self.added,
            removed=self.removed,
            changed=self.changed,
            key_match_rate=_float(self.key_match_rate()),
            changed_by_field=dict(sorted(self.changed_by_field.items())),
            examples=Examples(
                added=tuple(self.added_examples),
                removed=tuple(self.removed_examples),
                changed=tuple(self.changed_examples),
            ),
        )


def _violations(
    thresholds: Thresholds,
    sides: list[_Side],
    names: list[str],
    compared: int,
    new_errors: int,
    key_match_rate: Fraction | None,
) -> list[Violation]:
    # Ratios are exact until this point, so converting once to float makes
    # "observed equal to limit" behave as written (e.g. 0.94 - 0.89 == 0.05).
    baseline, candidate = sides
    found: list[Violation] = []
    drop_limit = thresholds.max_fill_rate_drop
    if drop_limit is not None:
        for name in names:
            limit = drop_limit.get(name) if isinstance(drop_limit, Mapping) else drop_limit
            before = baseline.rate(baseline.filled, name)
            after = candidate.rate(candidate.filled, name)
            if after is None and baseline.records:
                after = Fraction(0)  # returning nothing must not slip through the gate
            if limit is None or before is None or after is None:
                continue
            drop = float(before - after)
            if drop > limit:
                found.append(Violation("max_fill_rate_drop", name, drop, limit))
    count_limit = thresholds.max_record_count_drop
    if count_limit is not None and baseline.records:
        drop = float(Fraction(baseline.records - candidate.records, baseline.records))
        if drop > count_limit:
            found.append(Violation("max_record_count_drop", None, drop, count_limit))
    error_limit = thresholds.max_new_errors
    if error_limit is not None and new_errors > error_limit:
        found.append(Violation("max_new_errors", None, new_errors, error_limit))
    match_limit = thresholds.min_key_match_rate
    if match_limit is not None and key_match_rate is not None:
        rate = float(key_match_rate)
        if rate < match_limit:
            found.append(Violation("min_key_match_rate", None, rate, match_limit))
    if not compared and thresholds.is_set():
        found.append(Violation("no_data", None, 0, None))
    return found


def _copy(fixture: F, index: int) -> F:
    try:
        return copy.deepcopy(fixture)
    except Exception as exc:
        # The original message may quote fixture content, so it is not chained.
        raise TypeError(f"fixture {index} cannot be deep-copied ({type(exc).__name__})") from None


def compare(
    baseline: Parser[F],
    candidate: Parser[F],
    fixtures: Iterable[F],
    record_key: str = "id",
    *,
    thresholds: Thresholds | None = None,
    max_fixtures: int = 10_000,
    max_records: int = 1_000_000,
    max_examples: int = 5,
) -> ComparisonReport:
    """Run both parsers on every fixture and compare the records in aggregate.

    ``max_records`` bounds the records produced by each side over the whole run.

    Raises:
        TypeError: invalid argument, or a fixture that cannot be deep-copied.
        ValueError: negative limit.
        LimitExceeded: more than ``max_fixtures`` fixtures or ``max_records`` records.
    """
    if not callable(baseline) or not callable(candidate):
        raise TypeError("baseline and candidate must be callable")
    if not isinstance(record_key, str):
        raise TypeError("record_key must be a str")
    if thresholds is not None and not isinstance(thresholds, Thresholds):
        raise TypeError("thresholds must be a Thresholds instance")
    non_negative_int(max_fixtures, "max_fixtures")
    non_negative_int(max_records, "max_records")
    non_negative_int(max_examples, "max_examples")

    parsers = (baseline, candidate)
    sides = [_Side(), _Side()]
    produced = [0, 0]
    diff = _Diff(record_key, max_examples)
    errors: list[ErrorRecord] = []
    new_errors: list[int] = []
    total = compared = 0

    for index, fixture in enumerate(fixtures):
        if index >= max_fixtures:
            raise LimitExceeded(f"more than max_fixtures={max_fixtures} fixtures")
        total += 1
        copies = [_copy(fixture, index), _copy(fixture, index)]
        records: list[list[_Record]] = []
        failed: list[bool] = []
        for position, parser in enumerate(parsers):
            found, error, over = _run(parser, copies[position], max_records - produced[position])
            if over:
                raise LimitExceeded(
                    f"{_SIDES[position]} produced more than max_records={max_records} records"
                )
            produced[position] += len(found)
            records.append(found)
            failed.append(error is not None)
            if error is not None:
                errors.append(ErrorRecord(index, _SIDES[position], error))
        if failed == [False, True]:
            new_errors.append(index)
        if any(failed):
            continue
        compared += 1
        for side, found in zip(sides, records, strict=True):
            side.add(found)
        diff.add(index, sides, records)

    before, after = sides
    names = sorted(before.present.keys() | after.present.keys())
    fields: dict[str, FieldDelta] = {}
    for name in names:
        old = before.rate(before.filled, name)
        new = after.rate(after.filled, name)
        delta = None if old is None or new is None else float(new - old)
        fields[name] = FieldDelta(before.stats(name), after.stats(name), delta)

    violations = (
        []
        if thresholds is None
        else _violations(
            thresholds, sides, names, compared, len(new_errors), diff.gate_key_match_rate()
        )
    )
    return ComparisonReport(
        fixtures=total,
        compared_fixtures=compared,
        errors=tuple(errors),
        new_errors=tuple(new_errors),
        baseline_records=before.records,
        candidate_records=after.records,
        record_count_delta=after.records - before.records,
        fields=fields,
        keyed=diff.result(),
        missing_key=SideCounts(before.missing_key, after.missing_key),
        duplicate_keys=SideCounts(before.duplicate_keys, after.duplicate_keys),
        violations=tuple(violations),
        passed=not violations,
    )
