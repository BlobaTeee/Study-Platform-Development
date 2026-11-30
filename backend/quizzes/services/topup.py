from __future__ import annotations

QUIZ_MAX_PER_GENERATION = 15

TOPUP_PER_ROUND = 25

QUIZ_MIN_PER_GENERATION = 4

MAX_TOPUP_ROUNDS = 3

TOPUP_TIME_BUDGET_SECONDS = 90


def questions_to_request(pool_size: int, requested: int,
                         per_round_max: int = QUIZ_MAX_PER_GENERATION) -> int:
    missing = requested - pool_size
    if missing <= 0:
        return 0
    return min(missing, per_round_max)


def should_continue(pool_size: int, previous_pool_size: int, requested: int,
                    rounds_done: int, seconds_spent: float,
                    max_rounds: int = MAX_TOPUP_ROUNDS,
                    budget_seconds: float = TOPUP_TIME_BUDGET_SECONDS) -> bool:
    if pool_size >= requested:
        return False
    if rounds_done >= max_rounds:
        return False
    if seconds_spent >= budget_seconds:
        return False
    if rounds_done > 0 and pool_size <= previous_pool_size:
        return False
    return True
