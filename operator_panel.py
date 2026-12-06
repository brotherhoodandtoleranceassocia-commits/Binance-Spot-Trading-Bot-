from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import HTMLResponse

router = APIRouter()

PANEL = r"""<!doctype html>
<html lang="ar" dir="rtl"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>لوحة إدارة Binance Spot</title>
<style>
:root{color-scheme:dark;--bg:#0b1220;--panel:#121d30;--line:#26364f;--muted:#9fb0c8;--text:#edf4ff;--green:#39c6a5;--red:#ff7373;--yellow:#f5bd55}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:15px system-ui,Arial}
main{max-width:980px;margin:auto;padding:18px}header{display:flex;justify-content:space-between;gap:12px;align-items:center;flex-wrap:wrap}
h1{font-size:23px;margin:0}p,.muted,small{color:var(--muted)}.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:12px;margin:14px 0}
.card{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:15px;margin:12px 0}
.value{font-size:23px;font-weight:750;margin-top:7px;overflow-wrap:anywhere}
input,button{font:inherit;border-radius:9px;padding:11px;border:1px solid var(--line);background:#0b1526;color:var(--text)}
input{width:100%;margin-top:9px}button{cursor:pointer;font-weight:700;border:0;background:#176b60}
button.danger{background:#8c3038}button:disabled{opacity:.5;cursor:not-allowed}
.row{display:flex;gap:9px;flex-wrap:wrap;margin-top:12px}.row button{flex:1;min-width:125px}
.good{color:var(--green)}.bad{color:var(--red)}.warn{color:var(--yellow)}
pre{white-space:pre-wrap;overflow-wrap:anywhere;font-size:13px;color:#d6e2f3;max-height:320px;overflow:auto}
</style></head><body><main>
<header><div><h1>Binance Spot — لوحة الإدارة</h1><small>حالة الخدمة والتحكم الآمن</small></div><b id="connection" class="warn">بانتظار تسجيل الدخول</b></header>
<section class="card"><b>مصادقة المدير</b><input id="token" type="password" autocomplete="off" placeholder="رمز الإدارة X-Admin-Token"><div class="row"><button id="connect">اتصال وفحص</button></div><small>الرمز يبقى في ذاكرة الصفحة فقط ولا يُحفظ.</small></section>
<section class="grid">
<div class="card"><div class="muted">وضع التداول</div><div class="value" id="mode">—</div></div>
<div class="card"><div class="muted">حالة المشغّل</div><div class="value" id="runstate">—</div></div>
<div class="card"><div class="muted">السوق</div><div class="value" id="price">—</div><small id="symbol">—</small></div>
<div class="card"><div class="muted">إشارة EMA 9/21</div><div class="value" id="signal">—</div></div>
<div class="card"><div class="muted">الربح/الخسارة المحققة اليوم (تقديري)</div><div class="value" id="pnl">—</div></div>
<div class="card"><div class="muted">المركز المحلي</div><div class="value" id="position">—</div></div>
</section>
<section class="card"><b>التحكم بالمشغّل</b><div class="row">
<button id="start">تشغيل البوت</button><button id="stop" class="danger">إيقاف البوت</button><button id="refresh">تحديث الحالة</button></div>
<pre id="result">سجّل الدخول لعرض حالة التشغيل.</pre></section>
<section class="card"><b>فحوص الجاهزية</b><pre id="readiness">لم يتم الفحص.</pre></section>
<section class="card"><b>أرصدة Binance</b><pre id="balances">لم يتم جلب الأرصدة.</pre></section>
<section class="card"><b>آخر العمليات</b><pre id="events">—</pre></section>
</main>
<script>
const $=id=>document.getElementById(id);let token='';
async function api(path,method='GET'){const r=await fetch(path,{method,headers:{'X-Admin-Token':token,'Content-Type':'application/json'},cache:'no-store'});let d;try{d=await r.json()}catch{d={error:'Invalid server response'}}if(!r.ok)throw Object.assign(new Error(d.detail||d.error||('HTTP '+r.status)),{data:d,status:r.status});return d}
function show(id,v){$(id).textContent=v??'—'}
async function refresh(){
 const d=await api('/operator/api/status');
 show('mode',d.mode);show('runstate',d.operator_enabled?'مفعّل':'متوقف');
 show('price',d.market?Number(d.market.price).toLocaleString(undefined,{maximumFractionDigits:8}):'غير متاح');
 show('symbol',d.symbol);show('signal',d.market?.signal||'—');show('pnl',d.daily_realized_pnl_estimate);
 show('position',d.position?JSON.stringify(d.position):'لا يوجد');
 $('connection').textContent='متصل بالخادم';$('connection').className='good';
 $('readiness').textContent=JSON.stringify(d.readiness,null,2);
 $('balances').textContent=JSON.stringify(d.balances||d.account_error||'مفاتيح API غير مضبوطة',null,2);
 $('result').textContent='تم تحديث الحالة من الخادم.';
 const ev=await api('/events');$('events').textContent=JSON.stringify(ev.slice(0,15),null,2);
}
$('connect').onclick=async()=>{token=$('token').value.trim();if(!token){show('result','أدخل رمز الإدارة.');return}try{await refresh()}catch(e){$('connection').textContent='فشل الاتصال: '+e.message;$('connection').className='bad';show('result',e.message)}};
$('refresh').onclick=async()=>{try{await refresh()}catch(e){show('result',e.message)}};
$('stop').onclick=async()=>{if(!token)return;try{const d=await api('/operator/api/stop','POST');show('result',JSON.stringify(d,null,2));await refresh()}catch(e){show('result',e.message)}};
$('start').onclick=async()=>{if(!token)return;try{const d=await api('/operator/api/start','POST');show('result',JSON.stringify(d,null,2));await refresh()}catch(e){show('result',JSON.stringify(e.data||e.message,null,2));try{await refresh()}catch{}}};
</script></body></html>"""

@router.get("/operator", response_class=HTMLResponse, include_in_schema=False)
async def operator_page():
    return HTMLResponse(PANEL)

@router.get("/operator/api/status")
async def operator_status(x_admin_token: str = Header(default="")):
    import app as core
    core.require_admin(x_admin_token)
    try:
        market = await core.market_snapshot()
        market_error = None
    except Exception as exc:
        market = None
        market_error = type(exc).__name__
    try:
        report = core.readiness_report(False)
        with core.db() as con:
            unresolved = core.list_unresolved_order_intents(con, core.SYMBOL)
        report["unresolved_order_intents"] = len(unresolved)
    except Exception:
        report = {"ready": False, "blockers": ["تعذر قراءة حالة قاعدة البيانات"]}
    balances = None
    account_error = None
    if core.API_KEY and core.API_SECRET:
        try:
            account = await core.exchange("GET", "/api/v3/account", signed=True)
            balances = [{"asset": x["asset"], "free": x["free"], "locked": x["locked"]}
                        for x in account.get("balances", [])
                        if float(x.get("free", 0)) or float(x.get("locked", 0))]
        except Exception:
            account_error = "تعذر جلب أرصدة الحساب؛ تحقق من مفاتيح API والصلاحيات."
    return {
        "mode": core.MODE, "symbol": core.SYMBOL,
        "operator_enabled": core.state_get("operator_enabled", "false").lower() == "true",
        "auto_trade_configured": core.AUTO_TRADE,
        "live_trading_enabled": core.LIVE_ENABLED,
        "kill_switch_enabled": core.TRADING_KILL_SWITCH,
        "market": market, "market_error": market_error,
        "position": core.get_position(),
        "daily_realized_pnl_estimate": str(core.daily_realized_pnl()),
        "readiness": report, "balances": balances, "account_error": account_error,
    }

@router.post("/operator/api/stop")
async def operator_stop(x_admin_token: str = Header(default="")):
    import app as core
    core.require_admin(x_admin_token)
    core.state_set("operator_enabled", "false")
    core.log("operator_stop", "Operator requested bot stop; execution gate set to false")
    return {"ok": True, "operator_enabled": False, "message": "تم إيقاف المشغّل وحفظ الحالة في قاعدة البيانات."}

@router.post("/operator/api/start")
async def operator_start(x_admin_token: str = Header(default="")):
    import app as core
    core.require_admin(x_admin_token)
    blockers = []
    if not core.FULL_EXCHANGE_RECONCILIATION_IMPLEMENTED:
        blockers.append("مطابقة أوامر Binance والعمولات والصفقات مع دفتر الحسابات غير مكتملة.")
    if core.MODE != "live":
        blockers.append("الخدمة ليست مضبوطة على وضع Binance Spot الحقيقي.")
    if not core.LIVE_ENABLED:
        blockers.append("LIVE_TRADING_ENABLED غير مفعّل.")
    if not core.AUTO_TRADE:
        blockers.append("AUTO_TRADE غير مفعّل.")
    if core.TRADING_KILL_SWITCH:
        blockers.append("مفتاح إيقاف التداول الرئيسي مفعّل.")
    if not core.API_KEY or not core.API_SECRET:
        blockers.append("مفاتيح Binance API غير مضبوطة.")
    if not (core.DATABASE_URL or core.DB.startswith("/var/data/")):
        blockers.append("قاعدة بيانات دائمة غير مضبوطة.")
    try:
        with core.db() as con:
            unresolved = core.list_unresolved_order_intents(con, core.SYMBOL)
        if unresolved:
            blockers.append("توجد أوامر غير محسومة تحتاج إلى مطابقة.")
    except Exception:
        blockers.append("تعذر التحقق من قاعدة البيانات والأوامر غير المحسومة.")
    if blockers:
        core.state_set("operator_enabled", "false")
        core.log("operator_start_blocked", {"blockers": blockers})
        raise HTTPException(423, {"started": False, "operator_enabled": False, "blockers": blockers})
    core.state_set("operator_enabled", "true")
    core.log("operator_start", "Operator enabled the audited trading loop")
    return {"ok": True, "operator_enabled": True}
