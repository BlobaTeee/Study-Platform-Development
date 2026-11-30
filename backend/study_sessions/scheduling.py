from __future__ import annotations

from datetime import date, timedelta
from typing import NamedTuple

HARD, GOOD, EASY = "hard", "good", "easy"
RESULT_VALUES = (HARD, GOOD, EASY)

CORRECT_RESULTS = frozenset({GOOD, EASY})

RETIRED_RESULTS = frozenset({"again"})

MIN_EASE_FACTOR = 1.3


class Schedule(NamedTuple):
    interval: int
    ease_factor: float
    repetitions: int


INITIAL = Schedule(interval=1, ease_factor=2.5, repetitions=0)

FIRST_EASY_INTERVAL = 4
EASY_BONUS = 1.3


def next_schedule(result: str, *, interval: int, ease_factor: float,
                  repetitions: int) -> Schedule:
    if result not in RESULT_VALUES:
        raise ValueError(f"unknown grade {result!r}; expected one of {RESULT_VALUES}")

    repetitions += 1

    if result == HARD:
        return Schedule(1, max(MIN_EASE_FACTOR, ease_factor - 0.2), 0)

    good = _good_interval(interval, ease_factor, repetitions)
    if result == GOOD:
        return Schedule(good, ease_factor, repetitions)

    if repetitions == 1:
        easy = FIRST_EASY_INTERVAL
    else:
        easy = max(good + 1, round(good * EASY_BONUS))
    return Schedule(easy, ease_factor + 0.1, repetitions)


def _good_interval(interval: int, ease_factor: float, repetitions: int) -> int:
    if repetitions == 1:
        return 1
    if repetitions == 2:
        return max(3, int(interval * ease_factor))
    return int(interval * ease_factor)


STATUS_DUE = "due"
STATUS_NEW = "new"


class DailyBudget(NamedTuple):
    reviews_left: int
    new_left: int


def daily_budget(*, review_limit: int, new_limit: int, reviewed_today: int,
                 introduced_today: int, due_now: int) -> DailyBudget:
    reviews_left = max(0, review_limit - reviewed_today)
    if due_now > reviews_left:
        new_left = 0
    else:
        new_left = max(0, new_limit - introduced_today)
    return DailyBudget(reviews_left=reviews_left, new_left=new_left)


def todays_share(counts: dict[str, int], budget: DailyBudget,
                 exam_new_today: int = 0, exam_unseen: int = 0) -> dict:
    due_today = min(counts["due"], budget.reviews_left)
    ordinary_new = counts["new"] - exam_unseen
    return {
        "today": due_today + exam_new_today + min(ordinary_new, budget.new_left),
        "later": counts["due"] - due_today,
        "new_paused": ordinary_new > 0 and counts["due"] > budget.reviews_left,
    }


def todays_activity(rows: list[dict], today: date) -> tuple[int, int]:
    seen_before: set[int] = set()
    answered_today: set[int] = set()
    for row in rows:
        card = row["flashcard_id"]
        if row["day"] < today or row["is_seed"]:
            seen_before.add(card)
        elif row["day"] == today:
            answered_today.add(card)
    reviewed = answered_today & seen_before
    return len(reviewed), len(answered_today - seen_before)


EXAM_WINDOW_DAYS = 7


def exam_days(tests: list[dict], today: date,
              window: int = EXAM_WINDOW_DAYS) -> dict[int, int]:
    out: dict[int, int] = {}
    for test in tests:
        days = (test["day"] - today).days
        if 0 <= days <= window:
            nb = test["notebook_id"]
            out[nb] = min(days, out.get(nb, days))
    return out


def exam_new_allowance(unseen: dict[int, int], introduced_today: dict[int, int],
                       exam_days: dict[int, int]) -> dict[int, int]:
    allowance: dict[int, int] = {}
    for notebook, days in exam_days.items():
        learned = introduced_today.get(notebook, 0)
        at_dawn = unseen.get(notebook, 0) + learned
        per_day = -(-at_dawn // max(1, days))
        allowance[notebook] = max(0, per_day - learned)
    return allowance


def introduced_today_ids(rows: list[dict], today: date) -> set[int]:
    seen_before = {r["flashcard_id"] for r in rows if r["day"] < today or r["is_seed"]}
    return {r["flashcard_id"] for r in rows
            if r["day"] == today and not r["is_seed"]} - seen_before


def latest_schedule(reviews: list[dict]) -> dict[int, date]:
    newest: dict[int, dict] = {}
    for review in reviews:
        card_id = review["flashcard_id"]
        seen = newest.get(card_id)
        if seen is None or review["review_date"] > seen["review_date"]:
            newest[card_id] = review
    return {card_id: r["next_review_date"] for card_id, r in newest.items()}


def rank_due_cards(cards: list[dict], schedule: dict[int, date], today: date,
                   limit: int, budget: "DailyBudget | None" = None,
                   exam_days: dict[int, int] | None = None,
                   exam_new: dict[int, int] | None = None) -> list[dict]:
    exams = exam_days or {}
    due, new = [], []
    for card in cards:
        next_date = schedule.get(card["id"])
        exam = exams.get(card.get("notebook_id"))
        if next_date is None:
            new.append({**card, "status": STATUS_NEW, "overdue_days": 0,
                        "exam_in_days": exam})
        elif next_date <= today:
            due.append({**card, "status": STATUS_DUE,
                        "overdue_days": (today - next_date).days,
                        "exam_in_days": exam})

    def exam_first(card):
        days = card["exam_in_days"]
        return (days is None, days if days is not None else 0)

    due.sort(key=lambda c: (*exam_first(c), -c["overdue_days"], c["id"]))
    new.sort(key=lambda c: (*exam_first(c), c["id"]))
    if budget is not None:
        due = due[:budget.reviews_left]
        quota = dict(exam_new or {})
        paced, ordinary = [], []
        for card in new:
            notebook = card.get("notebook_id")
            if quota.get(notebook, 0) > 0:
                quota[notebook] -= 1
                paced.append(card)
            else:
                ordinary.append(card)
        new = paced + ordinary[:budget.new_left]
    return (due + new)[:limit]


def next_due_batch(schedule: dict[int, date], today: date) -> tuple[date | None, int]:
    future = [d for d in schedule.values() if d and d > today]
    if not future:
        return None, 0
    soonest = min(future)
    return soonest, sum(1 for d in future if d == soonest)


def due_counts(cards: list[dict], schedule: dict[int, date], today: date) -> dict[str, int]:
    counts = {"due": 0, "overdue": 0, "new": 0}
    for card in cards:
        next_date = schedule.get(card["id"])
        if next_date is None:
            counts["new"] += 1
        elif next_date <= today:
            counts["due"] += 1
            if next_date < today:
                counts["overdue"] += 1
    return counts


class Streak(NamedTuple):
    current: int
    best: int
    last_date: date


def streak_from_days(days, today: date) -> Streak:
    days = set(days)
    if not days:
        return Streak(0, 0, None)
    one = timedelta(days=1)
    best = 0
    for day in days:
        if day - one in days:
            continue
        length = 1
        while day + one * length in days:
            length += 1
        best = max(best, length)
    end = today if today in days else today - one
    current = 0
    while end - one * current in days:
        current += 1
    return Streak(current, best, max(days))


def advance_streak(current: int, best: int, last_date: date | None, today: date) -> Streak:
    if last_date is None:
        return Streak(1, max(best, 1), today)
    delta = (today - last_date).days
    if delta == 0:
        return Streak(current, best, last_date)
    if delta == 1:
        current += 1
        return Streak(current, max(best, current), today)
    return Streak(1, max(best, 1), today)
