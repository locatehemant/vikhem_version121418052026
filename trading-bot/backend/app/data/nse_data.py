"""
NSE market data adapter using jugaad-data.

Primary data source for Indian equities and indices.
No API key required — fetches directly from NSE website.

Usage:
  - Real-time quotes via NSELive
  - Historical OHLCV via stock_df / index_df
  - Option chains via NSELive.index_option_chain
  - Derivatives history via derivatives_df
"""
from __future__ import annotations

import logging
import time
from datetime import date, datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

try:
    from jugaad_data.nse import NSELive, stock_df, index_df
except ImportError:
    NSELive = None  # type: ignore[assignment,misc]
    stock_df = None  # type: ignore[assignment]
    index_df = None  # type: ignore[assignment]

try:
    from jugaad_data.nse import derivatives_df
except ImportError:
    derivatives_df = None  # type: ignore[assignment]


# ── Symbol mapping ────────────────────────────────────────────────────────────
# Maps internal instrument names to NSE names for different API calls
_INDEX_MAP: dict[str, str] = {
    "NIFTY": "NIFTY 50",
    "BANKNIFTY": "NIFTY BANK",
    "NIFTYIT": "NIFTY IT",
    "FINNIFTY": "NIFTY FIN SERVICE",
    "SENSEX": "SENSEX",
}

_OPTION_CHAIN_MAP: dict[str, str] = {
    "NIFTY": "NIFTY",
    "BANKNIFTY": "BANKNIFTY",
    "FINNIFTY": "FINNIFTY",
}

# In-memory cache with TTL
_cache: dict[str, tuple[float, Any]] = {}
_LIVE_TTL = 5       # 5 seconds for live data
_HIST_TTL = 86400   # 24 hours for historical data

# Rate limiting — 1 request per second to avoid NSE blocks
_last_request_time: float = 0.0
_MIN_INTERVAL = 1.0


def _rate_limit() -> None:
    """Enforce minimum interval between NSE requests."""
    global _last_request_time
    elapsed = time.monotonic() - _last_request_time
    if elapsed < _MIN_INTERVAL:
        time.sleep(_MIN_INTERVAL - elapsed)
    _last_request_time = time.monotonic()


def _cache_get(key: str) -> Any | None:
    entry = _cache.get(key)
    if entry is None:
        return None
    expiry, data = entry
    if time.time() > expiry:
        del _cache[key]
        return None
    return data


def _cache_set(key: str, data: Any, ttl: int = _LIVE_TTL) -> None:
    _cache[key] = (time.time() + ttl, data)


def _resolve_index(instrument: str) -> str | None:
    """Return NSE index name if instrument is an index, else None."""
    return _INDEX_MAP.get(instrument.upper())


def get_realtime_price(instrument: str) -> dict[str, Any] | None:
    """
    Fetch real-time price for an instrument from NSE.

    For indices: uses NSELive.live_index()
    For stocks: uses NSELive.stock_quote()
    """
    if NSELive is None:
        logger.error("jugaad-data not installed")
        return None

    cache_key = f"nse:rt:{instrument}"
    cached = _cache_get(cache_key)
    if cached is not None:
        cached["from_cache"] = True
        return cached

    try:
        _rate_limit()
        n = NSELive()
        upper = instrument.upper()
        index_name = _resolve_index(upper)

        if index_name:
            data = n.live_index(index_name)
            if not data or "data" not in data:
                return None
            # Find the main index row
            for row in data["data"]:
                if row.get("index") == index_name:
                    result = {
                        "instrument": instrument,
                        "open": float(row.get("open", 0)),
                        "high": float(row.get("high", 0)),
                        "low": float(row.get("low", 0)),
                        "close": float(row.get("last", 0)),
                        "prev_close": float(row.get("previousClose", 0)),
                        "volume": 0,
                        "last_price": float(row.get("last", 0)),
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "source": "nse_live",
                    }
                    _cache_set(cache_key, result)
                    return result
            return None
        else:
            data = n.stock_quote(upper)
            if not data or "priceInfo" not in data:
                return None
            pi = data["priceInfo"]
            result = {
                "instrument": instrument,
                "open": float(pi.get("open", 0)),
                "high": float(pi.get("intraDayHighLow", {}).get("max", 0)),
                "low": float(pi.get("intraDayHighLow", {}).get("min", 0)),
                "close": float(pi.get("lastPrice", 0)),
                "prev_close": float(pi.get("previousClose", 0)),
                "volume": int(data.get("securityWiseDP", {}).get("quantityTraded", 0)),
                "last_price": float(pi.get("lastPrice", 0)),
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "source": "nse_live",
            }
            _cache_set(cache_key, result)
            return result

    except Exception as exc:
        logger.error("NSE realtime price fetch failed for %s: %s", instrument, exc)
        return None


def get_historical_data(
    instrument: str,
    from_date: date | None = None,
    to_date: date | None = None,
    period: str = "1mo",
) -> list[dict[str, Any]]:
    """
    Fetch historical OHLCV data from NSE via jugaad-data.

    For indices: uses index_df()
    For stocks: uses stock_df()
    """
    if stock_df is None or index_df is None:
        logger.error("jugaad-data not installed")
        return []

    # Resolve date range from period if not explicitly given
    if to_date is None:
        to_date = date.today()
    if from_date is None:
        period_days = {
            "1d": 1, "5d": 5, "1mo": 30, "3mo": 90,
            "6mo": 180, "1y": 365, "2y": 730, "5y": 1825,
        }
        from_date = to_date - timedelta(days=period_days.get(period, 30))

    cache_key = f"nse:hist:{instrument}:{from_date}:{to_date}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        _rate_limit()
        upper = instrument.upper()
        index_name = _resolve_index(upper)

        if index_name:
            df = index_df(symbol=index_name, from_date=from_date, to_date=to_date)
        else:
            df = stock_df(symbol=upper, from_date=from_date, to_date=to_date)

        if df is None or df.empty:
            logger.warning("NSE returned empty history for %s", instrument)
            return []

        bars = []
        for _, row in df.iterrows():
            bars.append({
                "datetime": row.get("Date", row.name).isoformat()
                if hasattr(row.get("Date", row.name), "isoformat")
                else str(row.get("Date", row.name)),
                "open": float(row.get("Open", 0)),
                "high": float(row.get("High", 0)),
                "low": float(row.get("Low", 0)),
                "close": float(row.get("Close", 0)),
                "volume": int(row.get("Volume", 0)),
                "source": "nse_live",
            })

        _cache_set(cache_key, bars, ttl=_HIST_TTL)
        return bars

    except Exception as exc:
        logger.error("NSE historical fetch failed for %s: %s", instrument, exc)
        return []


def get_option_chain(underlying: str) -> dict[str, Any] | None:
    """
    Fetch live option chain from NSE for an underlying index.
    Returns raw chain data with OI, IV, LTP, Greeks placeholders.
    """
    if NSELive is None:
        logger.error("jugaad-data not installed")
        return None

    cache_key = f"nse:oc:{underlying}"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        _rate_limit()
        nse_symbol = _OPTION_CHAIN_MAP.get(underlying.upper(), underlying.upper())
        n = NSELive()
        data = n.index_option_chain(nse_symbol)

        if not data or "records" not in data:
            return None

        records = data["records"]
        spot = records.get("underlyingValue", 0)
        chain = []

        for rec in records.get("data", []):
            strike = rec.get("strikePrice", 0)
            # CE side
            ce = rec.get("CE")
            if ce:
                chain.append({
                    "strike_price": strike,
                    "option_type": "CE",
                    "underlying_price": spot,
                    "ltp": ce.get("lastPrice", 0),
                    "oi": ce.get("openInterest", 0),
                    "volume": ce.get("totalTradedVolume", 0),
                    "iv": ce.get("impliedVolatility", 0),
                    "change_oi": ce.get("changeinOpenInterest", 0),
                    "bid": ce.get("bidprice", 0),
                    "ask": ce.get("askPrice", 0),
                })
            # PE side
            pe = rec.get("PE")
            if pe:
                chain.append({
                    "strike_price": strike,
                    "option_type": "PE",
                    "underlying_price": spot,
                    "ltp": pe.get("lastPrice", 0),
                    "oi": pe.get("openInterest", 0),
                    "volume": pe.get("totalTradedVolume", 0),
                    "iv": pe.get("impliedVolatility", 0),
                    "change_oi": pe.get("changeinOpenInterest", 0),
                    "bid": pe.get("bidprice", 0),
                    "ask": pe.get("askPrice", 0),
                })

        result = {
            "underlying": underlying,
            "spot": spot,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "chain": chain,
        }
        _cache_set(cache_key, result)
        return result

    except Exception as exc:
        logger.error("NSE option chain fetch failed for %s: %s", underlying, exc)
        return None


def get_fno_data(symbol: str) -> dict[str, Any] | None:
    """Fetch F&O quote data for a stock/index."""
    if NSELive is None:
        return None

    try:
        _rate_limit()
        n = NSELive()
        return n.stock_quote_fno(symbol.upper())
    except Exception as exc:
        logger.error("NSE FnO fetch failed for %s: %s", symbol, exc)
        return None


def get_india_vix() -> float | None:
    """Fetch the current India VIX value."""
    if NSELive is None:
        return None

    cache_key = "nse:indiavix"
    cached = _cache_get(cache_key)
    if cached is not None:
        return cached

    try:
        _rate_limit()
        n = NSELive()
        data = n.live_index("INDIA VIX")
        if data and "data" in data:
            for row in data["data"]:
                if row.get("index") == "INDIA VIX":
                    vix = float(row.get("last", 0))
                    _cache_set(cache_key, vix, ttl=30)
                    return vix
    except Exception as exc:
        logger.error("India VIX fetch failed: %s", exc)
    return None


def get_market_breadth() -> dict[str, Any] | None:
    """Fetch market breadth (advance/decline) from NIFTY 50."""
    if NSELive is None:
        return None

    try:
        _rate_limit()
        n = NSELive()
        data = n.live_index("NIFTY 50")
        if data and "advance" in data:
            return {
                "advances": data["advance"].get("advances", 0),
                "declines": data["advance"].get("declines", 0),
                "unchanged": data["advance"].get("unchanged", 0),
            }
    except Exception as exc:
        logger.error("Market breadth fetch failed: %s", exc)
    return None


def get_derivatives_history(
    symbol: str,
    from_date: date,
    to_date: date,
    expiry_date: date,
    instrument_type: str = "OPTIDX",
    strike_price: float | None = None,
    option_type: str | None = None,
) -> list[dict[str, Any]]:
    """
    Fetch derivatives historical data from NSE via jugaad-data.
    """
    if derivatives_df is None:
        logger.error("jugaad-data derivatives module not available")
        return []

    try:
        _rate_limit()
        kwargs: dict[str, Any] = {
            "symbol": symbol.upper(),
            "from_date": from_date,
            "to_date": to_date,
            "expiry_date": expiry_date,
            "instrument_type": instrument_type,
        }
        if strike_price is not None:
            kwargs["strike_price"] = strike_price
        if option_type is not None:
            kwargs["option_type"] = option_type

        df = derivatives_df(**kwargs)
        if df is None or df.empty:
            return []

        return df.to_dict("records")

    except Exception as exc:
        logger.error("NSE derivatives history fetch failed for %s: %s", symbol, exc)
        return []


# Supported instruments for the UI
SUPPORTED_INSTRUMENTS = [
    "NIFTY", "BANKNIFTY", "FINNIFTY",
    "RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK",
    "SBIN", "TATAMOTORS", "ITC", "SENSEX",
]
