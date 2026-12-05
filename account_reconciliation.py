"""Read-only account snapshot reconciliation; never submits exchange orders."""
from decimal import Decimal, InvalidOperation


class AccountReconciliationError(ValueError):
    pass


def _amount(value, field):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise AccountReconciliationError(f"invalid {field}") from exc
    if not number.is_finite() or number < 0:
        raise AccountReconciliationError(f"invalid {field}")
    return number


def build_account_snapshot_report(
    *, balances, open_orders, local_positions, market_assets, unresolved_intents
):
    """Compare a complete Spot account balance/open-order snapshot to local positions.

    This is intentionally a snapshot check, not proof of complete historical
    trade/deposit/withdrawal reconciliation. Unknown nonzero assets remain
    explicitly unclassified and the result can never authorize execution.
    """
    if not isinstance(balances, list) or not isinstance(open_orders, list):
        raise AccountReconciliationError("account balances and open orders must be lists")
    if not isinstance(local_positions, list) or not isinstance(market_assets, dict):
        raise AccountReconciliationError("local positions and market asset map are required")
    if not isinstance(unresolved_intents, list):
        raise AccountReconciliationError("unresolved intent list is required")

    balance_map = {}
    for row in balances:
        if not isinstance(row, dict) or not row.get("asset"):
            raise AccountReconciliationError("invalid balance row")
        asset = str(row["asset"]).upper()
        if asset in balance_map:
            raise AccountReconciliationError("duplicate asset balance")
        free = _amount(row.get("free", "0"), "free balance")
        locked = _amount(row.get("locked", "0"), "locked balance")
        balance_map[asset] = {"free": free, "locked": locked, "total": free + locked}

    expected_by_asset = {}
    tracked_symbols = []
    for row in local_positions:
        if not isinstance(row, dict) or not row.get("symbol"):
            raise AccountReconciliationError("invalid local position")
        symbol = str(row["symbol"]).upper()
        assets = market_assets.get(symbol)
        if not isinstance(assets, dict) or not assets.get("baseAsset"):
            raise AccountReconciliationError(f"market assets missing for {symbol}")
        base = str(assets["baseAsset"]).upper()
        qty = _amount(row.get("qty"), "local position quantity")
        expected_by_asset[base] = expected_by_asset.get(base, Decimal("0")) + qty
        tracked_symbols.append(symbol)

    discrepancies = []
    for asset, expected in expected_by_asset.items():
        actual = balance_map.get(asset, {}).get("total", Decimal("0"))
        if actual != expected:
            discrepancies.append({
                "asset": asset, "local_tracked": str(expected),
                "exchange_total": str(actual), "difference": str(actual - expected),
            })

    known_assets = set(expected_by_asset)
    for assets in market_assets.values():
        known_assets.add(str(assets.get("quoteAsset", "")).upper())
    unclassified = [
        {"asset": asset, "free": str(item["free"]), "locked": str(item["locked"])}
        for asset, item in sorted(balance_map.items())
        if item["total"] > 0 and asset not in known_assets
    ]

    blockers = []
    if open_orders:
        blockers.append("open exchange orders require explicit reconciliation")
    if unresolved_intents:
        blockers.append("unresolved local order intents remain")
    if discrepancies:
        blockers.append("exchange balances differ from locally tracked base inventory")
    if unclassified:
        blockers.append("nonzero assets are not classified by the bot ledger")
    blockers.append("complete historical trades, deposits, withdrawals, and all-symbol coverage are not proven by this snapshot")

    return {
        "snapshot_only": True,
        "complete": False,
        "order_execution_ready": False,
        "tracked_symbols": sorted(set(tracked_symbols)),
        "nonzero_exchange_assets": [
            {"asset": asset, "free": str(item["free"]), "locked": str(item["locked"]),
             "total": str(item["total"])}
            for asset, item in sorted(balance_map.items()) if item["total"] > 0
        ],
        "open_order_count": len(open_orders),
        "unresolved_intent_count": len(unresolved_intents),
        "balance_discrepancies": discrepancies,
        "unclassified_assets": unclassified,
        "blockers": blockers,
    }
