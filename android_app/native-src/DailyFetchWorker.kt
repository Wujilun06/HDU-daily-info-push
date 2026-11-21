package com.hdu.digest

import android.app.NotificationChannel
import android.app.NotificationManager
import android.content.Context
import android.os.Build
import androidx.core.app.NotificationCompat
import androidx.work.ExistingPeriodicWorkPolicy
import androidx.work.PeriodicWorkRequestBuilder
import androidx.work.WorkManager
import androidx.work.Worker
import androidx.work.WorkerParameters
import java.text.SimpleDateFormat
import java.util.Calendar
import java.util.Date
import java.util.Locale
import java.util.concurrent.TimeUnit

/**
 * 系统级保活：WorkManager 每天在用户设定时刻触发抓取，有「今日发布的新文章」则发本地通知。
 * 不依赖 WebView，后台静默完成，抗 Doze / 进程回收。
 * **App 不需要保持打开**（也不需要后台常驻）：WorkManager 由系统调度，
 * App 被划掉后任务依然有效；只有用户在系统设置里「强行停止」或卸载才会失效。
 *
 * 设置项（SharedPreferences: hdu_prefs）：
 *   notify_enabled(默认 true) / notify_hour(默认 9) / notify_minute(默认 0)
 * 由设置面板经 HduBridge.setNotifySettings -> apply() 写入并即时重排期。
 */
class DailyFetchWorker(ctx: Context, params: WorkerParameters) : Worker(ctx, params) {
    override fun doWork(): Result {
        // 用户在设置里关闭了每日通知：直接跳过（避免无效抓取与打扰）
        if (!isEnabled(applicationContext)) return Result.success()
        HduFetcher.init(applicationContext)
        val (articles, expired) = HduFetcher.fetchAll(applicationContext)
        // 只统计「今天发布」的文章（published == 今天），而不是本次抓到的全部文章 ——
        // 列表页常年挂着几个月前的历史文章，按抓取量报数会把旧文一起算进去。
        val today = SimpleDateFormat("yyyy-MM-dd", Locale.CHINA).format(Date())
        val fresh = articles.count { it.published.take(10) == today }
        if (!expired && fresh > 0) {
            showNotification(applicationContext, fresh)
        }
        return Result.success()
    }

    private fun showNotification(ctx: Context, count: Int) {
        val nm = ctx.getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        val chId = "hdu_daily"
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            val ch = NotificationChannel(chId, "每日文章推送", NotificationManager.IMPORTANCE_DEFAULT)
            nm.createNotificationChannel(ch)
        }
        val notif = NotificationCompat.Builder(ctx, chId)
            .setContentTitle("HDU信息整合 · 今日更新")
            .setContentText("今日发布 $count 篇新文章，点开 App 查看")
            .setSmallIcon(android.R.drawable.ic_dialog_email)
            .setAutoCancel(true)
            .build()
        nm.notify(1001, notif)
    }

    companion object {
        private const val TAG = "hdu_daily"
        const val PREFS = "hdu_prefs"
        private const val KEY_ENABLED = "notify_enabled"
        private const val KEY_HOUR = "notify_hour"
        private const val KEY_MINUTE = "notify_minute"
        const val DEFAULT_HOUR = 9
        const val DEFAULT_MINUTE = 0

        private fun prefs(ctx: Context) = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)

        fun isEnabled(ctx: Context): Boolean = prefs(ctx).getBoolean(KEY_ENABLED, true)
        fun getHour(ctx: Context): Int = prefs(ctx).getInt(KEY_HOUR, DEFAULT_HOUR)
        fun getMinute(ctx: Context): Int = prefs(ctx).getInt(KEY_MINUTE, DEFAULT_MINUTE)

        /**
         * 读取设置并（重）排期：
         *  - 关闭 -> 取消唯一周期任务；
         *  - 开启 -> 排到下一个 HH:mm，之后每 24h 一次。
         * 用 CANCEL_AND_REENQUEUE 保证「改时间」后按新时刻重新计算首次延迟。
         */
        fun schedule(context: Context) {
            val wm = WorkManager.getInstance(context)
            if (!isEnabled(context)) {
                wm.cancelUniqueWork(TAG)
                return
            }
            val hour = getHour(context)
            val minute = getMinute(context)
            val now = Calendar.getInstance()
            val target = Calendar.getInstance().apply {
                set(Calendar.HOUR_OF_DAY, hour)
                set(Calendar.MINUTE, minute)
                set(Calendar.SECOND, 0)
                set(Calendar.MILLISECOND, 0)
                if (timeInMillis <= now.timeInMillis) add(Calendar.DAY_OF_MONTH, 1)
            }
            val delay = target.timeInMillis - now.timeInMillis
            val req = PeriodicWorkRequestBuilder<DailyFetchWorker>(24, TimeUnit.HOURS)
                .setInitialDelay(delay, TimeUnit.MILLISECONDS)
                .build()
            wm.enqueueUniquePeriodicWork(TAG, ExistingPeriodicWorkPolicy.CANCEL_AND_REENQUEUE, req)
        }

        /** 保存设置并立即重排期（供 HduBridge.setNotifySettings 调用） */
        fun apply(context: Context, enabled: Boolean, hour: Int, minute: Int) {
            prefs(context).edit()
                .putBoolean(KEY_ENABLED, enabled)
                .putInt(KEY_HOUR, hour.coerceIn(0, 23))
                .putInt(KEY_MINUTE, minute.coerceIn(0, 59))
                .apply()
            schedule(context)
        }
    }
}
