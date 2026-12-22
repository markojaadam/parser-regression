# parser-regression

Compare extraction quality of a baseline and a candidate parser on identical fixtures.

A parser change can pass its unit tests while the share of records with a filled field
collapses. `compare` runs both parsers in-process on the same fixtures, aggregates the
records and checks the differences against thresholds you choose. The baseline is a
reference point, not ground truth.

Python 3.11 or newer, no runtime dependencies.

## Install

    pip install parser-regression

## Quickstart

```python
from parser_regression import Thresholds, compare


def old_parser(page: dict[str, str]) -> dict[str, object]:
    return {"id": page["id"], "images": [page["img"]] if page["img"] else []}


def new_parser(page: dict[str, str]) -> dict[str, object]:
    return {"id": page["id"], "images": []}


fixtures = [{"id": "a", "img": "a.png"}, {"id": "b", "img": ""}]
report = compare(
    old_parser,
    new_parser,
    fixtures,
    thresholds=Thresholds(max_fill_rate_drop=0.05, max_record_count_drop=0.0),
)

assert not report.passed
assert report.fields["images"].fill_rate_delta == -0.5
assert report.violations[0].rule == "max_fill_rate_drop"
print(report.to_json())
```

## API

    compare(baseline, candidate, fixtures, record_key="id", *, thresholds=None,
            max_fixtures=10_000, max_records=1_000_000, max_examples=5)

A parser takes one fixture and returns a mapping (one record), an iterable of mappings, or
`None` (no records). Each side gets its own `copy.deepcopy` of the fixture; a fixture that
cannot be copied raises `TypeError`.

A side **fails** on a fixture when the parser raises an `Exception` (also part way through
a generator), returns another type (including `str` and `bytes`), yields a non-mapping, or
yields a record with a field name that is not a `str` or not valid Unicode. Only the
exception type name is kept, never the message. If either side fails, the fixture is left
out of all record, field and key statistics.

A field is **filled** when it is present and not `None`, `""`, `[]` or an empty mapping.
`0`, `False`, `()`, empty sets and `b""` are filled.

Records are matched by `record_key` within one fixture. Matching and value equality are
type-strict (`1`, `1.0` and `True` differ), ignore dict order, respect list order, and
treat NaN as equal to NaN. A field absent on one side differs from a field set to `None`.
Records without the key, or with an unhashable key, count as `missing_key`. A key that
occurs more than once on either side is excluded from the keyed diff on both sides, and its
records count as `duplicate_keys`. Such records still count in the field statistics.

## Thresholds

A value equal to the limit passes. Rates are computed exactly before comparison. Rate
limits must be between 0 and 1.

`max_new_errors` defaults to `0`, so any `Thresholds(...)` fails a candidate that newly
crashes unless you pass a higher limit or `None`. The other thresholds are off by
default. With `thresholds=None` (the default of `compare`) nothing is checked.

| Threshold | Violated when |
| --- | --- |
| `max_fill_rate_drop` | baseline fill rate minus candidate fill rate exceeds it. A number applies to every field, a mapping only to the fields named |
| `max_record_count_drop` | `(baseline_records - candidate_records) / baseline_records` exceeds it |
| `max_new_errors` | the number of fixtures failing only for the candidate exceeds it |
| `min_key_match_rate` | the key match rate, counted as described below, is below it |

A threshold whose metric is `None` is not violated, with one exception: when the baseline
has records and the candidate has none, `max_fill_rate_drop` treats the candidate fill
rate as 0 (the report still shows `None`). If any threshold is enabled, including the
default `max_new_errors`, and no fixture could be compared, the report has a `no_data`
violation.

Fixtures where either parser fails are excluded from the fill rates, so keep
`max_new_errors` enabled. A partial loss of records can leave fill rates unchanged; use
`max_record_count_drop` to catch it.

For `min_key_match_rate` only, a key that is unique in the baseline and repeated by the
candidate counts as unmatched, so duplicating records cannot hide them. The report's
`keyed.key_match_rate` leaves duplicated keys out, so the `observed` value of the violation
can be lower than it. Keys repeated by the baseline are not counted either way. If the
baseline has no record with a unique, usable key (for example a misspelled `record_key`),
this threshold never fires.

No threshold looks at changed values or types: a candidate that returns different,
non-empty values under the same keys passes. Inspect `keyed.changed_by_field` and
`type_counts` for that.

A fill rate limit for a field name that no record contains never fires, so check the
spelling of names in a mapping.

## Report fields

`to_dict()` and `to_json()` start from `"schema_version": 1, "tool": "parser-regression"`.
"Compared" means fixtures where neither side failed.

| Field | Meaning (denominator for ratios) |
| --- | --- |
| `fixtures`, `compared_fixtures` | fixtures consumed, fixtures compared |
| `errors` | `fixture_index`, `side`, `error_type` for each failed side |
| `new_errors` | indexes of fixtures failing only for the candidate |
| `baseline_records`, `candidate_records` | records in compared fixtures |
| `record_count_delta` | candidate minus baseline, a count |
| `fields.<name>.<side>.presence_rate` | records containing the field / that side's records |
| `fields.<name>.<side>.fill_rate` | records with the field filled / that side's records |
| `fields.<name>.<side>.type_counts` | type name (`null` for `None`) to count, over present values |
| `fields.<name>.fill_rate_delta` | candidate fill rate minus baseline fill rate |
| `keyed.matched`, `added`, `removed`, `changed` | keys on both sides, candidate only, baseline only, matched with any field differing |
| `keyed.key_match_rate` | `matched` / (`matched` + `removed`), the baseline records with a usable, unique key |
| `keyed.changed_by_field` | field name to number of matched records where it differs |
| `keyed.examples.added`, `removed`, `changed` | up to `max_examples` each: `fixture_index`, `key` |
| `missing_key`, `duplicate_keys` | record counts per side |
| `violations` | `rule`, `field`, `observed`, `limit`; `observed` is the drop for drop rules |
| `passed` | true when there are no violations |

A side with no records has `None` rates. A field absent on a side that has records has rate 0.

Example keys that are `None`, `bool`, `int`, finite `float`, valid `str` or tuples of these
are written as JSON (tuples as arrays). Other keys are written as
`{"repr": true, "value": ...}`; the value is the type name when `repr` is unusable.

## Limitations

- The baseline is not ground truth: a difference may be a fix.
- No network access, no fixture loading and no isolation of parser execution. Parsers run
  in your process; there are no timeouts, and global state is shared between them.
- Only top-level fields have statistics. Nested values are compared for equality only.
- Values of custom classes are compared with their `==`. A class without value equality
  always counts as changed, and an exception raised by `==` propagates.
- A custom `repr` that depends on set iteration or other run-specific state can make the
  report differ between runs.

## Complexity and limits

Time grows with records times fields, plus the size of compared values. Only the current
fixture's records are held, along with per-field counters and the error list.

`max_fixtures` bounds the fixtures and `max_records` the records produced by each side over
the whole run, including fixtures that later fail. Exceeding either raises `LimitExceeded`
(a `ValueError`); nothing is truncated silently.

## Alternatives

- [DeepDiff](https://pypi.org/project/deepdiff/) reports differences between Python objects,
  value by value.
- Snapshot testing stores expected output and reports per-value diffs.
- `twincheck` does black-box differential testing of CLIs and HTTP APIs.
