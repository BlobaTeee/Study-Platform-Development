from __future__ import annotations

KIND_FLASHCARD = "flashcard"
KIND_QUIZ = "quiz"

CORRECT_RESULTS = frozenset({"good", "easy"})
INCORRECT_RESULTS = frozenset({"again", "hard"})


def tally_reviews(reviews: list[dict]) -> dict[int, dict[str, int]]:
    tallies: dict[int, dict[str, int]] = {}
    for review in reviews:
        result = review.get("result")
        if result not in CORRECT_RESULTS and result not in INCORRECT_RESULTS:
            continue
        bucket = tallies.setdefault(review["flashcard_id"], {"correct": 0, "incorrect": 0})
        bucket["correct" if result in CORRECT_RESULTS else "incorrect"] += 1
    return tallies


def attach_review_counts(cards: list[dict], tallies: dict[int, dict[str, int]]) -> list[dict]:
    return [
        {
            **card,
            "correct_count": tallies.get(card["id"], {}).get("correct", 0),
            "incorrect_count": tallies.get(card["id"], {}).get("incorrect", 0),
        }
        for card in cards
    ]


def flashcard_events(cards: list[dict]) -> list[dict]:
    return [
        {
            "kind": KIND_FLASHCARD,
            "source_ids": list(card.get("source_ids", [])),
            "correct": card.get("correct_count", 0),
            "incorrect": card.get("incorrect_count", 0),
        }
        for card in cards
    ]


def quiz_events(questions: list[dict], answers: list[dict]) -> list[dict]:
    tallies: dict[int, dict[str, int]] = {}
    for answer in answers:
        bucket = tallies.setdefault(answer["question_id"], {"correct": 0, "incorrect": 0})
        bucket["correct" if answer.get("is_correct") else "incorrect"] += 1

    return [
        {
            "kind": KIND_QUIZ,
            "source_ids": list(question.get("source_ids", [])),
            "correct": tallies.get(question["id"], {}).get("correct", 0),
            "incorrect": tallies.get(question["id"], {}).get("incorrect", 0),
        }
        for question in questions
    ]


def _mastery(events: list[dict], groups_of, titles: dict[int, str], id_key: str) -> list[dict]:
    totals: dict[int, dict] = {}
    for event in events:
        for gid in groups_of(event):
            if gid not in titles:
                continue
            bucket = totals.setdefault(
                gid, {"correct": 0, "incorrect": 0, "cards": 0, "questions": 0}
            )
            bucket["correct"] += event.get("correct", 0)
            bucket["incorrect"] += event.get("incorrect", 0)
            bucket["cards" if event.get("kind") == KIND_FLASHCARD else "questions"] += 1

    out = []
    for gid, b in totals.items():
        reviews = b["correct"] + b["incorrect"]
        out.append({
            id_key: gid,
            "title": titles[gid],
            "cards": b["cards"],
            "questions": b["questions"],
            "reviews": reviews,
            "accuracy": round(b["correct"] / reviews * 100, 1) if reviews else None,
        })

    out.sort(key=lambda r: (r["accuracy"] is None, r["accuracy"] if r["accuracy"] is not None else 0))
    return out


def per_source_mastery(events: list[dict], source_titles: dict[int, str]) -> list[dict]:
    return _mastery(events, lambda e: set(e.get("source_ids", [])), source_titles, "source_id")


def per_notebook_mastery(events: list[dict], source_to_notebook: dict[int, int],
                         notebook_titles: dict[int, str]) -> list[dict]:
    def notebooks_of(event):
        return {source_to_notebook[sid] for sid in event.get("source_ids", [])
                if sid in source_to_notebook}
    return _mastery(events, notebooks_of, notebook_titles, "notebook_id")


def daily_activity(reviews: list[dict], mock_tests: list[dict], today, days: int,
                   quizzes: list[dict] = (), problems: list[dict] = (),
                   explanations: list[dict] = (), live: list[dict] = ()) -> dict:
    from datetime import timedelta

    start = today - timedelta(days=days - 1)
    buckets = {
        start + timedelta(days=i): {"reviews": 0, "correct": 0, "mock_scores": [], "quiz_scores": [],
                                    "worked": set(), "solved": set(), "explained": 0, "rounds": set()}
        for i in range(days)
    }
    for review in reviews:
        bucket = buckets.get(review["date"])
        result = review.get("result")
        if bucket is None or (result not in CORRECT_RESULTS and result not in INCORRECT_RESULTS):
            continue
        bucket["reviews"] += 1
        if result in CORRECT_RESULTS:
            bucket["correct"] += 1
    for key, rows in (("mock_scores", mock_tests), ("quiz_scores", quizzes)):
        for row in rows:
            bucket = buckets.get(row["date"])
            if bucket is not None and row.get("score") is not None:
                bucket[key].append(row["score"])
    for attempt in problems:
        bucket = buckets.get(attempt["date"])
        if bucket is not None:
            bucket["worked"].add(attempt["exercise_id"])
            if attempt.get("passed"):
                bucket["solved"].add(attempt["exercise_id"])
    for row in explanations:
        bucket = buckets.get(row["date"])
        if bucket is not None:
            bucket["explained"] += 1
    for answer in live:
        bucket = buckets.get(answer["date"])
        if bucket is not None:
            bucket["rounds"].add(answer["session_id"])

    def accuracy(correct, reviews):
        return round(correct / reviews * 100, 1) if reviews else None

    out_days = [
        {"date": day, "reviews": b["reviews"], "correct": b["correct"],
         "accuracy": accuracy(b["correct"], b["reviews"]), "mock_scores": b["mock_scores"],
         "quiz_scores": b["quiz_scores"], "problems": len(b["worked"]), "solved": len(b["solved"]),
         "explained": b["explained"], "live": len(b["rounds"])}
        for day, b in buckets.items()
    ]
    total_reviews = sum(d["reviews"] for d in out_days)
    total_correct = sum(d["correct"] for d in out_days)
    return {
        "days": out_days,
        "summary": {
            "days": sum(1 for d in out_days if studied(d)),
            "reviews": total_reviews,
            "correct": total_correct,
            "accuracy": accuracy(total_correct, total_reviews),
            "mock_tests": sum(len(d["mock_scores"]) for d in out_days),
            "quizzes": sum(len(d["quiz_scores"]) for d in out_days),
            "problems": sum(d["problems"] for d in out_days),
            "explained": sum(d["explained"] for d in out_days),
            "live": sum(d["live"] for d in out_days),
        },
    }


def studied(day: dict) -> bool:
    return bool(day["reviews"] or day["mock_scores"] or day["quiz_scores"]
                or day["problems"] or day["explained"] or day["live"])
