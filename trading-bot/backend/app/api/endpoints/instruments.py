"""Instruments API — search and list tradeable instruments."""
from fastapi import APIRouter, Query

from app.data.instrument_registry import (
    get_all_instruments,
    search_instruments,
)

router = APIRouter(prefix="/instruments", tags=["instruments"])


@router.get("/", response_model=list[dict])
async def list_instruments(
    instrument_type: str | None = Query(None, alias="type", description="Filter by type: index, equity, crypto, commodity"),
    exchange: str | None = Query(None, description="Filter by exchange: NSE, BSE, MCX, Crypto"),
) -> list[dict]:
    """Return full instrument registry, optionally filtered by type or exchange."""
    if instrument_type or exchange:
        return search_instruments(query="", instrument_type=instrument_type, exchange=exchange, limit=200)
    return get_all_instruments()


@router.get("/search", response_model=list[dict])
async def search(
    q: str = Query("", min_length=0, description="Search substring (symbol or name)"),
    instrument_type: str | None = Query(None, alias="type", description="Filter by type"),
    exchange: str | None = Query(None, description="Filter by exchange"),
    limit: int = Query(20, ge=1, le=100, description="Max results"),
) -> list[dict]:
    """Search instruments by substring match on symbol or name."""
    return search_instruments(query=q, instrument_type=instrument_type, exchange=exchange, limit=limit)
