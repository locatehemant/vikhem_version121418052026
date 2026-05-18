"""
Dhan broker adapter — order execution via dhanhq SDK.

Feature-gated: only activates when DHAN_CLIENT_ID + DHAN_ACCESS_TOKEN are set.
See: https://dhanhq.co/docs/v2/
"""
from __future__ import annotations

import asyncio
import logging
from typing import Literal

from app.brokers.base import BrokerAdapter, OrderResult
from app.core.config import get_settings

logger = logging.getLogger(__name__)

try:
    from dhanhq import dhanhq as DhanHQ
except ImportError:
    DhanHQ = None  # type: ignore[assignment,misc]

# Dhan exchange segment constants
NSE_EQ = "NSE_EQ"
NSE_FNO = "NSE_FNO"
BSE_EQ = "BSE_EQ"

# Map internal instrument names → Dhan security IDs (common ones)
# In production, load from dhan.fetch_security_list("compact")
_SECURITY_MAP: dict[str, tuple[str, str]] = {
    # (security_id, exchange_segment)
    "NIFTY": ("26000", NSE_FNO),
    "BANKNIFTY": ("26009", NSE_FNO),
    "RELIANCE": ("2885", NSE_EQ),
    "TCS": ("11536", NSE_EQ),
    "INFY": ("1594", NSE_EQ),
    "HDFCBANK": ("1333", NSE_EQ),
    "ICICIBANK": ("4963", NSE_EQ),
    "SBIN": ("3045", NSE_EQ),
    "TATAMOTORS": ("3456", NSE_EQ),
    "ITC": ("1660", NSE_EQ),
}


def _resolve_security(instrument: str) -> tuple[str, str]:
    """Resolve internal instrument name to (security_id, exchange_segment)."""
    return _SECURITY_MAP.get(instrument.upper(), (instrument, NSE_EQ))


class DhanAdapter(BrokerAdapter):
    """
    Wraps dhanhq SDK for order placement and position management.
    Requires DHAN_CLIENT_ID and DHAN_ACCESS_TOKEN environment variables.
    """

    def __init__(self) -> None:
        if DhanHQ is None:
            raise ImportError("dhanhq package not installed. Run: pip install dhanhq")
        settings = get_settings()
        self._client = DhanHQ(settings.dhan_client_id, settings.dhan_access_token)
        logger.info("Dhan adapter initialized")

    async def place_market_order(
        self, instrument: str, direction: Literal["buy", "sell"], quantity: int
    ) -> OrderResult:
        sec_id, exchange = _resolve_security(instrument)
        txn = self._client.BUY if direction == "buy" else self._client.SELL

        resp = await asyncio.to_thread(
            self._client.place_order,
            security_id=sec_id,
            exchange_segment=exchange,
            transaction_type=txn,
            quantity=quantity,
            order_type=self._client.MARKET,
            product_type=self._client.INTRA,
            price=0,
        )

        order_id = resp.get("data", {}).get("orderId", "")
        status = "placed" if resp.get("status") == "success" else "rejected"
        return OrderResult(
            order_id=str(order_id),
            status=status,
            instrument=instrument,
            quantity=quantity,
            message=resp.get("remarks", ""),
        )

    async def place_limit_order(
        self, instrument: str, direction: Literal["buy", "sell"],
        quantity: int, limit_price: float
    ) -> OrderResult:
        sec_id, exchange = _resolve_security(instrument)
        txn = self._client.BUY if direction == "buy" else self._client.SELL

        resp = await asyncio.to_thread(
            self._client.place_order,
            security_id=sec_id,
            exchange_segment=exchange,
            transaction_type=txn,
            quantity=quantity,
            order_type=self._client.LIMIT,
            product_type=self._client.INTRA,
            price=limit_price,
        )

        order_id = resp.get("data", {}).get("orderId", "")
        status = "placed" if resp.get("status") == "success" else "rejected"
        return OrderResult(
            order_id=str(order_id),
            status=status,
            instrument=instrument,
            quantity=quantity,
            message=resp.get("remarks", ""),
        )

    async def place_sl_order(
        self, instrument: str, direction: Literal["buy", "sell"],
        quantity: int, trigger_price: float, limit_price: float
    ) -> OrderResult:
        sec_id, exchange = _resolve_security(instrument)
        txn = self._client.BUY if direction == "buy" else self._client.SELL

        resp = await asyncio.to_thread(
            self._client.place_order,
            security_id=sec_id,
            exchange_segment=exchange,
            transaction_type=txn,
            quantity=quantity,
            order_type=self._client.SL,
            product_type=self._client.INTRA,
            price=limit_price,
            trigger_price=trigger_price,
        )

        order_id = resp.get("data", {}).get("orderId", "")
        status = "placed" if resp.get("status") == "success" else "rejected"
        return OrderResult(
            order_id=str(order_id),
            status=status,
            instrument=instrument,
            quantity=quantity,
            message=resp.get("remarks", ""),
        )

    async def cancel_order(self, order_id: str) -> bool:
        resp = await asyncio.to_thread(self._client.cancel_order, order_id=order_id)
        return resp.get("status") == "success"

    async def cancel_all_orders(self) -> int:
        orders = await asyncio.to_thread(self._client.get_order_list)
        cancelled = 0
        for order in orders.get("data", []):
            oid = order.get("orderId")
            if oid and order.get("orderStatus") in ("PENDING", "OPEN"):
                ok = await self.cancel_order(str(oid))
                if ok:
                    cancelled += 1
        return cancelled

    async def exit_all_positions(self) -> int:
        positions = await self.get_positions()
        closed = 0
        for pos in positions:
            qty = abs(pos.get("netQty", 0))
            if qty > 0:
                direction: Literal["buy", "sell"] = "sell" if pos.get("netQty", 0) > 0 else "buy"
                await self.place_market_order(pos["tradingSymbol"], direction, qty)
                closed += 1
        return closed

    async def cancel_orders_for_instrument(self, instrument: str) -> int:
        sec_id, _ = _resolve_security(instrument)
        orders = await asyncio.to_thread(self._client.get_order_list)
        cancelled = 0
        for order in orders.get("data", []):
            if str(order.get("securityId")) == sec_id and order.get("orderStatus") in ("PENDING", "OPEN"):
                ok = await self.cancel_order(str(order["orderId"]))
                if ok:
                    cancelled += 1
        return cancelled

    async def exit_position_for_instrument(self, instrument: str) -> int:
        positions = await self.get_positions()
        sec_id, _ = _resolve_security(instrument)
        closed = 0
        for pos in positions:
            if str(pos.get("securityId")) == sec_id:
                qty = abs(pos.get("netQty", 0))
                if qty > 0:
                    direction: Literal["buy", "sell"] = "sell" if pos.get("netQty", 0) > 0 else "buy"
                    await self.place_market_order(instrument, direction, qty)
                    closed += 1
        return closed

    async def exit_trade(self, trade_id: str, instrument: str) -> bool:
        # Dhan doesn't have direct trade-level exit; use order cancellation
        return await self.cancel_order(trade_id)

    async def get_positions(self) -> list[dict]:
        resp = await asyncio.to_thread(self._client.get_positions)
        return resp.get("data", [])

    async def get_account_balance(self) -> dict:
        resp = await asyncio.to_thread(self._client.get_fund_limits)
        data = resp.get("data", {})
        return {
            "available_balance": float(data.get("availabelBalance", 0)),
            "used_margin": float(data.get("utilizedAmount", 0)),
            "total_balance": float(data.get("sodLimit", 0)),
        }
