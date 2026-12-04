from dataclasses import dataclass
from typing import Any
import ccxt
from config import settings

@dataclass
class AccountSnapshot:
    symbol: str
    base_asset: str
    quote_asset: str
    base_free: float
    base_used: float
    quote_free: float
    quote_used: float
    open_orders: list[dict[str, Any]]

def create_readonly_exchange():
    """Create a signed Spot client for read-only endpoints; never submits orders."""
    if not settings.binance_api_key or not settings.binance_api_secret:
        raise RuntimeError("Read-only reconciliation requires local Binance API credentials.")
    return ccxt.binance({
        "apiKey": settings.binance_api_key,
        "secret": settings.binance_api_secret,
        "enableRateLimit": True,
        "options": {"defaultType": "spot"},
    })

def reconcile_account(exchange, symbol: str) -> AccountSnapshot:
    """Read pair balances and open orders from Binance; this function is read-only."""
    markets = exchange.load_markets()
    if symbol not in markets:
        raise ValueError(f"Unknown Binance Spot symbol: {symbol}")
    market = markets[symbol]
    base, quote = market["base"], market["quote"]
    balance = exchange.fetch_balance()
    open_orders = exchange.fetch_open_orders(symbol)
    free, used = balance.get("free", {}), balance.get("used", {})
    normalized_orders = []
    for order in open_orders:
        normalized_orders.append({
            "id": str(order.get("id", "")),
            "side": str(order.get("side", "")),
            "type": str(order.get("type", "")),
            "status": str(order.get("status", "")),
            "amount": float(order.get("amount") or 0),
            "filled": float(order.get("filled") or 0),
            "remaining": float(order.get("remaining") or 0),
            "price": float(order.get("price") or 0),
        })
    return AccountSnapshot(
        symbol=symbol,
        base_asset=base,
        quote_asset=quote,
        base_free=float(free.get(base) or 0),
        base_used=float(used.get(base) or 0),
        quote_free=float(free.get(quote) or 0),
        quote_used=float(used.get(quote) or 0),
        open_orders=normalized_orders,
    )

def main():
    exchange = create_readonly_exchange()
    snapshot = reconcile_account(exchange, settings.symbol)
    print(f"Symbol: {snapshot.symbol}")
    print(f"{snapshot.base_asset}: free={snapshot.base_free} locked={snapshot.base_used}")
    print(f"{snapshot.quote_asset}: free={snapshot.quote_free} locked={snapshot.quote_used}")
    print(f"Open orders: {len(snapshot.open_orders)}")
    for order in snapshot.open_orders:
        print(order)

if __name__ == "__main__":
    main()
