"""The Library of Alexandria over HTTP.

Uploads are sent as the raw request body (``POST /api/library?name=file.csv``) and streamed to
disk, so no form-parsing dependency is needed and large files never sit in memory.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse

from backend.mnemosyne.library import FORMATS, MAX_BYTES, MEDIA_TYPES, LibraryError

router = APIRouter(prefix="/api/library", tags=["library"])


@router.get("")
async def list_library(request: Request) -> dict[str, Any]:
    items = request.app.state.library.list()
    return {
        "items": items,
        "total_bytes": sum(item["size_bytes"] for item in items),
        "max_bytes": MAX_BYTES,
        "formats": sorted(FORMATS),
        "folder": str(request.app.state.library.folder),
    }


@router.post("")
async def upload(request: Request, name: str = Query(..., min_length=1, max_length=255)) -> JSONResponse:
    response = await upload_into(request.app.state.library, name, request)
    request.app.state.knowledge.request_sync()  # new documents become searchable
    return response


async def upload_into(library: Any, name: str, request: Request) -> JSONResponse:
    try:
        item, created = await library.add(name, request.stream())
    except LibraryError as exc:
        raise HTTPException(status_code=exc.status_code, detail=str(exc)) from None
    return JSONResponse({"item": item, "duplicate": not created}, status_code=201 if created else 200)


@router.get("/{item_id}")
async def get_item(item_id: int, request: Request) -> dict[str, Any]:
    item = request.app.state.library.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Library item {item_id} not found")
    return item


@router.get("/{item_id}/file")
async def get_file(item_id: int, request: Request, download: bool = False) -> FileResponse:
    """The stored file. Images are shown inline; everything else is a download."""
    return serve_file(request.app.state.library, item_id, download, cache="private, max-age=3600")


def serve_file(library: Any, item_id: int, download: bool, cache: str) -> FileResponse:
    item = library.get(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail=f"Library item {item_id} not found")
    path = library.path_of(item)
    if not path.is_file():
        raise HTTPException(status_code=404, detail=f"The file for '{item['name']}' is missing")
    inline = item["kind"] == "image" and not download
    return FileResponse(
        path,
        media_type=MEDIA_TYPES.get(item["format"], "application/octet-stream"),
        filename=item["name"],
        content_disposition_type="inline" if inline else "attachment",
        headers={"X-Content-Type-Options": "nosniff", "Cache-Control": cache},
    )


@router.delete("/{item_id}", status_code=204)
async def delete_item(item_id: int, request: Request) -> Response:
    if not request.app.state.library.delete(item_id):
        raise HTTPException(status_code=404, detail=f"Library item {item_id} not found")
    request.app.state.knowledge.request_sync()
    return Response(status_code=204)
