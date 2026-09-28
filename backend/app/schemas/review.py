from datetime import date, datetime
from typing import Literal

from app.schemas.common import Output


class ReviewItem(Output):
    """A task closed in the range. `repeat` is one occurrence of a series that moved on."""

    kind: Literal["done", "wont_do", "repeat"]
    task_id: str
    title: str
    list_id: str
    list_name: str
    parent_title: str | None
    at: datetime


class ReviewFocus(Output):
    task_id: str | None
    title: str | None
    seconds: int
    pomos: int


class ReviewRun(Output):
    id: str
    task_id: str
    task_title: str
    kind: str
    status: str
    summary: str | None
    finished_at: datetime


class ReviewDay(Output):
    date: date
    items: list[ReviewItem]
    created: int
    focus_seconds: int
    pomos: int
    focus: list[ReviewFocus]
    runs: list[ReviewRun]


class ReviewTotals(Output):
    done: int
    wont_do: int
    repeat: int
    created: int
    focus_seconds: int
    pomos: int
    runs: int


class ReviewList(Output):
    list_id: str
    name: str
    count: int


class Review(Output):
    start: date
    end: date
    totals: ReviewTotals
    lists: list[ReviewList]
    days: list[ReviewDay]
