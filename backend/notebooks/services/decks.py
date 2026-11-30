from __future__ import annotations

from typing import Iterable


def items_with_exact_sources(pairs: Iterable[tuple[int, int]],
                             source_ids: Iterable[int]) -> list[int]:
    wanted = set(source_ids)
    if not wanted:
        return []
    by_item: dict[int, set[int]] = {}
    for item_id, source_id in pairs:
        by_item.setdefault(item_id, set()).add(source_id)
    return [item_id for item_id, linked in by_item.items() if linked == wanted]
