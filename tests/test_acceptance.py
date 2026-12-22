import copy
import json
from collections.abc import Iterator, Mapping
from typing import Any

import pytest

from parser_regression import (
    ErrorRecord,
    Example,
    LimitExceeded,
    SideCounts,
    Thresholds,
    Violation,
    compare,
)

Records = list[dict[str, Any]]


def same(records: Records) -> Records:
    return records


def images(filled: int) -> Any:
    def parse(n: int) -> dict[str, Any]:
        return {"id": n, "images": ["a.png"] if n < filled else []}

    return parse


def test_ac01_example_fill_rate_collapse() -> None:
    report = compare(
        images(94), images(17), range(100), thresholds=Thresholds(max_fill_rate_drop=0.05)
    )
    delta = report.fields["images"]
    assert delta.baseline.fill_rate == 0.94
    assert delta.candidate.fill_rate == 0.17
    assert delta.fill_rate_delta == -0.77
    assert delta.baseline.presence_rate == delta.candidate.presence_rate == 1.0
    assert delta.candidate.type_counts == {"list": 100}
    assert report.violations == (Violation("max_fill_rate_drop", "images", 0.77, 0.05),)
    assert not report.passed
    assert report.keyed.matched == 100
    assert report.keyed.changed == 77
    assert report.keyed.changed_by_field == {"images": 77}
    assert len(report.keyed.examples.changed) == 5


def test_ac02_reordered_records_are_no_change() -> None:
    records = [{"id": i, "v": {"a": 1, "b": [i, float("nan")]}} for i in range(10)]

    def reordered(items: Records) -> Records:
        return [{"v": dict(reversed(r["v"].items())), "id": r["id"]} for r in reversed(items)]

    report = compare(same, reordered, [records])
    assert report.keyed.matched == 10
    assert (report.keyed.added, report.keyed.removed, report.keyed.changed) == (0, 0, 0)
    assert report.fields["v"].fill_rate_delta == 0.0
    assert report.record_count_delta == 0


def test_ac03_duplicate_missing_added_removed() -> None:
    before = [{"id": 1}, {"id": 2}, {"id": 3}, {"id": 3}, {"name": "x"}, {"id": []}, {"id": 9}]
    after = [{"id": 1}, {"id": 3}, {"id": 4}, {"id": 9}, {"id": 9}]
    report = compare(lambda _: before, lambda _: after, [0])
    assert report.missing_key == SideCounts(2, 0)
    assert report.duplicate_keys == SideCounts(3, 3)
    assert (report.keyed.matched, report.keyed.added, report.keyed.removed) == (1, 1, 1)
    assert report.keyed.key_match_rate == 0.5
    assert report.keyed.examples.added == (Example(0, 4),)
    assert report.keyed.examples.removed == (Example(0, 2),)
    assert (report.baseline_records, report.candidate_records) == (7, 5)
    assert report.fields["id"].baseline.presence_rate == 6 / 7


def test_ac03_keys_are_scoped_per_fixture_and_type_strict() -> None:
    report = compare(lambda k: {"id": k}, lambda k: {"id": k}, ["a", "a"])
    assert report.keyed.matched == 2
    assert report.duplicate_keys == SideCounts(0, 0)
    for left, right in [(1, 1.0), (1, True), ((1,), (True,)), (frozenset([1]), frozenset([1.0]))]:
        report = compare(lambda _, v=left: {"id": v}, lambda _, v=right: {"id": v}, [0])
        assert (report.keyed.matched, report.keyed.added, report.keyed.removed) == (0, 1, 1)


def test_ac04_errors_on_either_side() -> None:
    def baseline(n: int) -> dict[str, Any]:
        if n in (1, 3):
            raise KeyError("secret-value")
        return {"id": n}

    def candidate(n: int) -> Iterator[Any]:
        yield {"id": n, "extra": 1}
        if n in (2, 3):
            raise RuntimeError("secret-value")

    report = compare(baseline, candidate, range(4), thresholds=Thresholds(max_new_errors=0))
    assert report.errors == (
        ErrorRecord(1, "baseline", "KeyError"),
        ErrorRecord(2, "candidate", "RuntimeError"),
        ErrorRecord(3, "baseline", "KeyError"),
        ErrorRecord(3, "candidate", "RuntimeError"),
    )
    assert report.new_errors == (2,)
    assert (report.fixtures, report.compared_fixtures) == (4, 1)
    assert (report.baseline_records, report.candidate_records) == (1, 1)
    assert report.violations == (Violation("max_new_errors", None, 1, 0),)
    assert "secret-value" not in report.to_json()


@pytest.mark.parametrize(
    "result",
    [5, "text", b"x", [1], [None], [{"id": 1}, "x"], [{1: 2}], {"\udcff": 1}],
)
def test_ac04_wrong_return_values_are_errors(result: Any) -> None:
    report = compare(lambda _: {"id": 1}, lambda _: result, [0])
    assert [e.side for e in report.errors] == ["candidate"]
    assert report.compared_fixtures == 0


def test_ac04_mapping_that_fails_while_read() -> None:
    class Broken(Mapping[str, Any]):
        def __getitem__(self, key: str) -> Any:
            raise OSError("boom")

        def __iter__(self) -> Iterator[str]:
            return iter(["id"])

        def __len__(self) -> int:
            return 1

    report = compare(lambda _: Broken(), lambda _: None, [0])
    assert report.errors == (ErrorRecord(0, "baseline", "OSError"),)


def test_ac04_base_exceptions_propagate() -> None:
    def interrupted(_: int) -> None:
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        compare(interrupted, interrupted, [0])


def test_ac05_fill_rate_drop_boundary() -> None:
    # 0.94 - 0.89 is not exactly 0.05 in float arithmetic; equality must still pass.
    for limit, passed in [(0.05, True), (0.0499, False)]:
        report = compare(
            images(94), images(89), range(100), thresholds=Thresholds(max_fill_rate_drop=limit)
        )
        assert report.passed is passed
    for filled, limit in [(7, 0.3), (9, 0.1), (3, 0.7)]:
        report = compare(
            images(10), images(filled), range(10), thresholds=Thresholds(max_fill_rate_drop=limit)
        )
        assert report.passed


def test_ac05_per_field_fill_rate_drop() -> None:
    def baseline(_: int) -> dict[str, Any]:
        return {"a": 1, "b": 1}

    def candidate(_: int) -> dict[str, Any]:
        return {"a": None, "b": ""}

    gates = Thresholds(max_fill_rate_drop={"b": 0.5, "absent": 0.0})
    report = compare(baseline, candidate, [0], thresholds=gates)
    assert report.violations == (Violation("max_fill_rate_drop", "b", 1.0, 0.5),)
    gates = Thresholds(max_fill_rate_drop={"a": 1.0})
    assert compare(baseline, candidate, [0], thresholds=gates).passed


def test_ac05_record_count_drop_boundary() -> None:
    def parse(count: int) -> Any:
        return lambda _: [{"id": i} for i in range(count)]

    for limit, passed in [(0.3, True), (0.29, False)]:
        gates = Thresholds(max_record_count_drop=limit)
        report = compare(parse(10), parse(7), [0], thresholds=gates)
        assert report.passed is passed
    gates = Thresholds(max_record_count_drop=0.0)
    assert compare(parse(7), parse(10), [0], thresholds=gates).passed
    assert compare(parse(0), parse(3), [0], thresholds=gates).passed


def test_ac05_new_errors_boundary() -> None:
    def candidate(n: int) -> None:
        if n:
            raise ValueError

    for limit, passed in [(2, True), (1, False)]:
        gates = Thresholds(max_new_errors=limit)
        report = compare(lambda _: None, candidate, range(3), thresholds=gates)
        assert report.passed is passed


def test_ac05_key_match_rate_boundary() -> None:
    before = [{"id": i} for i in range(10)]
    for limit, passed in [(0.7, True), (0.71, False)]:
        gates = Thresholds(min_key_match_rate=limit)
        report = compare(lambda _: before, lambda _: before[:7], [0], thresholds=gates)
        assert report.passed is passed


def test_ac05_key_match_gate_catches_duplicating_candidate() -> None:
    def baseline(n: int) -> dict[str, Any]:
        return {"id": n}

    def doubled(n: int) -> Records:
        return [{"id": n}, {"id": n}]

    gates = Thresholds(min_key_match_rate=1.0)
    report = compare(baseline, doubled, range(4), thresholds=gates)
    assert report.keyed.key_match_rate is None
    assert report.violations == (Violation("min_key_match_rate", None, 0.0, 1.0),)

    def half_doubled(n: int) -> Records:
        return doubled(n) if n % 2 else [baseline(n)]

    report = compare(baseline, half_doubled, range(4), thresholds=gates)
    assert report.keyed.key_match_rate == 1.0
    assert report.violations == (Violation("min_key_match_rate", None, 0.5, 1.0),)
    limit = Thresholds(min_key_match_rate=0.5)
    assert compare(baseline, half_doubled, range(4), thresholds=limit).passed
    # Duplicates that the baseline already has are not held against the candidate.
    assert compare(doubled, doubled, range(4), thresholds=gates).passed
    assert compare(doubled, baseline, range(4), thresholds=gates).passed


def test_ac06_all_fixtures_failing() -> None:
    def broken(_: int) -> None:
        raise ValueError

    report = compare(broken, broken, range(3), thresholds=Thresholds(max_new_errors=0))
    assert report.violations == (Violation("no_data", None, 0, None),)
    assert report.new_errors == ()
    assert report.fields == {}
    assert report.keyed.key_match_rate is None
    assert compare(broken, broken, range(3)).passed
    assert not compare(broken, broken, range(3), thresholds=Thresholds()).passed
    disabled = Thresholds(max_new_errors=None)
    assert compare(broken, broken, range(3), thresholds=disabled).passed


def test_ac06_empty_fixtures() -> None:
    report = compare(same, same, [], thresholds=Thresholds(min_key_match_rate=1.0))
    assert (report.fixtures, report.baseline_records, report.record_count_delta) == (0, 0, 0)
    assert [v.rule for v in report.violations] == ["no_data"]
    assert json.loads(report.to_json())["keyed"]["key_match_rate"] is None


def test_ac06_side_without_records_has_no_rates() -> None:
    gates = Thresholds(max_fill_rate_drop=0.0, max_record_count_drop=0.5)
    report = compare(lambda _: {"id": 1, "a": 1}, lambda _: None, [0], thresholds=gates)
    delta = report.fields["a"]
    assert delta.candidate.fill_rate is None
    assert delta.fill_rate_delta is None
    assert [(v.rule, v.field, v.observed) for v in report.violations] == [
        ("max_fill_rate_drop", "a", 1.0),
        ("max_fill_rate_drop", "id", 1.0),
        ("max_record_count_drop", None, 1.0),
    ]


def test_ac05_fill_rate_gate_alone_catches_empty_candidate() -> None:
    gates = Thresholds(max_fill_rate_drop=0.05)
    report = compare(images(94), lambda _: None, range(100), thresholds=gates)
    assert not report.passed
    assert Violation("max_fill_rate_drop", "images", 0.94, 0.05) in report.violations
    assert report.fields["images"].candidate.fill_rate is None
    assert report.fields["images"].fill_rate_delta is None


def test_ac05_fill_rate_gate_alone_catches_partial_crash() -> None:
    def crashing(n: int) -> dict[str, Any]:
        if n % 2:
            raise ValueError
        return {"id": n, "images": ["a.png"]}

    gates = Thresholds(max_fill_rate_drop=0.05)
    report = compare(images(100), crashing, range(10), thresholds=gates)
    assert report.violations == (Violation("max_new_errors", None, 5, 0),)
    assert not report.passed


def test_ac07_mutation_does_not_leak() -> None:
    fixtures = [[{"id": 1, "tags": ["a"]}]]
    original = copy.deepcopy(fixtures)

    def mutating(items: Records) -> Records:
        items[0]["tags"].clear()
        return items

    for first, second in [(mutating, same), (same, mutating)]:
        report = compare(first, second, fixtures)
        assert report.keyed.changed == 1
        assert fixtures == original


def test_ac07_uncopyable_fixture_raises_without_content() -> None:
    class Secret:
        def __deepcopy__(self, memo: object) -> None:
            raise RuntimeError("secret-value")

    with pytest.raises(TypeError, match="fixture 0") as info:
        compare(same, same, [Secret()])  # type: ignore[list-item]
    assert "secret-value" not in str(info.value)


def test_ac07_fixture_limit_and_single_consumption() -> None:
    assert compare(same, same, iter([[], []]), max_fixtures=2).fixtures == 2
    with pytest.raises(LimitExceeded):
        compare(same, same, [[], [], []], max_fixtures=2)


def test_ac07_record_limit_is_per_side_and_stops_endless_generators() -> None:
    def endless(_: int) -> Iterator[dict[str, int]]:
        while True:
            yield {"id": 1}

    two = [{"id": 1}, {"id": 2}]
    assert compare(lambda _: two, lambda _: two, [0, 1], max_records=4).baseline_records == 4
    with pytest.raises(LimitExceeded):
        compare(lambda _: two, lambda _: two, [0, 1], max_records=3)
    with pytest.raises(LimitExceeded, match="candidate"):
        compare(lambda _: None, endless, [0], max_records=10)


def test_ac07_determinism() -> None:
    def run() -> str:
        return compare(
            lambda n: [{"id": frozenset({"x", "y", str(n)}), "s": {"q", "r"}}],
            lambda n: [{"id": n, "s": {"r", "q"}}],
            range(3),
            thresholds=Thresholds(max_fill_rate_drop=0.1, min_key_match_rate=1.0),
        ).to_json()

    assert run() == run()
