package com.hdu.digest

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Build
import androidx.core.app.NotificationCompat
import org.json.JSONArray

/**
 * 调试用广播接收器：由 HduBridge.testNotify 在 debug 版本下，通过 AlarmManager
 * 在 10 秒后触发，展示一条「今日各来源文章数量」本地通知，用于验证设备端通知能力。
 *
 * 复用与 DailyFetchWorker 相同的渠道 id（hdu_daily），保证通知能在系统设置里统一管理。
 */
class TestNotifyReceiver : BroadcastReceiver() {

    companion object {
        const val EXTRA_DATA = "data"          // JSON 字符串：[{"source":"...","count":N}, ...]
        const val NOTIF_ID = 2001              // 与每日推送(1001)区分，避免互相覆盖
        const val CHANNEL_ID = "hdu_daily"
    }

    override fun onReceive(ctx: Context, intent: Intent) {
        val data = intent.getStringExtra(EXTRA_DATA) ?: "[]"
        val (lines, total, sources) = parse(data)

        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(
                CHANNEL_ID, "每日文章推送", NotificationManager.IMPORTANCE_DEFAULT
            )
            nm.createNotificationChannel(ch)
        }

        val style = NotificationCompat.InboxStyle()
            .setBigContentTitle("今日各来源文章数量")
        if (lines.isEmpty()) {
            style.addLine("（今日暂无新文章）")
        } else {
            lines.forEach { style.addLine(it) }
        }

        val notif = NotificationCompat.Builder(ctx, CHANNEL_ID)
            .setContentTitle("今日各来源文章数量")
            .setContentText("共 $total 篇 · 来自 $sources 个来源")
            .setStyle(style)
            .setSmallIcon(android.R.drawable.ic_dialog_email)
            .setAutoCancel(true)
            .setWhen(System.currentTimeMillis())
            .build()

        nm.notify(NOTIF_ID, notif)
    }

    /** 解析 [{source,count}] -> (每行文本, 总数, 来源数) */
    private fun parse(data: String): Triple<List<String>, Int, Int> {
        val lines = mutableListOf<String>()
        var total = 0
        var sources = 0
        try {
            val arr = JSONArray(data)
            for (i in 0 until arr.length()) {
                val o = arr.getJSONObject(i)
                val src = o.optString("source", "未知来源")
                val cnt = o.optInt("count", 0)
                lines.add("• $src：$cnt 篇")
                total += cnt
                sources++
            }
        } catch (e: Exception) {
            lines.add("（数据解析失败）")
        }
        return Triple(lines, total, sources)
    }
}
