package com.brotherhood.binancespot

import android.app.Activity
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.graphics.Typeface
import android.view.Gravity
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import org.json.JSONArray
import java.net.HttpURLConnection
import java.net.URL
import java.util.concurrent.Executors

class MainActivity : Activity() {
    private val executor = Executors.newSingleThreadExecutor()
    private val handler = Handler(Looper.getMainLooper())
    private lateinit var status: TextView
    private lateinit var priceView: TextView
    private lateinit var signalView: TextView
    private lateinit var positionView: TextView
    private lateinit var pnlView: TextView
    private var running = false
    private var position = false
    private var entry = 0.0
    private var pnl = 0.0
    private val prefs by lazy { getSharedPreferences("paper_bot", MODE_PRIVATE) }

    private val loop = object : Runnable {
        override fun run() {
            if (!running) return
            fetchAndUpdate()
            handler.postDelayed(this, 30_000)
        }
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        position = prefs.getBoolean("position", false)
        entry = java.lang.Double.longBitsToDouble(prefs.getLong("entry", 0L))
        pnl = java.lang.Double.longBitsToDouble(prefs.getLong("pnl", 0L))
        buildUi()
        refreshViews()
    }

    private fun buildUi() {
        val root = LinearLayout(this).apply {
            orientation = LinearLayout.VERTICAL
            gravity = Gravity.CENTER_HORIZONTAL
            setPadding(28, 34, 28, 24)
            layoutDirection = LinearLayout.LAYOUT_DIRECTION_RTL
            setBackgroundColor(0xFFF4F7FA.toInt())
        }
        fun text(value: String, size: Float, bold: Boolean = false): TextView =
            TextView(this).apply {
                text = value; textSize = size; gravity = Gravity.CENTER
                setTextColor(0xFF142B45.toInt())
                if (bold) setTypeface(null, Typeface.BOLD)
                setPadding(4, 12, 4, 12)
            }
        root.addView(text("بوت Binance Spot", 26f, true))
        root.addView(text("يتابع BTC/USDT — وضع تداول تجريبي", 15f))
        status = text("متوقف", 18f, true); root.addView(status)
        priceView = text("السعر: --", 22f, true); root.addView(priceView)
        signalView = text("الإشارة: --", 17f); root.addView(signalView)
        positionView = text("", 16f); root.addView(positionView)
        pnlView = text("", 16f); root.addView(pnlView)
        root.addView(Button(this).apply {
            text = "تشغيل البوت"
            setOnClickListener {
                if (!running) {
                    running = true
                    status.text = "يعمل — وضع تجريبي"
                    handler.removeCallbacks(loop)
                    handler.post(loop)
                }
            }
        })
        root.addView(Button(this).apply {
            text = "إيقاف البوت"
            setOnClickListener {
                running = false
                handler.removeCallbacks(loop)
                status.text = "متوقف"
            }
        })
        root.addView(text("هذه النسخة لا ترسل أوامر شراء أو بيع حقيقية إلى Binance.", 13f))
        setContentView(root)
    }

    private fun fetchAndUpdate() {
        executor.execute {
            try {
                val url = URL("https://api.binance.com/api/v3/klines?symbol=BTCUSDT&interval=5m&limit=100")
                val connection = (url.openConnection() as HttpURLConnection).apply {
                    connectTimeout = 10000; readTimeout = 10000; requestMethod = "GET"
                }
                val raw = connection.inputStream.bufferedReader().use { it.readText() }
                connection.disconnect()
                val rows = JSONArray(raw)
                val closes = (0 until rows.length() - 1).map { rows.getJSONArray(it).getDouble(4) }
                if (closes.size < 60) throw IllegalStateException("بيانات غير كافية")
                val price = closes.last()
                val fast = ema(closes.takeLast(50), 9)
                val slow = ema(closes.takeLast(50), 21)
                val action = when {
                    fast > slow -> "شراء"
                    fast < slow -> "بيع"
                    else -> "انتظار"
                }
                if (position && (price <= entry * 0.98 || price >= entry * 1.04 || action == "بيع")) {
                    pnl += price - entry
                    position = false; entry = 0.0
                } else if (!position && action == "شراء") {
                    position = true; entry = price
                }
                prefs.edit()
                    .putBoolean("position", position)
                    .putLong("entry", java.lang.Double.doubleToRawLongBits(entry))
                    .putLong("pnl", java.lang.Double.doubleToRawLongBits(pnl))
                    .apply()
                runOnUiThread {
                    priceView.text = "BTC/USDT: " + "%.2f".format(price)
                    signalView.text = "الإشارة: $action"
                    refreshViews()
                }
            } catch (e: Exception) {
                runOnUiThread { signalView.text = "تعذر جلب بيانات Binance: ${e.message ?: "خطأ اتصال"}" }
            }
        }
    }

    private fun ema(values: List<Double>, period: Int): Double {
        val alpha = 2.0 / (period + 1.0)
        var result = values.first()
        for (v in values.drop(1)) result = alpha * v + (1 - alpha) * result
        return result
    }

    private fun refreshViews() {
        positionView.text = if (position) "المركز التجريبي: مفتوح — الدخول %.2f".format(entry) else "المركز التجريبي: لا يوجد"
        pnlView.text = "الربح/الخسارة التقديري: %.4f USDT".format(pnl)
    }

    override fun onDestroy() {
        running = false
        handler.removeCallbacks(loop)
        executor.shutdownNow()
        super.onDestroy()
    }
}
