import os, time, hmac, hashlib, sqlite3, asyncio
from urllib.parse import urlencode
from contextlib import asynccontextmanager
import httpx
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

MODE = os.getenv("TRADING_MODE", "testnet").lower()
SYMBOL = os.getenv("SYMBOL", "BTCUSDT").upper()
AUTO_TRADE = os.getenv("AUTO_TRADE", "false").lower() == "true"
LIVE_ENABLED = os.getenv("LIVE_TRADING_ENABLED", "false").lower() == "true"
ORDER_SIZE = float(os.getenv("QUOTE_ORDER_SIZE", "15"))
MAX_DAILY_LOSS = float(os.getenv("MAX_DAILY_LOSS", "5"))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
BASE_URL = "https://testnet.binance.vision" if MODE == "testnet" else "https://api.binance.com"
API_KEY = os.getenv("BINANCE_API_KEY", "")
API_SECRET = os.getenv("BINANCE_API_SECRET", "")
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()
DB = os.getenv("DATABASE_PATH", "bot.db")
USE_POSTGRES = bool(DATABASE_URL)
if USE_POSTGRES:
    import psycopg
    from psycopg.rows import tuple_row

def db():
    if USE_POSTGRES:
        con = psycopg.connect(DATABASE_URL, connect_timeout=10, row_factory=tuple_row)
        con.execute("CREATE TABLE IF NOT EXISTS events (id BIGSERIAL PRIMARY KEY, ts BIGINT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)")
        con.commit()
        return con
    con = sqlite3.connect(DB)
    con.execute("CREATE TABLE IF NOT EXISTS events (id INTEGER PRIMARY KEY, ts INTEGER, kind TEXT, detail TEXT)")
    con.commit()
    return con

def log(kind, detail):
    with db() as con:
        if USE_POSTGRES:
            con.execute("INSERT INTO events(ts,kind,detail) VALUES(%s,%s,%s)", (int(time.time()), kind, str(detail)[:1000]))
        else:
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
    closes = [float(c[4]) for c in candles]
    def ema(values, period):
        alpha = 2 / (period + 1)
        result = values[0]
        for value in values[1:]:
            result = alpha * value + (1 - alpha) * result
        return result
    return {"symbol": SYMBOL, "price": float(ticker["price"]), "ema9": ema(closes[-9:], 9),
            "ema21": ema(closes[-21:], 21), "candle_close_ms": candles[-1][6]}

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
            "live_trading_enabled": LIVE_ENABLED, "order_size_limit_usdt": ORDER_SIZE,
            "daily_loss_limit_usdt": MAX_DAILY_LOSS,
            "database_backend": "postgresql" if USE_POSTGRES else "sqlite",
            "database_configured": USE_POSTGRES,
            "note": "Observation-only until strategy approval."}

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
    if order.side.upper() not in ("BUY", "SELL"):
        raise HTTPException(400, "side must be BUY or SELL")
    if order.quote_order_qty > ORDER_SIZE:
        raise HTTPException(400, "Order exceeds configured QUOTE_ORDER_SIZE")
    if MODE != "testnet" and not LIVE_ENABLED:
        raise HTTPException(403, "Live trading is disabled")
    if not API_KEY or not API_SECRET:
        raise HTTPException(503, "Binance API credentials are not configured")
    result = await exchange("POST", "/api/v3/order", {
        "symbol": SYMBOL, "side": order.side.upper(), "type": "MARKET",
        "quoteOrderQty": f"{order.quote_order_qty:.8f}"
    }, signed=True)
    log("order", result)
    return result

@app.get("/events")
async def events(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute("SELECT ts,kind,detail FROM events ORDER BY id DESC LIMIT 100").fetchall()
    return [{"timestamp": r[0], "type": r[1], "detail": r[2]} for r in rows]
