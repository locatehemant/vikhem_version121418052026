"""
Dhan market data service — LTP, quotes, option chains, historical data.

Feature-gated: only activates when DHAN_CLIENT_ID + DHAN_ACCESS_TOKEN are set.
Uses dhanhq SDK methods: ticker_data, quote_data, option_chain, historical_daily_data, etc.
"""
from __future__ import annotations

import asyncio
import logging
from datetime import date
from typing import Any

logger = logging.getLogger(__name__)

try:
    from dhanhq import dhanhq as DhanHQ
except ImportError:
    DhanHQ = None  # type: ignore[assignment,misc]

# Dhan exchange segment constants
NSE_EQ = "NSE_EQ"
NSE_FNO = "NSE_FNO"

# Common security IDs (same as dhan_adapter.py)
_SECURITY_MAP: dict[str, tuple[str, str]] = {
    "NIFTY": ("26000", NSE_FNO),
    "BANKNIFTY": ("26009", NSE_FNO),
    "RELIANCE": ("2885", NSE_EQ),
    "TCS": ("11536", NSE_EQ),
    "INFY": ("1594", NSE_EQ),
    "HDFCBANK": ("1333", NSE_EQ),
    "ICICIBANK": ("4963", NSE_EQ),
    "SBIN": ("3045", NSE_EQ),
}


class DhanMarketData:
    """Dhan market data service using dhanhq SDK."""

    def __init__(self, client_id: str, access_token: str) -> None:
        if DhanHQ is None:
            raise ImportError("dhanhq package not installed. Run: pip install dhanhq")
        self._client = DhanHQ(client_id, access_token)

    def _resolve(self, instrument: str) -> tuple[str, str]:
        return _SECURITY_MAP.get(instrument.upper(), (instrument, NSE_EQ))

    async def get_ltp(self, instruments: list[str]) -> dict[str, float]:
        """Get last traded prices for multiple instruments."""
        # Build request in Dhan format: {exchange_segment: security_id}
        request_map: dict[str, str] = {}
        inst_lookup: dict[str, str] = {}
        for inst in instruments:
            sec_id, exchange = self._resolve(inst)
            request_map[exchange] = sec_id
            inst_lookup[sec_id] = inst

        resp = await asyncio.to_thread(self._client.ticker_data, request_map)
        result: dict[str, float] = {}
        for item in resp.get("data", []):
            sec_id = str(item.get("securityId", ""))
            if sec_id in inst_lookup:
                result[inst_lookup[sec_id]] = float(item.get("lastPrice", 0))
        return result

    async def get_quote(self, instruments: list[str]) -> dict[str, dict[str, Any]]:
        """Get full quote data (OHLC, OI, depth) for instruments."""
        request_map: dict[str, str] = {}
        inst_lookup: dict[str, str] = {}
        for inst in instruments:
            sec_id, exchange = self._resolve(inst)
            request_map[exchange] = sec_id
            inst_lookup[sec_id] = inst

        resp = await asyncio.to_thread(self._client.quote_data, request_map)
        result: dict[str, dict[str, Any]] = {}
        for item in resp.get("data", []):
            sec_id = str(item.get("securityId", ""))
            if sec_id in inst_lookup:
                result[inst_lookup[sec_id]] = {
                    "open": float(item.get("openPrice", 0)),
                    "high": float(item.get("highPrice", 0)),
                    "low": float(item.get("lowPrice", 0)),
                    "close": float(item.get("lastPrice", 0)),
                    "volume": int(item.get("volume", 0)),
                    "oi": int(item.get("openInterest", 0)),
                }
        return result

    async def get_option_chain(
        self, underlying: str, expiry: str
    ) -> dict[str, Any] | None:
        """
        Fetch option chain from Dhan.

        Args:
            underlying: e.g. "NIFTY", "BANKNIFTY"
            expiry: e.g. "2024-01-25"
        """
        sec_id, exchange = self._resolve(underlying)
        resp = await asyncio.to_thread(
            self._client.option_chain, under_security_id=sec_id, expiry=expiry
        )
        if not resp or resp.get("status") != "success":
            return None

        chain = []
        for item in resp.get("data", []):
            chain.append({
                "strike_price": float(item.get("strikePrice", 0)),
                "option_type": item.get("optionType", ""),
                "ltp": float(item.get("lastPrice", 0)),
                "oi": int(item.get("openInterest", 0)),
                "volume": int(item.get("volume", 0)),
                "iv": float(item.get("impliedVolatility", 0)),
                "security_id": item.get("securityId", ""),
            })
        return {"underlying": underlying, "expiry": expiry, "chain": chain}

    async def get_expiry_list(self, underlying: str) -> list[str]:
        """Get list of available expiry dates for an underlying."""
        sec_id, _ = self._resolve(underlying)
        resp = await asyncio.to_thread(self._client.expiry_list, under_security_id=sec_id)
        return resp.get("data", [])

    async def get_historical_daily(
        self, instrument: str, from_date: date, to_date: date
    ) -> list[dict[str, Any]]:
        """Fetch daily historical OHLCV candles."""
        sec_id, exchange = self._resolve(instrument)
        resp = await asyncio.to_thread(
            self._client.historical_daily_data,
            security_id=sec_id,
            exchange_segment=exchange,
            from_date=from_date.isoformat(),
            to_date=to_date.isoformat(),
        )
        bars = []
        for item in resp.get("data", []):
            bars.append({
                "datetime": item.get("start_Time", ""),
                "open": float(item.get("open", 0)),
                "high": float(item.get("high", 0)),
                "low": float(item.get("low", 0)),
                "close": float(item.get("close", 0)),
                "volume": int(item.get("volume", 0)),
                "source": "dhan",
            })
        return bars

    async def get_intraday(
        self, instrument: str, from_date: date, to_date: date
    ) -> list[dict[str, Any]]:
        """Fetch intraday minute candles."""
        sec_id, exchange = self._resolve(instrument)
        resp = await asyncio.to_thread(
            self._client.intraday_minute_data,
            security_id=sec_id,
            exchange_segment=exchange,
            from_date=from_date.isoformat(),
            to_date=to_date.isoformat(),
        )
        bars = []
        for item in resp.get("data", []):
            bars.append({
                "datetime": item.get("start_Time", ""),
                "open": float(item.get("open", 0)),
                "high": float(item.get("high", 0)),
                "low": float(item.get("low", 0)),
                "close": float(item.get("close", 0)),
                "volume": int(item.get("volume", 0)),
                "source": "dhan",
            })
        return bars
