"""Schedule an open practice card from the latest graded attempt."""
from __future__ import annotations

from datetime import date, timedelta

INTERVALS = {0: 1, 1: 3, 2: 7}


def next_review(stage: int, due_on: str | None, correct: bool, today: date) -> tuple[int, str | None] | None:
    if correct and (not due_on or due_on > today.isoformat()):
        return None
    stage = min(stage + 1, 3) if correct else 0
    interval = INTERVALS.get(stage)
    return stage, (today + timedelta(days=interval)).isoformat() if interval is not None else None
