"""Incognito chats over HTTP (see backend/incognito.py).

    POST   /api/incognito                          start one → {id, conversation}
    POST   /api/incognito/{id}/messages            send a message (streams like a conversation)
    POST   /api/incognito/{id}/library?name=…      attach a file (kept only in this chat)
    GET    /api/incognito/{id}/library/{item}/file a file of this chat (never cached)
    DELETE /api/incognito/{id}                     end it: everything is deleted
    POST   /api/incognito/{id}/end                 the same, for navigator.sendBeacon on window close
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse

from backend.api.chat import converse
from backend.api.deps import get_registry
from backend.api.library import serve_file, upload_into
from backend.incognito import IncognitoSession
from backend.nous import ProviderRegistry
from backend.schemas import SendMessageRequest

router = APIRouter(prefix="/api/incognito", tags=["incognito"])


def _session(request: Request, session_id: str) -> IncognitoSession:
    session = request.app.state.incognito.get(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="This incognito chat has ended")
    return session


@router.post("", status_code=201)
async def start(request: Request) -> dict[str, Any]:
    session = request.app.state.incognito.start()
    return {"id": session.id, "conversation": session.conversation}


@router.post("/{session_id}/messages")
async def send(
    session_id: str,
    body: SendMessageRequest,
    request: Request,
    registry: ProviderRegistry = Depends(get_registry),
) -> StreamingResponse:
    session = _session(request, session_id)
    return await converse(
        request,
        body,
        registry,
        store=session.store,
        settings_store=request.app.state.store,
        conversation_id=session.conversation["id"],
        library=session.library,
        workspace=session.workspace,
        # Tools whose purpose is saving files into the user's folders are not offered.
        # Nothing an incognito chat makes may outlive it: no plans either.
        tools=[tool for tool in request.app.state.tools if tool.risk != "write" and tool.name != "propose_plan"],
    )


@router.post("/{session_id}/library")
async def upload(session_id: str, request: Request, name: str = Query(..., min_length=1, max_length=255)) -> JSONResponse:
    return await upload_into(_session(request, session_id).library, name, request)


@router.get("/{session_id}/library/{item_id}/file")
async def get_file(session_id: str, item_id: int, request: Request, download: bool = False) -> FileResponse:
    return serve_file(_session(request, session_id).library, item_id, download, cache="no-store")


@router.delete("/{session_id}", status_code=204)
async def end(session_id: str, request: Request) -> Response:
    request.app.state.incognito.end(session_id)
    return Response(status_code=204)


@router.post("/{session_id}/end", status_code=204)
async def end_by_beacon(session_id: str, request: Request) -> Response:
    request.app.state.incognito.end(session_id)
    return Response(status_code=204)
