"""Conversation management (Mnemosyne over HTTP)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response

from backend.api.deps import get_store
from backend.mnemosyne import Mnemosyne
from backend.schemas import (
    ConversationCreate,
    ConversationDetail,
    ConversationOut,
    ConversationRename,
)

router = APIRouter(prefix="/api/conversations", tags=["conversations"])


def _require(store: Mnemosyne, conversation_id: int) -> dict:
    conversation = store.get_conversation(conversation_id)
    if conversation is None:
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")
    return conversation


@router.get("", response_model=list[ConversationOut])
async def list_conversations(store: Mnemosyne = Depends(get_store)) -> list[dict]:
    """Chats only. A department's transcript is opened from its work order."""
    return store.list_conversations("chat")


@router.post("", response_model=ConversationOut, status_code=201)
async def create_conversation(
    body: ConversationCreate | None = None, store: Mnemosyne = Depends(get_store)
) -> dict:
    return store.create_conversation(body.title if body else None)


@router.get("/{conversation_id}", response_model=ConversationDetail)
async def get_conversation(conversation_id: int, store: Mnemosyne = Depends(get_store)) -> dict:
    conversation = _require(store, conversation_id)
    return {**conversation, "messages": store.get_messages(conversation_id), "summaries": store.list_summaries(conversation_id)}


@router.patch("/{conversation_id}", response_model=ConversationOut)
async def rename_conversation(
    conversation_id: int, body: ConversationRename, store: Mnemosyne = Depends(get_store)
) -> dict:
    if not body.title.strip():
        raise HTTPException(status_code=422, detail="Title must not be blank")
    renamed = store.rename_conversation(conversation_id, body.title)
    if renamed is None:
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")
    return renamed


@router.delete("/{conversation_id}", status_code=204)
async def delete_conversation(
    conversation_id: int, request: Request, store: Mnemosyne = Depends(get_store)
) -> Response:
    if not store.delete_conversation(conversation_id):
        raise HTTPException(status_code=404, detail=f"Conversation {conversation_id} not found")
    request.app.state.broker.revoke_conversation(conversation_id)
    return Response(status_code=204)
