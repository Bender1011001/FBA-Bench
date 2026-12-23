"""Shared rules for numeric observations, counts and absolute tolerances."""

import math
import numbers
from fractions import Fraction


def finite_number(value: object, label: str) -> float:
    """Preserve integer counts exactly, including integers above 2**53."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise ValueError(f"{label} must be a finite real number")
    if isinstance(value, numbers.Integral):
        return int(value)
    try:
        number = float(value)
    except OverflowError as exc:
        raise ValueError(f"{label} is outside the supported range") from exc
    if not math.isfinite(number):
        raise ValueError(f"{label} must be a finite real number")
    return number


def tolerance(value: object) -> float:
    tol = finite_number(value, "Tolerance")
    if tol < 0:
        raise ValueError("Tolerance must be non-negative")
    return tol


def within_tolerance(a: float, b: float, tol: float) -> bool:
    if tol == 0:
        return a == b
    # Mixed integer/float subtraction can round two distinct large counts
    # to the same value before taking the difference.
    if isinstance(a, int) != isinstance(b, int):
        return abs(Fraction(a) - Fraction(b)) <= tol
    return abs(a - b) <= tol
