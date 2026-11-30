from __future__ import annotations

from datetime import timedelta


def deadline_for(started_at, duration_minutes: int):
    return started_at + timedelta(minutes=duration_minutes)


def answers_are_open(started_at, duration_minutes: int, now) -> bool:
    return now < deadline_for(started_at, duration_minutes)


def seconds_remaining(started_at, duration_minutes: int, now) -> int:
    remaining = (deadline_for(started_at, duration_minutes) - now).total_seconds()
    return max(0, int(remaining))


def plan_is_open(scheduled_for, now) -> bool:
    return now >= scheduled_for
