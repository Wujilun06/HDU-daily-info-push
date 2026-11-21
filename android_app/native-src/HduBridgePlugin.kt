package com.hdu.digest

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.content.pm.ApplicationInfo
import android.util.Log
import com.getcapacitor.JSObject
import com.getcapacitor.Plugin
import com.getcapacitor.PluginCall
import com.getcapacitor.PluginMethod
import com.getcapacitor.annotation.CapacitorPlugin
import org.json.JSONArray
import java.text.SimpleDateFormat
import java.util.Date
import java.util.Locale

/**
 * 原生桥：Web 端 <-> 设备端抓取/登录。
 * 方法：
 *   getArticles() -> {articles, loggedIn, lastUpdate}
 *   refresh()     -> 触发抓取，返回新文章；needLogin=true 表示会话失效
 *   openLogin()   -> 让原生 Activity 弹出 WebVPN 登录页
 *   getSources()              -> {sources:[{name,url,vpn}]} 自定义数据源
 *   addSource({name,url,vpn}) -> 新增数据源（设置页「+」弹窗提交）
 *   removeSource({url})       -> 移除数据源
 * 反向推送：notifyListeners("articles", ...) / ("loginState", ...)
 */
@CapacitorPlugin(name = "HduBridge")
class HduBridgePlugin : Plugin() {

    override fun load() {
        HduFetcher.init(context)
        instance = this
    }

    @PluginMethod
    fun getArticles(call: PluginCall) {
        val json = HduFetcher.readArticles(context)
        val ret = JSObject()
        if (json == null) {
            ret.put("articles", JSONArray())
            ret.put("loggedIn", true)
            ret.put("lastUpdate", "")
            ret.put("debug", isDebugBuild())
        } else {
            ret.put("articles", json.optJSONArray("articles"))
            ret.put("loggedIn", json.optBoolean("loggedIn", true))
            ret.put("lastUpdate", json.optString("lastUpdate", ""))
            ret.put("debug", isDebugBuild())
        }
        call.resolve(ret)
    }

    /** 读取每日通知设置：enabled / hour / minute（默认 true / 9 / 0） */
    @PluginMethod
    fun getNotifySettings(call: PluginCall) {
        val ret = JSObject().apply {
            put("enabled", DailyFetchWorker.isEnabled(context))
            put("hour", DailyFetchWorker.getHour(context))
            put("minute", DailyFetchWorker.getMinute(context))
        }
        call.resolve(ret)
    }

    /** 保存每日通知设置并即时重排期（关闭则取消周期任务） */
    @PluginMethod
    fun setNotifySettings(call: PluginCall) {
        val enabled = call.getBoolean("enabled", true) ?: true
        val hour = call.getInt("hour", DailyFetchWorker.DEFAULT_HOUR) ?: DailyFetchWorker.DEFAULT_HOUR
        val minute = call.getInt("minute", DailyFetchWorker.DEFAULT_MINUTE) ?: DailyFetchWorker.DEFAULT_MINUTE
        DailyFetchWorker.apply(context, enabled, hour, minute)
        val ret = JSObject().apply {
            put("enabled", enabled)
            put("hour", hour.coerceIn(0, 23))
            put("minute", minute.coerceIn(0, 59))
        }
        call.resolve(ret)
    }

    @PluginMethod
    fun refresh(call: PluginCall) {
        Thread {
            try {
                val ret = doFetch()
                call.resolve(ret)
                notifyListeners("articles", ret)
            } catch (e: Exception) {
                call.reject(e.message ?: "refresh failed")
            }
        }.start()
    }

    /** 读取用户自定义数据源列表 */
    @PluginMethod
    fun getSources(call: PluginCall) {
        call.resolve(sourceResult(HduFetcher.customSources(context)))
    }

    /**
     * 新增一个数据源（设置页「+ 新增数据源」弹窗提交）。
     * 参数：name(名称) / url(列表页网址) / vpn(是否校内站点，经 WebVPN 代理)
     * 保存后即参与 fetchAll，因此前端紧接着调 refresh() 就能看到抓取结果。
     */
    @PluginMethod
    fun addSource(call: PluginCall) {
        val name = call.getString("name")?.trim().orEmpty()
        val url = call.getString("url")?.trim().orEmpty()
        val vpn = call.getBoolean("vpn", true) ?: true
        if (name.isEmpty()) { call.reject("数据源名称不能为空"); return }
        if (!url.startsWith("http://") && !url.startsWith("https://")) {
            call.reject("列表页网址需以 http:// 或 https:// 开头")
            return
        }
        call.resolve(sourceResult(HduFetcher.addSource(context, name, url, vpn)))
    }

    /** 按 url 移除一个自定义数据源 */
    @PluginMethod
    fun removeSource(call: PluginCall) {
        val url = call.getString("url")?.trim().orEmpty()
        if (url.isEmpty()) { call.reject("missing url"); return }
        call.resolve(sourceResult(HduFetcher.removeSource(context, url)))
    }

    private fun sourceResult(list: List<HduFetcher.SourceDef>): JSObject {
        val arr = JSONArray()
        for (s in list) {
            arr.put(JSObject().apply {
                put("name", s.name)
                put("url", s.url)
                put("vpn", s.vpn)
            })
        }
        return JSObject().apply { put("sources", arr) }
    }

    @PluginMethod
    fun openLogin(call: PluginCall) {
        bridge.activity.runOnUiThread {
            (bridge.activity as? MainActivity)?.openLoginPage()
        }
        call.resolve()
    }

    /** 前往原文：在 App 内 WebView 打开已改写为 WebVPN 代理的链接（复用 webvpn cookie） */
    @PluginMethod
    fun openOriginal(call: PluginCall) {
        val url = call.getString("url")
        if (url.isNullOrEmpty()) {
            call.reject("missing url")
            return
        }
        bridge.activity.runOnUiThread {
            (bridge.activity as? MainActivity)?.openOriginal(url)
        }
        call.resolve()
    }

    /**
     * 调试专用（仅 debug 版本）：安排 10 秒后由 TestNotifyReceiver 发一条
     * 「今日各来源文章数量」本地通知，用于验证设备端通知能力。
     * 参数 data：JSON 字符串，形如 [{"source":"...","count":N}, ...]
     * 用 AlarmManager.set(RTC_WAKEUP)（非精确闹钟，无需 SCHEDULE_EXACT_ALARM 权限）
     * 即使 App 在此期间退到后台也能正常触发。
     */
    @PluginMethod
    fun testNotify(call: PluginCall) {
        if (!isDebugBuild()) {
            call.reject("测试通知仅限 debug 版本")
            return
        }
        val data = call.getString("data") ?: "[]"
        val am = context.getSystemService(Context.ALARM_SERVICE) as AlarmManager
        val intent = Intent(context, TestNotifyReceiver::class.java).apply {
            putExtra(TestNotifyReceiver.EXTRA_DATA, data)
        }
        val pi = PendingIntent.getBroadcast(
            context,
            TestNotifyReceiver.NOTIF_ID,
            intent,
            PendingIntent.FLAG_UPDATE_CURRENT or PendingIntent.FLAG_IMMUTABLE
        )
        val triggerAt = System.currentTimeMillis() + 10_000L
        am.set(AlarmManager.RTC_WAKEUP, triggerAt, pi)
        val ret = JSObject().apply {
            put("scheduled", true)
            put("delayMs", 10_000)
        }
        call.resolve(ret)
    }

    /**
     * 登录成功后由 MainActivity 调用（WebView 内手动登录完成、cookie 已存回）。
     * 在后台线程重新抓取并推送 loginState + articles 给前端。
     */
    fun onLoginSucceeded() {
        Thread {
            try {
                val ret = doFetch()
                val js = JSObject().apply { put("loggedIn", true) }
                notifyListeners("loginState", js)
                notifyListeners("articles", ret)
            } catch (e: Exception) {
                Log.w(TAG, "post-login refresh failed: ${e.message}")
            }
        }.start()
    }

    /** 抓取全部板块并组装成供前端消费的 JSObject（共享给 refresh / onLoginSucceeded） */
    private fun doFetch(): JSObject {
        val (articles, expired) = HduFetcher.fetchAll(context)
        val arr = JSONArray()
        for (a in articles) {
            arr.put(JSObject().apply {
                put("title", a.title)
                put("link", a.link)
                put("source", a.source)
                put("site", a.site)
                put("category", a.category)
                put("published", a.published)
                put("summary", a.summary)
            })
        }
        return JSObject().apply {
            put("articles", arr)
            put("loggedIn", !expired)
            put("needLogin", expired)
            put("debug", isDebugBuild())
            put("lastUpdate", SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA).format(Date()))
        }
    }

    companion object {
        const val TAG = "HduBridge"
        var instance: HduBridgePlugin? = null
    }

    /** 运行时判断是否为 debug 构建（等价于 BuildConfig.DEBUG，但不依赖 BuildConfig 生成） */
    private fun isDebugBuild(): Boolean {
        return (context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0
    }
}
