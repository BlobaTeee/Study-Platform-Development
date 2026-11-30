import logging
import re

from django.conf import settings
from django.db import transaction
from django.utils.translation import gettext as _
from ml_pipeline.language import detect_language, language_name
from flashcards.models import Flashcard
from flashcards.services.card_format import ANSWER_RULES, BLANK_RULES
from .writing_style import WRITING_STYLE, tidy_prose, tidy_question
from .units import unit_symbols
from quizzes.models import Quiz, Question
from .gemini_client import (
    GeminiNotConfiguredError,
    GeminiGenerationError,
    GeminiQuotaError,
    is_quota_error,
)
from .ai_provider import get_ai_provider
from . import dedupe, fallback
from .decks import items_with_exact_sources
from .provenance import excerpt_of, source_of
from .deck_limits import batch_size

logger = logging.getLogger(__name__)

BY_EXTRACTIVE_ML = 'extractive-ml'
BY_EXTRACTIVE_FALLBACK = 'extractive-fallback'


def _needs_provider(lang: str) -> bool:
    return lang == 'vi'


def _provider_required_error(exc) -> GeminiGenerationError:
    return GeminiGenerationError(
        _('This document is in Vietnamese, so it needs Gemini or Ollama. The offline '
          'generator only handles English. Check the AI settings and try again.'))


def _mark(meta, provider: str, reason: str = ''):
    if meta is not None:
        meta['provider'] = provider
        if reason:
            meta['reason'] = reason
    return meta


def _fell_back(meta, exc, kind: str):
    logger.warning('%s generation fell back to the extractive ML pipeline: %s', kind, exc)
    return _mark(meta, BY_EXTRACTIVE_FALLBACK, str(exc))


def _document_chunks(sources) -> list[str]:
    from ml_pipeline.services.chunking import chunk_text, select_chunks
    k = getattr(settings, 'RAG_CHUNKS', 3)
    chunks = []
    for source in sources:
        chunks.extend(chunk_text(source.extracted_text[:18000]))
    return select_chunks(chunks, k=k) or [_sources_text(sources)[:12000]]


PASSAGE_SEPARATOR = '\n\n--- Next passage ---\n\n'


IDEA_HEADER = '### Main idea'


def _idea_units(sources) -> list[str]:
    from .key_points import ensure_key_points
    units = []
    for source in sources:
        for kp in ensure_key_points(source):
            units.append((kp['importance'] != 'core',
                          f"{IDEA_HEADER} ({kp['importance']}): {kp['point']}\n{kp['passage']}"))
    units.sort(key=lambda u: u[0])
    return [u for _, u in units]


def _is_ideas(units) -> bool:
    return bool(units) and units[0].startswith(IDEA_HEADER)


def _passages_for_round(sources, round_no: int) -> tuple[list[str], bool]:
    ideas = _idea_units(sources)
    if ideas:
        return ideas, False
    from ml_pipeline.services.chunking import chunk_text, select_chunks
    k = getattr(settings, 'RAG_CHUNKS', 3)
    remaining = []
    for source in sources:
        remaining.extend(chunk_text(source.extracted_text[:18000]))
    if len(remaining) <= k:
        return _document_chunks(sources), False
    for _ in range(round_no):
        used = set(select_chunks(remaining, k))
        remaining = [c for c in remaining if c not in used]
    picked = select_chunks(remaining, k)
    if picked:
        return picked, True
    return _document_chunks(sources), False


def _packed(chunks: list[str], items: int = 0) -> list[list[str]]:
    calls = max(1, int(getattr(settings, 'GENERATE_CALLS', 1)))
    per_request = max(1, int(getattr(settings, 'GENERATE_PER_REQUEST', 12)))
    calls = min(len(chunks), max(calls, -(-items // per_request))) or 1
    size = -(-len(chunks) // calls)
    return [chunks[i:i + size] for i in range(0, len(chunks), size)]


def _passage_of(item: dict, passages: list[str]) -> str:
    if len(passages) == 1:
        return passages[0]
    text = ' '.join(str(item.get(k) or '') for k in
                    ('question', 'answer', 'question_text', 'correct_answer', 'explanation'))
    from sklearn.feature_extraction.text import TfidfVectorizer
    vec = TfidfVectorizer(analyzer='char_wb', ngram_range=(3, 5), sublinear_tf=True)
    mat = vec.fit_transform([text] + passages)
    return passages[int((mat[0] @ mat[1:].T).toarray().ravel().argmax())]


def _chunk_results(provider, chunks, per_chunk, build_prompt):
    if len(chunks) < 2:
        return [_one_chunk(provider, chunk, per_chunk, build_prompt) for chunk in chunks]

    from concurrent.futures import ThreadPoolExecutor
    workers = min(len(chunks), max(1, getattr(settings, 'GENERATE_CONCURRENCY', 3)))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = [pool.submit(_one_chunk, provider, chunk, per_chunk, build_prompt)
                   for chunk in chunks]
        return [f.result() for f in futures]


def _one_chunk(provider, chunk, per_chunk, build_prompt):
    try:
        return provider.generate_json(build_prompt(chunk, per_chunk)), None
    except Exception as exc:
        logger.warning('Excerpt generation failed (continuing): %s', exc)
        return None, exc


def _generate_over_chunks(provider, packs, per_chunk, build_prompt, key, limit):
    texts = [PASSAGE_SEPARATOR.join(pack) for pack in packs]
    items, seen, errors = [], set(), []
    for pack, (data, error) in zip(packs, _chunk_results(
            provider, texts, per_chunk, build_prompt)):
        if error is not None:
            errors.append(error)
            continue
        for item in (data.get(key) or []):
            dedup = (item.get('question') or item.get('question_text') or '').strip().lower()
            if not dedup or dedup in seen:
                continue
            seen.add(dedup)
            item['_excerpt'] = _passage_of(item, pack)
            items.append(item)
    if not items and errors:
        raise errors[0]
    return items[:limit]


def _use_local_fallback() -> bool:
    return getattr(settings, 'USE_LOCAL_FALLBACK_ON_QUOTA', True)


def _use_ml_primary() -> bool:
    return getattr(settings, 'USE_ML_PRIMARY', False)


_DOC_HEADER = re.compile(r'^### (?:Document: |Main idea).*$', re.M)


def _without_document_headers(passage: str) -> str:
    return _DOC_HEADER.sub('', passage).strip()


def _sources_text(sources) -> str:
    if not sources:
        raise ValueError('No sources selected.')
    parts = []
    for source in sources:
        if source.status != 'ready' or not source.extracted_text.strip():
            raise ValueError(
                f'Source "{source.title}" has no extracted text. '
                'Wait for processing or use a document with readable text.'
            )
        parts.append(f'### Document: {source.title}\n{source.extracted_text[:18000]}')
    return '\n\n'.join(parts)[:40000]


def _titles_label(sources) -> str:
    if len(sources) == 1:
        return sources[0].title
    return ', '.join(s.title for s in sources[:3]) + (
        f' (+{len(sources) - 3} more)' if len(sources) > 3 else ''
    )


def _generate_flashcards_ml(sources, user, count: int) -> list[Flashcard]:
    from ml.adapter import generate_flashcards_ml
    return generate_flashcards_ml(sources, user, count)


def _generate_quiz_ml(sources, user, question_count: int) -> Quiz:
    from ml.adapter import generate_quiz_ml
    return generate_quiz_ml(sources, user, question_count)


def _save_flashcards_from_json(
    data: dict, user, source_ids: list[int], count: int
) -> list[Flashcard]:
    from notebooks.models import Source
    titles = list(Source.objects.filter(id__in=source_ids).values_list('title', flat=True))
    title = titles[0] if len(titles) == 1 else ''
    items = data.get('flashcards') or []
    if not items:
        raise GeminiGenerationError('No flashcards were generated.')

    fresh = dedupe.new_flashcards(items[:count], [])[:count]

    valid = []
    for item in fresh:
        question = tidy_question(item.get('question'))
        answer = unit_symbols((item.get('answer') or '').strip())
        explanation = tidy_prose(str(item.get('explanation') or ''), source_title=title)
        difficulty = (item.get('difficulty') or 'medium').lower()
        if difficulty not in ('easy', 'medium', 'hard'):
            difficulty = 'medium'
        if not question or not answer:
            continue
        valid.append({'kind': 'basic', 'question': question, 'answer': answer,
                      'explanation': explanation, 'difficulty': difficulty})

    created = [Flashcard.objects.create(user=user, is_public=False, **fields) for fields in valid]

    if not created:
        raise GeminiGenerationError('No valid flashcards could be saved.')
    return created


def _replace_deck(cards: list[Flashcard], user, source_ids: list[int], notebook) -> None:
    fresh_ids = [c.id for c in cards]
    Through = Flashcard.sources.through
    with transaction.atomic():
        Through.objects.bulk_create(
            [Through(flashcard_id=cid, source_id=sid)
             for cid in fresh_ids for sid in source_ids],
            ignore_conflicts=True)
        if notebook is not None:
            Flashcard.objects.filter(id__in=fresh_ids).update(notebook=notebook)
            for card in cards:
                card.notebook = notebook
        previous = items_with_exact_sources(
            Through.objects
            .filter(flashcard__user=user, flashcard__archived=False)
            .exclude(flashcard_id__in=fresh_ids)
            .values_list('flashcard_id', 'source_id'),
            source_ids)
        Flashcard.objects.filter(id__in=previous).update(
            archived=True, needs_regeneration=False)


def generate_flashcards_for_sources(sources, user, count: int = 10,
                                    meta: dict | None = None) -> list[Flashcard]:
    count = batch_size(count)
    source_ids = [s.id for s in sources]
    notebook = getattr(sources[0], 'notebook', None) if sources else None

    cards = _generate_flashcards(sources, user, count, source_ids, meta)
    if cards:
        _replace_deck(cards, user, source_ids, notebook)
    return cards


def _generate_flashcards(sources, user, count: int, source_ids: list[int],
                         meta: dict | None) -> list[Flashcard]:
    text = _sources_text(sources)
    from ml_pipeline.source_guard import check_source_text, MIN_WORDS_FLASHCARDS
    check_source_text(text, kind='flashcard set', min_words=MIN_WORDS_FLASHCARDS)
    lang = detect_language(text)

    if _use_ml_primary() and not _needs_provider(lang):
        try:
            cards = _generate_flashcards_ml(sources, user, count)
            _mark(meta, BY_EXTRACTIVE_ML)
            return cards
        except Exception as exc:
            if not _use_local_fallback():
                raise GeminiGenerationError(f'ML flashcard generation failed: {exc}') from exc

    label = _titles_label(sources)
    units = _idea_units(sources)
    chunks = _packed(units or _document_chunks(sources), count)
    per_chunk = -(-count // len(chunks))
    intro = IDEAS_INTRO if units else 'from this excerpt.'

    def build_prompt(chunk: str, n: int) -> str:
        return f"""Create exactly {n} study flashcards {intro}
Write in {language_name(lang)}, the language of the excerpt.
Each flashcard must be answerable from the excerpt alone.
Ask about concepts, definitions, mechanisms, reasons and relationships: the
things a student must understand.
Do not ask about the order of items ("the first requirement", "the third step"); ask what an
item is, or why it matters. Do not ask about incidental figures (page
counts, sample sizes, dates of publication) unless the number is itself the
point of the passage.

{ANSWER_RULES}

{WRITING_STYLE}

Return ONLY valid JSON:
{{"flashcards": [{{"question": "...", "answer": "...", "explanation": "...", "difficulty": "easy|medium|hard"}}]}}

Source: {label}
Excerpt:
{chunk}
"""

    try:
        provider = get_ai_provider()
        items = _generate_over_chunks(
            provider, chunks, per_chunk, build_prompt, 'flashcards', count)
        cards = _save_flashcards_from_json({'flashcards': items}, user, source_ids, count)
        _mark(meta, provider.name)
        return cards
    except GeminiNotConfiguredError as exc:
        if _use_local_fallback():
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Flashcard')
            return fallback.generate_flashcards_fallback_multi(sources, user, count)
        raise
    except (GeminiQuotaError, GeminiGenerationError) as exc:
        if _use_local_fallback() and (isinstance(exc, GeminiQuotaError) or is_quota_error(exc)):
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Flashcard')
            return fallback.generate_flashcards_fallback_multi(sources, user, count)
        if isinstance(exc, GeminiQuotaError):
            raise
        raise GeminiGenerationError(f'Flashcard generation failed: {exc}') from exc
    except Exception as exc:
        if _use_local_fallback():
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Flashcard')
            return fallback.generate_flashcards_fallback_multi(sources, user, count)
        raise GeminiGenerationError(f'Content generation failed: {exc}') from exc


def retire_previous_quizzes(quiz: Quiz, user, source_ids: list[int]) -> None:
    Through = Quiz.sources.through
    previous = items_with_exact_sources(
        Through.objects
        .filter(quiz__user=user, quiz__is_published=True)
        .exclude(quiz_id=quiz.id)
        .values_list('quiz_id', 'source_id'),
        source_ids)
    Quiz.objects.filter(id__in=previous).update(is_published=False)


def generate_quiz_for_sources(sources, user, question_count: int = 8,
                              meta: dict | None = None) -> Quiz:
    quiz = _generate_quiz(sources, user, question_count, meta)
    retire_previous_quizzes(quiz, user, [s.id for s in sources])
    return quiz


def generate_more_questions(sources, user, count: int, existing: list[str],
                            round_no: int, max_count: int = 15) -> Quiz:
    passages, fresh = _passages_for_round(sources, round_no)
    return _generate_quiz(sources, user, count, None, existing=existing,
                          passages=passages, thin=bool(existing) and not fresh,
                          max_count=max_count)


IDEAS_INTRO = """on the main ideas of this document, listed below. Each idea
comes with the passage it was read from: write about the idea, using the passage
for detail. Cover every core idea before a supporting one; give each idea its own
item unless there are fewer ideas than items."""


def quiz_prompt(chunk: str, n: int, lang: str, label: str,
                existing: list[str] = (), thin: bool = False, ideas: bool = False,
                blanks: bool = False) -> str:
    already = ''
    if existing:
        listed = '\n'.join(f'- {q}' for q in list(existing)[-40:])
        already = f"""
These questions already exist for this document. Do not repeat them or ask the same thing in
other words:
{listed}
"""
    if thin:
        already += """
Most facts in this excerpt are already asked about. Ask about the same facts
from a different angle: an example or an application, a cause or an effect, a comparison
between two ideas, or which statement is NOT true. Each question must still be answerable
from the excerpt alone.
"""
    intro = IDEAS_INTRO if ideas else 'from this excerpt.'
    kinds = f'\n{BLANK_RULES}\nWhat follows is for the multiple-choice ones.\n' if blanks else ''
    shape = ('{{"questions": [{{"kind": "multiple_choice|fill_blank", "question_text": "...", "correct_answer": "...", '
             '"distractors": ["...", "...", "..."], "explanation": "..."}}]}}' if blanks else
             '{{"questions": [{{"question_text": "...", "correct_answer": "...", "distractors": ["...", "...", "..."], '
             '"explanation": "..."}}]}}').replace('{{', '{').replace('}}', '}')
    return f"""Create exactly {n} {'' if blanks else 'multiple-choice '}questions {intro}
Write in {language_name(lang)}, the language of the excerpt.{kinds}
For each question give: the question, the single correct answer, and exactly 3
plausible but incorrect answers (distractors) on the same topic. Do NOT put the
correct answer in the distractors, and make the distractors distinct.
Each distractor must be clearly wrong according to the excerpt, never a
synonym, a near-synonym, or a partial restatement of the correct answer.
Write answers and distractors as plain text: no "A)", "B." or similar prefixes.
Each question must be answerable from the excerpt alone.
Do not ask about the order of items ("the first requirement", "the third step"); ask what an
item is, or why it matters.
{already}
{WRITING_STYLE}

Return ONLY valid JSON in exactly this shape:
{shape}

Source: {label}
Excerpt:
{chunk}
"""


def _quality_margin(count: int) -> int:
    return max(1, -(-count // 4))


def _best_first(items: list[dict]) -> list[dict]:
    from ml_pipeline.question_quality import rank_by_quality
    ranked = rank_by_quality(items)
    if ranked != items:
        logger.info('Quality check moved flawed questions behind sound ones (%d generated)',
                    len(items))
    return ranked


def _generate_quiz(sources, user, question_count: int, meta: dict | None,
                   existing: list[str] = (), passages: list[str] | None = None,
                   thin: bool = False, max_count: int = 15) -> Quiz:
    question_count = max(4, min(question_count, max_count))
    source_ids = [s.id for s in sources]

    text = _sources_text(sources)
    from ml_pipeline.source_guard import check_source_text, MIN_WORDS_QUIZ
    check_source_text(text, kind='quiz', min_words=MIN_WORDS_QUIZ)
    lang = detect_language(text)

    if _use_ml_primary() and not _needs_provider(lang):
        try:
            quiz = _generate_quiz_ml(sources, user, question_count)
            _mark(meta, BY_EXTRACTIVE_ML)
            return quiz
        except Exception as exc:
            if not _use_local_fallback():
                raise GeminiGenerationError(f'ML quiz generation failed: {exc}') from exc

    label = _titles_label(sources)
    asked = question_count + _quality_margin(question_count)
    units = passages or _idea_units(sources)
    ideas = _is_ideas(units)
    chunks = _packed(units or _document_chunks(sources), asked)
    per_chunk = -(-asked // len(chunks))

    def build_prompt(chunk: str, n: int) -> str:
        return quiz_prompt(chunk, n, lang, label, existing, thin, ideas, blanks=not existing)

    try:
        provider = get_ai_provider()
        questions_data = _generate_over_chunks(
            provider, chunks, per_chunk, build_prompt, 'questions', asked)
        if existing:
            asked_before = {dedupe.normalize_question(q) for q in existing}
            questions_data = [q for q in questions_data
                              if dedupe.normalize_question(q.get('question_text') or '') not in asked_before]
        questions_data = _best_first(questions_data)
        _mark(meta, provider.name)
    except GeminiNotConfiguredError as exc:
        if _use_local_fallback():
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Quiz')
            return fallback.generate_quiz_fallback_multi(sources, user, question_count)
        raise
    except (GeminiQuotaError, GeminiGenerationError) as exc:
        if _use_local_fallback() and (isinstance(exc, GeminiQuotaError) or is_quota_error(exc)):
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Quiz')
            return fallback.generate_quiz_fallback_multi(sources, user, question_count)
        if isinstance(exc, GeminiQuotaError):
            raise
        raise GeminiGenerationError(f'Quiz generation failed: {exc}') from exc
    except Exception as exc:
        if _use_local_fallback():
            if _needs_provider(lang):
                raise _provider_required_error(exc) from exc
            _fell_back(meta, exc, 'Quiz')
            return fallback.generate_quiz_fallback_multi(sources, user, question_count)
        raise GeminiGenerationError(f'Content generation failed: {exc}') from exc

    if not questions_data:
        raise GeminiGenerationError('No quiz questions were generated.')

    title = f'Quiz: {label}' if len(sources) == 1 else f'Quiz: {len(sources)} sources'
    quiz = Quiz.objects.create(
        user=user,
        title=title[:255],
        description=f'Generated from {label}'[:2000],
        time_limit=0,
        is_public=False,
        is_published=True,
    )

    quiz.sources.set(source_ids)

    import random
    from .quiz_shaping import shape_quiz_question
    rng = random.Random(42)
    source_texts = [(s.id, s.extracted_text) for s in sources]
    titles = {s.id: s.title for s in sources}

    order = 0
    for q in questions_data:
        if order >= question_count:
            break
        shaped = shape_quiz_question(q, rng)
        if shaped is None:
            continue

        passage = _without_document_headers(q.get('_excerpt') or '')
        source_id = source_of(passage, source_texts)
        Question.objects.create(
            quiz=quiz,
            question_text=tidy_question(shaped['question_text']),
            question_type=shaped['question_type'],
            options=shaped['options'],
            correct_answer=shaped['correct_answer'],
            explanation=tidy_prose(shaped['explanation'], source_title=titles.get(source_id, label)) or None,
            order=order,
            source_id=source_id,
            source_excerpt=excerpt_of(passage),
        )
        order += 1

    if order == 0:
        quiz.delete()
        raise GeminiGenerationError('No valid questions could be saved.')

    return quiz


def generate_flashcards_for_source(source, user, count: int = 10) -> list[Flashcard]:
    return generate_flashcards_for_sources([source], user, count=count)


def generate_quiz_for_source(source, user, question_count: int = 8) -> Quiz:
    return generate_quiz_for_sources([source], user, question_count=question_count)
