"""Typed API schemas."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_SYSTEM_PROMPT = (
    "You are The Logos, a private personal AI assistant running on the user's own "
    "computer. Reason carefully, answer clearly and concisely, use Markdown where it "
    "aids readability, and say plainly when you are uncertain. Match the length to the question: "
    "a few sentences are enough for most. When the user asks you to look at, find or do something, "
    "use your tools for it, several at once where possible, and answer as soon as you have what was "
    "asked for. Otherwise just answer."
)


class ErrorResponse(BaseModel):
    detail: str
    status: int


class HealthResponse(BaseModel):
    status: str
    version: str
    # When this server process started (Unix time). The launcher compares it with the code's
    # modification times to restart a server that is older than the code it should be running.
    started_at: float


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
    context_max_messages: int = Field(60, ge=1, le=200)
    temperature: float | None = Field(None, ge=0, le=2)
    num_ctx: int | None = Field(None, ge=512, le=262144)
    # auto: simple messages are answered without a reasoning trace first (backend/praxis/selection.py)
    reasoning: Literal["auto", "always", "never"] = "auto"


class SettingsUpdate(BaseModel):
    default_provider: str | None = None
    default_model: str | None = Field(None, max_length=200)
    system_prompt: str | None = Field(None, max_length=8000)
    context_max_messages: int | None = Field(None, ge=1, le=200)
    temperature: float | None = Field(None, ge=0, le=2)
    num_ctx: int | None = Field(None, ge=512, le=262144)
    reasoning: Literal["auto", "always", "never"] = "auto"


class ConversationOut(BaseModel):
    id: int
    title: str
    provider: str | None
    model: str | None
    origin: Literal["chat", "department"] = "chat"  # department: a work order's transcript
    created_at: str
    updated_at: str
    message_count: int


class MessageOut(BaseModel):
    id: int
    conversation_id: int
    role: Literal["system", "user", "assistant", "tool"]
    content: str
    thinking: str | None
    status: str
    provider: str | None
    model: str | None
    error: str | None
    tool_calls: list[dict[str, Any]] | None = None
    tool_call_id: str | None = None
    tool_name: str | None = None
    attachments: list[dict[str, Any]] | None = None
    citations: list[dict[str, Any]] | None = None
    stats: dict[str, Any] | None = None  # what the reply cost (backend/nous/metrics.py)
    created_at: str


class SummaryOut(BaseModel):
    """Older messages condensed for the model (compaction)."""

    id: int
    conversation_id: int
    through_message_id: int
    content: str
    folded_count: int
    provider: str | None
    model: str | None
    created_at: str


class ConversationDetail(ConversationOut):
    messages: list[MessageOut]
    summaries: list[SummaryOut] = []


class ConversationCreate(BaseModel):
    title: str | None = Field(None, max_length=200)


class ConversationRename(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)


class SendMessageRequest(BaseModel):
    content: str = Field("", max_length=100_000)
    attachments: list[int] = Field(default_factory=list, max_length=8)  # library item ids
    model: str | None = Field(None, max_length=200)
    provider: str | None = Field(None, max_length=64)


TOOL_NAME_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"
MAX_TOOLS = 64


class ToolFunctionIn(BaseModel):
    name: str = Field(..., pattern=TOOL_NAME_PATTERN)
    description: str = Field("", max_length=4000)
    parameters: dict[str, Any] = Field(default_factory=lambda: {"type": "object", "properties": {}})

    @field_validator("parameters")
    @classmethod
    def _object_schema(cls, value: dict[str, Any]) -> dict[str, Any]:
        if value.get("type") != "object":
            raise ValueError("parameters must be a JSON schema of type 'object'")
        return value


class ToolIn(BaseModel):
    """A tool definition in the function-tool format used by Ollama and OpenAI."""

    type: Literal["function"] = "function"
    function: ToolFunctionIn


class ToolCallFunctionIn(BaseModel):
    name: str = Field(..., pattern=TOOL_NAME_PATTERN)
    arguments: dict[str, Any] = Field(default_factory=dict)


class ToolCallIn(BaseModel):
    id: str | None = Field(None, max_length=128)
    function: ToolCallFunctionIn


class ChatMessageIn(BaseModel):
    role: Literal["system", "user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCallIn] = Field(default_factory=list, max_length=MAX_TOOLS)
    tool_name: str | None = Field(None, pattern=TOOL_NAME_PATTERN)
    tool_call_id: str | None = Field(None, max_length=128)

    @model_validator(mode="after")
    def _tool_fields(self) -> "ChatMessageIn":
        if self.role == "tool" and not (self.tool_name or self.tool_call_id):
            raise ValueError("tool messages need tool_name or tool_call_id")
        if self.tool_calls and self.role != "assistant":
            raise ValueError("only assistant messages can contain tool_calls")
        return self


class ChatRequest(BaseModel):
    """Stateless chat (no persistence).

    ``tools`` are offered to the model; any tool calls it makes are returned to the
    client. The server never executes them.
    """

    messages: list[ChatMessageIn] = Field(..., min_length=1)
    model: str | None = Field(None, max_length=200)
    provider: str | None = Field(None, max_length=64)
    tools: list[ToolIn] | None = Field(None, max_length=MAX_TOOLS)

    @field_validator("tools")
    @classmethod
    def _unique_tool_names(cls, value: list[ToolIn] | None) -> list[ToolIn] | None:
        names = [tool.function.name for tool in value or []]
        duplicates = sorted({name for name in names if names.count(name) > 1})
        if duplicates:
            raise ValueError(f"Duplicate tool name: {', '.join(duplicates)}")
        return value


class PhoneStatus(BaseModel):
    enabled: bool  # phone access is on (phone-access.ps1)
    this_computer: bool  # the request comes from the computer running The Logos


class PhonePairLink(BaseModel):
    url: str  # one-time sign-in link for a phone on the home network
    qr: str  # the link as a QR code (SVG data URI)
    expires_in: int  # seconds


class VaultIn(BaseModel):
    path: str = Field(..., min_length=1, max_length=1000)
    name: str | None = Field(None, max_length=100)
    write: bool = False  # notes may be written into <vault>/Logos/ (each write approved)


class KnowledgeSettingsIn(BaseModel):
    vaults: list[VaultIn] = Field(default_factory=list, max_length=10)
    auto: bool = True  # add clearly related passages to chats automatically


class MemoryIn(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)


class PlanStepIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    instruction: str = Field(..., min_length=1, max_length=4000)


class PlanIn(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    goal: str = Field(..., min_length=1, max_length=2000)
    steps: list[PlanStepIn] = Field(..., min_length=1, max_length=12)
    schedule: str | None = Field(None, max_length=60)  # 'daily 08:00', 'weekdays 07:30', … or empty
    # The model every step uses; empty: the model of the chat the plan came from.
    provider: str | None = Field(None, max_length=64)
    model: str | None = Field(None, max_length=200)


ProspectStage = Literal["found", "site_built", "contacted", "replied", "won", "lost"]


class ProspectIn(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    category: str | None = Field(None, max_length=100)
    location: str | None = Field(None, max_length=300)
    contact: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=60)
    website: str | None = Field(None, max_length=300)
    stage: ProspectStage | None = None
    next_action: str | None = Field(None, max_length=500)
    follow_up_on: str | None = Field(None, max_length=10)  # YYYY-MM-DD
    notes: str | None = Field(None, max_length=5000)
    brand_colors: str | None = Field(None, max_length=200)
    personality: str | None = Field(None, max_length=500)
    facts: str | None = Field(None, max_length=2000)


class ProspectPatch(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=200)
    category: str | None = Field(None, max_length=100)
    location: str | None = Field(None, max_length=300)
    contact: str | None = Field(None, max_length=200)
    email: str | None = Field(None, max_length=200)
    phone: str | None = Field(None, max_length=60)
    website: str | None = Field(None, max_length=300)
    stage: ProspectStage | None = None
    next_action: str | None = Field(None, max_length=500)
    follow_up_on: str | None = Field(None, max_length=10)  # YYYY-MM-DD, or "" to clear
    notes: str | None = Field(None, max_length=5000)
    brand_colors: str | None = Field(None, max_length=200)
    personality: str | None = Field(None, max_length=500)
    facts: str | None = Field(None, max_length=2000)
    note: str | None = Field(None, max_length=2000)  # adds a note to the activity log


# --- Agora: departments ---------------------------------------------------------------------------

Department = Literal["director", "sales", "web_studio", "outreach"]


class BuildIn(BaseModel):
    """A website brief: only the name is required; what is given here is kept on the business."""

    name: str = Field(..., min_length=1, max_length=200)
    category: str | None = Field(None, max_length=100)
    location: str | None = Field(None, max_length=300)
    phone: str | None = Field(None, max_length=60)
    email: str | None = Field(None, max_length=200)
    brand_colors: str | None = Field(None, max_length=200)
    personality: str | None = Field(None, max_length=500)
    facts: str | None = Field(None, max_length=2000)


class ReviseIn(BaseModel):
    request: str = Field(..., min_length=3, max_length=1000)


class AssignIn(BaseModel):
    department: Department
    kind: str = Field(..., min_length=1, max_length=40)
    prospect_ids: list[int] = Field(default_factory=list, max_length=500)
    business_names: list[str] = Field(default_factory=list, max_length=50)


class DraftPatch(BaseModel):
    subject: str | None = Field(None, max_length=120)
    body: str | None = Field(None, max_length=10000)


class AgencyProfileIn(BaseModel):
    owner_name: str | None = Field(None, max_length=120)
    agency_name: str | None = Field(None, max_length=120)
    reply_email: str | None = Field(None, max_length=200)
    postal_address: str | None = Field(None, max_length=300)
    offer: str | None = Field(None, max_length=600)
    follow_up_days: int | None = Field(None, ge=1, le=90)
    auto_handoff: dict[Department, bool] | None = None
    models: dict[Department, str | None] | None = None
