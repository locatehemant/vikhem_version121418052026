"""
Data sources API — unified endpoint for fetching market data from multiple sources.

Supports:
  - NSE Live (jugaad-data) — real-time quotes, historical OHLCV, option chains
  - Kite Connect — NSE live data
  - Delta Exchange — crypto perpetuals
  - Dhan — NSE equities and F&O (when configured)

Provides data source status, toggling, and multi-source price comparison.
"""
import json
import logging
from datetime import datetime, timezone
from typing import Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, RedisClient, BrokerRegistry
from app.core.config import get_settings

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/data", tags=["data-sources"])

settings = get_settings()


# ── Schemas ───────────────────────────────────────────────────────────────────

class DataSourceStatus(BaseModel):
    name: str
    enabled: bool
    connected: bool
    last_fetch: str | None = None
    error: str | None = None


class DataSourcesResponse(BaseModel):
    sources: list[DataSourceStatus]
    active_sources: list[str]


class PriceResponse(BaseModel):
    instrument: str
    source: str
    open: float | None = None
    high: float | None = None
    low: float | None = None
    close: float | None = None
    volume: int | None = None
    last_price: float | None = None
    timestamp: str | None = None


class HistoricalDataResponse(BaseModel):
    instrument: str
    source: str
    bars: list[dict[str, Any]]
    count: int


class MultiSourcePriceResponse(BaseModel):
    instrument: str
    prices: dict[str, PriceResponse | None]


class DataSourceHealthResponse(BaseModel):
    nse_live: dict[str, Any] | None = None
    kite: dict[str, Any] | None = None
    delta: dict[str, Any] | None = None
    dhan: dict[str, Any] | None = None


class UpdateActiveSourcesRequest(BaseModel):
    active_sources: list[str] = Field(..., description="List of data source names to activate")


@router.get("/sources/health", response_model=DataSourceHealthResponse)
async def get_data_sources_health(
    _: CurrentUser,
    broker_registry: BrokerRegistry,
) -> DataSourceHealthResponse:
    """
    Health check for all configured data sources.
    Returns latency and connectivity status for each source.
    """
    import time as _time

    result: dict[str, Any] = {}

    # NSE Live health (jugaad-data — no auth required)
    try:
        from app.data.nse_data import get_realtime_price
        t0 = _time.monotonic()
        data = get_realtime_price("NIFTY")
        latency_ms = int((_time.monotonic() - t0) * 1000)
        if data:
            result["nse_live"] = {"status": "ok", "latency_ms": latency_ms}
        else:
            result["nse_live"] = {"status": "degraded", "message": "No data returned", "latency_ms": latency_ms}
    except Exception as exc:
        result["nse_live"] = {"status": "error", "message": str(exc)}

    # Kite health
    if settings.kite_api_key:
        if "kite" in broker_registry:
            result["kite"] = {"status": "ok", "latency_ms": 0}
        else:
            result["kite"] = {"status": "error", "message": "Broker not connected"}
    else:
        result["kite"] = {"status": "not_configured", "message": "KITE_API_KEY not set"}

    # Delta health
    if settings.delta_api_key:
        if "delta" in broker_registry:
            result["delta"] = {"status": "ok", "latency_ms": 0}
        else:
            result["delta"] = {"status": "error", "message": "Broker not connected"}
    else:
        result["delta"] = {"status": "not_configured", "message": "DELTA_API_KEY not set"}

    # Dhan health
    if settings.dhan_client_id and settings.dhan_access_token:
        if "dhan" in broker_registry:
            result["dhan"] = {"status": "ok", "latency_ms": 0}
        else:
            result["dhan"] = {"status": "error", "message": "Broker not connected"}
    else:
        result["dhan"] = {"status": "not_configured", "message": "DHAN_CLIENT_ID not set"}

    return DataSourceHealthResponse(**result)


@router.put("/sources/active", response_model=DataSourcesResponse)
async def update_active_sources(
    request: UpdateActiveSourcesRequest,
    user: CurrentUser,
    redis: RedisClient,
    broker_registry: BrokerRegistry,
) -> DataSourcesResponse:
    """Update the active data sources for the current user."""
    # Reject empty array
    if not request.active_sources:
        raise HTTPException(
            status_code=422,
            detail="At least one data source required"
        )

    # Validate that requested sources are available
    available_sources = {"nse_live", "kite", "delta", "dhan"}
    invalid_sources = set(request.active_sources) - available_sources
    if invalid_sources:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid data sources: {', '.join(invalid_sources)}. Available: {', '.join(available_sources)}"
        )

    # Store user's active sources preference in Redis
    user_key = f"user:{user.id}:active_data_sources"
    await redis.set(user_key, json.dumps(request.active_sources))

    # Return updated status (same logic as get_data_sources)
    return await get_data_sources(user, redis, broker_registry)

@router.get("/sources", response_model=DataSourcesResponse)
async def get_data_sources(
    user: CurrentUser,
    redis: RedisClient,
    broker_registry: BrokerRegistry,
) -> DataSourcesResponse:
    """Get status of all configured data sources."""
    sources: list[DataSourceStatus] = []

    # Get user's active sources preference from Redis
    user_key = f"user:{user.id}:active_data_sources"
    user_active_raw = await redis.get(user_key)
    first_load = user_active_raw is None

    user_active_sources = set()
    if user_active_raw:
        try:
            user_active_sources = set(json.loads(user_active_raw))
        except json.JSONDecodeError:
            pass

    # NSE Live (jugaad-data — always available, no auth)
    nse_enabled = first_load or "nse_live" in user_active_sources
    nse_connected = False
    nse_error = None
    if nse_enabled:
        try:
            from app.data.nse_data import get_realtime_price
            test = get_realtime_price("NIFTY")
            nse_connected = test is not None
        except Exception as exc:
            nse_error = str(exc)
    nse_last = await redis.get("datasource:nse_live:last_fetch")
    sources.append(DataSourceStatus(
        name="nse_live",
        enabled=nse_enabled,
        connected=nse_connected,
        last_fetch=nse_last,
        error=nse_error,
    ))

    # Kite Connect
    kite_enabled = bool(settings.kite_api_key) and (first_load or "kite" in user_active_sources)
    kite_connected = "kite" in broker_registry
    kite_last = await redis.get("datasource:kite:last_fetch")
    sources.append(DataSourceStatus(
        name="kite",
        enabled=kite_enabled,
        connected=kite_connected,
        last_fetch=kite_last,
    ))

    # Delta Exchange
    delta_enabled = bool(settings.delta_api_key) and (first_load or "delta" in user_active_sources)
    delta_connected = "delta" in broker_registry
    delta_last = await redis.get("datasource:delta:last_fetch")
    sources.append(DataSourceStatus(
        name="delta",
        enabled=delta_enabled,
        connected=delta_connected,
        last_fetch=delta_last,
    ))

    # Dhan
    dhan_enabled = bool(settings.dhan_client_id and settings.dhan_access_token) and (first_load or "dhan" in user_active_sources)
    dhan_connected = "dhan" in broker_registry
    dhan_last = await redis.get("datasource:dhan:last_fetch")
    sources.append(DataSourceStatus(
        name="dhan",
        enabled=dhan_enabled,
        connected=dhan_connected,
        last_fetch=dhan_last,
    ))

    # Return user's selected sources, or all enabled sources on first load
    if first_load:
        active_sources = [s.name for s in sources if s.enabled]
    else:
        active_sources = [s.name for s in sources if s.enabled and s.name in user_active_sources]

    return DataSourcesResponse(sources=sources, active_sources=active_sources)


@router.get("/price/{instrument}", response_model=PriceResponse)
async def get_price(
    instrument: str,
    _: CurrentUser,
    redis: RedisClient,
    source: Literal["nse_live", "kite", "delta", "dhan", "auto"] = Query("auto"),
) -> PriceResponse:
    """
    Get current price for an instrument from the specified data source.
    source=auto will try NSE Live first, then cached broker data.
    """
    now_iso = datetime.now(timezone.utc).isoformat()

    if source in ("nse_live", "auto"):
        try:
            from app.data.nse_data import get_realtime_price
            data = get_realtime_price(instrument)
            if data:
                await redis.setex("datasource:nse_live:last_fetch", 300, now_iso)
                return PriceResponse(
                    instrument=instrument,
                    source="nse_live",
                    open=data.get("open"),
                    high=data.get("high"),
                    low=data.get("low"),
                    close=data.get("close"),
                    volume=data.get("volume"),
                    last_price=data.get("last_price"),
                    timestamp=data.get("timestamp"),
                )
        except Exception as exc:
            logger.warning("NSE Live price fetch failed for %s: %s", instrument, exc)
            if source == "nse_live":
                raise HTTPException(status_code=502, detail=f"NSE Live error: {exc}")

    # Fall through to cached broker data
    cached = await redis.get(f"price:{instrument}:latest")
    if cached:
        price_data = json.loads(cached)
        return PriceResponse(
            instrument=instrument,
            source=price_data.get("source", "broker_cache"),
            open=price_data.get("open"),
            high=price_data.get("high"),
            low=price_data.get("low"),
            close=price_data.get("close"),
            volume=price_data.get("volume"),
            last_price=price_data.get("close"),
            timestamp=price_data.get("fetched_at"),
        )

    raise HTTPException(
        status_code=404,
        detail=f"No price data available for {instrument}. "
        f"Check data source configuration and connectivity. "
        f"Logs: /api/data/logs?instrument={instrument}",
    )


@router.get("/history/{instrument}", response_model=HistoricalDataResponse)
async def get_history(
    instrument: str,
    _: CurrentUser,
    source: Literal["nse_live", "dhan"] = Query("nse_live"),
    period: str = Query("1mo", description="1d, 5d, 1mo, 3mo, 6mo, 1y, 2y, 5y, max"),
    interval: str = Query("1d", description="1m, 5m, 15m, 30m, 1h, 1d, 1wk, 1mo"),
) -> HistoricalDataResponse:
    """
    Fetch historical OHLCV data for an instrument.
    Primary source: NSE via jugaad-data. Fallback: Dhan (if configured).
    """
    if source == "nse_live":
        try:
            from app.data.nse_data import get_historical_data
            bars = get_historical_data(instrument, period=period)
            return HistoricalDataResponse(
                instrument=instrument,
                source="nse_live",
                bars=bars,
                count=len(bars),
            )
        except Exception as exc:
            raise HTTPException(
                status_code=502,
                detail=f"NSE historical data error: {exc}. "
                f"Logs: /api/data/logs?instrument={instrument}",
            )

    if source == "dhan":
        if not (settings.dhan_client_id and settings.dhan_access_token):
            raise HTTPException(status_code=400, detail="Dhan is not configured.")
        try:
            from datetime import timedelta
            from app.data.dhan_market_data import DhanMarketData
            from datetime import date as date_type
            dhan = DhanMarketData(settings.dhan_client_id, settings.dhan_access_token)
            period_days = {"1d": 1, "5d": 5, "1mo": 30, "3mo": 90, "6mo": 180, "1y": 365}
            to_d = date_type.today()
            from_d = to_d - timedelta(days=period_days.get(period, 30))
            import asyncio
            bars = await dhan.get_historical_daily(instrument, from_d, to_d)
            return HistoricalDataResponse(
                instrument=instrument, source="dhan", bars=bars, count=len(bars),
            )
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Dhan historical data error: {exc}")

    raise HTTPException(status_code=400, detail=f"Unsupported data source: {source}")


@router.get("/price/{instrument}/compare", response_model=MultiSourcePriceResponse)
async def compare_prices(
    instrument: str,
    _: CurrentUser,
    redis: RedisClient,
) -> MultiSourcePriceResponse:
    """
    Fetch price from all available sources and return side-by-side for comparison.
    Useful for data consistency verification.
    """
    prices: dict[str, PriceResponse | None] = {}

    # NSE Live
    try:
        from app.data.nse_data import get_realtime_price
        data = get_realtime_price(instrument)
        if data:
            prices["nse_live"] = PriceResponse(
                instrument=instrument, source="nse_live",
                open=data.get("open"), high=data.get("high"),
                low=data.get("low"), close=data.get("close"),
                volume=data.get("volume"), last_price=data.get("last_price"),
                timestamp=data.get("timestamp"),
            )
        else:
            prices["nse_live"] = None
    except Exception:
        prices["nse_live"] = None

    # Broker cache
    cached = await redis.get(f"price:{instrument}:latest")
    if cached:
        price_data = json.loads(cached)
        prices["broker_cache"] = PriceResponse(
            instrument=instrument, source="broker_cache",
            open=price_data.get("open"), high=price_data.get("high"),
            low=price_data.get("low"), close=price_data.get("close"),
            volume=price_data.get("volume"), last_price=price_data.get("close"),
            timestamp=price_data.get("fetched_at"),
        )

    return MultiSourcePriceResponse(instrument=instrument, prices=prices)


@router.get("/instruments")
async def list_instruments(_: CurrentUser) -> dict:
    """List all supported instruments across all data sources."""
    from app.data.nse_data import SUPPORTED_INSTRUMENTS
    instruments = {
        "nse_live": SUPPORTED_INSTRUMENTS,
        "kite": ["NIFTY", "BANKNIFTY", "SENSEX"],
        "delta": ["BTCUSDT", "ETHUSDT", "SOLUSDT"],
        "dhan": SUPPORTED_INSTRUMENTS,
    }
    return {"instruments": instruments}


@router.get("/options-chain/{underlying}")
async def get_options_chain(
    underlying: str,
    _: CurrentUser,
    redis: RedisClient,
) -> dict:
    """
    Get the options chain for an underlying instrument.
    Priority: Redis broker cache → NSE Live (jugaad-data) → Dhan → 404
    """
    # Try cached chain first (populated by data_worker)
    cache_key = f"options_chain:{underlying.upper()}"
    cached = await redis.get(cache_key)
    if cached:
        data = json.loads(cached)
        from app.engines.max_pain import calculate_max_pain
        chain = data.get("chain", [])
        max_pain = calculate_max_pain(chain) if chain else 0
        return {
            "underlying": underlying,
            "timestamp": data.get("timestamp"),
            "chain": chain,
            "max_pain_strike": max_pain,
            "source": "broker_cache",
        }

    # Fallback 1: Real option chain from NSE via jugaad-data
    try:
        from app.data.nse_data import get_option_chain
        oc = get_option_chain(underlying)
        if oc and oc.get("chain"):
            from app.engines.max_pain import calculate_max_pain
            chain = oc["chain"]
            # Build max_pain input
            strike_oi: dict[float, dict] = {}
            for item in chain:
                s = item["strike_price"]
                if s not in strike_oi:
                    strike_oi[s] = {"strike": s, "call_oi": 0, "put_oi": 0}
                if item["option_type"] == "CE":
                    strike_oi[s]["call_oi"] = item.get("oi", 0)
                else:
                    strike_oi[s]["put_oi"] = item.get("oi", 0)
            max_pain = calculate_max_pain(list(strike_oi.values())) if strike_oi else 0

            # Compute Greeks for each strike
            try:
                from app.engines.greeks_engine import compute_greeks, GreeksInput
                spot = oc.get("spot", 0)
                for item in chain:
                    if item.get("iv", 0) > 0 and spot > 0:
                        inp = GreeksInput(
                            option_type=item["option_type"],
                            spot=spot,
                            strike=item["strike_price"],
                            expiry_days=7,
                            iv=item["iv"] / 100 if item["iv"] > 1 else item["iv"],
                        )
                        g = compute_greeks(inp)
                        item["greeks"] = {
                            "delta": g.delta, "gamma": g.gamma,
                            "theta": g.theta, "vega": g.vega, "iv": g.iv,
                        }
            except Exception:
                pass  # Greeks computation is optional

            return {
                "underlying": underlying,
                "timestamp": oc.get("timestamp"),
                "chain": chain,
                "max_pain_strike": max_pain,
                "source": "nse_live",
            }
    except Exception as exc:
        logger.warning("NSE option chain fetch failed for %s: %s", underlying, exc)

    # Fallback 2: Dhan option chain (if configured)
    if settings.dhan_client_id and settings.dhan_access_token:
        try:
            from app.data.dhan_market_data import DhanMarketData
            dhan = DhanMarketData(settings.dhan_client_id, settings.dhan_access_token)
            expiries = await dhan.get_expiry_list(underlying)
            if expiries:
                oc = await dhan.get_option_chain(underlying, expiries[0])
                if oc and oc.get("chain"):
                    return {
                        "underlying": underlying,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "chain": oc["chain"],
                        "max_pain_strike": 0,
                        "source": "dhan",
                    }
        except Exception as exc:
            logger.warning("Dhan option chain fetch failed for %s: %s", underlying, exc)

    raise HTTPException(
        status_code=404,
        detail=f"No options chain data available for {underlying}. "
        f"Ensure NSE is accessible or configure Kite/Dhan API.",
    )


# ── Market Ticker ─────────────────────────────────────────────────────────────

TICKER_INSTRUMENTS = ["NIFTY", "BANKNIFTY", "SENSEX", "RELIANCE", "BTCUSDT"]


@router.get("/market-ticker")
async def get_market_ticker(
    _: CurrentUser,
    redis: RedisClient,
) -> dict:
    """
    Returns live market data for major indices/instruments with timestamps.
    Used for the scrolling ticker bar in the frontend.
    """
    cache_key = "market_ticker:latest"
    cached = await redis.get(cache_key)
    if cached:
        data = json.loads(cached)
        # Serve from cache if less than 60s old
        cached_at = datetime.fromisoformat(data["fetched_at"])
        age_seconds = (datetime.now(timezone.utc) - cached_at).total_seconds()
        if age_seconds < 60:
            return data

    # Fetch fresh prices
    tickers: list[dict[str, Any]] = []
    from app.data.nse_data import get_realtime_price as nse_get_price
    for inst in TICKER_INSTRUMENTS:
        try:
            price_data = nse_get_price(inst)
            if price_data and price_data.get("close"):
                current = price_data["close"]
                prev = price_data.get("prev_close", price_data.get("open", current))
                change = round(current - prev, 2)
                change_pct = round((change / prev) * 100, 2) if prev else 0
                tickers.append({
                    "instrument": inst,
                    "price": current,
                    "prev_close": prev,
                    "high": price_data.get("high"),
                    "low": price_data.get("low"),
                    "change": change,
                    "change_pct": change_pct,
                    "source": "nse_live",
                })
        except Exception as exc:
            logger.debug("Ticker fetch failed for %s: %s", inst, exc)

    now = datetime.now(timezone.utc)

    # Fetch India VIX and market breadth
    india_vix: float | None = None
    breadth: dict[str, Any] | None = None
    try:
        from app.data.nse_data import get_india_vix, get_market_breadth
        india_vix = get_india_vix()
        breadth = get_market_breadth()
    except Exception as exc:
        logger.debug("VIX/breadth fetch failed: %s", exc)

    # Persist VIX for strategy worker consumption
    if india_vix is not None:
        await redis.set("nse:india_vix", str(india_vix), ex=60)

    result = {
        "tickers": tickers,
        "india_vix": india_vix,
        "market_breadth": breadth,
        "fetched_at": now.isoformat(),
        "market_date": now.strftime("%a, %d %b %Y"),
        "market_time": now.strftime("%H:%M:%S UTC"),
    }

    # Cache for 60s
    await redis.set(cache_key, json.dumps(result), ex=60)
    return result


@router.get("/source-health")
async def get_source_health(_: CurrentUser) -> dict:
    """
    Returns health status of all configured data sources.
    Used by the DataSourceHealthBar component.
    """
    from app.data.source_manager import get_source_manager
    manager = get_source_manager()
    return {
        "sources": manager.get_health_status(),
        "active": manager.get_active_sources(),
    }


@router.get("/logs")
async def get_data_logs(
    _: CurrentUser,
    redis: RedisClient,
    instrument: str | None = Query(None),
    source: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
) -> dict:
    """
    Get recent data ingestion logs from Redis.
    Provides error context when data fetching fails.
    """
    log_key_pattern = "datalog:*"
    if instrument:
        log_key_pattern = f"datalog:*:{instrument}:*"

    # Scan for recent log entries
    logs: list[dict] = []
    cursor = 0
    while len(logs) < limit:
        cursor, keys = await redis.scan(cursor, match=log_key_pattern, count=100)
        for key in keys:
            raw = await redis.get(key)
            if raw:
                try:
                    entry = json.loads(raw)
                    if source and entry.get("source") != source:
                        continue
                    logs.append(entry)
                except json.JSONDecodeError:
                    continue
        if cursor == 0:
            break

    logs.sort(key=lambda x: x.get("timestamp", ""), reverse=True)
    return {"logs": logs[:limit], "count": len(logs[:limit])}
