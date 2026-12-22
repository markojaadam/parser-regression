from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass


def _rate(value: object, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{name} must be a number")
    if not 0 <= value <= 1:  # also rejects NaN
        raise ValueError(f"{name} must be between 0 and 1")
    return float(value)


def non_negative_int(value: object, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int):
        raise TypeError(f"{name} must be an int")
    if value < 0:
        raise ValueError(f"{name} must not be negative")


@dataclass(frozen=True)
class Thresholds:
    """Quality gates. ``None`` disables a gate; a value equal to the limit passes.

    ``max_new_errors`` is on by default; the other gates are off.

    ``max_fill_rate_drop`` is an absolute drop in fill rate: a number applies to
    every field, a mapping only to the fields it names.
    """

    max_fill_rate_drop: float | Mapping[str, float] | None = None
    max_record_count_drop: float | None = None
    max_new_errors: int | None = 0
    min_key_match_rate: float | None = None

    def __post_init__(self) -> None:
        drop = self.max_fill_rate_drop
        if isinstance(drop, Mapping):
            limits: dict[str, float] = {}
            for field, limit in drop.items():
                if not isinstance(field, str):
                    raise TypeError("max_fill_rate_drop keys must be str")
                limits[field] = _rate(limit, "max_fill_rate_drop values")
            object.__setattr__(self, "max_fill_rate_drop", limits)
        elif drop is not None:
            object.__setattr__(self, "max_fill_rate_drop", _rate(drop, "max_fill_rate_drop"))
        for name in ("max_record_count_drop", "min_key_match_rate"):
            value = getattr(self, name)
            if value is not None:
                object.__setattr__(self, name, _rate(value, name))
        if self.max_new_errors is not None:
            non_negative_int(self.max_new_errors, "max_new_errors")

    def is_set(self) -> bool:
        """Whether any gate is configured."""
        return any(
            value is not None
            for value in (
                self.max_fill_rate_drop,
                self.max_record_count_drop,
                self.max_new_errors,
                self.min_key_match_rate,
            )
        )
