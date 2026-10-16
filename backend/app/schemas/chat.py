from pydantic import Field, field_validator

from app.schemas.agent import AgentRunOut
from app.schemas.common import EntityOut, Input, Name


def nonempty(value):
    if not value.strip():
        raise ValueError("消息不能为空")
    return value.strip()


class MessageIn(Input):
    message: str = Field(max_length=20_000)

    _nonempty = field_validator("message")(nonempty)


class ConversationCreate(MessageIn):
    # Chatting about a task puts the task's details in front of the first message.
    task_id: str | None = None


class ConversationPatch(Input):
    title: Name


class ConversationOut(EntityOut):
    title: str
    task_id: str | None
    # A reply is queued or being written; the composer waits for it.
    busy: bool


class ConversationDetail(ConversationOut):
    """The conversation and its turns, oldest first: each `chat` run is your message and the
    reply."""

    turns: list[AgentRunOut]
