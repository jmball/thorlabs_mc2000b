"""Pure input validation shared by hardware and virtual drivers."""

from __future__ import annotations

import math


def validate_float(
    command: str,
    value: float,
    minimum: float | None = None,
    maximum: float | None = None,
) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Value must be finite")
    if minimum is not None and number < minimum:
        raise ValueError(f"{command} must be at least {minimum:g}")
    if maximum is not None and number > maximum:
        raise ValueError(f"{command} must be at most {maximum:g}")
    return number


def validate_integer(
    command: str,
    value: float,
    minimum: int | None = None,
    maximum: int | None = None,
) -> float:
    number = float(value)
    if not math.isfinite(number):
        raise ValueError("Value must be finite")
    if not number.is_integer():
        raise ValueError(f"{command} must be an integer")
    return validate_float(command, number, minimum, maximum)


def validate_flag(command: str, value: bool) -> bool:
    if value not in (True, False, 0, 1):
        raise ValueError(f"{command} must be True, False, 0, or 1")
    return bool(value)
