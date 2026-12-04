import os, time, hmac, hashlib, sqlite3, asyncio
from urllib.parse import urlencode
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field
from strategy import completed_candle_closes, ema
from trade_ledger import connect as connect_ledger, LedgerError
from binance_reconcile import ingest_my_trades

MODE = os.getenv("TRADING_MODE", "testnet").lower()
SYMBOL = os.getenv("SYMBOL", "BTCUSDT").upper()
AUTO_TRADE = os.getenv("AUTO_TRADE", "false").lower() == "true"
LIVE_ENABLED = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"
# Hard safety interlock: live order execution stays blocked until the full risk engine is implemented and reviewed.
LIVE_EXECUTION_APPROVED = False
ORDER_SIZE = float(os.getenv("QUOTE_ORDER_SIZE", "15"))
MAX_DAILY_LOSS = float(os.getenv("MAX_DAILY_LOSS", "5"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
BASE_URL = "https://testnet.binance.vision" if MODE == "testnet" else "https://api.binance.com"
API_KEY = os.getenv("BINANCE_API_KEY", "")
API_SECRET = os.getenv("BINANCE_API_SECRET", "")
DB = os.getenv("DATABASE_PATH", "bot.db")

def db():
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, detail TEXT)")
    con.commit()
    return con

def log(kind, detail):
    with db() as con:
        con.execute("INSERT INTO events(ts,kind,detail) VALUES(?,?,?)", (int(time.time()), kind, str(detail)[:1000]))
        con.commit()

def require_admin(token):
    if not ADMIN_TOKEN or not hmac.compare_digest(token or "", ADMIN_TOKEN):
        raise HTTPException(401, "Unauthorized")

def signed_params(params):
    query = urlencode(params)
    signature = hmac.new(API_SECRET.encode(), query.encode(), hashlib.sha256).hexdigest()
    return query + "&signature=" + signature

async def exchange(method, path, params=None, signed=False):
    params = dict(params or {})
    headers = {}
    if API_KEY:
        headers["X-MBX-APIKEY"] = API_KEY
    if signed:
        if not API_KEY or not API_SECRET:
            raise HTTPException(503, "Binance API credentials are not configured")
        params["timestamp"] = int(time.time() * 1000)
        params["recvWindow"] = 5000
        url = BASE_URL + path + "?" + signed_params(params)
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, url, headers=headers)
    else:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.request(method, BASE_URL + path, params=params, headers=headers)
    if response.is_error:
        log("exchange_error", response.text)
        raise HTTPException(response.status_code, response.text[:500])
    return response.json()

async def market_snapshot():
    ticker, candles = await asyncio.gather(
        exchange("GET", "/api/v3/ticker/price", {"symbol": SYMBOL}),
        exchange("GET", "/api/v3/klines", {"symbol": SYMBOL, "interval": "5m", "limit": 30})
    )
    closes, last_closed_at = completed_candle_closes(candles, int(time.time() * 1000))
    if len(closes) < 22:
        raise HTTPException(503, "Not enough completed candles for indicators")
    return {"symbol": SYMBOL, "price": float(ticker["price"]), "ema9": ema(closes[-9:], 9),
            "ema21": ema(closes[-21:], 21), "candle_close_ms": last_closed_at}


async def trading_loop():
    # Intentionally observation-only until a strategy and risk profile are explicitly configured.
    while True:
        try:
            snap = await market_snapshot()
            log("market", snap)
        except Exception as exc:
            log("loop_error", repr(exc))
        await asyncio.sleep(60)

@asynccontextmanager
async def lifespan(app):
    task = asyncio.create_task(trading_loop())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

app = FastAPI(title="Binance Spot Bot API", version="1.0.0", lifespan=lifespan)

@app.get("/")
async def home():
    return RedirectResponse(url="/docs", status_code=302)

class OrderRequest(BaseModel):
    side: str
    quote_order_qty: float = Field(gt=5, le=100)

@app.get("/health")
async def health():
    return {"ok": True, "service": "binance-spot-bot"}

@app.get("/status")
async def status():
    return {"mode": MODE, "symbol": SYMBOL, "auto_trade": AUTO_TRADE,
            "live_trading_enabled": LIVE_ENABLED and LIVE_EXECUTION_APPROVED,
            "live_execution_approved": LIVE_EXECUTION_APPROVED,
            "order_size_limit_usdt": ORDER_SIZE,
            "daily_loss_limit_usdt": MAX_DAILY_LOSS,
            "note": "Live execution is hard-disabled pending complete risk controls and review."}

@app.get("/market")
async def market():
    return await market_snapshot()

@app.get("/account")
async def account(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    if MODE == "live" and not LIVE_ENABLED:
        raise HTTPException(403, "Live account access is disabled until explicitly enabled in server settings")
    return await exchange("GET", "/api/v3/account", signed=True)

@app.post("/orders/market")
async def market_order(order: OrderRequest, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    raise HTTPException(403, "All order execution is disabled until order-intent, balance, exchange-filter, and reconciliation guards are integrated and reviewed")
    if order.side.upper() not in ("BUY", "SELL"):
        raise HTTPException(400, "side must be BUY or SELL")
    if order.quote_order_qty > ORDER_SIZE:
        raise HTTPException(400, "Order exceeds configured QUOTE_ORDER_SIZE")
    if MODE != "testnet" and (not LIVE_ENABLED or not LIVE_EXECUTION_APPROVED):
        raise HTTPException(403, "Live order execution is hard-disabled until all safety controls are implemented and reviewed")
    if not API_KEY or not API_SECRET:
        raise HTTPException(503, "Binance API credentials are not configured")
    result = await exchange("POST", "/api/v3/order", {
        "symbol": SYMBOL, "side": order.side.upper(), "type": "MARKET",
        "quoteOrderQty": f"{order.quote_order_qty:.8f}"
    }, signed=True)
    log("order", result)
    return result


@app.post("/reconcile")
async def reconcile_trades(from_id: int = Query(default=0, ge=0),
                           x_admin_token: str = Header(default="")):
    """Read-only import of one page of Binance Spot fills; never places orders."""
    require_admin(x_admin_token)
    if not API_KEY or not API_SECRET:
        raise HTTPException(503, "Binance API credentials are not configured")
    info = await exchange("GET", "/api/v3/exchangeInfo", {"symbol": SYMBOL})
    symbols = info.get("symbols", [])
    match = next((item for item in symbols if item.get("symbol") == SYMBOL), None)
    if not match:
        raise HTTPException(404, "Configured symbol is not available in this Binance environment")
    trades = await exchange("GET", "/api/v3/myTrades",
                            {"symbol": SYMBOL, "fromId": from_id, "limit": 1000},
                            signed=True)
    ledger = connect_ledger(DB)
    try:
        result = ingest_my_trades(
            ledger, symbol=SYMBOL, base_asset=match["baseAsset"],
            quote_asset=match["quoteAsset"], trades=trades)
    except LedgerError as exc:
        log("reconciliation_blocked", str(exc))
        raise HTTPException(409, str(exc))
    finally:
        ledger.close()
    result.update({"symbol": SYMBOL, "read_only": True,
                   "complete": len(trades) < 1000,
                   "note": "If complete is false, call again with next_from_id. Unsupported fee assets block reconciliation."})
    log("reconciliation_page", result)
    return result

@app.get("/events")
async def events(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute("SELECT ts,kind,detail FROM events ORDER BY id DESC LIMIT 100").fetchall()
    return [{"timestamp": r[0], "type": r[1], "detail": r[2]} for r in rows]
