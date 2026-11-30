from datetime import timedelta

from django.db.models import Avg
from django.utils import timezone
from rest_framework import viewsets, permissions
from rest_framework.decorators import action
from rest_framework.response import Response

from exercises.models import ExerciseAttempt
from flashcards.models import Flashcard
from live.models import LiveAnswer
from notebooks.models import Notebook, Source
from quizzes.models import Answer, MockTest, Question, Quiz, QuizAttempt
from study_sessions import daily, scheduling
from study_sessions.models import CardReview, FeynmanAttempt
from study_sessions.views import studiable_cards
from users.timezones import zone_for
from . import insights


def _review_tallies(user):
    return insights.tally_reviews(
        list(CardReview.objects.filter(user=user).values('flashcard_id', 'result'))
    )


def _sources_by_flashcard(user):
    by_card: dict[int, list[int]] = {}
    for card_id, source_id in (Flashcard.sources.through.objects
                               .filter(flashcard__user=user)
                               .values_list('flashcard_id', 'source_id')):
        by_card.setdefault(card_id, []).append(source_id)
    return by_card


def _questions_with_sources(user):
    by_question: dict[int, list[int]] = {}
    for row in Question.objects.filter(quiz__user=user).values('id', 'quiz__sources'):
        ids = by_question.setdefault(row['id'], [])
        if row['quiz__sources'] is not None:
            ids.append(row['quiz__sources'])
    return [{'id': qid, 'source_ids': ids} for qid, ids in by_question.items()]


def _exams_first(exam_days, cards, schedule, today):
    studiable_now = {c['notebook_id'] for c in cards
                     if schedule.get(c['id']) is None or schedule[c['id']] <= today}
    named = sorted((days, nb) for nb, days in exam_days.items() if nb in studiable_now)
    if not named:
        return []
    titles = dict(Notebook.objects.filter(id__in=[nb for _, nb in named])
                  .values_list('id', 'title'))
    return [{'notebook_id': nb, 'title': titles.get(nb), 'days': days} for days, nb in named]


class AnalyticsViewSet(viewsets.ViewSet):
    permission_classes = [permissions.IsAuthenticated]

    @action(detail=False, methods=['get'])
    def summary(self, request):
        user = request.user
        completed = QuizAttempt.objects.filter(user=user, is_completed=True)
        avg_quiz_score = completed.aggregate(avg=Avg('score'))['avg']

        flashcards = Flashcard.objects.filter(user=user, archived=False)
        reviews_qs = CardReview.objects.filter(user=user)
        correct = reviews_qs.filter(result__in=insights.CORRECT_RESULTS).count()
        incorrect = reviews_qs.filter(result__in=insights.INCORRECT_RESULTS).count()
        reviews = correct + incorrect

        return Response({
            'notebooks_count': Notebook.objects.filter(user=user).count(),
            'sources_count': Source.objects.filter(notebook__user=user).count(),
            'flashcards_count': flashcards.count(),
            'quizzes_count': Quiz.objects.filter(user=user).count(),
            'quiz_attempts_completed': completed.count(),
            'average_quiz_score': round(avg_quiz_score, 1) if avg_quiz_score is not None else None,
            'flashcard_reviews': reviews,
            'flashcard_correct': correct,
            'flashcard_incorrect': incorrect,
            'flashcard_accuracy': round(correct / reviews * 100, 1) if reviews else None,
        })

    @action(detail=False, methods=['get'])
    def recommendations(self, request):
        user = request.user

        by_card = _sources_by_flashcard(user)
        cards = insights.attach_review_counts(
            [{'id': c['id'], 'source_ids': by_card.get(c['id'], [])}
             for c in Flashcard.objects.filter(user=user, archived=False).values('id')],
            _review_tallies(user),
        )
        source_to_notebook = dict(
            Source.objects.filter(notebook__user=user).values_list('id', 'notebook_id')
        )
        notebook_titles = dict(
            Notebook.objects.filter(user=user).values_list('id', 'title')
        )

        schedule = scheduling.latest_schedule(
            list(CardReview.objects.filter(user=user).latest_per_card()
                 .values('flashcard_id', 'next_review_date', 'review_date'))
        )
        today = timezone.localdate()
        queue_cards = list(studiable_cards(user).values('id', 'notebook_id'))
        due = scheduling.due_counts(queue_cards, schedule, today)
        plan = daily.plan_for(user, queue_cards, schedule, today, timezone.now())
        due = {**due, **scheduling.todays_share(
            due, plan.budget,
            exam_new_today=sum(plan.exam_new.values()), exam_unseen=plan.exam_unseen)}
        due['exams_first'] = _exams_first(plan.exam_days, queue_cards, schedule, today)
        next_date, next_count = scheduling.next_due_batch(schedule, today)
        due = {**due, 'next_date': next_date, 'next_count': next_count}

        events = insights.flashcard_events(cards) + insights.quiz_events(
            _questions_with_sources(user),
            list(Answer.objects.filter(quiz_attempt__user=user)
                 .values('question_id', 'is_correct')),
        )

        return Response({
            'due': due,
            'weak_notebooks': insights.per_notebook_mastery(
                events, source_to_notebook, notebook_titles),
            'beyond_cards': _beyond_cards(user, today),
        })

    ACTIVITY_DAYS = 14

    @action(detail=False, methods=['get'])
    def activity(self, request):
        user = request.user
        zone = zone_for(user)
        today = timezone.now().astimezone(zone).date()

        reviews = [
            {'date': when.astimezone(zone).date(), 'result': result}
            for when, result in CardReview.objects.grades().filter(user=user)
            .values_list('review_date', 'result')
        ]
        mock_tests = [
            {'date': when.astimezone(zone).date(), 'score': score}
            for when, score in MockTest.objects.filter(user=user, completed_at__isnull=False)
            .values_list('completed_at', 'score')
        ]
        since = timezone.now() - timedelta(days=self.ACTIVITY_DAYS + 1)
        quizzes = [
            {'date': when.astimezone(zone).date(), 'score': score}
            for when, score in QuizAttempt.objects.filter(
                user=user, is_completed=True, completed_at__gte=since)
            .values_list('completed_at', 'score')
        ]
        problems = [
            {'date': when.astimezone(zone).date(), 'exercise_id': exercise_id,
             'passed': kind == 'submit' and (result or {}).get('verdict') == 'passed'}
            for when, exercise_id, kind, result in ExerciseAttempt.objects.filter(
                exercise__user=user, created_at__gte=since)
            .values_list('created_at', 'exercise_id', 'kind', 'result')
        ]
        explanations = [
            {'date': when.astimezone(zone).date()}
            for when in FeynmanAttempt.objects.filter(user=user, created_at__gte=since)
            .values_list('created_at', flat=True)
        ]
        live = [
            {'date': when.astimezone(zone).date(), 'session_id': session_id}
            for when, session_id in LiveAnswer.objects.filter(user=user, answered_at__gte=since)
            .values_list('answered_at', 'session_id')
        ]
        data = insights.daily_activity(reviews, mock_tests, today=today,
                                       days=self.ACTIVITY_DAYS, quizzes=quizzes,
                                       problems=problems, explanations=explanations, live=live)
        for day in data['days']:
            day['date'] = day['date'].isoformat()
        return Response(data)


def _beyond_cards(user, today) -> dict:
    from exercises.models import Exercise
    from notebooks.services.membership import notebooks_for
    from quizzes.views import _owed_question_ids
    owed = 0
    for notebook in notebooks_for(user):
        owed += len(_owed_question_ids(user, notebook))
    practice_due = Exercise.objects.filter(user=user, status='revisit', revisit_on__lte=today).count()
    return {'owed': owed, 'practice_due': practice_due}
