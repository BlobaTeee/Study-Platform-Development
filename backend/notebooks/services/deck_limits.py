from __future__ import annotations

MAX_CARDS_PER_SOURCE = 10

MIN_CARDS_PER_SOURCE = 3


def batch_size(requested: int, maximum: int = MAX_CARDS_PER_SOURCE,
               minimum: int = MIN_CARDS_PER_SOURCE) -> int:
    return max(min(minimum, maximum), min(requested, maximum))
