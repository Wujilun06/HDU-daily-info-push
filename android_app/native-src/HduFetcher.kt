package com.hdu.digest

import android.content.Context
import android.content.SharedPreferences
import android.util.Log
import org.json.JSONArray
import org.json.JSONObject
import java.net.HttpURLConnection
import java.net.URL
import java.text.SimpleDateFormat
import java.util.Date
import java.util.LinkedHashSet
import java.util.Locale

/**
 * 杭电计算机学院官网抓取（设备端，经 WebVPN）。
 * 复刻 daily_digest/webvpn_backend.py + fetcher.py 的 WebVPN 改写与列表解析逻辑。
 * 使用 Android 标准库 HttpURLConnection，零额外网络依赖。
 */
object HduFetcher {
    private const val TAG = "HduFetcher"
    private const val WEBVPN_DOMAIN = "webvpn.hdu.edu.cn"
    private const val UA = "Mozilla/5.0 (Linux; Android 14; Pixel 8) AppleWebKit/537.36 " +
            "(KHTML, like Gecko) Chrome/120.0.0.0 Mobile Safari/537.36"
    private const val REF = "https://webvpn.hdu.edu.cn/"
    private const val PREFS = "hdu_prefs"
    private const val KEY_TOKEN = "webvpn_token"
    private const val KEY_SESS = "jsessionid"
    private const val KEY_SOURCES = "custom_sources"
    private const val MAX_PER_BOARD = 15

    /** 内置数据源的展示名（设置页按它聚合 8 个栏目） */
    private const val SITE_BUILTIN = "杭电计算机学院官网"

    /** 内置数据源：杭电计算机学院官网 8 个栏目 */
    private val BOARDS = listOf(
        Board("https://cs.hdu.edu.cn/6738/list.htm", "通知公告", "通知公告", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6739/list.htm", "学院新闻", "学院新闻", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6729/list.htm", "本科教学", "本科教学", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6730/list.htm", "研究生教育", "研究生教育", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6798/list.htm", "招生就业", "招生就业", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6733/list.htm", "党建思政", "党建思政", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6777/list.htm", "科研信息", "科研信息", SITE_BUILTIN, true),
        Board("https://cs.hdu.edu.cn/6788/list.htm", "学生工作", "学生工作", SITE_BUILTIN, true)
    )

    /**
     * 一个栏目/列表页。`site` 用于设置页按数据源聚合展示，`source` 用于列表卡片标签与筛选胶囊；
     * `vpn=true` 表示该 URL 属校内站点，需要经 WebVPN 代理访问。
     */
    private data class Board(
        val url: String, val name: String, val category: String,
        val site: String, val vpn: Boolean
    )

    /** 用户自定义的数据源（由设置页「+ 新增数据源」写入 SharedPreferences） */
    data class SourceDef(val name: String, val url: String, val vpn: Boolean)

    /**
     * 一篇文章。**只有 `published` 一个日期**（发布日，`yyyy-MM-dd`）——
     * 列表展示、日期筛选、每日通知条数全部以它为准。
     */
    data class Article(
        val title: String, val link: String, val source: String,
        val site: String, val category: String, val published: String, val summary: String
    )

    /** 登录失效（会话 cookie 过期 / 被重定向到登录页） */
    class LoginExpired : Exception("WebVPN 登录已失效，请重新登录")

    private lateinit var prefs: SharedPreferences
    fun init(ctx: Context) {
        if (!::prefs.isInitialized) {
            prefs = ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE)
        }
    }

    fun saveCookies(token: String, jsessionid: String) {
        prefs.edit().putString(KEY_TOKEN, token).putString(KEY_SESS, jsessionid).apply()
    }

    fun hasCookies(): Boolean = !prefs.getString(KEY_TOKEN, "").isNullOrEmpty()

    // ---------- 自定义数据源（SharedPreferences 持久化，JSON 数组） ----------

    /** 读取用户在设置页新增的数据源 */
    fun customSources(ctx: Context): List<SourceDef> {
        init(ctx)
        val raw = prefs.getString(KEY_SOURCES, "") ?: ""
        if (raw.isEmpty()) return emptyList()
        return try {
            val arr = JSONArray(raw)
            (0 until arr.length()).mapNotNull { i ->
                val o = arr.optJSONObject(i) ?: return@mapNotNull null
                val name = o.optString("name", "").trim()
                val url = o.optString("url", "").trim()
                if (name.isEmpty() || url.isEmpty()) null
                else SourceDef(name, url, o.optBoolean("vpn", true))
            }
        } catch (e: Exception) {
            Log.w(TAG, "customSources parse failed: ${e.message}")
            emptyList()
        }
    }

    private fun writeSources(ctx: Context, list: List<SourceDef>) {
        init(ctx)
        val arr = JSONArray()
        for (s in list) {
            arr.put(JSONObject().apply {
                put("name", s.name)
                put("url", s.url)
                put("vpn", s.vpn)
            })
        }
        prefs.edit().putString(KEY_SOURCES, arr.toString()).apply()
    }

    /** 新增（同网址覆盖同名的重复项），返回保存后的完整列表 */
    fun addSource(ctx: Context, name: String, url: String, vpn: Boolean): List<SourceDef> {
        val list = customSources(ctx).toMutableList()
        list.removeAll { it.url == url }
        list.add(SourceDef(name.trim(), url.trim(), vpn))
        writeSources(ctx, list)
        return list
    }

    /** 按 URL 移除，返回保存后的完整列表 */
    fun removeSource(ctx: Context, url: String): List<SourceDef> {
        val list = customSources(ctx).filterNot { it.url == url }
        writeSources(ctx, list)
        return list
    }

    private fun cookieHeader(): String {
        val t = prefs.getString(KEY_TOKEN, "") ?: ""
        val s = prefs.getString(KEY_SESS, "") ?: ""
        val sb = StringBuilder()
        if (t.isNotEmpty()) sb.append("webvpn-token=").append(t)
        if (s.isNotEmpty()) {
            if (sb.isNotEmpty()) sb.append("; ")
            sb.append("JSESSIONID=").append(s)
        }
        return sb.toString()
    }

    /** 校内域名判定：hdu.edu.cn 及其子域 */
    private fun isHduHost(host: String): Boolean =
        host == "hdu.edu.cn" || host.endsWith(".hdu.edu.cn")

    /**
     * 内网 URL -> WebVPN 代理主机形式（Sangfor 主机改写式）。
     * 泛化到整个 `hdu.edu.cn`（不再只认 cs.hdu.edu.cn），这样用户新增的校内数据源
     * （如 jwc.hdu.edu.cn）也能走代理；公网域名原样返回（直连）。
     */
    fun toWebvpn(url: String): String {
        val u = try { URL(url) } catch (e: Exception) { return url }
        val host = u.host ?: return url
        if (!isHduHost(host)) return url
        val port = if (u.port == -1) 443 else u.port
        val proxyHost = "https-" + host.replace(".", "-") + "-$port.$WEBVPN_DOMAIN"
        val path = if (u.path.isEmpty()) "/" else u.path
        val q = if (u.query != null) "?" + u.query else ""
        return "https://$proxyHost$path$q"
    }

    private val A_RE = Regex("(?is)<a[^>]*href=[\"']([^\"']*page\\.htm[^\"']*)[\"'][^>]*>(.*?)</a>")
    // 显式捕获 年/月/日 三段，便于补零归一化；站点可能给 2026-03-02 / 2026.3.2 / 2026年3月2日
    private val DATE_RE = Regex("(\\d{4})[-/.年](\\d{1,2})[-/.月](\\d{1,2})")
    private val TAG_RE = Regex("<[^>]+>")

    @Throws(LoginExpired::class)
    private fun fetchBoard(board: Board): List<Article> {
        // vpn=true 且是校内域名才改写代理；公网数据源与用户显式选择「直连」的都原样访问
        val proxy = if (board.vpn) toWebvpn(board.url) else board.url
        val conn = (URL(proxy).openConnection() as HttpURLConnection).apply {
            requestMethod = "GET"
            setRequestProperty("User-Agent", UA)
            setRequestProperty("Referer", REF)
            val ck = cookieHeader()
            if (ck.isNotEmpty()) setRequestProperty("Cookie", ck)
            connectTimeout = 40000
            readTimeout = 40000
            instanceFollowRedirects = false
        }
        val code = conn.responseCode
        if (code in 300..399) {
            val loc = conn.getHeaderField("Location") ?: ""
            if (loc.contains("login", ignoreCase = true)) throw LoginExpired()
        }
        val html = conn.inputStream.bufferedReader(Charsets.UTF_8).use { it.readText() }
        conn.disconnect()
        // 登录壳检测：页面是 WebVPN 登录页（含“登录”且无文章链接）
        if (html.contains("登录", ignoreCase = true) &&
            html.contains("webvpn", ignoreCase = true) &&
            !html.contains("page.htm", ignoreCase = true)
        ) {
            throw LoginExpired()
        }
        return parseBoard(html, board)
    }

    private fun parseBoard(html: String, board: Board): List<Article> {
        val out = mutableListOf<Article>()
        // 按 <li 切分，逐条提取「a[page.htm] + 日期」
        val chunks = html.split("(?i)<li".toRegex())
        for (chunk in chunks) {
            val aM = A_RE.find(chunk) ?: continue
            val href = aM.groupValues[1]
            if (href.contains("c6818")) continue // 跳过公共头条 banner
            var title = TAG_RE.replace(aM.groupValues[2], "").replace("\\s+".toRegex(), " ").trim()
            if (title.isEmpty()) continue
            val link = normalize(board.url, href)
            val published = normalizeDate(DATE_RE.find(chunk))
            out.add(Article(title, link, board.name, board.site, board.category, published, ""))
        }
        return out
    }

    /**
     * 把站点上的日期文本归一化成 `yyyy-MM-dd`（补零）。
     *
     * 站点日期格式不统一（`2026-03-02` / `2026.3.2` / `2026年3月2日`），若不补零就直接当字符串比较，
     * `2026-3-2` 会因逐字符比对（`'3' > '1'`）被误判为**晚于** `2026-10-03`，日期筛选与排序全部失真。
     * 月/日越界（站点笔误）时返回空串 —— 宁可当「无发布日期」，也不让错误日期参与筛选。
     */
    private fun normalizeDate(m: MatchResult?): String {
        if (m == null) return ""
        val y = m.groupValues[1].toIntOrNull() ?: return ""
        val mo = m.groupValues[2].toIntOrNull() ?: return ""
        val d = m.groupValues[3].toIntOrNull() ?: return ""
        if (mo !in 1..12 || d !in 1..31) return ""
        return String.format(Locale.CHINA, "%04d-%02d-%02d", y, mo, d)
    }

    fun normalize(base: String, href: String): String {
        var h = href.split("#")[0].trim()
        h = h.replace(Regex("[?&](utm_[^=&]+|spm|from|scene|subscene|variant|source)=[^&]*"), "")
        return try {
            URL(URL(base), h).toString()
        } catch (e: Exception) {
            h
        }
    }

    /**
     * 抓取全部数据源（内置 8 栏目 + 用户在设置页新增的自定义源），去重、限流、写本地 JSON。
     * 单个源失败只记日志、不影响其它源（新增源无法解析时表现为 0 篇，不会中断抓取）。
     * 返回 (文章列表, 是否因登录失效中断)
     */
    fun fetchAll(ctx: Context): Pair<List<Article>, Boolean> {
        init(ctx)
        val extra = customSources(ctx).map { Board(it.url, it.name, it.name, it.name, it.vpn) }
        val boards = BOARDS + extra
        val all = mutableListOf<Article>()
        var expired = false
        for (b in boards) {
            try {
                all.addAll(fetchBoard(b))
            } catch (e: LoginExpired) {
                expired = true
                break
            } catch (e: Exception) {
                Log.w(TAG, "fetch ${b.name} failed: ${e.message}")
            }
        }
        val seen = LinkedHashSet<String>()
        val dedup = all.filter { seen.add(it.link) }
        val limited = dedup.groupBy { it.source }.flatMap { (_, list) -> list.take(MAX_PER_BOARD) }
        writeArticles(ctx, limited, !expired)
        return limited to expired
    }

    private fun writeArticles(ctx: Context, articles: List<Article>, loggedIn: Boolean) {
        val arr = JSONArray()
        for (a in articles) {
            arr.put(JSONObject().apply {
                put("title", a.title)
                put("link", a.link)
                put("source", a.source)
                put("site", a.site)
                put("category", a.category)
                put("published", a.published)
                put("summary", a.summary)
            })
        }
        val root = JSONObject().apply {
            put("lastUpdate", SimpleDateFormat("yyyy-MM-dd HH:mm", Locale.CHINA).format(Date()))
            put("loggedIn", loggedIn)
            put("articles", arr)
        }
        ctx.openFileOutput("articles.json", Context.MODE_PRIVATE).use { it.write(root.toString().toByteArray()) }
    }

    /** 读取本地 articles.json 供原生桥返回给 Web 端 */
    fun readArticles(ctx: Context): JSONObject? {
        return try {
            val txt = ctx.openFileInput("articles.json").bufferedReader().use { it.readText() }
            JSONObject(txt)
        } catch (e: Exception) {
            null
        }
    }
}
