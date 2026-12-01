"""The brand kit over HTTP (Settings → Brand)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request

from backend.api.deps import get_store
from backend.mnemosyne import Mnemosyne
from backend.poiesis.brand import BrandKit, load_brand, save_brand, system_fonts
from backend.poiesis.compose import FORMATS

router = APIRouter(prefix="/api/brand", tags=["brand"])


@router.get("", response_model=BrandKit)
async def get_brand(store: Mnemosyne = Depends(get_store)) -> BrandKit:
    return load_brand(store)


@router.put("", response_model=BrandKit)
async def put_brand(brand: BrandKit, request: Request, store: Mnemosyne = Depends(get_store)) -> BrandKit:
    library = request.app.state.library
    if brand.logo is not None:
        item = library.get(brand.logo)
        if item is None or item["kind"] != "image":
            raise HTTPException(status_code=422, detail=f"The logo must be an image in the library (item {brand.logo} is not)")
    for label, choice in (("heading", brand.heading_font), ("body", brand.body_font)):
        if choice.library_id is not None:
            item = library.get(choice.library_id)
            if item is None or item["kind"] != "font":
                raise HTTPException(status_code=422, detail=f"The {label} font must be a font in the library")
    save_brand(store, brand)
    return brand


@router.get("/fonts")
async def fonts(request: Request) -> dict[str, Any]:
    library_fonts = [
        {"library_id": item["id"], "name": item["name"], **item["profile"]}
        for item in request.app.state.library.list()
        if item["kind"] == "font"
    ]
    return {
        "system": system_fonts(),
        "library": library_fonts,
        "formats": {name: f"{w}×{h}" for name, (w, h) in FORMATS.items()},
    }
