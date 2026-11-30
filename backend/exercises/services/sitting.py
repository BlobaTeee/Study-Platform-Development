import math

BASE_POINTS = {'choice': 0.25, 'true_false': 1.0, 'short': 0.25, 'written': 1.0}
MINUTES = {'choice': 1.5, 'true_false': 4, 'short': 3, 'written': 10}
TOTAL = 10.0


def weigh(rows: list[dict]) -> int:
    base = sum(BASE_POINTS[r['section']] for r in rows) or 1.0
    for r in rows:
        r['points'] = round(BASE_POINTS[r['section']] * TOTAL / base, 3)
    minutes = sum(MINUTES[r['section']] for r in rows)
    return int(min(180, max(10, 5 * math.ceil(minutes / 5))))

