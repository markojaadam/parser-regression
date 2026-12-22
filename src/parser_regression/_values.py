"""Type-strict equality, key normalisation and safe JSON encoding of caller values."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping
from decimal import Decimal
from typing import Any

_ADDRESS = re.compile(r" at 0x[0-9a-fA-F]+")


def _is_nan(value: object) -> bool:
    if isinstance(value, float):
        return math.isnan(value)
    if isinstance(value, complex):
        return math.isnan(value.real) or math.isnan(value.imag)
    if isinstance(value, Decimal):
        return value.is_nan()
    return False


def typed_key(value: object) -> tuple[object, object]:
    """A hashable form of ``value`` that keeps types apart and makes NaN equal NaN.

    Raises if ``value`` cannot be hashed.
    """
    kind = type(value)
    if _is_nan(value):
        return (kind, "nan")
    if isinstance(value, tuple):
        return (kind, tuple(typed_key(item) for item in value))
    if isinstance(value, frozenset):
        return (kind, frozenset(typed_key(item) for item in value))
    hash(value)
    return (kind, value)


def equal(left: object, right: object) -> bool:
    """Recursive type-strict equality; iterative, so deep or cyclic values are fine."""
    stack: list[tuple[Any, Any]] = [(left, right)]
    # Holding the objects keeps their ids from being reused.
    seen: dict[tuple[int, int], tuple[object, object]] = {}
    while stack:
        a, b = stack.pop()
        if a is b:
            continue
        if type(a) is not type(b):
            return False
        if isinstance(a, (Mapping, list, tuple)):
            pair = (id(a), id(b))
            if pair in seen:
                continue
            seen[pair] = (a, b)
            if len(a) != len(b):
                return False
            if isinstance(a, Mapping):
                first = {typed_key(k): v for k, v in a.items()}
                second = {typed_key(k): v for k, v in b.items()}
                if first.keys() != second.keys():
                    return False
                stack.extend((v, second[k]) for k, v in first.items())
            else:
                stack.extend(zip(a, b, strict=True))
        elif isinstance(a, (set, frozenset)):
            if len(a) != len(b) or {typed_key(i) for i in a} != {typed_key(i) for i in b}:
                return False
        elif not (_is_nan(a) and _is_nan(b)) and a != b:
            return False
    return True


def _valid_unicode(text: str) -> bool:
    try:
        text.encode("utf-8")
    except UnicodeEncodeError:
        return False
    return True


def _repr(value: object) -> str:
    """``repr`` with set members sorted, or the type name when it is unusable."""
    try:
        if type(value) in (set, frozenset) and value:
            members = ", ".join(sorted(_repr(item) for item in value))  # type: ignore[attr-defined]
            return f"{type(value).__name__}({{{members}}})"
        text = repr(value)
    except Exception:
        return type(value).__name__
    if _ADDRESS.search(text) or not _valid_unicode(text):
        return type(value).__name__
    return text


def _plain(value: object) -> bool:
    kind = type(value)
    if value is None or kind is bool:
        return True
    if isinstance(value, float):
        return kind is float and math.isfinite(value)
    if isinstance(value, str):
        return kind is str and _valid_unicode(value)
    if isinstance(value, int) and kind is int:
        try:
            str(value)  # very large ints cannot be written as decimal
        except ValueError:
            return False
        return True
    return False


def encode(value: object) -> Any:
    """JSON form of a caller value; unsupported values become a flagged ``repr``."""
    if _plain(value):
        return value
    if type(value) is tuple:
        try:
            return [encode(item) for item in value]
        except RecursionError:
            return {"repr": True, "value": "tuple"}
    return {"repr": True, "value": _repr(value)}
