"""Nous — intelligence and reasoning.

V1 scope: an interchangeable provider abstraction (Ollama by default, optional
OpenAI-compatible endpoint), streaming, error mapping and context management.
"""

from backend.nous.base import (
    ChatMessage,
    ContextTooSmall,
    GenerationOptions,
    InvalidUpstreamResponse,
    ModelInfo,
    ModelNotFound,
    Provider,
    ProviderError,
    ProviderTimeout,
    ProviderUnavailable,
    StreamEvent,
    ToolCall,
    ToolSpec,
    ToolsNotSupported,
)
from backend.nous.context import build_context, estimate_messages, estimate_text, estimate_tools, prompt_budget
from backend.nous.ollama import OllamaProvider
from backend.nous.openai_compat import OpenAICompatibleProvider
from backend.nous.registry import ProviderRegistry

__all__ = [
    "ChatMessage",
    "ContextTooSmall",
    "GenerationOptions",
    "InvalidUpstreamResponse",
    "ModelInfo",
    "ModelNotFound",
    "OllamaProvider",
    "OpenAICompatibleProvider",
    "Provider",
    "ProviderError",
    "ProviderRegistry",
    "ProviderTimeout",
    "ProviderUnavailable",
    "StreamEvent",
    "ToolCall",
    "ToolSpec",
    "ToolsNotSupported",
    "build_context",
    "estimate_messages",
    "estimate_text",
    "estimate_tools",
    "prompt_budget",
]
