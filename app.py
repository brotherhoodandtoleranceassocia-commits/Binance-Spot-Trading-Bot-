import os, time, hmac, hashlib, sqlite3, asyncio
from datetime import datetime, timezone
from decimal import Decimal, ROUND_DOWN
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
# Fail-closed master switch: must be explicitly set to false to permit any order.
TRADING_KILL_SWITCH = os.getenv("TRADING_KILL_SWITCH", "true").lower() != "false"
ORDER_SIZE = Decimal(os.getenv("QUOTE_ORDER_SIZE", "15"))
MAX_DAILY_LOSS = Decimal(os.getenv("MAX_DAILY_LOSS", "5"))
STOP_LOSS_PCT = Decimal(os.getenv("STOP_LOSS_PCT", "1.0"))
TAKE_PROFIT_PCT = Decimal(os.getenv("TAKE_PROFIT_PCT", "2.0"))
POLL_SECONDS = max(15, int(os.getenv("POLL_SECONDS", "60")))
MAX_CANDLE_AGE_SECONDS = max(300, int(os.getenv("MAX_CANDLE_AGE_SECONDS", "600")))
ADMIN_TOKEN = os.getenv("ADMIN_TOKEN", "")
API_KEY = os.getenv("BINANCE_API_KEY", "")
API_SECRET = os.getenv("BINANCE_API_SECRET", "")
DB = os.getenv("DATABASE_PATH", "bot.db")
BASE_URL = "https://testnet.binance.vision" if MODE == "testnet" else "https://api.binance.com"
trade_lock = asyncio.Lock()

if MODE not in ("testnet", "live"):
    raise RuntimeError("TRADING_MODE must be testnet or live")
if ORDER_SIZE <= 0 or MAX_DAILY_LOSS <= 0:
    raise RuntimeError("Order size and daily loss limit must be positive")
if STOP_LOSS_PCT <= 0 or TAKE_PROFIT_PCT <= 0:
    raise RuntimeError("Stop loss and take profit percentages must be positive")

# Render's free filesystem is ephemeral. Refuse automated execution unless
# durable storage is mounted at /var/data.
if AUTO_TRADE and not DB.startswith("/var/data/"):
    raise RuntimeError("AUTO_TRADE requires persistent storage under /var/data")

def db():
    con = sqlite3.connect(DB, timeout=20)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("""CREATE TABLE IF NOT EXISTS events (
        id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL)""")
    con.execute("""CREATE TABLE IF NOT EXISTS position (
        symbol TEXT PRIMARY KEY, qty TEXT NOT NULL, entry_price TEXT NOT NULL,
        opened_at INTEGER NOT NULL, entry_order_id TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS trades (
        id INTEGER PRIMARY KEY, ts INTEGER NOT NULL, symbol TEXT NOT NULL,
        side TEXT NOT NULL, qty TEXT NOT NULL, price TEXT NOT NULL,
        realized_pnl TEXT NOT NULL, reason TEXT NOT NULL, order_id TEXT)""")
    con.execute("""CREATE TABLE IF NOT EXISTS bot_state (
        key TEXT PRIMARY KEY, value TEXT NOT NULL)""")
    con.commit()
    return con

def log(kind, detail):
    with db() as con:
        con.execute("INSERT INTO events(ts,kind,detail) VALUES(?,?,?)",
                    (int(time.time()), kind, str(detail)[:1000]))
        con.commit()

def state_get(key, default=""):
    with db() as con:
        row = con.execute("SELECT value FROM bot_state WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

def state_set(key, value):
    with db() as con:
        con.execute("INSERT INTO bot_state(key,value) VALUES(?,?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                    (key, str(value)))
        con.commit()

def get_position():
    with db() as con:
        row = con.execute("SELECT * FROM position WHERE symbol=?", (SYMBOL,)).fetchone()
        return dict(row) if row else None

def require_admin(token):
    if not ADMIN_TOKEN or not hmac.compare_digest(token or "", ADMIN_TOKEN):
        raise HTTPException(401, "Unauthorized")

def signed_query(params):
    query = urlencode(params)
    signature = hmac.new(API_SECRET.encode(), query.encode(), hashlib.sha256).hexdigest()
    return query + "&signature=" + signature

async def exchange(method, path, params=None, signed=False):
    params = dict(params or {})
    headers = {"X-MBX-APIKEY": API_KEY} if API_KEY else {}
    url = BASE_URL + path
    if signed:
        if not API_KEY or not API_SECRET:
            raise HTTPException(503, "Binance API credentials are not configured")
        params["timestamp"] = int(time.time() * 1000)
        params["recvWindow"] = 5000
        url += "?" + signed_query(params)
        request_params = None
    else:
        request_params = params
    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.request(method, url, params=request_params, headers=headers)
    if response.is_error:
        log("exchange_error", response.text)
        raise HTTPException(response.status_code, response.text[:500])
    return response.json()

def daily_loss_limit_reached(pnl, limit):
    return Decimal(str(pnl)) <= -Decimal(str(limit))

def candle_is_fresh(close_ms, now_ms, max_age_seconds=MAX_CANDLE_AGE_SECONDS):
    age_ms = int(now_ms) - int(close_ms)
    return 0 <= age_ms <= int(max_age_seconds) * 1000

def ema(values, period):
    alpha = 2 / (period + 1)
    result = float(values[0])
    for value in values[1:]:
        result = alpha * float(value) + (1 - alpha) * result
    return result

async def market_snapshot():
    ticker, candles = await asyncio.gather(
        exchange("GET", "/api/v3/ticker/price", {"symbol": SYMBOL}),
        exchange("GET", "/api/v3/klines", {"symbol": SYMBOL, "interval": "5m", "limit": 100})
    )
    now_ms = int(time.time() * 1000)
    closed = [c for c in candles if int(c[6]) < now_ms]
    if len(closed) < 25:
        raise HTTPException(503, "Not enough closed candles for strategy")
    if not candle_is_fresh(closed[-1][6], now_ms):
        raise HTTPException(503, "Market candles are stale; trading decision blocked")
    closes = [float(c[4]) for c in closed]
    fast_now, slow_now = ema(closes, 9), ema(closes, 21)
    fast_prev, slow_prev = ema(closes[:-1], 9), ema(closes[:-1], 21)
    signal = "BUY" if fast_prev <= slow_prev and fast_now > slow_now else (
        "SELL" if fast_prev >= slow_prev and fast_now < slow_now else "HOLD")
    return {
        "symbol": SYMBOL, "price": float(ticker["price"]),
        "ema9": fast_now, "ema21": slow_now, "previous_ema9": fast_prev,
        "previous_ema21": slow_prev, "signal": signal,
        "candle_close_ms": int(closed[-1][6])
    }

def daily_realized_pnl():
    with db() as con:
        rows = con.execute("SELECT realized_pnl FROM trades WHERE ts >= ?",
                           (int(datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0).timestamp()),)).fetchall()
    return sum((Decimal(r["realized_pnl"]) for r in rows), Decimal("0"))

async def symbol_filters():
    info = await exchange("GET", "/api/v3/exchangeInfo", {"symbol": SYMBOL})
    item = info["symbols"][0]
    filters = {f["filterType"]: f for f in item["filters"]}
    # MARKET_LOT_SIZE is the relevant filter for market orders when present.
    lot = filters.get("MARKET_LOT_SIZE") or filters.get("LOT_SIZE")
    step = Decimal(lot["stepSize"]) if lot else Decimal("0.000001")
    min_qty = Decimal(lot["minQty"]) if lot else Decimal("0")
    notional_filter = filters.get("NOTIONAL") or filters.get("MIN_NOTIONAL") or {}
    min_notional = Decimal(str(notional_filter.get("minNotional", "0")))
    return step, min_qty, min_notional

def floor_step(value, step):
    step = Decimal(step)
    if step <= 0:
        raise ValueError("step size must be positive")
    return (Decimal(value) / step).to_integral_value(rounding=ROUND_DOWN) * step

def buy_size_is_valid(quote_amount, price, step, min_qty, min_notional):
    quote_amount = Decimal(str(quote_amount))
    price = Decimal(str(price))
    estimated_qty = floor_step(quote_amount / price, step)
    return quote_amount >= Decimal(str(min_notional)) and estimated_qty >= Decimal(str(min_qty))

async def place_buy(price, reason):
    if TRADING_KILL_SWITCH:
        return {"blocked": "master kill switch is enabled"}
    if MODE == "live" and not LIVE_ENABLED:
        return {"blocked": "live trading is disabled"}
    if get_position():
        return {"skipped": "position already open"}
    if daily_loss_limit_reached(daily_realized_pnl(), MAX_DAILY_LOSS):
        log("risk_block", "Daily loss limit reached; new entries blocked")
        return {"skipped": "daily loss limit reached"}
    if ORDER_SIZE > Decimal("100"):
        raise HTTPException(400, "Configured order size exceeds hard safety cap of 100 quote units")
    step, min_qty, min_notional = await symbol_filters()
    if not buy_size_is_valid(ORDER_SIZE, price, step, min_qty, min_notional):
        log("risk_block", {"reason": "buy_below_exchange_minimum", "quote_amount": str(ORDER_SIZE),
                           "price": str(price), "min_qty": str(min_qty), "min_notional": str(min_notional)})
        return {"skipped": "buy size is below Binance market-order minimum"}
    client_id = "bot-buy-" + str(int(time.time() * 1000))
    try:
        result = await exchange("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "BUY", "type": "MARKET",
            "quoteOrderQty": format(ORDER_SIZE, "f"), "newClientOrderId": client_id
        }, signed=True)
    except (httpx.TimeoutException, httpx.NetworkError):
        try:
            result = await exchange("GET", "/api/v3/order", {
                "symbol": SYMBOL, "origClientOrderId": client_id
            }, signed=True)
        except Exception:
            log("order_uncertain", {"client_order_id": client_id, "side": "BUY"})
            return {"error": "Buy result uncertain; manual reconciliation required", "client_order_id": client_id}
    status = result.get("status")
    executed = Decimal(str(result.get("executedQty", "0")))
    quote = Decimal(str(result.get("cummulativeQuoteQty", "0")))
    if status not in ("FILLED", "PARTIALLY_FILLED") or executed <= 0 or quote <= 0:
        log("order_unresolved", {"side": "BUY", "result": result})
        return {"error": "Buy order is not confirmed filled; reconciliation required", "exchange": result}
    avg = quote / executed
    net_qty = executed
    for fill in result.get("fills", []):
        if fill.get("commissionAsset") == SYMBOL.replace("USDT", ""):
            net_qty -= Decimal(str(fill.get("commission", "0")))
    if net_qty <= 0:
        raise HTTPException(502, "Net filled quantity is invalid")
    with db() as con:
        con.execute("INSERT OR REPLACE INTO position(symbol,qty,entry_price,opened_at,entry_order_id) VALUES(?,?,?,?,?)",
                    (SYMBOL, str(net_qty), str(avg), int(time.time()), str(result.get("orderId", ""))))
        con.commit()
    log("auto_buy", {"reason": reason, "order": result})
    return {"side": "BUY", "qty": str(net_qty), "entry_price": str(avg), "order_id": result.get("orderId")}

async def close_position(price, reason):
    if TRADING_KILL_SWITCH:
        return {"blocked": "master kill switch is enabled"}
    if MODE == "live" and not LIVE_ENABLED:
        return {"blocked": "live trading is disabled"}
    pos = get_position()
    if not pos:
        return {"skipped": "no open position"}
    step, min_qty, min_notional = await symbol_filters()
    qty = floor_step(Decimal(pos["qty"]), step)
    if qty < min_qty or qty * Decimal(str(price)) < min_notional:
        log("position_dust", {"qty": str(qty), "reason": reason})
        return {"skipped": "position below exchange minimum; manual review required"}
    client_id = "bot-sell-" + str(int(time.time() * 1000))
    try:
        result = await exchange("POST", "/api/v3/order", {
            "symbol": SYMBOL, "side": "SELL", "type": "MARKET",
            "quantity": format(qty, "f"), "newClientOrderId": client_id
        }, signed=True)
    except (httpx.TimeoutException, httpx.NetworkError):
        try:
            result = await exchange("GET", "/api/v3/order", {
                "symbol": SYMBOL, "origClientOrderId": client_id
            }, signed=True)
        except Exception:
            log("order_uncertain", {"client_order_id": client_id, "side": "SELL"})
            return {"error": "Sell result uncertain; position retained for reconciliation", "client_order_id": client_id}
    status = result.get("status")
    executed = Decimal(str(result.get("executedQty", "0")))
    quote = Decimal(str(result.get("cummulativeQuoteQty", "0")))
    if status not in ("FILLED", "PARTIALLY_FILLED") or executed <= 0 or quote <= 0:
        log("order_unresolved", {"side": "SELL", "result": result})
        return {"error": "Sell order is not confirmed filled; position retained for reconciliation", "exchange": result}
    exit_price = quote / executed
    entry_price = Decimal(pos["entry_price"])
    pnl = (exit_price - entry_price) * executed
    # Preserve any unfilled remainder: a MARKET order can be partially filled.
    remaining = max(Decimal("0"), Decimal(pos["qty"]) - executed)
    with db() as con:
        con.execute("INSERT INTO trades(ts,symbol,side,qty,price,realized_pnl,reason,order_id) VALUES(?,?,?,?,?,?,?,?)",
                    (int(time.time()), SYMBOL, "SELL", str(executed), str(exit_price), str(pnl), reason, str(result.get("orderId", ""))))
        if remaining > 0:
            con.execute("UPDATE position SET qty=? WHERE symbol=?", (str(remaining), SYMBOL))
        else:
            con.execute("DELETE FROM position WHERE symbol=?", (SYMBOL,))
        con.commit()
    log("auto_sell", {"reason": reason, "pnl_estimate": str(pnl), "order": result})
    return {"side": "SELL", "qty": str(executed), "price": str(exit_price),
            "estimated_realized_pnl": str(pnl), "reason": reason, "order_id": result.get("orderId")}

async def strategy_step(snapshot):
    async with trade_lock:
        price = Decimal(str(snapshot["price"]))
        pos = get_position()
        if pos:
            entry = Decimal(pos["entry_price"])
            stop = entry * (Decimal("1") - STOP_LOSS_PCT / Decimal("100"))
            target = entry * (Decimal("1") + TAKE_PROFIT_PCT / Decimal("100"))
            if price <= stop:
                return await close_position(price, "stop_loss")
            if price >= target:
                return await close_position(price, "take_profit")
            if snapshot["signal"] == "SELL":
                return await close_position(price, "ema_bearish_cross")
            return {"action": "HOLD_POSITION"}
        if snapshot["signal"] == "BUY":
            return await place_buy(price, "ema_bullish_cross")
        return {"action": "WAIT"}

async def trading_loop():
    while True:
        try:
            snap = await market_snapshot()
            log("market", snap)
            if AUTO_TRADE and not TRADING_KILL_SWITCH and (MODE == "testnet" or LIVE_ENABLED):
                # One decision per completed 5-minute candle; persist the marker across restarts.
                candle = snap["candle_close_ms"]
                stored_candle = int(state_get("last_strategy_candle", "0"))
                if candle != stored_candle:
                    outcome = await strategy_step(snap)
                    state_set("last_strategy_candle", candle)
                    log("strategy", outcome)
                elif get_position():
                    outcome = await strategy_step({**snap, "signal": "HOLD"})
                    if outcome.get("side") == "SELL":
                        log("strategy", outcome)
        except Exception as exc:
            log("loop_error", repr(exc))
        await asyncio.sleep(POLL_SECONDS)

@asynccontextmanager
async def lifespan(app):
    db().close()
    task = asyncio.create_task(trading_loop())
    yield
    task.cancel()
    try:
        await task
    except asyncio.CancelledError:
        pass

app = FastAPI(title="Binance Spot Trading Bot", version="2.0.0", lifespan=lifespan)

@app.api_route("/", methods=["HEAD"], include_in_schema=False)
async def home_head():
    return RedirectResponse(url="/docs", status_code=302)

@app.get("/")
async def home():
    return RedirectResponse(url="/docs", status_code=302)

class OrderRequest(BaseModel):
    side: str
    quote_order_qty: float = Field(gt=5, le=100)

@app.get("/health")
async def health():
    return {"ok": True, "service": "binance-spot-bot", "version": "2.0.0"}

@app.get("/status")
async def status():
    return {
        "mode": MODE, "symbol": SYMBOL, "auto_trade": AUTO_TRADE,
        "trading_kill_switch": TRADING_KILL_SWITCH,
        "live_trading_enabled": LIVE_ENABLED, "order_size_limit_quote": str(ORDER_SIZE),
        "daily_loss_limit_quote": str(MAX_DAILY_LOSS), "daily_realized_pnl_estimate": str(daily_realized_pnl()),
        "stop_loss_pct": str(STOP_LOSS_PCT), "take_profit_pct": str(TAKE_PROFIT_PCT),
        "strategy": "EMA 9/21 crossover with stop-loss and take-profit",
        "position": get_position(), "note": "Automatic trading requires AUTO_TRADE=true and configured API credentials."
    }

@app.get("/market")
async def market():
    return await market_snapshot()

@app.get("/strategy/preview")
async def strategy_preview():
    snap = await market_snapshot()
    return {**snap, "position": get_position(), "daily_realized_pnl_estimate": str(daily_realized_pnl())}

@app.get("/risk")
async def risk():
    pnl = daily_realized_pnl()
    return {
        "daily_loss_limit_quote": str(MAX_DAILY_LOSS),
        "daily_realized_pnl_estimate": str(pnl),
        "new_entries_blocked": daily_loss_limit_reached(pnl, MAX_DAILY_LOSS),
        "stop_loss_pct": str(STOP_LOSS_PCT), "take_profit_pct": str(TAKE_PROFIT_PCT),
        "open_position": get_position()
    }

@app.get("/account")
async def account(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    if MODE == "live" and not LIVE_ENABLED:
        raise HTTPException(403, "Live account access is disabled")
    return await exchange("GET", "/api/v3/account", signed=True)

@app.post("/orders/market")
async def market_order(order: OrderRequest, x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    if order.side.upper() not in ("BUY", "SELL"):
        raise HTTPException(400, "side must be BUY or SELL")
    amount = Decimal(str(order.quote_order_qty))
    if amount > ORDER_SIZE:
        raise HTTPException(400, "Order exceeds configured QUOTE_ORDER_SIZE")
    if MODE == "live" and not LIVE_ENABLED:
        raise HTTPException(403, "Live trading is disabled")
    if TRADING_KILL_SWITCH:
        raise HTTPException(423, "Trading is disabled by the master kill switch")
    if not API_KEY or not API_SECRET:
        raise HTTPException(503, "Binance API credentials are not configured")
    result = await exchange("POST", "/api/v3/order", {
        "symbol": SYMBOL, "side": order.side.upper(), "type": "MARKET",
        "quoteOrderQty": format(amount, "f")
    }, signed=True)
    log("manual_order", result)
    return result

@app.get("/events")
async def events(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute("SELECT ts,kind,detail FROM events ORDER BY id DESC LIMIT 100").fetchall()
    return [{"timestamp": r["ts"], "type": r["kind"], "detail": r["detail"]} for r in rows]

@app.get("/trades")
async def trades(x_admin_token: str = Header(default="")):
    require_admin(x_admin_token)
    with db() as con:
        rows = con.execute("SELECT * FROM trades ORDER BY id DESC LIMIT 100").fetchall()
    return [dict(row) for row in rows]
