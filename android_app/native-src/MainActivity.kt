package com.hdu.digest

import android.content.Context
import android.Manifest
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.os.Build
import android.os.Bundle
import android.os.PowerManager
import android.provider.Settings
import android.webkit.CookieManager
import android.webkit.WebView
import android.webkit.WebViewClient
import androidx.core.app.ActivityCompat
import androidx.core.content.ContextCompat
import com.getcapacitor.BridgeActivity

/**
 * 主 Activity：Capacitor 桥接 + 系统级保活调度 + WebVPN 登录桥。
 */
class MainActivity : BridgeActivity() {

    override fun onCreate(savedInstanceState: Bundle?) {
        // 必须在 super.onCreate() 之前注册，Bridge 才会在 load() 时把插件暴露给 JS 端
        registerPlugin(HduBridgePlugin::class.java)
        super.onCreate(savedInstanceState)
        // 安排每日 9:00 后台抓取 + 通知（WorkManager，抗 Doze）
        DailyFetchWorker.schedule(this)
        // 引导关闭电池优化，确保国产 ROM 上每日定时推送不被杀后台
        requestBatteryOptimizationWhitelist()
        // Android 13+ 运行时申请通知权限，否则 9 点推送不弹通知
        requestNotificationPermission()
        // 首次启动若无 WebVPN 会话，自动弹出登录页（App 自维护 cookie，与系统浏览器无关）
        HduFetcher.init(this)
        maybeAutoLogin()
    }

    /**
     * 首次启动且尚未登录时，自动弹出 WebVPN 登录页（仅一次）。之后由界面「去登录」按钮手动触发。
     */
    private fun maybeAutoLogin() {
        if (HduFetcher.hasCookies()) return
        val prefs = getSharedPreferences("hdu_prefs", Context.MODE_PRIVATE)
        if (prefs.getBoolean("asked_login", false)) return
        prefs.edit().putBoolean("asked_login", true).apply()
        openLoginPage()
    }

    /**
     * 首次启动时引导用户把本应用加入电池优化白名单（仅弹一次）。
     * 国产 ROM（EMUI/MIUI/ColorOS 等）会强制杀后台，不加白名单 WorkManager 可能在 9:00 不触发。
     */
    private fun requestBatteryOptimizationWhitelist() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.M) return
        val pm = getSystemService(Context.POWER_SERVICE) as PowerManager
        if (pm.isIgnoringBatteryOptimizations(packageName)) return
        val prefs = getSharedPreferences("hdu_prefs", Context.MODE_PRIVATE)
        if (prefs.getBoolean("asked_battery", false)) return
        try {
            val intent = Intent(Settings.ACTION_REQUEST_IGNORE_BATTERY_OPTIMIZATIONS)
            intent.data = Uri.parse("package:$packageName")
            startActivity(intent)
        } catch (e: Exception) {
            // 个别 ROM 无此页面，静默忽略
        }
        prefs.edit().putBoolean("asked_battery", true).apply()
    }

    /**
     * 打开 WebVPN 登录页（由 HduBridge.openLogin 触发）。
     * 用户在 WebView 内手动登录；登录成功后从 CookieManager 读回
     * webvpn-token + JSESSIONID 持久化，再切回本地首页并通知前端刷新。
     */
    fun openLoginPage() {
        val webView: WebView = bridge.webView
        // 关键：先保存 Capacitor 自带的 WebViewClient，登录结束后必须还原，
        // 否则桥接（JS<->原生 getArticles/refresh）会失效，导致登录后依然刷不出文章。
        val originalClient = webView.webViewClient
        val loginUrl = "https://webvpn.hdu.edu.cn/"
        webView.webViewClient = object : WebViewClient() {
            override fun onPageFinished(view: WebView?, url: String?) {
                super.onPageFinished(view, url)
                val cm = CookieManager.getInstance()
                val cookie = cm.getCookie("https://webvpn.hdu.edu.cn") ?: ""
                val token = parseCookie(cookie, "webvpn-token")
                if (!token.isNullOrEmpty()) {
                    val sess = parseCookie(cookie, "JSESSIONID") ?: ""
                    HduFetcher.saveCookies(token, sess)
                    // 登录成功：还原 Capacitor 原生 WebViewClient，再回本地首页
                    webView.webViewClient = originalClient
                    val home = bridge.localUrl ?: "https://localhost/index.html"
                    webView.loadUrl(home)
                    // 通知 HduBridge 插件：登录态恢复 + 触发一次刷新推送
                    HduBridgePlugin.instance?.onLoginSucceeded()
                }
            }
        }
        webView.loadUrl(loginUrl)
    }

    private fun parseCookie(cookie: String, key: String): String? {
        return cookie.split(";").map { it.trim() }.firstOrNull { it.startsWith("$key=") }
            ?.substringAfter("=")
    }

    /**
     * 在 App 内 WebView 打开「前往原文」链接。
     * URL 已是 WebVPN 主机改写式代理（https-...-443.webvpn.hdu.edu.cn/...），
     * 程序化 loadUrl 不受 shouldOverrideUrlLoading 拦截，直接复用 webvpn.hdu.edu.cn 的登录 cookie，
     * 因此文章可正常加载（外部浏览器/新标签则无此 cookie，会卡在登录页）。
     */
    fun openOriginal(url: String) {
        bridge.webView.loadUrl(url)
    }

    /**
     * Android 13+（API 33，TIRAMISU）要求在运行时申请 POST_NOTIFICATIONS 权限，
     * 否则即便 manifest 已声明，系统也不会弹出每日 9:00 的推送通知。仅首次启动申请一次。
     */
    private fun requestNotificationPermission() {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) return
        val perm = Manifest.permission.POST_NOTIFICATIONS
        if (ContextCompat.checkSelfPermission(this, perm) == PackageManager.PERMISSION_GRANTED) return
        val prefs = getSharedPreferences("hdu_prefs", Context.MODE_PRIVATE)
        if (prefs.getBoolean("asked_notify", false)) return
        ActivityCompat.requestPermissions(this, arrayOf(perm), REQ_NOTIFY)
        prefs.edit().putBoolean("asked_notify", true).apply()
    }

    override fun onRequestPermissionsResult(
        requestCode: Int,
        permissions: Array<out String>,
        grantResults: IntArray
    ) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults)
        if (requestCode == REQ_NOTIFY && grantResults.isNotEmpty() &&
            grantResults[0] != PackageManager.PERMISSION_GRANTED
        ) {
            // 用户拒绝：通知不会弹，可后续在系统设置里手动开启；此处不反复打扰
        }
    }

    companion object {
        private const val REQ_NOTIFY = 1002
    }
}
