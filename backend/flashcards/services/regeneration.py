from __future__ import annotations

MAX_REGENERATIONS_PER_FETCH = 3

MAX_REGENERATION_ATTEMPTS = 3

REGENERATION_TIME_BUDGET_SECONDS = 15


def select_for_regeneration(cards: list[dict], limit: int) -> list[dict]:
    flagged = [
        c for c in cards
        if c.get("needs_regeneration")
        and c.get("status") == "due"
        and (c.get("regeneration_attempts") or 0) < MAX_REGENERATION_ATTEMPTS
    ]
    return flagged[:limit]


def record_failed_attempt(card) -> None:
    card.regeneration_attempts = (card.regeneration_attempts or 0) + 1
    fields = ['regeneration_attempts']
    if card.regeneration_attempts >= MAX_REGENERATION_ATTEMPTS:
        card.needs_regeneration = False
        fields.append('needs_regeneration')
    card.save(update_fields=fields)


def replace_card(card, variant: dict):
    from django.db import transaction
    from django.utils import timezone
    from flashcards.models import Flashcard
    from study_sessions.models import CardReview

    with transaction.atomic():
        replacement = Flashcard.objects.create(
            user=card.user,
            topic=card.topic,
            notebook=card.notebook,
            question=variant["question"],
            answer=variant["answer"],
            explanation=variant.get("explanation", ""),
            difficulty=variant.get("difficulty", "medium"),
            is_public=False,
            origin=card,
            generation=card.generation + 1,
        )
        replacement.sources.set(card.sources.all())

        previous = (CardReview.objects.filter(user=card.user, flashcard=card)
                    .order_by('-review_date').first())
        CardReview.objects.create(
            user=card.user,
            flashcard=replacement,
            result="seed",
            is_seed=True,
            interval=previous.interval if previous else 1,
            ease_factor=previous.ease_factor if previous else 2.5,
            repetitions=previous.repetitions if previous else 0,
            next_review_date=(previous.next_review_date if previous
                              else timezone.localdate()),
        )

        card.archived = True
        card.needs_regeneration = False
        card.save(update_fields=['archived', 'needs_regeneration'])
    return replacement


def merge_replacements(ranked: list[dict], replacements: dict[int, dict]) -> list[dict]:
    return [replacements.get(entry["id"], entry) for entry in ranked]
