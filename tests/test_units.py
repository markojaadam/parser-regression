import json
import re
from collections import OrderedDict
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest

from parser_regression import Thresholds, compare


def changed(left: Any, right: Any) -> int:
    return compare(
        lambda _: {"id": 1, "v": left}, lambda _: {"id": 1, "v": right}, [0]
    ).keyed.changed


def cyclic() -> list[Any]:
    value: list[Any] = [1]
    value.append(value)
    return value


def deep() -> list[Any]:
    value: list[Any] = []
    for _ in range(5000):
        value = [value]
    return value


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (float("nan"), float("nan")),
        (Decimal("NaN"), Decimal("NaN")),
        (complex("nan"), complex("nan")),
        (OrderedDict(a=1, b=2), OrderedDict(b=2, a=1)),
        ({1, 2}, {2, 1}),
        (cyclic(), cyclic()),
        (deep(), deep()),
    ],
)
def test_equal_values(left: Any, right: Any) -> None:
    assert changed(left, right) == 0


@pytest.mark.parametrize(
    ("left", "right"),
    [
        (1, 1.0),
        (1, True),
        ([1], (1,)),
        ([1, 2], [2, 1]),
        ([[1]], [[True]]),
        ({1: "a"}, {True: "a"}),
        ({1}, {1.0}),
        ({"a": None}, {}),
        ([1], [1, 1]),
    ],
)
def test_different_values(left: Any, right: Any) -> None:
    assert changed(left, right) == 1


def test_missing_field_differs_from_null() -> None:
    report = compare(lambda _: {"id": 1, "v": None}, lambda _: {"id": 1}, [0])
    assert report.keyed.changed_by_field == {"v": 1}
    assert report.fields["v"].baseline.type_counts == {"null": 1}
    assert report.fields["v"].candidate.presence_rate == 0.0


@pytest.mark.parametrize("value", [None, "", [], {}])
def test_empty_values_are_not_filled(value: Any) -> None:
    report = compare(lambda _: {"v": value}, lambda _: {"v": value}, [0])
    assert report.fields["v"].baseline.fill_rate == 0.0


@pytest.mark.parametrize("value", [0, False, 0.0, " ", (), b""])
def test_other_values_are_filled(value: Any) -> None:
    report = compare(lambda _: {"v": value}, lambda _: {"v": value}, [0])
    assert report.fields["v"].baseline.fill_rate == 1.0


class Opaque:
    pass


class Unprintable:
    def __repr__(self) -> str:
        raise RuntimeError


@pytest.mark.parametrize(
    ("key", "encoded"),
    [
        (None, None),
        ("é", "é"),
        ((1, ("a", 2.5)), [1, ["a", 2.5]]),
        (float("inf"), {"repr": True, "value": "inf"}),
        (b"k", {"repr": True, "value": "b'k'"}),
        (frozenset({"b", "a"}), {"repr": True, "value": "frozenset({'a', 'b'})"}),
        ("\udcff", {"repr": True, "value": "'\\udcff'"}),
        (Opaque(), {"repr": True, "value": "Opaque"}),
        (Unprintable(), {"repr": True, "value": "Unprintable"}),
        pytest.param(10**5000, {"repr": True, "value": "int"}, id="huge-int"),
    ],
)
def test_key_encoding(key: Any, encoded: Any) -> None:
    report = compare(lambda _: {"id": key}, lambda _: None, [0])
    text = report.to_json()
    text.encode("utf-8")
    assert json.loads(text)["keyed"]["examples"]["removed"][0]["key"] == encoded


def test_custom_record_key_and_max_examples_zero() -> None:
    report = compare(lambda _: {"sku": "a"}, lambda _: {"sku": "b"}, [0], "sku", max_examples=0)
    assert (report.keyed.added, report.keyed.removed) == (1, 1)
    assert report.keyed.examples.added == report.keyed.examples.removed == ()


def test_report_header() -> None:
    data = compare(lambda _: None, lambda _: None, [0]).to_dict()
    assert list(data)[:2] == ["schema_version", "tool"]
    assert (data["schema_version"], data["tool"]) == (1, "parser-regression")


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"max_fill_rate_drop": -0.1}, ValueError),
        ({"max_fill_rate_drop": float("nan")}, ValueError),
        ({"max_fill_rate_drop": {"a": 2}}, ValueError),
        ({"max_fill_rate_drop": {1: 0.5}}, TypeError),
        ({"max_record_count_drop": "0.1"}, TypeError),
        ({"min_key_match_rate": True}, TypeError),
        ({"max_new_errors": -1}, ValueError),
        ({"max_new_errors": 1.0}, TypeError),
    ],
)
def test_invalid_thresholds(kwargs: dict[str, Any], error: type[Exception]) -> None:
    with pytest.raises(error):
        Thresholds(**kwargs)


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"baseline": None}, TypeError),
        ({"candidate": 1}, TypeError),
        ({"fixtures": 1}, TypeError),
        ({"record_key": 1}, TypeError),
        ({"thresholds": {}}, TypeError),
        ({"max_fixtures": -1}, ValueError),
        ({"max_records": True}, TypeError),
        ({"max_examples": 1.5}, TypeError),
    ],
)
def test_invalid_arguments(kwargs: dict[str, Any], error: type[Exception]) -> None:
    calls: list[int] = []
    arguments: dict[str, Any] = {
        "baseline": calls.append,
        "candidate": calls.append,
        "fixtures": [0],
    }
    with pytest.raises(error):
        compare(**(arguments | kwargs))
    assert not calls


def test_readme_quickstart_runs() -> None:
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    match = re.search(r"```python\n(.*?)```", readme, re.DOTALL)
    assert match
    exec(compile(match.group(1), "README.md", "exec"), {})
