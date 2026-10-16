"""Conversations on the web page; every message is a `chat` run (§9.12)."""

from fastapi import HTTPException
from sqlalchemy import exists, select
from sqlalchemy.exc import IntegrityError

from app.core.types import utcnow
from app.models import AgentRun, Conversation
from app.schemas.chat import ConversationDetail, ConversationOut
from app.services import agent, drive, knowledge
from app.services.tasks import get

ACTIVE = ("queued", "running", "waiting_auth")


def busy(conversation_id):
    return exists().where(AgentRun.conversation_id == conversation_id, AgentRun.status.in_(ACTIVE))


def out(db, conversation):
    return ConversationOut(
        id=conversation.id,
        created_at=conversation.created_at,
        updated_at=conversation.updated_at,
        title=conversation.title,
        task_id=conversation.task_id,
        busy=db.scalar(select(busy(conversation.id))),
    )


def detail(db, id):
    conversation = get(db, Conversation, id)
    turns = db.scalars(
        select(AgentRun)
        .where(AgentRun.conversation_id == id)
        .order_by(AgentRun.created_at, AgentRun.id)
    )
    return ConversationDetail(
        **out(db, conversation).model_dump(),
        turns=[agent.serialize(db, run) for run in turns],
    )


def listing(db, limit=50):
    rows = db.scalars(
        select(Conversation)
        .order_by(Conversation.updated_at.desc(), Conversation.id.desc())
        .limit(limit)
    )
    return [out(db, row) for row in rows]


def title_for(message):
    first = next(line for line in message.splitlines() if line.strip()).strip()
    return first if len(first) <= 40 else first[:39] + "…"


def queue(db, conversation, message):
    db.add(AgentRun(kind="chat", conversation_id=conversation.id, message=message))
    conversation.updated_at = utcnow()
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(409, "上一条消息还没回复完") from exc


def create(db, body):
    if body.task_id is not None:
        # Tasks in lists kept away from the agent are not sent to Codex (§9.11).
        knowledge.visible_task(db, body.task_id)
    conversation = Conversation(title=title_for(body.message), task_id=body.task_id)
    db.add(conversation)
    db.flush()
    queue(db, conversation, body.message)
    return detail(db, conversation.id)


def send(db, id, body):
    conversation = get(db, Conversation, id)
    queue(db, conversation, body.message)
    return detail(db, id)


def rename(db, id, body):
    conversation = get(db, Conversation, id)
    conversation.title = body.title
    db.commit()
    return out(db, conversation)


def delete(db, id):
    """Delete a conversation with its runs and their event logs. A reply being written stops:
    the runner sees its run gone and interrupts the turn."""
    conversation = get(db, Conversation, id)
    runs = list(db.scalars(select(AgentRun.id).where(AgentRun.conversation_id == id)))
    db.delete(conversation)
    db.commit()
    for run in runs:
        (drive.data_dir(db) / "runs" / f"{run}.jsonl").unlink(missing_ok=True)
