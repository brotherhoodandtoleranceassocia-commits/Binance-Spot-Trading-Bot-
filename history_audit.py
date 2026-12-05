"""Read-only validation and retrieval for paginated Binance Spot trade history.

The fetcher accepts an injected read-only page function. It performs no direct
HTTP, database writes, booking, or exchange order actions. Exhausting
pagination from fromId=0 is not proof of lifetime retention or account-wide
coverage.
"""

import inspect


class HistoryAuditError(ValueError):
    """Raised when paginated trade-history evidence is malformed or incomplete."""


def _trade_id(value):
    if isinstance(value, bool):
        raise HistoryAuditError("invalid trade id")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise HistoryAuditError("invalid trade id")
    if str(parsed) != str(value) or parsed < 0:
        raise HistoryAuditError("invalid trade id")
    return parsed


async def fetch_symbol_trade_history(
    fetch_page, *, symbol, from_id=0, page_limit=1000, max_pages=1000
):
    """Fetch all pages from a caller-provided read-only myTrades function.

    fetch_page receives (symbol, from_id, limit) and must return one decoded
    Binance response page. The caller owns transport/authentication. No writes
    or order endpoints are called here.
    """
    market = str(symbol or "").strip().upper()
    if not market:
        raise HistoryAuditError("symbol is required")
    if isinstance(page_limit, bool) or not isinstance(page_limit, int) or not 1 <= page_limit <= 1000:
        raise HistoryAuditError("page limit must be between 1 and 1000")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise HistoryAuditError("max pages must be positive")
    cursor = _trade_id(from_id)
    pages = []
    for _ in range(max_pages):
        response = fetch_page(market, cursor, page_limit)
        if inspect.isawaitable(response):
            response = await response
        if not isinstance(response, list) or len(response) > page_limit:
            raise HistoryAuditError("invalid exchange trade history response")
        pages.append({"from_id": cursor, "trades": response})
        if len(response) < page_limit:
            break
        last_id = _trade_id(response[-1].get("id") if isinstance(response[-1], dict) else None)
        cursor = last_id + 1
    else:
        raise HistoryAuditError("trade history page safety limit reached before exhaustion")

    report = audit_symbol_trade_pages(
        pages, symbol=market, requested_from_id=from_id,
        page_limit=page_limit, max_pages=max_pages,
    )
    report["query_started_at_from_id"] = _trade_id(from_id)
    report["lifetime_coverage_proven"] = False
    report["account_history_complete"] = False
    report["writes_performed"] = False
    return report


def audit_symbol_trade_pages(
    pages, *, symbol, requested_from_id, page_limit=1000,
    known_oldest_trade_id=None, max_pages=1000,
):
    """Validate one symbol's myTrades pages and report conservative coverage.

    Each page is {"from_id": cursor_used_for_request, "trades": [...]}. Binance
    treats fromId as inclusive, so the next cursor is last_trade_id + 1.
    Trade IDs must increase, but need not be contiguous. A full page requires
    another request; an empty page may terminate only after a full page.
    """
    market = str(symbol or "").strip().upper()
    if not market:
        raise HistoryAuditError("symbol is required")
    if isinstance(page_limit, bool) or not isinstance(page_limit, int) or not 1 <= page_limit <= 1000:
        raise HistoryAuditError("page limit must be between 1 and 1000")
    if isinstance(max_pages, bool) or not isinstance(max_pages, int) or max_pages < 1:
        raise HistoryAuditError("max pages must be positive")
    start = _trade_id(requested_from_id)
    oldest = None if known_oldest_trade_id is None else _trade_id(known_oldest_trade_id)
    if oldest is not None and start > oldest:
        raise HistoryAuditError("requested cursor starts after the independently known oldest trade")

    if not isinstance(pages, list) or not pages:
        raise HistoryAuditError("trade history pages are required")
    if len(pages) > max_pages:
        raise HistoryAuditError("trade history page safety limit exceeded")

    seen = set()
    rows_seen = 0
    cursor = start
    previous_id = None
    exhausted = False
    nonempty_pages = 0

    for index, page in enumerate(pages):
        if exhausted or not isinstance(page, dict):
            raise HistoryAuditError("unexpected page after history exhaustion")
        if _trade_id(page.get("from_id")) != cursor:
            raise HistoryAuditError("page request cursor does not match expected cursor")
        rows = page.get("trades")
        if not isinstance(rows, list) or len(rows) > page_limit:
            raise HistoryAuditError("invalid trade history page")
        if not rows:
            if index == 0 or previous_id is None or len(pages[index - 1]["trades"]) != page_limit:
                raise HistoryAuditError("empty page is not a valid terminal page")
            exhausted = True
            continue

        nonempty_pages += 1
        page_last = None
        for row in rows:
            if not isinstance(row, dict):
                raise HistoryAuditError("invalid trade row")
            row_symbol = str(row.get("symbol", "")).upper()
            if row_symbol != market:
                raise HistoryAuditError("trade row symbol does not match requested symbol")
            trade_id = _trade_id(row.get("id"))
            if trade_id < cursor:
                raise HistoryAuditError("trade id precedes requested cursor")
            if trade_id in seen:
                raise HistoryAuditError("duplicate trade id across pages")
            if page_last is not None and trade_id <= page_last:
                raise HistoryAuditError("trade ids are not strictly increasing")
            if previous_id is not None and trade_id <= previous_id:
                raise HistoryAuditError("page does not advance beyond previous page")
            seen.add(trade_id)
            page_last = trade_id
            rows_seen += 1

        previous_id = page_last
        if len(rows) < page_limit:
            exhausted = True
        else:
            cursor = page_last + 1

    if not exhausted:
        raise HistoryAuditError("trade history pagination did not reach a terminal page")

    start_verified = oldest is not None and start <= oldest
    return {
        "symbol": market,
        "requested_from_id": start,
        "known_oldest_trade_id": oldest,
        "page_count": len(pages),
        "nonempty_page_count": nonempty_pages,
        "trade_count": rows_seen,
        "last_trade_id": previous_id,
        "pagination_exhausted": True,
        "start_coverage_verified": start_verified,
        "symbol_history_complete": bool(start_verified and exhausted),
        "account_history_complete": False,
        "order_execution_ready": False,
        "writes_performed": False,
    }
