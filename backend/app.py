"""Application factory."""

from __future__ import annotations

import asyncio
import logging
import time
from contextlib import asynccontextmanager
from typing import AsyncIterator

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import __version__
from backend.agora import Prospects
from backend.agora.company import Company
from backend.api import brand, business, chat, company, conversations, incognito, knowledge, library, phone, plans, praxis, system
from backend.config import AppConfig
from backend.errors import install_error_handlers
from backend.incognito import IncognitoSessions
from backend.mnemosyne.knowledge import Knowledge
from backend.praxis.planner import PlanRunner, Plans
from backend.phone import PhoneGate, PhonePairing, lan_addresses
from backend.mnemosyne import Mnemosyne
from backend.mnemosyne.library import Library
from backend.poiesis import ImageEngine
from backend.nous.priority import ChatFirst
from backend.nous import OllamaProvider, OpenAICompatibleProvider, Provider, ProviderRegistry
from backend.security import DEV_SERVER_PORT, OriginGuard
from backend.praxis import ApprovalBroker, default_tools

log = logging.getLogger("logos")


def build_registry(config: AppConfig) -> ProviderRegistry:
    providers: list[Provider] = [OllamaProvider(config.ollama_url, timeout=config.request_timeout, keep_alive=config.keep_alive)]
    if config.openai_base_url:
        providers.append(
            OpenAICompatibleProvider(
                config.openai_base_url,
                api_key=config.openai_api_key,
                label=config.openai_label,
                timeout=config.request_timeout,
            )
        )
    return ProviderRegistry(providers)


def _embedder(registry: ProviderRegistry, model: str):
    """Embeddings come from the local Ollama provider (never an external one)."""
    provider = next((p for p in registry.all() if getattr(p, "kind", "") == "ollama" and hasattr(p, "embed")), None)
    if provider is None:
        return None

    async def embed(texts: list[str]) -> list[list[float]]:
        return await provider.embed(model, texts)

    return embed


def create_app(config: AppConfig | None = None, registry: ProviderRegistry | None = None) -> FastAPI:
    config = config or AppConfig.from_env()
    store = Mnemosyne(config.db_path)
    recovered = store.recover_interrupted()
    if recovered:
        log.info("Marked %d unfinished replies from a previous run as interrupted", recovered)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        syncing = asyncio.create_task(app.state.knowledge.run_forever(config.knowledge_sync_s))
        planning = asyncio.create_task(app.state.plan_runner.run_forever())
        working = asyncio.create_task(app.state.company.run_forever())  # Agora's departments
        yield
        working.cancel()
        planning.cancel()
        syncing.cancel()
        app.state.incognito.end_all()  # incognito chats never outlive the server

    app = FastAPI(title="The Logos", version=__version__, description="Reason. Wisdom. Action.", lifespan=lifespan)
    app.state.config = config
    app.state.store = store
    app.state.registry = registry or build_registry(config)
    app.state.started_at = time.monotonic()  # for uptime
    app.state.started_wall = time.time()  # for the launcher's "is this server out of date?" check
    app.state.tools = default_tools()
    app.state.broker = ApprovalBroker()
    app.state.turns = ChatFirst(config.chat_grace_s)  # chats go before background work
    app.state.workspace = config.data_dir / "workspace"  # where run_python / run_command run
    app.state.workspace.mkdir(parents=True, exist_ok=True)
    app.state.library = Library(store, config.data_dir / "library")  # the Library of Alexandria
    app.state.knowledge = Knowledge(  # indexed Library and Obsidian notes, memories
        store, app.state.library, _embedder(app.state.registry, config.embed_model), model=config.embed_model
    )
    app.state.prospects = Prospects(store)  # Agora: prospects and customers
    app.state.plans = Plans(store)  # multi-step work the user approved (backend/praxis/planner.py)
    app.state.plan_runner = PlanRunner(app)
    app.state.company = Company(app)  # Agora's departments and their work orders
    app.state.incognito = IncognitoSessions(config.data_dir / "incognito", store)  # chats that keep nothing
    app.state.images = ImageEngine(
        config.data_dir / "models", config.image_model, config.image_device, edit_model=config.image_edit_model
    )

    hosts = config.allowed_hosts
    app.state.phone = None  # phone access: {"addresses", "pairing"} when on
    if config.phone_access:
        # Other devices on the home network reach this computer by its own private address(es),
        # and must enter the passcode or scan a QR code (this computer itself never has to).
        addresses = lan_addresses()
        hosts = hosts + tuple(a for a in addresses if a not in hosts)
        app.state.phone = {"addresses": addresses, "pairing": PhonePairing()}
        app.add_middleware(PhoneGate, passcode=config.phone_passcode, pairing=app.state.phone["pairing"])
    # Refuse state-changing requests made by other websites (CSRF protection).
    app.add_middleware(OriginGuard, hosts=hosts, ports=(config.port, DEV_SERVER_PORT))
    # Reject requests whose Host header is not this computer (DNS-rebinding protection).
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(hosts))
    install_error_handlers(app)

    app.include_router(system.router)
    app.include_router(conversations.router)
    app.include_router(chat.router)
    app.include_router(incognito.router)
    app.include_router(praxis.router)
    app.include_router(library.router)
    app.include_router(knowledge.router)
    app.include_router(plans.router)
    app.include_router(business.router)
    app.include_router(company.router)
    app.include_router(brand.router)
    app.include_router(phone.router)

    dist = config.frontend_dist
    if dist is not None and (dist / "index.html").is_file():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    else:
        @app.get("/", include_in_schema=False)
        async def root() -> dict:
            return {
                "name": "The Logos",
                "version": __version__,
                "detail": "Frontend not built. Run start.ps1, or 'npm run build' in frontend/.",
            }

    return app
