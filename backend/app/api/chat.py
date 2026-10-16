from fastapi import APIRouter, Query

from app.api.deps import DB
from app.schemas.chat import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationPatch,
    MessageIn,
)
from app.schemas.common import Result
from app.services import chat as service

router = APIRouter(prefix="/conversations", tags=["chat"])


@router.get("", response_model=list[ConversationOut])
def get_conversations(db: DB, limit: int = Query(50, ge=1, le=200)):
    return service.listing(db, limit)


@router.post("", response_model=ConversationDetail, status_code=201)
def create_conversation(body: ConversationCreate, db: DB):
    return service.create(db, body)


@router.get("/{id}", response_model=ConversationDetail)
def get_conversation(id: str, db: DB):
    return service.detail(db, id)


@router.post("/{id}/messages", response_model=ConversationDetail)
def send_message(id: str, body: MessageIn, db: DB):
    """Queue the next message; 409 while the previous one is still being answered."""
    return service.send(db, id, body)


@router.patch("/{id}", response_model=ConversationOut)
def rename_conversation(id: str, body: ConversationPatch, db: DB):
    return service.rename(db, id, body)


@router.delete("/{id}", response_model=Result)
def delete_conversation(id: str, db: DB):
    service.delete(db, id)
    return Result()
