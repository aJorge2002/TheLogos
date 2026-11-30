"""Typed API schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

DEFAULT_SYSTEM_PROMPT = (
    "You are The Logos, a private personal AI assistant running on the user's own "
    "computer. Reason carefully, answer clearly and concisely, use Markdown where it "
    "aids readability, and say plainly when you are uncertain."
)


class ErrorResponse(BaseModel):
    detail: str
    status: int


class HealthResponse(BaseModel):
    status: str
    version: str


class ModelOut(BaseModel):
    id: str
    name: str
    provider: str
    provider_label: str
    local: bool
    details: dict[str, Any] = {}


class ProviderModelsError(BaseModel):
    provider: str
    detail: str
    status: int


class ModelsResponse(BaseModel):
    status: str
    models: list[ModelOut]
    errors: list[ProviderModelsError] = []


class AppSettings(BaseModel):
    default_provider: str | None = None
    default_model: str | None = Field(None, max_length=200)
    system_prompt: str = Field(DEFAULT_SYSTEM_PROMPT, max_length=8000)
    context_max_messages: int = Field(20, ge=1, le=200)
    temperature: float | None = Field(None, ge=0, le=2)
    num_ctx: int | None = Field(None, ge=512, le=262144)


class SettingsUpdate(BaseModel):
    default_provider: str | None = None
    default_model: str | None = Field(None, max_length=200)
    system_prompt: str | None = Field(None, max_length=8000)
    context_max_messages: int | None = Field(None, ge=1, le=200)
    temperature: float | None = Field(None, ge=0, le=2)
    num_ctx: int | None = Field(None, ge=512, le=262144)


class ConversationOut(BaseModel):
    id: int
    title: str
    provider: str | None
    model: str | None
    created_at: str
    updated_at: str
    message_count: int


class MessageOut(BaseModel):
    id: int
    conversation_id: int
    role: Literal["system", "user", "assistant"]
    content: str
    thinking: str | None
    status: str
    provider: str | None
    model: str | None
    error: str | None
    created_at: str


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]


class ConversationCreate(BaseModel):
    title: str | None = Field(None, max_length=200)


class ConversationRename(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class SendMessageRequest(BaseModel):
    content: str = Field(..., min_length=1, max_length=100_000)
    model: str | None = Field(None, max_length=200)
    provider: str | None = Field(None, max_length=64)


class ChatMessageIn(BaseModel):
    role: Literal["system", "user", "assistant"]
    content: str


class ChatRequest(BaseModel):
    """Stateless chat (no persistence)."""

    messages: list[ChatMessageIn] = Field(..., min_length=1)
    model: str | None = Field(None, max_length=200)
    provider: str | None = Field(None, max_length=64)
