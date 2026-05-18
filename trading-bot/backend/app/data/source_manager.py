"""
Smart Data Source Router — routes data requests to the best available source
with automatic failover and health monitoring.

Routing by instrument class:
  - NSE equity/index live: Dhan WebSocket → Kite WebSocket → jugaad-data polling
  - NSE options chain: Dhan API → jugaad-data → Kite
  - NSE historical: Dhan → jugaad-data
  - Crypto: Delta (sole source)
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Callable, Literal

logger = logging.getLogger(__name__)

SourceName = Literal["dhan", "kite", "nse_live", "delta"]


@dataclass
class SourceHealth:
    """Tracks health status and metrics for a single data source."""
    name: SourceName
    is_healthy: bool = True
    consecutive_failures: int = 0
    last_success: float = 0.0
    last_failure: float = 0.0
    last_error: str = ""
    total_requests: int = 0
    total_failures: int = 0

    # Source is unhealthy after 3 consecutive failures
    FAILURE_THRESHOLD: int = 3
    # Re-check unhealthy source after 60 seconds
    RECOVERY_INTERVAL: float = 60.0

    def record_success(self) -> None:
        self.is_healthy = True
        self.consecutive_failures = 0
        self.last_success = time.monotonic()
        self.total_requests += 1

    def record_failure(self, error: str) -> None:
        self.consecutive_failures += 1
        self.last_failure = time.monotonic()
        self.last_error = error
        self.total_requests += 1
        self.total_failures += 1
        if self.consecutive_failures >= self.FAILURE_THRESHOLD:
            self.is_healthy = False
            logger.warning(
                "Data source '%s' marked unhealthy after %d consecutive failures: %s",
                self.name, self.consecutive_failures, error,
            )

    def should_retry(self) -> bool:
        """Check if an unhealthy source should be retried (recovery window)."""
        if self.is_healthy:
            return True
        elapsed = time.monotonic() - self.last_failure
        return elapsed >= self.RECOVERY_INTERVAL

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "is_healthy": self.is_healthy,
            "consecutive_failures": self.consecutive_failures,
            "last_error": self.last_error,
            "total_requests": self.total_requests,
            "total_failures": self.total_failures,
            "uptime_pct": round(
                (1 - self.total_failures / max(self.total_requests, 1)) * 100, 1
            ),
        }


# Crypto symbols that route to Delta
_CRYPTO_KEYWORDS = ("BTC", "ETH", "SOL", "USDT", "USDC", "PERP", "LTC", "XRP", "DOGE", "ADA")


def _is_crypto(instrument: str) -> bool:
    upper = instrument.upper()
    return any(kw in upper for kw in _CRYPTO_KEYWORDS)


class DataSourceManager:
    """
    Routes data requests to the best available source with automatic failover.

    Usage:
        manager = DataSourceManager(settings)
        price = manager.get_realtime_price("NIFTY")
        chain = manager.get_option_chain("NIFTY")
        history = manager.get_historical_data("RELIANCE", from_date, to_date)
    """

    def __init__(self, settings: Any = None) -> None:
        self._settings = settings
        self._health: dict[SourceName, SourceHealth] = {
            "nse_live": SourceHealth(name="nse_live"),
            "dhan": SourceHealth(name="dhan"),
            "kite": SourceHealth(name="kite"),
            "delta": SourceHealth(name="delta"),
        }

        # Detect which sources are configured
        self._dhan_available = bool(
            settings and getattr(settings, "dhan_client_id", "") and getattr(settings, "dhan_access_token", "")
        )
        self._kite_available = bool(
            settings and getattr(settings, "kite_api_key", "")
        )
        self._delta_available = bool(
            settings and getattr(settings, "delta_api_key", "")
        )

    # ── Public API ────────────────────────────────────────────────────────────

    def get_realtime_price(self, instrument: str) -> dict[str, Any] | None:
        """
        Fetch real-time price with failover chain.
        NSE: Dhan → Kite → jugaad-data
        Crypto: Delta
        """
        if _is_crypto(instrument):
            return self._try_source("delta", self._delta_realtime, instrument)

        # NSE priority chain
        sources: list[tuple[SourceName, Callable]] = []
        if self._dhan_available:
            sources.append(("dhan", self._dhan_realtime))
        if self._kite_available:
            sources.append(("kite", self._kite_realtime))
        sources.append(("nse_live", self._nse_realtime))

        return self._try_chain(sources, instrument)

    def get_option_chain(self, underlying: str) -> dict[str, Any] | None:
        """
        Fetch option chain with failover.
        Priority: Dhan → jugaad-data → Kite
        """
        sources: list[tuple[SourceName, Callable]] = []
        if self._dhan_available:
            sources.append(("dhan", self._dhan_option_chain))
        sources.append(("nse_live", self._nse_option_chain))
        if self._kite_available:
            sources.append(("kite", self._kite_option_chain))

        return self._try_chain(sources, underlying)

    def get_historical_data(
        self,
        instrument: str,
        from_date: date | None = None,
        to_date: date | None = None,
        period: str = "1mo",
    ) -> list[dict[str, Any]]:
        """
        Fetch historical OHLCV with failover.
        Priority: Dhan → jugaad-data
        """
        sources: list[tuple[SourceName, Callable]] = []
        if self._dhan_available:
            sources.append(("dhan", lambda i: self._dhan_historical(i, from_date, to_date)))
        sources.append(("nse_live", lambda i: self._nse_historical(i, from_date, to_date, period)))

        result = self._try_chain(sources, instrument)
        return result if result else []

    def get_india_vix(self) -> float | None:
        """Fetch India VIX (NSE only)."""
        return self._try_source("nse_live", self._nse_india_vix)

    def get_market_breadth(self) -> dict[str, Any] | None:
        """Fetch market breadth (NSE only)."""
        return self._try_source("nse_live", self._nse_market_breadth)

    def get_health_status(self) -> list[dict[str, Any]]:
        """Return health status of all sources."""
        return [h.to_dict() for h in self._health.values()]

    def get_active_sources(self) -> list[str]:
        """Return names of healthy, available sources."""
        result = []
        if self._health["nse_live"].is_healthy:
            result.append("nse_live")
        if self._dhan_available and self._health["dhan"].is_healthy:
            result.append("dhan")
        if self._kite_available and self._health["kite"].is_healthy:
            result.append("kite")
        if self._delta_available and self._health["delta"].is_healthy:
            result.append("delta")
        return result

    # ── Failover logic ────────────────────────────────────────────────────────

    def _try_chain(
        self,
        sources: list[tuple[SourceName, Callable]],
        *args: Any,
    ) -> Any | None:
        """Try each source in priority order, skip unhealthy ones (unless recovery window)."""
        for name, func in sources:
            health = self._health[name]
            if not health.should_retry():
                continue
            result = self._try_source(name, func, *args)
            if result is not None:
                return result
        return None

    def _try_source(self, name: SourceName, func: Callable, *args: Any) -> Any | None:
        """Execute a source function with health tracking."""
        health = self._health[name]
        try:
            result = func(*args)
            if result is not None:
                health.record_success()
                return result
            health.record_failure("returned None")
            return None
        except Exception as exc:
            health.record_failure(str(exc))
            logger.error("Source '%s' failed: %s", name, exc)
            return None

    # ── NSE (jugaad-data) adapters ────────────────────────────────────────────

    @staticmethod
    def _nse_realtime(instrument: str) -> dict[str, Any] | None:
        from app.data.nse_data import get_realtime_price
        return get_realtime_price(instrument)

    @staticmethod
    def _nse_option_chain(underlying: str) -> dict[str, Any] | None:
        from app.data.nse_data import get_option_chain
        return get_option_chain(underlying)

    @staticmethod
    def _nse_historical(
        instrument: str,
        from_date: date | None,
        to_date: date | None,
        period: str = "1mo",
    ) -> list[dict[str, Any]] | None:
        from app.data.nse_data import get_historical_data
        result = get_historical_data(instrument, from_date, to_date, period)
        return result if result else None

    @staticmethod
    def _nse_india_vix(*_args: Any) -> float | None:
        from app.data.nse_data import get_india_vix
        return get_india_vix()

    @staticmethod
    def _nse_market_breadth(*_args: Any) -> dict[str, Any] | None:
        from app.data.nse_data import get_market_breadth
        return get_market_breadth()

    # ── Dhan adapters ─────────────────────────────────────────────────────────

    @staticmethod
    def _dhan_realtime(instrument: str) -> dict[str, Any] | None:
        try:
            from app.data.dhan_market_data import DhanMarketData
            dhan = DhanMarketData()
            return dhan.get_ltp(instrument)
        except Exception:
            return None

    @staticmethod
    def _dhan_option_chain(underlying: str) -> dict[str, Any] | None:
        try:
            from app.data.dhan_market_data import DhanMarketData
            dhan = DhanMarketData()
            return dhan.get_option_chain(underlying)
        except Exception:
            return None

    @staticmethod
    def _dhan_historical(
        instrument: str,
        from_date: date | None,
        to_date: date | None,
    ) -> list[dict[str, Any]] | None:
        try:
            from app.data.dhan_market_data import DhanMarketData
            dhan = DhanMarketData()
            return dhan.get_historical_daily(instrument, from_date, to_date)
        except Exception:
            return None

    # ── Kite adapters ─────────────────────────────────────────────────────────

    @staticmethod
    def _kite_realtime(instrument: str) -> dict[str, Any] | None:
        try:
            from app.brokers.kite_adapter import KiteAdapter
            kite = KiteAdapter()
            quotes = kite.get_quotes([instrument])
            return quotes.get(instrument) if quotes else None
        except Exception:
            return None

    @staticmethod
    def _kite_option_chain(underlying: str) -> dict[str, Any] | None:
        try:
            from app.brokers.kite_adapter import KiteAdapter
            kite = KiteAdapter()
            return kite.get_option_chain(underlying)
        except Exception:
            return None

    # ── Delta adapter ─────────────────────────────────────────────────────────

    @staticmethod
    def _delta_realtime(instrument: str) -> dict[str, Any] | None:
        try:
            from app.brokers.delta_adapter import DeltaAdapter
            delta = DeltaAdapter()
            return delta.get_ticker(instrument)
        except Exception:
            return None


# ── Module-level singleton ────────────────────────────────────────────────────
_manager: DataSourceManager | None = None


def get_source_manager(settings: Any = None) -> DataSourceManager:
    """Get or create the global DataSourceManager singleton."""
    global _manager
    if _manager is None:
        if settings is None:
            from app.core.config import get_settings
            settings = get_settings()
        _manager = DataSourceManager(settings)
    return _manager
