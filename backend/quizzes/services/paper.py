from __future__ import annotations

import random

WEAK_ACCURACY = 60.0
STRONG_ACCURACY = 85.0

WEAK_WEIGHT = 1.5
NEUTRAL_WEIGHT = 1.0
STRONG_WEIGHT = 0.6

MIN_QUESTIONS = 5
MAX_QUESTIONS = 50
MIN_DURATION_MINUTES = 5
MAX_DURATION_MINUTES = 180


def clamp_int(value, minimum: int, maximum: int, default: int) -> int:
    if value is None:
        return default
    if isinstance(value, bool):
        raise ValueError(f'expected a whole number, got {value!r}')
    if isinstance(value, int):
        parsed = value
    elif isinstance(value, float):
        if not value.is_integer():
            raise ValueError(f'expected a whole number, got {value!r}')
        parsed = int(value)
    elif isinstance(value, str):
        stripped = value.strip()
        digits = stripped[1:] if stripped[:1] == '-' else stripped
        if not digits.isdigit():
            raise ValueError(f'expected a whole number, got {value!r}')
        parsed = int(stripped)
    else:
        raise ValueError(f'expected a whole number, got {value!r}')
    return max(minimum, min(maximum, parsed))


def _answer_matches(given: str | None, expected: str | None) -> bool:
    return (given or '').strip().casefold() == (expected or '').strip().casefold()


def typed_verdict(given: str | None, expected: str | None) -> str:
    said, meant = _plain(given), _plain(expected)
    if not said:
        return 'empty'
    if said == meant:
        return 'correct'
    if _unaccented(said) == _unaccented(meant):
        return 'close'
    if len(meant) >= 6 and _edits(said, meant) <= 1:
        return 'close'
    return 'wrong'


def typed_matches(given: str | None, expected: str | None) -> bool:
    return typed_verdict(given, expected) in ('correct', 'close')


def _plain(text: str | None) -> str:
    import re
    import unicodedata
    text = unicodedata.normalize('NFC', text or '').lower()
    return re.sub(r'\s+', ' ', re.sub(r'[^\w\s]|_', ' ', text)).strip()


def _unaccented(text: str) -> str:
    import unicodedata
    return ''.join(c for c in unicodedata.normalize('NFD', text) if not unicodedata.combining(c)).replace('đ', 'd')


def _edits(a: str, b: str) -> int:
    prev = list(range(len(b) + 1))
    for i in range(1, len(a) + 1):
        row = [i]
        for j in range(1, len(b) + 1):
            row.append(min(prev[j] + 1, row[j - 1] + 1, prev[j - 1] + (a[i - 1] != b[j - 1])))
        prev = row
    return prev[len(b)]


def source_accuracy(answer_rows: list[dict]) -> dict[int, float]:
    totals: dict[int, list[int]] = {}
    for row in answer_rows:
        for sid in row.get("source_ids") or []:
            bucket = totals.setdefault(sid, [0, 0])
            bucket[0] += 1 if row.get("is_correct") else 0
            bucket[1] += 1
    return {sid: correct / total * 100
            for sid, (correct, total) in totals.items() if total}


def source_weights(accuracy: dict[int, float]) -> dict[int, float]:
    weights = {}
    for sid, pct in accuracy.items():
        if pct < WEAK_ACCURACY:
            weights[sid] = WEAK_WEIGHT
        elif pct >= STRONG_ACCURACY:
            weights[sid] = STRONG_WEIGHT
        else:
            weights[sid] = NEUTRAL_WEIGHT
    return weights


def question_weight(entry: dict, weights: dict[int, float]) -> float:
    sids = entry.get("source_ids") or []
    if not sids:
        return NEUTRAL_WEIGHT
    return max(weights.get(sid, NEUTRAL_WEIGHT) for sid in sids)


def sample_paper(pool: list[dict], weights: dict[int, float], count: int,
                 seed=None) -> list[dict]:
    if count <= 0 or not pool:
        return []

    deduped = []
    seen_ids = set()
    for entry in pool:
        eid = entry.get("id")
        if eid in seen_ids:
            continue
        seen_ids.add(eid)
        deduped.append(entry)

    deduped.sort(key=lambda entry: entry["id"])

    rng = random.Random(seed)
    scored = []
    for entry in deduped:
        weight = max(question_weight(entry, weights), 1e-9)
        scored.append((rng.random() ** (1.0 / weight), entry))
    scored.sort(key=lambda pair: pair[0], reverse=True)
    return [entry for _key, entry in scored[:count]]
