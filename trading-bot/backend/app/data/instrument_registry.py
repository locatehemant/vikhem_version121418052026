"""
Instrument registry — master list of tradeable symbols with metadata.

Used by:
  - GET /api/instruments/ (full list)
  - GET /api/instruments/search?q=... (substring match)
  - Strategy engine (instrument resolution)
"""
from __future__ import annotations

from typing import Literal

InstrumentType = Literal["index", "equity", "crypto", "commodity", "currency"]

INSTRUMENT_REGISTRY: list[dict[str, str]] = [
    # ── NSE Indices ───────────────────────────────────────────────────────────
    {"symbol": "NIFTY", "name": "Nifty 50 Index", "exchange": "NSE", "type": "index"},
    {"symbol": "BANKNIFTY", "name": "Bank Nifty Index", "exchange": "NSE", "type": "index"},
    {"symbol": "FINNIFTY", "name": "Nifty Financial Services", "exchange": "NSE", "type": "index"},
    {"symbol": "MIDCPNIFTY", "name": "Nifty Midcap Select", "exchange": "NSE", "type": "index"},
    {"symbol": "NIFTYNXT50", "name": "Nifty Next 50", "exchange": "NSE", "type": "index"},
    # ── BSE Indices ───────────────────────────────────────────────────────────
    {"symbol": "SENSEX", "name": "S&P BSE Sensex", "exchange": "BSE", "type": "index"},
    {"symbol": "BANKEX", "name": "S&P BSE Bankex", "exchange": "BSE", "type": "index"},
    # ── NSE Equities (Large Cap) ──────────────────────────────────────────────
    {"symbol": "RELIANCE", "name": "Reliance Industries", "exchange": "NSE", "type": "equity"},
    {"symbol": "TCS", "name": "Tata Consultancy Services", "exchange": "NSE", "type": "equity"},
    {"symbol": "HDFCBANK", "name": "HDFC Bank", "exchange": "NSE", "type": "equity"},
    {"symbol": "INFY", "name": "Infosys", "exchange": "NSE", "type": "equity"},
    {"symbol": "ICICIBANK", "name": "ICICI Bank", "exchange": "NSE", "type": "equity"},
    {"symbol": "HINDUNILVR", "name": "Hindustan Unilever", "exchange": "NSE", "type": "equity"},
    {"symbol": "ITC", "name": "ITC Limited", "exchange": "NSE", "type": "equity"},
    {"symbol": "SBIN", "name": "State Bank of India", "exchange": "NSE", "type": "equity"},
    {"symbol": "BHARTIARTL", "name": "Bharti Airtel", "exchange": "NSE", "type": "equity"},
    {"symbol": "KOTAKBANK", "name": "Kotak Mahindra Bank", "exchange": "NSE", "type": "equity"},
    {"symbol": "LT", "name": "Larsen & Toubro", "exchange": "NSE", "type": "equity"},
    {"symbol": "AXISBANK", "name": "Axis Bank", "exchange": "NSE", "type": "equity"},
    {"symbol": "TATAMOTORS", "name": "Tata Motors", "exchange": "NSE", "type": "equity"},
    {"symbol": "MARUTI", "name": "Maruti Suzuki", "exchange": "NSE", "type": "equity"},
    {"symbol": "SUNPHARMA", "name": "Sun Pharmaceutical", "exchange": "NSE", "type": "equity"},
    {"symbol": "TITAN", "name": "Titan Company", "exchange": "NSE", "type": "equity"},
    {"symbol": "BAJFINANCE", "name": "Bajaj Finance", "exchange": "NSE", "type": "equity"},
    {"symbol": "WIPRO", "name": "Wipro", "exchange": "NSE", "type": "equity"},
    {"symbol": "HCLTECH", "name": "HCL Technologies", "exchange": "NSE", "type": "equity"},
    {"symbol": "ASIANPAINT", "name": "Asian Paints", "exchange": "NSE", "type": "equity"},
    {"symbol": "ADANIENT", "name": "Adani Enterprises", "exchange": "NSE", "type": "equity"},
    {"symbol": "ADANIPORTS", "name": "Adani Ports", "exchange": "NSE", "type": "equity"},
    {"symbol": "POWERGRID", "name": "Power Grid Corporation", "exchange": "NSE", "type": "equity"},
    {"symbol": "NTPC", "name": "NTPC Limited", "exchange": "NSE", "type": "equity"},
    {"symbol": "TATASTEEL", "name": "Tata Steel", "exchange": "NSE", "type": "equity"},
    {"symbol": "ONGC", "name": "Oil & Natural Gas Corporation", "exchange": "NSE", "type": "equity"},
    {"symbol": "COALINDIA", "name": "Coal India", "exchange": "NSE", "type": "equity"},
    {"symbol": "BAJAJFINSV", "name": "Bajaj Finserv", "exchange": "NSE", "type": "equity"},
    {"symbol": "JSWSTEEL", "name": "JSW Steel", "exchange": "NSE", "type": "equity"},
    {"symbol": "TECHM", "name": "Tech Mahindra", "exchange": "NSE", "type": "equity"},
    {"symbol": "HDFCLIFE", "name": "HDFC Life Insurance", "exchange": "NSE", "type": "equity"},
    {"symbol": "ULTRACEMCO", "name": "UltraTech Cement", "exchange": "NSE", "type": "equity"},
    {"symbol": "NESTLEIND", "name": "Nestle India", "exchange": "NSE", "type": "equity"},
    {"symbol": "DIVISLAB", "name": "Divi's Laboratories", "exchange": "NSE", "type": "equity"},
    {"symbol": "DRREDDY", "name": "Dr. Reddy's Laboratories", "exchange": "NSE", "type": "equity"},
    {"symbol": "CIPLA", "name": "Cipla", "exchange": "NSE", "type": "equity"},
    {"symbol": "EICHERMOT", "name": "Eicher Motors", "exchange": "NSE", "type": "equity"},
    {"symbol": "APOLLOHOSP", "name": "Apollo Hospitals", "exchange": "NSE", "type": "equity"},
    {"symbol": "SBILIFE", "name": "SBI Life Insurance", "exchange": "NSE", "type": "equity"},
    {"symbol": "GRASIM", "name": "Grasim Industries", "exchange": "NSE", "type": "equity"},
    {"symbol": "INDUSINDBK", "name": "IndusInd Bank", "exchange": "NSE", "type": "equity"},
    {"symbol": "M&M", "name": "Mahindra & Mahindra", "exchange": "NSE", "type": "equity"},
    {"symbol": "TATACONSUM", "name": "Tata Consumer Products", "exchange": "NSE", "type": "equity"},
    # ── Crypto (Delta Exchange) ───────────────────────────────────────────────
    {"symbol": "BTCUSDT", "name": "Bitcoin / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "ETHUSDT", "name": "Ethereum / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "SOLUSDT", "name": "Solana / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "XRPUSDT", "name": "XRP / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "DOGEUSDT", "name": "Dogecoin / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "ADAUSDT", "name": "Cardano / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "LTCUSDT", "name": "Litecoin / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "AVAXUSDT", "name": "Avalanche / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "MATICUSDT", "name": "Polygon / USDT", "exchange": "Crypto", "type": "crypto"},
    {"symbol": "DOTUSDT", "name": "Polkadot / USDT", "exchange": "Crypto", "type": "crypto"},
    # ── Commodities ───────────────────────────────────────────────────────────
    {"symbol": "GOLDM", "name": "Gold Mini", "exchange": "MCX", "type": "commodity"},
    {"symbol": "SILVERM", "name": "Silver Mini", "exchange": "MCX", "type": "commodity"},
    {"symbol": "CRUDEOIL", "name": "Crude Oil", "exchange": "MCX", "type": "commodity"},
    {"symbol": "NATURALGAS", "name": "Natural Gas", "exchange": "MCX", "type": "commodity"},
    {"symbol": "COPPER", "name": "Copper", "exchange": "MCX", "type": "commodity"},
]


def search_instruments(
    query: str = "",
    instrument_type: str | None = None,
    exchange: str | None = None,
    limit: int = 20,
) -> list[dict[str, str]]:
    """Search instruments by substring match on symbol or name."""
    results = INSTRUMENT_REGISTRY

    if instrument_type:
        results = [i for i in results if i["type"] == instrument_type]

    if exchange:
        results = [i for i in results if i["exchange"].lower() == exchange.lower()]

    if query:
        q = query.lower()
        results = [
            i for i in results
            if q in i["symbol"].lower() or q in i["name"].lower()
        ]

    return results[:limit]


def get_all_instruments() -> list[dict[str, str]]:
    """Return the full instrument registry."""
    return INSTRUMENT_REGISTRY


def validate_instruments(symbols: list[str]) -> list[str]:
    """Validate that all symbols exist in the registry. Returns list of invalid symbols."""
    valid_symbols = {i["symbol"] for i in INSTRUMENT_REGISTRY}
    return [s for s in symbols if s not in valid_symbols]
