# SPDX-FileCopyrightText: 2026 MulticoreWare Inc.
# SPDX-License-Identifier: Apache-2.0
"""MXL (TAI) time and index helpers.

Grain index = TAI time x grain rate. Every process computes the same index for the
same instant, so no handshake is needed between writers and readers.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any, Union

from ._mxl_cffi import ffi, lib

NS_PER_S = 1_000_000_000
UNDEFINED_INDEX: int = lib.MXL_UNDEFINED_INDEX


class Rate:
    """An exact rational edit rate (grain rate for video/data, sample rate for audio).

    Accepts ``Rate(30000, 1001)``, ``Rate("30000/1001")``, ``Rate(Fraction(...))``,
    ``Rate(25)``, ``Rate({"numerator": 48000})`` (NMOS JSON form) or another Rate.
    """

    __slots__ = ("num", "den", "_c")
    num: int
    den: int

    def __init__(self, num: Any, den: int | None = None):
        if isinstance(num, Rate):
            n, d = num.num, num.den
        elif isinstance(num, dict):
            n, d = int(num["numerator"]), int(num.get("denominator", 1))
        elif isinstance(num, (tuple, list)):
            n, d = int(num[0]), int(num[1])
        elif isinstance(num, str):
            f = Fraction(num)
            n, d = f.numerator, f.denominator
        elif isinstance(num, Fraction):
            n, d = num.numerator, num.denominator
        else:
            n, d = int(num), int(den if den is not None else 1)
        if n <= 0 or d <= 0:
            raise ValueError(f"rate must be positive, got {n}/{d}")
        self.num, self.den = n, d
        self._c = ffi.new("mxlRational*", [n, d])

    # -- conversions -----------------------------------------------------------
    @property
    def fps(self) -> float:
        return self.num / self.den

    @property
    def period_ns(self) -> int:
        """Duration of one grain/sample in ns (rounded down)."""
        return NS_PER_S * self.den // self.num

    frame_ns = period_ns  # alias kept for scripts written against the prototype mxl.py

    def as_fraction(self) -> Fraction:
        return Fraction(self.num, self.den)

    def to_json(self) -> dict:
        return {"numerator": self.num, "denominator": self.den}

    # -- libmxl clock ------------------------------------------------------------
    def current_index(self) -> int:
        """Index of 'now' on this rate's timeline."""
        return lib.mxlGetCurrentIndex(self._c)

    def index_to_ns(self, index: int) -> int:
        return lib.mxlIndexToTimestamp(self._c, index)

    def ns_to_index(self, timestamp_ns: int) -> int:
        return lib.mxlTimestampToIndex(self._c, timestamp_ns)

    def ns_until_index(self, index: int) -> int:
        return lib.mxlGetNsUntilIndex(index, self._c)

    def sleep_until_index(self, index: int) -> None:
        """Sleep (GIL released) until `index` starts."""
        lib.mxlSleepForNs(lib.mxlGetNsUntilIndex(index, self._c))

    # -- dunder ------------------------------------------------------------------
    def __eq__(self, other: object) -> bool:
        if isinstance(other, Rate):
            return self.num * other.den == other.num * self.den
        return NotImplemented

    def __hash__(self) -> int:
        return hash(self.as_fraction())

    def __str__(self) -> str:
        return f"{self.num}/{self.den}"

    def __repr__(self) -> str:
        return f"Rate({self.num}, {self.den})"

    def __reduce__(self):
        return (Rate, (self.num, self.den))


RateLike = Union[Rate, Fraction, str, int, tuple, dict]


def now_ns() -> int:
    """Current MXL (TAI) time in nanoseconds."""
    return lib.mxlGetTime()


def sleep_ns(ns: int) -> None:
    """Sleep for `ns` nanoseconds (GIL released)."""
    lib.mxlSleepForNs(max(0, int(ns)))


def sleep_until_ns(timestamp_ns: int) -> None:
    """Sleep until the absolute MXL timestamp (GIL released)."""
    lib.mxlSleepUntil(int(timestamp_ns))
