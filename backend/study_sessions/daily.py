from __future__ import annotations

from collections import Counter
from datetime import date, timedelta
from typing import NamedTuple

from django.conf import settings
from django.utils import timezone

from . import scheduling
from .models import CardReview


class DayPlan(NamedTuple):
    budget: scheduling.DailyBudget
    exam_days: dict[int, int]
    exam_new: dict[int, int]
    exam_unseen: int


def _activity_rows(user, today: date) -> list[dict]:
    today_rows = list(CardReview.objects
                      .filter(user=user, review_date__date=today)
                      .values('flashcard_id', 'is_seed'))
    if not today_rows:
        return []
    card_ids = {r['flashcard_id'] for r in today_rows}
    earlier_rows = (CardReview.objects
                    .filter(user=user, flashcard_id__in=card_ids,
                            review_date__date__lt=today)
                    .values('flashcard_id', 'is_seed'))
    before = today - timedelta(days=1)
    return ([{**r, 'day': today} for r in today_rows]
            + [{**r, 'day': before} for r in earlier_rows])


def exam_days_for(user, now) -> dict[int, int]:
    from quizzes.models import PlannedTest
    rows = (PlannedTest.objects.filter(user=user, scheduled_for__gte=now)
            .values('notebook_id', 'scheduled_for'))
    tests = [{'notebook_id': r['notebook_id'], 'day': timezone.localdate(r['scheduled_for'])}
             for r in rows]
    return scheduling.exam_days(tests, timezone.localdate(now))


def plan_for(user, cards: list[dict], schedule: dict, today: date, now) -> DayPlan:
    rows = _activity_rows(user, today)
    reviewed, introduced = scheduling.todays_activity(rows, today)
    owed = scheduling.due_counts(cards, schedule, today)['due']
    budget = scheduling.daily_budget(
        review_limit=getattr(settings, 'DAILY_REVIEW_LIMIT', 40),
        new_limit=getattr(settings, 'DAILY_NEW_LIMIT', 10),
        reviewed_today=reviewed,
        introduced_today=introduced,
        due_now=owed,
    )

    exams = exam_days_for(user, now)
    notebook_of = {c['id']: c.get('notebook_id') for c in cards}
    unseen = Counter(notebook_of[c['id']] for c in cards
                     if schedule.get(c['id']) is None and notebook_of[c['id']] in exams)
    learned = Counter(notebook_of.get(card_id)
                      for card_id in scheduling.introduced_today_ids(rows, today)
                      if notebook_of.get(card_id) in exams)
    exam_new = scheduling.exam_new_allowance(dict(unseen), dict(learned), exams)
    return DayPlan(budget, exams, exam_new, sum(unseen.values()))
