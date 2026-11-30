from __future__ import annotations

from datetime import timedelta


def _resolved(plan: dict) -> bool:
    return (plan.get("reminder_sent_at") is not None
            or plan.get("reminder_skipped_at") is not None
            or bool(plan.get("taken")))


def due_reminders(plans: list[dict], now) -> list[dict]:
    due = []
    for plan in plans:
        if _resolved(plan):
            continue
        scheduled = plan["scheduled_for"]
        if scheduled <= now:
            continue
        lead = timedelta(hours=plan.get("reminder_lead_hours") or 0)
        if scheduled - lead <= now:
            due.append(plan)
    return due


def missed_reminders(plans: list[dict], now) -> list[dict]:
    missed = []
    for plan in plans:
        if _resolved(plan):
            continue
        if plan["scheduled_for"] <= now:
            missed.append(plan)
    return missed
