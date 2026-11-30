import json
import re
import threading
import time
from django.conf import settings

from .model_lane import budget_seconds, is_long, is_quick, seconds_left, thinks_less


class GeminiNotConfiguredError(Exception):
    pass


class GeminiGenerationError(Exception):
    pass


class GeminiQuotaError(GeminiGenerationError):
    pass


def is_quota_error(exc: BaseException) -> bool:
    msg = str(exc).upper()
    return (
        '429' in msg
        or 'RESOURCE_EXHAUSTED' in msg
        or 'QUOTA' in msg
        or 'RATE_LIMIT' in msg
    )


def is_missing_model_error(exc: BaseException) -> bool:
    msg = str(exc).upper()
    return '404' in msg or 'NOT_FOUND' in msg or 'NOT FOUND' in msg


def is_transient_error(exc: BaseException) -> bool:
    msg = str(exc).upper()
    return (
        '503' in msg
        or 'UNAVAILABLE' in msg
        or 'OVERLOADED' in msg
        or '500 INTERNAL' in msg
        or 'INTERNAL ERROR' in msg
        or '504' in msg
        or 'DEADLINE_EXCEEDED' in msg
        or '499 CANCELLED' in msg
        or 'TIMEOUT' in msg
        or 'TIMED OUT' in msg
    )


def quota_user_message() -> str:
    return (
        'Gemini API quota exceeded (free tier limit). '
        'Wait about a minute and try again, switch GEMINI_MODEL in backend/.env '
        '(e.g. gemini-3.1-flash-lite), or enable billing at https://aistudio.google.com. '
        'Basic local flashcards/quiz can be used if USE_LOCAL_FALLBACK_ON_QUOTA=True.'
    )


MIN_TIMEOUT_SECONDS = 10


def _genai_client_class():
    try:
        from google import genai
    except ImportError as exc:
        raise GeminiNotConfiguredError('Install google-genai: pip install google-genai') from exc
    return genai.Client


def _get_client():
    api_key = getattr(settings, 'GEMINI_API_KEY', '') or ''
    if not api_key:
        raise GeminiNotConfiguredError(
            'GEMINI_API_KEY is not set. Add it to backend/.env'
        )
    from google.genai import types
    seconds = int(_wait_seconds())
    return _genai_client_class()(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=seconds * 1000),
    )


_unavailable_until: dict[str, float] = {}


def forget_failures() -> None:
    _unavailable_until.clear()


DAILY_QUOTA_COOLDOWN_SECONDS = 3600


def _is_daily_quota(exc) -> bool:
    return 'perday' in str(exc).lower().replace('_', '')


def _note_failure(model: str, seconds: int | None = None) -> None:
    if seconds is None:
        seconds = max(0, int(getattr(settings, 'GEMINI_COOLDOWN_SECONDS', 300)))
    if seconds:
        _unavailable_until[model] = time.monotonic() + seconds


def _note_success(model: str) -> None:
    _unavailable_until.pop(model, None)


def _in_cooldown(model: str) -> bool:
    until = _unavailable_until.get(model)
    if until is None:
        return False
    if time.monotonic() >= until:
        del _unavailable_until[model]
        return False
    return True


def _worth_trying(models: list[str]) -> list[str]:
    live = [m for m in models if not _in_cooldown(m)]
    return live or models[:1]


def _model_list(quick: bool = False) -> list[str]:
    primary = getattr(settings, 'GEMINI_MODEL', 'gemini-3.8-flash')
    fallbacks = getattr(settings, 'GEMINI_MODEL_FALLBACKS', '')
    extra = [m.strip() for m in fallbacks.split(',') if m.strip()]
    order = [primary, *extra]
    if quick:
        fast = getattr(settings, 'GEMINI_FAST_MODEL', '') or ''
        order = [fast, primary] if fast else order
    seen = set()
    models = []
    for name in order:
        if name and name not in seen:
            seen.add(name)
            models.append(name)
    return models


def _parse_json_response(text: str) -> dict:
    cleaned = (text or '').strip()
    if cleaned.startswith('```'):
        cleaned = re.sub(r'^```(?:json)?\s*', '', cleaned)
        cleaned = re.sub(r'\s*```$', '', cleaned)
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise GeminiGenerationError('Model returned invalid JSON.') from exc


def _is_thinking_rejected(exc) -> bool:
    text = str(exc).lower()
    return '400' in text and 'thinking' in text


def _request_config(thinking: str | None = None):
    from google.genai import types
    mode = (thinking if thinking is not None
            else getattr(settings, 'GEMINI_THINKING', 'default')).lower()
    thinking_config = None
    if mode == 'off':
        thinking_config = types.ThinkingConfig(thinking_budget=0)
    elif mode in ('low', 'high'):
        thinking_config = types.ThinkingConfig(thinking_level=mode)
    return types.GenerateContentConfig(
        response_mime_type='application/json',
        thinking_config=thinking_config,
    )


def _wait_seconds(quick: bool = False) -> float:
    if is_long():
        setting, default = 'GEMINI_READ_TIMEOUT_SECONDS', 90
    else:
        setting = 'GEMINI_FAST_TIMEOUT_SECONDS' if quick else 'GEMINI_TIMEOUT_SECONDS'
        default = 12 if quick else 30
    return float(max(MIN_TIMEOUT_SECONDS, int(getattr(settings, setting, default))))


def _call_with_deadline(call, seconds: float):
    box: dict = {}

    def run():
        try:
            box['value'] = call()
        except BaseException as exc:      # noqa: BLE001
            box['error'] = exc

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(seconds)
    if worker.is_alive():
        raise GeminiGenerationError(f'Model timed out after {seconds:g}s')
    if 'error' in box:
        raise box['error']
    return box.get('value')


def _contents(prompt: str, images):
    if not images:
        return prompt
    from google.genai import types
    return [types.Part.from_bytes(data=data, mime_type=mime) for data, mime in images] + [prompt]


def generate_json(prompt: str, images: list[tuple[bytes, str]] | None = None) -> dict:
    client = _get_client()
    contents = _contents(prompt, images)
    quick = is_quick()
    models = _worth_trying(_model_list(quick))
    thinking = (getattr(settings, 'GEMINI_FAST_THINKING', 'low') if quick
                else getattr(settings, 'GEMINI_READ_THINKING', 'low') if thinks_less() else None)
    config = _request_config(thinking)
    last_quota_error = None
    last_transient_error = None
    last_format_error = None
    left = seconds_left()
    deadline = time.monotonic() + (left if left is not None else budget_seconds(quick, is_long()))

    for model in models:
        remaining = deadline - time.monotonic()
        if remaining < MIN_TIMEOUT_SECONDS:
            last_transient_error = last_transient_error or GeminiGenerationError(
                'Model timed out: out of time for this request')
            break
        try:
            wait = min(_wait_seconds(quick), remaining)
            try:
                response = _call_with_deadline(lambda: client.models.generate_content(
                    model=model, contents=contents, config=config), wait)
            except Exception as exc:
                if not _is_thinking_rejected(exc):
                    raise
                
                response = _call_with_deadline(lambda: client.models.generate_content(
                    model=model, contents=contents, config=_request_config('default')), wait)
            _note_success(model)
            try:
                return _parse_json_response(response.text or '')
            except GeminiGenerationError as exc:
                last_format_error = exc
                continue
        except GeminiNotConfiguredError:
            raise
        except GeminiGenerationError as exc:
            if not is_transient_error(exc):
                raise
            _note_failure(model)
            last_transient_error = exc
            continue
        except Exception as exc:
            if is_quota_error(exc):
                last_quota_error = exc
                if _is_daily_quota(exc):
                    _note_failure(model, DAILY_QUOTA_COOLDOWN_SECONDS)
                else:
                    time.sleep(1)
                continue
            if is_transient_error(exc) or is_missing_model_error(exc):
                _note_failure(model)
                last_transient_error = exc
                continue
            raise GeminiGenerationError(str(exc)) from exc

    if last_quota_error:
        raise GeminiQuotaError(quota_user_message()) from last_quota_error
    if last_transient_error:
        raise GeminiGenerationError(
            f'Every Gemini model was busy: {last_transient_error}') from last_transient_error
    if last_format_error:
        raise last_format_error
    raise GeminiGenerationError('No Gemini model available.')
