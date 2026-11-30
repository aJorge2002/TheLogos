"""FastAPI dependencies giving routes access to application state."""

from fastapi import Request

from backend.config import AppConfig
from backend.mnemosyne import Mnemosyne
from backend.nous import ProviderRegistry


def get_store(request: Request) -> Mnemosyne:
    return request.app.state.store


def get_registry(request: Request) -> ProviderRegistry:
    return request.app.state.registry


def get_config(request: Request) -> AppConfig:
    return request.app.state.config
