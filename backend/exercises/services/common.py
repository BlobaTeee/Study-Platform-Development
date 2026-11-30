import logging
import re
import time

from django.utils.translation import gettext as _

from ml_pipeline.language import detect_language
from notebooks.services import ai_provider
from notebooks.services.gemini_client import GeminiNotConfiguredError, GeminiQuotaError, is_quota_error
from notebooks.services.model_lane import budget_seconds, long_read, quick as quick_lane, within

logger = logging.getLogger(__name__)

ERROR_TYPES = ('misread', 'concept', 'missing_step', 'execution', 'unsupported')
ERROR_MEANINGS = {
    'misread': 'misread the problem: answered a different question, missed a given or a condition',
    'concept': 'wrong concept or principle: applied a rule, definition or idea that does not hold here',
    'missing_step': 'missing step or reasoning: skipped something the answer needs, or stopped short',
    'execution': 'slip carrying out a step: arithmetic, units, syntax, a wrong word or value',
    'unsupported': 'conclusion without grounds: claims something the steps do not establish',
}
ERROR_LIST = '\n'.join(f'- "{k}": {v}' for k, v in ERROR_MEANINGS.items())

MAX_STEPS = 40
MAX_STEP_CHARS = 2000
MAX_ANSWER_CHARS = 4000


class PracticeUnavailable(Exception):
    pass


RETRY_PAUSE_SECONDS = 1.0


def _transient(exc: Exception) -> bool:
    try:
        import httpx
        if isinstance(exc, httpx.TransportError) and not isinstance(exc, httpx.TimeoutException):
            return True
    except ImportError:  # pragma: no cover
        pass
    if isinstance(exc, (ConnectionError, BrokenPipeError)):
        return True
    text = str(exc).lower()
    return any(s in text for s in ('connection reset', 'connection aborted', 'server disconnected',
                                   'remote end closed', 'broken pipe'))


def ask(prompt: str, images: list[tuple[bytes, str]] | None = None, quick: bool = False,
        reading: bool = False, long: bool = False, typed: bool | None = None) -> dict:
    def call():
        provider = ai_provider.get_ai_provider()
        if quick:
            with quick_lane():
                return provider.generate_json(prompt)
        if reading or long:
            with long_read(think_less=reading):
                return provider.generate_json_from_images(prompt, images) if images else provider.generate_json(prompt)
        return provider.generate_json_from_images(prompt, images) if images else provider.generate_json(prompt)

    try:
        with within(budget_seconds(quick, reading or long)):
            try:
                data = call()
            except Exception as exc:  # noqa: BLE001
                if not _transient(exc):
                    raise
                logger.warning('Practice request dropped, trying once more: %s', exc)
                time.sleep(RETRY_PAUSE_SECONDS)
                data = call()
    except NotImplementedError as exc:
        raise PracticeUnavailable(_('Reading a photo needs the Gemini provider, which is not the one in use.')) from exc
    except GeminiNotConfiguredError as exc:
        raise PracticeUnavailable(_('This needs the AI provider, which is not available right now.')) from exc
    except Exception as exc:  # noqa: BLE001
        logger.warning('Practice request failed: %s', exc)
        typed = not (reading or long) if typed is None else typed
        if isinstance(exc, GeminiQuotaError) or is_quota_error(exc):
            raise PracticeUnavailable(
                _('The AI has used up its free requests for now. Wait a few minutes and try again.') if not typed
                else _('The AI has used up its free requests for now. Wait a few minutes and try '
                       'again; what you wrote is kept.')) from exc
        text = str(exc).lower()
        if '503' in text or 'overloaded' in text or 'unavailable' in text:
            raise PracticeUnavailable(
                _('The AI is overloaded right now. Try again in a few minutes.') if not typed
                else _('The AI is overloaded right now. Try again in a few minutes; what you wrote is kept.')) from exc
        if 'busy' in text or 'timed out' in text:
            raise PracticeUnavailable(
                _('The AI took too long to read the problems. Try again.') if reading
                else _('The AI took too long to answer. Try again.') if long
                else _('The AI took too long to answer. Try again; what you wrote is kept.')) from exc
        raise PracticeUnavailable(
            _('The problems could not be read just now. Try again in a minute.') if not typed
            else _('That could not be done just now. Try again in a minute; what you wrote is kept.')) from exc
    if isinstance(data, list):
        return {'items': data}
    return data if isinstance(data, dict) else {}


def items_of(reply: dict, key: str) -> list:
    for value in (reply.get(key), reply.get('items')):
        if isinstance(value, list):
            return value
    return []


def language_of(*texts: str) -> str:
    for text in texts:
        lang = detect_language(text or '')
        if lang != 'other':
            return lang
    return 'other'


def clean_steps(raw) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(s).strip()[:MAX_STEP_CHARS] for s in raw if str(s or '').strip()][:MAX_STEPS]


_END = re.compile(r'[.!?…]+["”’»)\]]*(?=\s)')
_MARKER = re.compile(r'^(?:\d{1,2}|[a-zA-Z])[.)]$')
_ABBREVIATION = re.compile(
    r'(?:^|[\s(])(?:TP|Tp|Q|P|Mr|Mrs|Ms|Dr|St|No|Fig|Eq|vs|etc|e\.g|i\.e|TS|ThS|PGS|GS|v\.v|vd|VD|Vd|tr|cf)\.$'
    r'|(?:^|\s)[A-ZĐ]\.$')


def split_sentences(text: str) -> list[str]:
    out: list[str] = []
    for line in (text or '').splitlines():
        line = line.strip()
        start = 0
        for m in _END.finditer(line):
            if not line[m.end():].strip():
                continue
            piece = line[start:m.end()].strip()
            if _MARKER.match(piece) or _ABBREVIATION.search(piece):
                continue
            out.append(piece)
            start = m.end()
        tail = line[start:].strip()
        if tail:
            out.append(tail)
    out = [s[:MAX_STEP_CHARS] for s in out if s]
    if len(out) > MAX_STEPS:
        out = out[:MAX_STEPS - 1] + [' '.join(out[MAX_STEPS - 1:])[:MAX_STEP_CHARS]]
    return out


def answer_from(data) -> tuple[list[str], str]:
    text = data.get('text') if hasattr(data, 'get') else None
    if isinstance(text, str) and text.strip():
        text = text.strip()[:MAX_ANSWER_CHARS]
        return split_sentences(text), text
    return clean_steps(data.get('steps') if hasattr(data, 'get') else None), ''


_TRUE = {'true', 'đúng', 'đ', 'd', 't', 'yes'}
_FALSE = {'false', 'sai', 's', 'f', 'no'}


def printed_answer(raw):
    if isinstance(raw, bool) or raw is None:
        return None
    if isinstance(raw, (int, float)):
        raw = str(raw)
    if isinstance(raw, str):
        value = ' '.join(raw.split())
        return value[:40] if value else None
    if isinstance(raw, dict) and raw:
        marks = {}
        for label, mark in list(raw.items())[:8]:
            label = str(label).strip().strip(').').lower()
            if isinstance(mark, str):
                word = mark.strip().lower()
                mark = True if word in _TRUE else False if word in _FALSE else None
            if not (len(label) == 1 and label.isalpha()) or not isinstance(mark, bool):
                return None
            marks[label] = mark
        return marks
    return None
