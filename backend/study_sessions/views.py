import threading

from django.conf import settings
from rest_framework import viewsets, status
from rest_framework.decorators import action
from rest_framework.response import Response
from rest_framework.permissions import IsAuthenticated
from rest_framework.views import APIView
from django.utils import timezone
from datetime import timedelta

from . import daily, scheduling
from .models import StudySession, StudyStreak, CardReview
from .serializers import (
    StudySessionSerializer, StudySessionCreateSerializer,
    CardReviewSerializer, StudyStreakSerializer
)
from flashcards.models import Flashcard
from notebooks.services.membership import notebooks_for
from studyplatform.throttling import GenerationRateThrottle
from flashcards.services.regeneration import (
    MAX_REGENERATIONS_PER_FETCH, merge_replacements, select_for_regeneration,
)

def _source_ids_param(raw) -> set[int]:
    ids = set()
    for part in (raw or '').split(','):
        part = part.strip()
        if part.isdigit():
            ids.add(int(part))
    return ids


DUE_CARDS_DEFAULT = 50
DUE_CARDS_LIMIT = 200


def studiable_cards(user):
    from django.db.models import Q
    return Flashcard.objects.filter(
        Q(user=user) | Q(notebook__in=notebooks_for(user)), archived=False
    ).distinct()


def resolve_review_request(request):
    flashcard_id = request.data.get('flashcard_id')
    result = request.data.get('result')

    if result not in scheduling.RESULT_VALUES:
        return None, None, Response(
            {'error': f"result must be one of {list(scheduling.RESULT_VALUES)}"},
            status=status.HTTP_400_BAD_REQUEST
        )

    try:
        flashcard = studiable_cards(request.user).get(id=flashcard_id)
    except (Flashcard.DoesNotExist, ValueError, TypeError):
        return None, None, Response(
            {'error': 'Flashcard not found'},
            status=status.HTTP_404_NOT_FOUND
        )

    return flashcard, result, None


def _swap_in_variants(user, ranked, pending):
    import time

    from notebooks.services.ai_provider import get_ai_provider
    from flashcards.services.variant_generator import generate_variant
    from flashcards.services.regeneration import (
        REGENERATION_TIME_BUDGET_SECONDS, record_failed_attempt, replace_card,
    )

    try:
        provider = get_ai_provider()
    except Exception:
        return ranked

    replacements = {}
    deadline = time.monotonic() + REGENERATION_TIME_BUDGET_SECONDS
    for entry in pending:
        if time.monotonic() >= deadline:
            break
        try:
            card = Flashcard.objects.filter(id=entry['id'], user=user).first()
            if card is None:
                continue
            excerpt = _source_excerpt(user, entry.get('source_ids', []))
            variant = generate_variant(card.question, card.answer,
                                       provider=provider, excerpt=excerpt)
            if not variant:
                record_failed_attempt(card)
                continue
            new_card = replace_card(card, variant)
        except Exception:
            continue
        replacements[entry['id']] = {
            'id': new_card.id, 'question': new_card.question,
            'answer': new_card.answer, 'explanation': new_card.explanation,
            'kind': new_card.kind,
            'difficulty': new_card.difficulty,
            'source_ids': list(new_card.sources.values_list('id', flat=True)),
            'status': entry['status'],
            'overdue_days': entry['overdue_days'], 'regenerated': True,
        }

    return merge_replacements(ranked, replacements)


_rewriting: dict[int, threading.Thread] = {}
_rewriting_lock = threading.Lock()


def wait_for_variants(timeout: float = 30) -> None:
    for thread in list(_rewriting.values()):
        thread.join(timeout)


def _swap_later(user, ranked, pending):
    with _rewriting_lock:
        running = _rewriting.get(user.id)
        if running is not None and running.is_alive():
            return
        thread = threading.Thread(target=_swap_in_background, args=(user, ranked, pending), daemon=True)
        _rewriting[user.id] = thread
        thread.start()


def _swap_in_background(user, ranked, pending):
    from django.db import close_old_connections
    try:
        _swap_in_variants(user, ranked, pending)
    finally:
        close_old_connections()
        with _rewriting_lock:
            _rewriting.pop(user.id, None)


def _source_excerpt(user, source_ids, limit=4000):
    from notebooks.models import Source

    if not source_ids:
        return ""
    texts = Source.objects.filter(
        id__in=source_ids, notebook__user=user
    ).values_list('extracted_text', flat=True)
    return "\n\n".join(t for t in texts if t)[:limit]


class StudySessionViewSet(viewsets.ModelViewSet):
    serializer_class = StudySessionSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return StudySession.objects.filter(user=self.request.user)

    def perform_create(self, serializer):
        serializer.save(user=self.request.user)

    def get_serializer_class(self):
        if self.action == 'create':
            return StudySessionCreateSerializer
        return StudySessionSerializer

    @action(detail=True, methods=['post'])
    def start(self, request, pk=None):
        session = self.get_object()
        if session.actual_start:
            return Response(
                {'error': 'Session already started'},
                status=status.HTTP_400_BAD_REQUEST
            )
        session.actual_start = timezone.now()
        session.save()
        return Response(StudySessionSerializer(session).data)

    @action(detail=True, methods=['post'])
    def end(self, request, pk=None):
        session = self.get_object()
        if not session.actual_start:
            return Response(
                {'error': 'Session not started'},
                status=status.HTTP_400_BAD_REQUEST
            )

        session.actual_end = timezone.now()
        session.completed = True

        if 'mood_after' in request.data:
            session.mood_after = request.data['mood_after']
        if 'focus_level' in request.data:
            session.focus_level = request.data['focus_level']

        session.save()

        self._update_streak(request.user)

        return Response(StudySessionSerializer(session).data)

    @action(detail=False, methods=['get'])
    def upcoming(self, request):
        now = timezone.now()
        sessions = self.get_queryset().filter(
            scheduled_start__gte=now,
            completed=False
        ).order_by('scheduled_start')[:7]
        return Response(StudySessionSerializer(sessions, many=True).data)

    @action(detail=False, methods=['get'])
    def today(self, request):
        today = timezone.localdate()
        tomorrow = today + timedelta(days=1)
        sessions = self.get_queryset().filter(
            scheduled_start__date=today
        ).order_by('scheduled_start')
        return Response(StudySessionSerializer(sessions, many=True).data)

    @action(detail=True, methods=['post'])
    def record_card_result(self, request, pk=None):
        session = self.get_object()
        flashcard, result, error = resolve_review_request(request)
        if error:
            return error

        review = CardReview.record(request.user, flashcard, result, session=session)

        session.cards_reviewed += 1
        if result in scheduling.CORRECT_RESULTS:
            session.cards_correct += 1
        else:
            session.cards_incorrect += 1
        session.save()

        return Response(CardReviewSerializer(review).data)

    def _update_streak(self, user):
        streak, created = StudyStreak.objects.get_or_create(user=user)
        today = timezone.localdate()
        
        completed_today = StudySession.objects.filter(
            user=user,
            completed=True,
            created_at__date=today
        )
        total_today = sum(s.actual_duration for s in completed_today if s.actual_duration)
        
        if not streak.last_session_date or streak.last_session_date < today:
            streak.update_streak(today)
            streak.total_study_minutes += total_today
            streak.save()


class StudyStreakViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = StudyStreakSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return StudyStreak.objects.filter(user=self.request.user)

    @action(detail=False, methods=['get'])
    def me(self, request):
        from users.timezones import zone_for
        from .study_days import study_days

        stored, _ = StudyStreak.objects.get_or_create(user=request.user)
        zone = zone_for(request.user)
        now = scheduling.streak_from_days(study_days(request.user, zone),
                                          timezone.now().astimezone(zone).date())
        data = StudyStreakSerializer(stored).data
        data['current_streak'] = now.current
        data['best_streak'] = max(now.best, stored.best_streak, now.current)
        data['last_session_date'] = now.last_date.isoformat() if now.last_date else None
        return Response(data)


class CardReviewViewSet(viewsets.ReadOnlyModelViewSet):
    serializer_class = CardReviewSerializer
    permission_classes = [IsAuthenticated]

    def get_queryset(self):
        return CardReview.objects.filter(user=self.request.user)

    @action(detail=False, methods=['post'])
    def record(self, request):
        flashcard, result, error = resolve_review_request(request)
        if error:
            return error

        review = CardReview.record(request.user, flashcard, result)
        return Response(CardReviewSerializer(review).data,
                        status=status.HTTP_201_CREATED)

    @action(detail=False, methods=['get'])
    def due_today(self, request):
        user = request.user
        limit = min(int(request.query_params.get('limit', DUE_CARDS_DEFAULT)),
                    DUE_CARDS_LIMIT)
        schedule = scheduling.latest_schedule(
            list(CardReview.objects.filter(user=user).latest_per_card()
                 .values('flashcard_id', 'next_review_date', 'review_date'))
        )
        cards = list(studiable_cards(user)
                     .values('id', 'question', 'answer', 'explanation', 'kind', 'difficulty', 'notebook_id',
                             'needs_regeneration', 'regeneration_attempts'))
        by_card: dict[int, list[int]] = {}
        for card_id, source_id in (Flashcard.sources.through.objects
                                   .filter(flashcard__in=studiable_cards(user))
                                   .values_list('flashcard_id', 'source_id')):
            by_card.setdefault(card_id, []).append(source_id)
        for card in cards:
            card['source_ids'] = by_card.get(card['id'], [])
        wanted = _source_ids_param(request.query_params.get('source'))
        if wanted:
            cards = [c for c in cards if wanted <= set(c['source_ids'])]
            from .forgotten import remembered_ids
            done = remembered_ids(user, [c['id'] for c in cards])
            cards = [c for c in cards if c['id'] not in done]

        today = timezone.localdate()
        plan = daily.plan_for(user, cards, schedule, today, timezone.now())
        budget = plan.budget
        if wanted:
            budget = budget._replace(new_left=len(cards))
        ranked = scheduling.rank_due_cards(cards, schedule, today, limit=limit,
                                           budget=budget,
                                           exam_days=plan.exam_days,
                                           exam_new=plan.exam_new)

        pending = select_for_regeneration(ranked, MAX_REGENERATIONS_PER_FETCH)
        if pending:
            if getattr(settings, 'CARD_VARIANTS_IN_BACKGROUND', True):
                _swap_later(user, ranked, pending)
            else:
                ranked = _swap_in_variants(user, ranked, pending)

        for entry in ranked:
            entry.pop('needs_regeneration', None)
            entry.pop('regeneration_attempts', None)

        return Response(ranked)

    @action(detail=False, methods=['get'])
    def forgotten_groups(self, request):
        from .forgotten import forgotten_by_notebook
        return Response({'notebooks': forgotten_by_notebook(request.user, studiable_cards(request.user))})

    @action(detail=False, methods=['get'])
    def stats(self, request):
        user = request.user
        today = timezone.localdate()
        week_ago = today - timedelta(days=7)

        total_reviews = CardReview.objects.grades().filter(user=user).count()
        reviews_this_week = CardReview.objects.grades().filter(
            user=user,
            review_date__date__gte=week_ago
        ).count()
        accuracy_this_week = CardReview.objects.grades().filter(
            user=user,
            review_date__date__gte=week_ago,
            result__in=['good', 'easy']
        ).count()

        accuracy_pct = (round(accuracy_this_week / reviews_this_week * 100, 1)
                        if reviews_this_week > 0 else None)

        return Response({
            'total_reviews': total_reviews,
            'reviews_this_week': reviews_this_week,
            'recalled_this_week': accuracy_this_week,
            'accuracy_this_week_percent': accuracy_pct,
        })


class ForecastView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        from .forecast import forecast
        return Response({'notebooks': forecast(request.user, studiable_cards(request.user))})


class FeynmanView(APIView):
    permission_classes = [IsAuthenticated]

    def get_throttles(self):
        if self.request.method == 'POST':
            return [GenerationRateThrottle()]
        return super().get_throttles()

    def get(self, request):
        from .feynman import card_key, payload
        from .models import FeynmanAttempt
        ids = _source_ids_param(request.query_params.get('cards'))
        attempt = (FeynmanAttempt.objects.filter(user=request.user, card_key=card_key(ids)).first()
                   if ids else None)
        return Response(payload(attempt) if attempt else {})

    def post(self, request):
        from django.utils.translation import gettext as _
        from .feynman import MAX_CARDS, MAX_CHARS, MIN_CHARS, ExplainUnavailable, explain, payload

        text = str(request.data.get('text') or '').strip()[:MAX_CHARS]
        if len(text) < MIN_CHARS:
            return Response({'detail': _('Write a few sentences first, as if teaching someone.')}, status=400)
        raw = request.data.get('card_ids')
        ids = {i for i in raw if isinstance(i, int)} if isinstance(raw, list) else set()
        cards = list(studiable_cards(request.user).filter(id__in=ids).prefetch_related('sources'))
        if not ids or len(ids) > MAX_CARDS or len(cards) != len(ids):
            return Response({'detail': _('Those cards are not yours to study.')}, status=400)
        concept = str(request.data.get('concept') or '').strip()[:200] or cards[0].question[:200]
        try:
            attempt = explain(request.user, cards, concept, text)
        except ExplainUnavailable as exc:
            return Response({'detail': str(exc)}, status=503)
        return Response(payload(attempt), status=status.HTTP_201_CREATED)
