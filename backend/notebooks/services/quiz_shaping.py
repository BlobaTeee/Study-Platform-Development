from __future__ import annotations

import re

from .units import unit_symbols

MAX_OPTIONS = 4

_OPTION_PREFIX = re.compile(r"^\(?[A-Da-d][\).:]\s+")


def strip_option_prefix(text: str) -> str:
    return _OPTION_PREFIX.sub("", text.strip()).strip()


def shape_quiz_question(raw: dict, rng) -> dict | None:
    question = (raw.get("question_text") or raw.get("question") or "").strip()
    correct = unit_symbols(strip_option_prefix(raw.get("correct_answer") or raw.get("answer") or ""))
    if not question or not correct:
        return None
    if str(raw.get("kind") or "").strip().lower() == "fill_blank":
        from flashcards.services.card_format import checked_cloze
        sentence = checked_cloze(question, correct)
        if sentence is None:
            return None
        return {"question_text": sentence, "question_type": "fill_blank", "options": [],
                "correct_answer": correct, "explanation": (raw.get("explanation") or "").strip() or None}

    candidates = raw.get("distractors")
    if not candidates:
        candidates = raw.get("options") or []
    distractors = [unit_symbols(strip_option_prefix(str(d))) for d in candidates if str(d).strip()]
    distractors = [d for d in distractors if d]

    seen = {correct.lower()}
    unique = []
    for d in distractors:
        if d.lower() not in seen:
            seen.add(d.lower())
            unique.append(d)

    if not unique:
        return None

    options = [correct] + unique[: MAX_OPTIONS - 1]
    rng.shuffle(options)

    explanation = (raw.get("explanation") or "").strip()
    return {
        "question_text": question,
        "question_type": "multiple_choice",
        "options": options,
        "correct_answer": correct,
        "explanation": explanation or None,
    }
