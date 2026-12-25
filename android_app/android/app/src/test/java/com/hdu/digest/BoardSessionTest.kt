package com.hdu.digest

import okhttp3.mockwebserver.MockResponse
import okhttp3.mockwebserver.MockWebServer
import okhttp3.Protocol
import okhttp3.Request
import okhttp3.Response
import okhttp3.ResponseBody.Companion.toResponseBody
import org.junit.Assert.*
import org.junit.Test
import java.net.CookieHandler
import java.net.CookieManager
import java.net.HttpCookie
import java.net.Proxy
import java.net.URI
import java.util.concurrent.TimeUnit

class BoardSessionTest {
    private val school = "https://cs.hdu.edu.cn/6738/list.htm"
    private val synthetic = "test-session=fixture"

    // 拦截校内请求，既不访问学校也不读取设备凭据。
    private fun fetch(
        url: String,
        vpn: Boolean,
        cookies: () -> String = { error("直连请求不应读取会话") },
        html: String = "ok",
        redirect: String? = null,
        checkRequest: (Request) -> Unit = {}
    ): String {
        val client = HduFetcher.boardClient.newBuilder().addInterceptor { chain ->
            val request = chain.request()
            checkRequest(request)
            Response.Builder().request(request).protocol(Protocol.HTTP_1_1)
                .code(if (redirect == null) 200 else 302).message("fixture")
                .apply { if (redirect != null) header("Location", redirect) }
                .body(html.toResponseBody()).build()
        }.build()
        return HduFetcher.fetchBoardHtml(url, vpn, cookies, client)
    }

    @Test fun directRequestsNeverReadOrSendSession() {
        val cases = listOf(
            "https://news.example.org/list.htm" to false,
            "https://news.example.org/list.htm" to true,
            "https://hdu.edu.cn.example.org/list.htm" to true,
            "https://nothdu.edu.cn/list.htm" to true,
            school to false,
            "https://webvpn.hdu.edu.cn/list.htm" to false
        )
        for ((url, vpn) in cases) {
            assertEquals("ok", fetch(url, vpn) { request ->
                assertEquals(url, request.url.toString())
                assertNull(request.header("Cookie"))
                assertNull(request.header("Referer"))
            })
        }
    }

    @Test fun schoolSessionOnlyGoesToGeneratedHttpsProxy() {
        val cases = mapOf(
            school to "https://https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn/6738/list.htm",
            "https://HDU.EDU.CN" to "https://https-hdu-edu-cn-443.webvpn.hdu.edu.cn/",
            "https://jwc.hdu.edu.cn:8443/a%20b?x=1" to
                "https://https-jwc-hdu-edu-cn-8443.webvpn.hdu.edu.cn/a%20b?x=1"
        )
        for ((url, expected) in cases) {
            fetch(url, true, { synthetic }) { request ->
                assertEquals(expected, request.url.toString())
                assertEquals(synthetic, request.header("Cookie"))
                assertEquals("https://webvpn.hdu.edu.cn/", request.header("Referer"))
            }
        }
    }

    @Test fun emptySessionOmitsCookie() {
        fetch(school, true, { "" }) { assertNull(it.header("Cookie")) }
    }

    @Test fun directLoginPagesDoNotInvalidateWebVpn() {
        val direct = "https://news.example.org/"
        assertEquals("", fetch(direct, false, redirect = "/login"))
        assertEquals("WebVPN 登录", fetch(direct, true, html = "WebVPN 登录"))
    }

    @Test fun proxyStillDetectsExpiredLogin() {
        assertThrows(HduFetcher.LoginExpired::class.java) {
            fetch(school, true, { synthetic }, redirect = "/login")
        }
        assertThrows(HduFetcher.LoginExpired::class.java) {
            fetch(school, true, { synthetic }, html = "WebVPN 登录")
        }
        assertEquals("", fetch(school, true, { synthetic }, redirect = "https://example.org/"))
    }

    @Test fun directTransportIgnoresGlobalCookiesAndDoesNotFollowRedirects() {
        val previous = CookieHandler.getDefault()
        val server = MockWebServer()
        server.enqueue(MockResponse().setResponseCode(302)
            .addHeader("Location", "/login")
            .addHeader("Set-Cookie", "from-server=fixture; Path=/"))
        server.enqueue(MockResponse().setBody("unexpected redirect"))
        server.start()
        try {
            val url = server.url("/list").toString()
            val uri = URI(url)
            val global = CookieManager()
            global.cookieStore.add(uri, HttpCookie("ambient", "fixture").apply { path = "/" })
            CookieHandler.setDefault(global)
            assertTrue(global.get(uri, emptyMap())["Cookie"]!!.isNotEmpty())
            val client = HduFetcher.boardClient.newBuilder().proxy(Proxy.NO_PROXY).build()
            assertFalse(client.followRedirects)
            assertFalse(client.followSslRedirects)
            val body = HduFetcher.fetchBoardHtml(url, false, { error("unexpected cookie read") }, client)
            assertEquals("", body)
            assertEquals(1, server.requestCount)
            val received = checkNotNull(server.takeRequest(2, TimeUnit.SECONDS))
            assertNull(received.getHeader("Cookie"))
            assertNull(received.getHeader("Referer"))
            assertEquals(listOf("ambient"), global.cookieStore.cookies.map { it.name })
        } finally {
            CookieHandler.setDefault(previous)
            server.shutdown()
        }
    }
}
