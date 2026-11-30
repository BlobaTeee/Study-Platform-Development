from __future__ import annotations

import re

from flashcards.services.card_format import ANSWER_RULES
from notebooks.services.writing_style import WRITING_STYLE, tidy_prose, tidy_question
from notebooks.services.units import unit_symbols

BLANK = "______"
_WORD = re.compile(r"\w+")

MIN_REFORMAT_CHARS = 12


def _normalize(text: str | None) -> str:
    from notebooks.services.dedupe import normalize_question
    return normalize_question(text)


def build_variant_prompt(question: str, answer: str, excerpt: str) -> str:
    grounding = (
        f"\nGround the question in this source excerpt, and make it answerable "
        f"from the excerpt alone:\n{excerpt[:2000]}\n" if excerpt.strip() else ""
    )
    return f"""A student keeps failing this flashcard, so they have memorised its
wording rather than the material.

Existing question: {question}
Existing answer: {answer}

Write ONE different flashcard that tests the same underlying concept from
another angle. Use different wording, and prefer a different facet of the
concept. Do not restate the existing question.
{grounding}
{ANSWER_RULES}

{WRITING_STYLE}

Return ONLY valid JSON:
{{"question": "...", "answer": "...", "explanation": "...", "difficulty": "easy|medium|hard"}}
"""


def _clean(payload: dict) -> dict | None:
    if not isinstance(payload, dict):
        return None
    question = tidy_question(str(payload.get("question") or ""))
    answer = unit_symbols(str(payload.get("answer") or "").strip())
    if not question or not answer:
        return None
    difficulty = str(payload.get("difficulty") or "medium").strip().lower()
    if difficulty not in ("easy", "medium", "hard"):
        difficulty = "medium"
    explanation = tidy_prose(str(payload.get("explanation") or ""))
    return {"question": question, "answer": answer, "explanation": explanation,
            "difficulty": difficulty}


def reformat_fallback(question: str, answer: str) -> dict | None:
    question, answer = (question or "").strip(), (answer or "").strip()
    if len(answer) < MIN_REFORMAT_CHARS:
        return None
    subject = [w for w in _WORD.findall(question) if w.strip("_")]
    term = subject[-1] if subject else ""
    if not term:
        return None
    return {
        "question": f"{answer.rstrip('.')}. Which term does this describe? ({BLANK})",
        "answer": term.capitalize(),
        "difficulty": "medium",
    }


def generate_variant(question: str, answer: str, provider,
                     excerpt: str = "") -> dict | None:
    original_key = _normalize(question)
    prompt = build_variant_prompt(question, answer, excerpt)

    for attempt in range(2):
        text = prompt if attempt == 0 else (
            prompt + "\nYour previous answer repeated the existing question. "
                     "Ask about a different aspect of the concept."
        )
        try:
            card = _clean(provider.generate_json(text))
        except Exception:
            card = None
        if card and _normalize(card["question"]) != original_key:
            return card

    fallback = reformat_fallback(question, answer)
    if fallback and _normalize(fallback["question"]) != original_key:
        return fallback
    return None
