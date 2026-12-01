"""Phone access from the app: a QR code that a phone scans to connect and sign in (backend/phone.py)."""

from __future__ import annotations

import segno
from fastapi import APIRouter, HTTPException, Request

from backend.phone import LOOPBACK, PAIR_LIFETIME_S
from backend.schemas import PhonePairLink, PhoneStatus

router = APIRouter(prefix="/api/phone", tags=["phone"])


def _this_computer(request: Request) -> bool:
    return (request.client.host if request.client else "") in LOOPBACK


@router.get("", response_model=PhoneStatus)
async def phone_status(request: Request) -> PhoneStatus:
    return PhoneStatus(enabled=request.app.state.phone is not None, this_computer=_this_computer(request))


@router.post("/pair", response_model=PhonePairLink)
async def pair(request: Request) -> PhonePairLink:
    """A one-time sign-in link for a phone, as a QR code. Only ever shown on this computer itself."""
    phone = request.app.state.phone
    if phone is None:
        raise HTTPException(status_code=409, detail="Phone access is off. Run phone-access.ps1 to turn it on.")
    if not _this_computer(request):
        raise HTTPException(status_code=403, detail="QR codes can only be shown on the computer running The Logos")
    if not phone["addresses"]:
        raise HTTPException(status_code=409, detail="This computer is not on a home network right now")
    pairing = phone["pairing"]
    url = f"http://{phone['addresses'][0]}:{request.app.state.config.port}{pairing.path(pairing.new())}"
    qr = segno.make(url, error="m").svg_data_uri(scale=6, border=2, dark="#111111", light="#ffffff")
    return PhonePairLink(url=url, qr=qr, expires_in=PAIR_LIFETIME_S)
