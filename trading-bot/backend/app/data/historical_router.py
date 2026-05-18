"""
Historical data router for backtesting.

Provides a unified interface to fetch historical OHLCV data with a fallback chain:
  1. jugaad-data (NSE — no auth required)
  2. Dhan (if DHAN_CLIENT_ID configured)

Used by the backtest and optimize endpoints in strategies.py.
"""
from __future__ import annotations

import logging
from typing import Any

import pandas as pd

logger = logging.getLogger(__name__)


def fetch_historical_ohlcv(
    instrument: str,
    period: str = "6mo",
    interval: str = "1d",
) -> pd.DataFrame:
    """
    Fetch historical OHLCV data using the best available source.

    Returns a DataFrame with columns: open, high, low, close, volume
    Raises ValueError if no source can provide data.
    """
    errors: list[str] = []

    # Source 1: jugaad-data (NSE — free, no auth)
    df = _try_jugaad_data(instrument, period, interval, errors)
    if df is not None and not df.empty:
        logger.info("Historical data for %s fetched from jugaad-data", instrument)
        return df

    # Source 2: Dhan (if configured)
    df = _try_dhan(instrument, period, interval, errors)
    if df is not None and not df.empty:
        logger.info("Historical data for %s fetched from Dhan", instrument)
        return df

    raise ValueError(
        f"No historical data available for '{instrument}' from any source. "
        f"Errors: {'; '.join(errors)}"
    )


def _try_jugaad_data(
    instrument: str, period: str, interval: str, errors: list[str]
) -> pd.DataFrame | None:
    """Attempt to fetch from jugaad-data (NSE adapter)."""
    try:
        from app.data.nse_data import get_historical_data as nse_historical

        data = nse_historical(instrument, period=period, interval=interval)
        if data is not None:
            if isinstance(data, pd.DataFrame) and not data.empty:
                return _normalize_columns(data)
            elif isinstance(data, list) and len(data) > 0:
                df = pd.DataFrame(data)
                return _normalize_columns(df)
    except ImportError:
        errors.append("jugaad-data adapter (nse_data) not available")
    except Exception as exc:
        errors.append(f"jugaad-data: {exc}")
    return None


def _try_dhan(
    instrument: str, period: str, interval: str, errors: list[str]
) -> pd.DataFrame | None:
    """Attempt to fetch from Dhan market data adapter."""
    try:
        from app.core.config import get_settings
        _settings = get_settings()
        if not (_settings.dhan_client_id and _settings.dhan_access_token):
            return None

        from app.data.dhan_market_data import get_historical_daily

        data = get_historical_daily(instrument, period=period)
        if data is not None:
            if isinstance(data, pd.DataFrame) and not data.empty:
                return _normalize_columns(data)
            elif isinstance(data, list) and len(data) > 0:
                df = pd.DataFrame(data)
                return _normalize_columns(df)
    except ImportError:
        errors.append("Dhan adapter not available")
    except Exception as exc:
        errors.append(f"Dhan: {exc}")
    return None


def _normalize_columns(df: pd.DataFrame) -> pd.DataFrame:
    """Normalize column names to lowercase ohlcv standard."""
    col_map = {
        "Open": "open", "High": "high", "Low": "low",
        "Close": "close", "Volume": "volume",
        "OPEN": "open", "HIGH": "high", "LOW": "low",
        "CLOSE": "close", "VOLUME": "volume",
    }
    df = df.rename(columns={k: v for k, v in col_map.items() if k in df.columns})

    required = {"open", "high", "low", "close", "volume"}
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Data source returned DataFrame missing columns: {missing}")

    return df[["open", "high", "low", "close", "volume"]]
