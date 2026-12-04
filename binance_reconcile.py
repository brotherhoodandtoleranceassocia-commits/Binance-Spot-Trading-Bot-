"""Read-only ingestion of Binance Spot myTrades rows into the FIFO ledger."""
from trade_ledger import LedgerError, record_fill


def ingest_my_trades(con, *, symbol, base_asset, quote_asset, trades):
    """Idempotently ingest one Binance myTrades page.

    Returns a cursor for the next page. A full page is not proof of completion.
    """
    symbol = str(symbol).upper()
    base_asset = str(base_asset).upper()
    quote_asset = str(quote_asset).upper()
    if not symbol or not base_asset or not quote_asset or base_asset == quote_asset:
        raise LedgerError("Invalid exchange symbol metadata")
    if not isinstance(trades, list):
        raise LedgerError("Binance myTrades response must be a list")

    inserted = 0
    duplicates = 0
    ids = []
    for item in trades:
        if not isinstance(item, dict):
            raise LedgerError("Malformed Binance trade row")
        try:
            trade_id = int(item["id"])
            order_id = int(item["orderId"])
            is_buyer = item["isBuyer"]
            if not isinstance(is_buyer, bool):
                raise ValueError("isBuyer must be boolean")
            result = record_fill(
                con,
                symbol=symbol,
                trade_id=str(trade_id),
                order_id=str(order_id),
                side="BUY" if is_buyer else "SELL",
                qty=item["qty"],
                quote_qty=item["quoteQty"],
                commission=item["commission"],
                commission_asset=item["commissionAsset"],
                quote_asset=quote_asset,
                fill_time_ms=item["time"],
            )
        except LedgerError:
            raise
        except (KeyError, TypeError, ValueError, OverflowError) as exc:
            raise LedgerError("Malformed Binance trade row") from exc
        if result["inserted"]:
            inserted += 1
        else:
            duplicates += 1
        ids.append(trade_id)

    last_id = max(ids) if ids else None
    return {
        "received": len(trades),
        "inserted": inserted,
        "duplicates": duplicates,
        "next_from_id": last_id + 1 if last_id is not None else None,
        "page_may_be_incomplete": len(trades) == 1000,
    }
