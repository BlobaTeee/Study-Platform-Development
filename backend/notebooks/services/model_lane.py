import time
from contextlib import contextmanager
from contextvars import ContextVar

_QUICK: ContextVar[bool] = ContextVar('gemini_quick_lane', default=False)


@contextmanager
def quick():
    token = _QUICK.set(True)
    try:
        yield
    finally:
        _QUICK.reset(token)


def is_quick() -> bool:
    return _QUICK.get()


_LONG: ContextVar[bool] = ContextVar('gemini_long_read', default=False)
_THINK_LESS: ContextVar[bool] = ContextVar('gemini_long_think_less', default=True)


@contextmanager
def long_read(think_less: bool = True):
    token, thinking = _LONG.set(True), _THINK_LESS.set(think_less)
    try:
        yield
    finally:
        _LONG.reset(token)
        _THINK_LESS.reset(thinking)


def is_long() -> bool:
    return _LONG.get()


def thinks_less() -> bool:
    return _LONG.get() and _THINK_LESS.get()


_DEADLINE: ContextVar[float | None] = ContextVar('gemini_deadline', default=None)


def budget_seconds(quick: bool = False, long: bool = False) -> float:
    from django.conf import settings
    if long:
        return float(getattr(settings, 'GEMINI_READ_TOTAL_SECONDS', 200))
    if quick:
        return float(getattr(settings, 'GEMINI_FAST_TOTAL_SECONDS', 30))
    return float(getattr(settings, 'GEMINI_TOTAL_SECONDS', 90))


@contextmanager
def within(seconds: float):
    end = time.monotonic() + seconds
    current = _DEADLINE.get()
    token = _DEADLINE.set(end if current is None else min(current, end))
    try:
        yield
    finally:
        _DEADLINE.reset(token)


def seconds_left() -> float | None:
    end = _DEADLINE.get()
    return None if end is None else end - time.monotonic()
