from typing import Any

from pydantic import BaseModel


class BadgeProfile(BaseModel):
    name: str
    title: str
    org: str
    url: str


class BadgeStatusOut(BaseModel):
    key: str
    text: str
    until: int | None


class BadgeStatusOption(BaseModel):
    key: str
    text: str


class BadgeTodo(BaseModel):
    id: str
    title: str
    done: bool
    due: int | None


class BadgeSnapshot(BaseModel):
    """Documented shape only; the endpoint returns pre-encoded JSON so it can cap the byte size."""

    etag: str
    profile: BadgeProfile
    status: BadgeStatusOut
    statuses: list[BadgeStatusOption]
    todos: list[BadgeTodo]
    tz_min: int


class BadgeOps(BaseModel):
    # Ops are passed through as the badge wrote them; unknown fields and types are ignored.
    ops: list[dict[str, Any]]


class BadgeAccepted(BaseModel):
    accepted: list[str]
