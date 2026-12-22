"""Compare extraction quality of a baseline and a candidate parser on identical fixtures."""

from ._compare import LimitExceeded, Parser, compare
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
from ._thresholds import Thresholds

__all__ = [
    "ComparisonReport",
    "ErrorRecord",
    "Example",
    "Examples",
    "FieldDelta",
    "FieldStats",
    "KeyedDiff",
    "LimitExceeded",
    "Parser",
    "SideCounts",
    "Thresholds",
    "Violation",
    "compare",
]
