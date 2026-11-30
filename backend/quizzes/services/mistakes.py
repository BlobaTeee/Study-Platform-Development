from __future__ import annotations

from collections import defaultdict
from typing import Iterable, Optional


def is_owed(history: list[Optional[bool]]) -> bool:
    graded = [h for h in history if h is not None]
    if not any(h is False for h in graded):
        return False
    return graded[-2:] != [True, True]


def owed_question_ids(events: Iterable[tuple[int, object, Optional[bool]]]) -> set[int]:
    by_question: dict[int, list[tuple[object, Optional[bool]]]] = defaultdict(list)
    for qid, when, correct in events:
        by_question[qid].append((when, correct))
    return {qid for qid, rows in by_question.items()
            if is_owed([c for _, c in sorted(rows, key=lambda r: r[0])])}
