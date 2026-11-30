import re

ANSWER_RULES = """The "answer" is what the student must recall: a short phrase of at most
12 words, holding only the key words. No full sentences, and do not repeat
the question. Put the reasoning or extra detail in "explanation" (one or two
sentences), which the student reads after answering.
If a question would need a list of more than three items, write
separate flashcards instead, each asking for one part."""

BLANK = '___'

BLANK_RULES = """About one question in four should be fill-in-the-blank, for definitions and
key terms: "kind": "fill_blank", the "question_text" is one sentence from the excerpt
with exactly one key term replaced by ___, the "correct_answer" is that hidden term
(one to four words), and it has no distractors. Every other question is
"kind": "multiple_choice"."""

MAX_CLOZE_ANSWER_WORDS = 6

_RUN_OF_UNDERSCORES = re.compile(r'_{3,}')


def checked_cloze(question: str, answer: str) -> str | None:
    question = _RUN_OF_UNDERSCORES.sub(BLANK, question)
    if question.count(BLANK) != 1:
        return None
    if not answer or len(answer.split()) > MAX_CLOZE_ANSWER_WORDS:
        return None
    if re.search(rf'(?<!\w){re.escape(answer)}(?!\w)', question, re.IGNORECASE):
        return None
    return question
