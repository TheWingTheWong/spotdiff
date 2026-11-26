"""Delta debugging primitives, independent of HTML.

`ddmin(items, keeps)` returns a subset of `items` for which `keeps(subset)` is still true, and that
is 1-minimal with respect to `keeps`: removing any single remaining item makes it false (as long
as the budget did not run out). `keeps` must be true for the full list; it is never called on
it again.
"""
from __future__ import annotations

import time
from typing import Callable, Sequence, TypeVar

T = TypeVar("T")


class Budget:
    """Wall-clock and test-count limit shared by all passes of one reduction."""

    def __init__(self, seconds: float = float("inf"), tests: int = 10**9):
        self.deadline = time.monotonic() + seconds
        self.tests_left = tests
        self.exhausted = False

    def spend(self) -> bool:
        if self.tests_left <= 0 or time.monotonic() > self.deadline:
            self.exhausted = True
            return False
        self.tests_left -= 1
        return True


def _split(items: list[T], n: int) -> list[list[T]]:
    k, m = divmod(len(items), n)
    out, i = [], 0
    for j in range(n):
        size = k + (1 if j < m else 0)
        out.append(items[i:i + size])
        i += size
    return [c for c in out if c]


def ddmin(items: Sequence[T], keeps: Callable[[list[T]], bool],
          budget: Budget | None = None) -> list[T]:
    """Zeller & Hildebrandt's ddmin (complement removal). Ends 1-minimal unless out of budget."""
    budget = budget or Budget()
    cur = list(items)
    if not cur:
        return cur
    if budget.spend() and keeps([]):
        return []
    n = 2
    while len(cur) >= 2:
        chunks = _split(cur, n)
        reduced = False
        for i in range(len(chunks)):
            cand = [x for j, c in enumerate(chunks) if j != i for x in c]
            if not budget.spend():
                return cur
            if keeps(cand):
                cur = cand
                n = max(n - 1, 2)
                reduced = True
                break
        if not reduced:
            if n >= len(cur):
                break
            n = min(len(cur), 2 * n)
    return cur


def is_one_minimal(result: Sequence[T], keeps: Callable[[list[T]], bool]) -> bool:
    r = list(result)
    return all(not keeps(r[:i] + r[i + 1:]) for i in range(len(r)))
