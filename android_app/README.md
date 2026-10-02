# HDU 每日信息整合 · 安卓客户端（android_app）

一个 **Capacitor 混合原生（Android-only）** 客户端：用 WebView 承载与 PC 端同一份 `www/` 网页，
由原生 Kotlin 插件接管「经 WebVPN 抓取杭电计算机学院官网」与「App 内手动登录 WebVPN」，
并用 WorkManager 实现**系统级保活**（每天 9:00 后台静默抓取 + 本地通知；点开 App 即刷新）。

> 上游数据/网页来自 `daily_digest/`（Python 抓取 + 摘要），本目录只负责安卓壳与设备端抓取。
> 仓库：`https://github.com/Wujilun06/HDU-daily-info-push`

---

## 1. 简介

- **形态**：Android APK（单端，不做 iOS）。`app-debug.apk` 约 4.2 MB，包名 `com.hdu.digest`。
- **核心能力**：
  1. WebView 渲染 `www/index.html`，UI 与 PC 端一致（分类筛选 / 搜索 / 前往原文）。
  2. 原生 `HduBridge` 插件用 `HttpURLConnection` 经 WebVPN 抓取 8 个官网板块，零额外网络依赖。
  3. **系统级保活**：WorkManager 每日 9:00 后台抓取，有新文章发本地通知；App 切回前台自动刷新。
  4. **WebVPN 登录失效**时，App 内直接弹出登录页让用户手动登录，登录成功后从 CookieManager
     读回 `webvpn-token` + `JSESSIONID` 持久化，并自动重新抓取。
  5. 首次启动引导关闭电池优化，确保国产 ROM 上定时推送不被杀后台。

---

## 2. 原理

- **混合原生框架**：[Capacitor 6](https://capacitorjs.com/) 把 Web 前端放进原生 `BridgeActivity` 的 WebView。
  Web 层通过 `window.Capacitor.Plugins.HduBridge` 调用原生能力，原生通过事件监听（`addListener`）
  把抓取结果 / 登录态推回 Web 层。
- **设备端抓取（零依赖）**：`HduFetcher.kt` 复刻 `daily_digest/webvpn_backend.py` + `fetcher.py` 的逻辑——
  Sangfor 主机改写式代理（`cs.hdu.edu.cn/xxx` → `https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn/xxx`），
  带 `webvpn-token`+`JSESSIONID` cookie 的 `HttpURLConnection` GET，正则解析列表页，结果写入 `articles.json`。
- **系统级保活**：`DailyFetchWorker.kt` 用 `PeriodicWorkRequestBuilder(24h)` + `setInitialDelay` 到下一个 9:00，
  后台静默抓取（不依赖 WebView，抗 Doze / 进程回收）。
- **App 内登录**：`MainActivity.openLoginPage()` 用 `bridge.webView` 加载 `https://webvpn.hdu.edu.cn/`，
  `onPageFinished` 时从 `CookieManager` 读回登录态 cookie 存 `SharedPreferences`。
- **用到的第三方库 / 程序**：
  - `Capacitor 6.1.2`（核心混合框架，npm 包 + `capacitor-android` AAR）
  - `org.jetbrains.kotlin:kotlin-stdlib:1.9.24`（Kotlin 运行时）
  - `androidx.work:work-runtime-ktx:2.9.0`（WorkManager）
  - Android SDK `platform-34` + `build-tools;34.0.0` + JDK 17
  - 抓取本身只用 Android 标准库 `HttpURLConnection`，**不**引入 OkHttp 等额外网络库。

---

## 3. 具体实现方式

### 目录结构（关键文件）

```
android_app/
├── package.json                 # capacitor 依赖与 scripts (sync/open/build)
├── capacitor.config.json        # appId=com.hdu.digest, webDir=www, androidScheme=https
├── www/                        # Web 前端（与 PC 端同源）
│   ├── index.html  styles.css  app.js  articles.json  manifest.webmanifest
├── native-src/                 # Kotlin 源码「源」，构建前 cp 到包目录
│   ├── HduFetcher.kt           # WebVPN 抓取 + 解析 + 写 articles.json
│   ├── HduBridgePlugin.kt      # Capacitor 原生桥（getArticles/refresh/openLogin/onLoginSucceeded）
│   ├── MainActivity.kt         # BridgeActivity 子类：注册插件 + 调度 + 登录桥
│   └── DailyFetchWorker.kt     # WorkManager 每日 9:00 后台任务
└── android/                    # Capacitor 生成的原生工程（cap add android）
    ├── app/build.gradle        # 已加 kotlin-android / kotlin-stdlib / work-runtime-ktx
    ├── build.gradle            # 已加 kotlin-gradle-plugin:1.9.24 classpath
    ├── gradle.properties       # 含 android.overridePathCheck=true（路径含中文）
    └── app/src/main/java/com/hdu/digest/*.kt   # 实际参与编译的源码
```

### 关键桥接契约（Web ↔ Native）

| Web 调用 | 原生方法 | 说明 |
|---|---|---|
| `bridge.getArticles()` | `HduBridgePlugin.getArticles` | 读本地 `articles.json` 返回 `{articles,loggedIn,lastUpdate}` |
| `bridge.refresh()` | `HduBridgePlugin.refresh` | 后台抓取，返回新文章；`needLogin=true` 表示会话失效 |
| `bridge.openLogin()` | `HduBridgePlugin.openLogin` | 切 UI 线程调 `MainActivity.openLoginPage()` |
| `bridge.addListener('articles', cb)` | `notifyListeners("articles", ret)` | 抓取完成后推送文章列表 |
| `bridge.addListener('loginState', cb)` | `notifyListeners("loginState", {loggedIn})` | 登录态变化推送 |

### 构建 / 同步命令速览

```bash
# 1) 安装依赖（首次）
npm install                      # 安装 @capacitor/* 与 CLI

# 2) 同步 Web 资源 → 原生工程（改了 www/ 后必须跑）
npx cap sync android

# 3) 用 Android Studio 打开并出包（推荐，Windows 上最省心）
npx cap open android

# 4) 或命令行直接构建 Debug APK
cd android
export ANDROID_HOME='D:\Android\Sdk'
export JAVA_HOME='D:\Android\jdk-17'
./gradlew assembleDebug         # 产物：android/app/build/outputs/apk/debug/app-debug.apk

# 5) 安装到已连接设备/模拟器
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

> **本机 Windows 约定**：
> - Android Studio 装在 `D:\Android\Android Studio`（首次启动向导里把 SDK 路径指向 `D:\Android\Sdk`，**不重复下载**系统镜像）。
> - JDK 与 Android SDK 统一装在 `D:\Android\`（见根 README 的软件下载约定）；`ANDROID_HOME=D:\Android\Sdk`、`JAVA_HOME=D:\Android\jdk-17` 已写入用户级环境变量，开箱即定位，无需每次手设。
> - `gradle-wrapper.properties` 的 `distributionUrl` 指向本地 `file://` 的 gradle-8.2.1 分发（离线可用）。

---

## 4. 可能用到的隐私权限和私人内容

- **本安卓 App 自身不需要任何密钥文件**（`private_config.json` 是 PC 端 `daily_digest/` 的微信抓取凭证，
  与安卓端无关，安卓端只抓官网、不碰微信源）。
- **设备端保存的私人内容**：登录后的 WebVPN 会话 cookie（`webvpn-token` + `JSESSIONID`），
  仅存于 App 私有 `SharedPreferences`（`hdu_prefs`），不上传、不入库。
- **所需权限**（已在 `AndroidManifest.xml` 声明）：
  - `INTERNET` —— 经 WebVPN 抓取官网
  - `POST_NOTIFICATIONS` —— 每日新文章本地通知（Android 13+ 需用户授权）
  - `WAKE_LOCK` / `RECEIVE_BOOT_COMPLETED` —— 保活相关
  - `REQUEST_IGNORE_BATTERY_OPTIMIZATIONS` —— 引导加入电池白名单（仅弹一次）
- **无运行密钥时**：未登录则 `getArticles` 返回空列表，登录失效则前端提示「重新登录」，功能降级但不崩溃。

---

## 5. 项目部署 / 开发过程中遇到的问题及解决方案（真实踩坑）

1. **Gradle 分发下载超时（沙箱代理白名单只放行 google 系）**
   - 现象：`./gradlew` 卡在 `Downloading .../gradle-8.2.1-all.zip ... timeout`。
   - 解决：从腾讯云镜像 `https://mirrors.cloud.tencent.com/gradle/gradle-8.2.1-all.zip` 下载，
     改 `gradle-wrapper.properties` 的 `distributionUrl=file:///C:/Users/WJL/AppData/Local/Temp/gradle-8.2.1-all.zip`。
   - 注意：用户真机/Android Studio 里应改回 `https\://services.gradle.org/distributions/gradle-8.2.1-all.zip`。

2. **项目路径含中文导致 AGP 拒绝构建**
   - 现象：`Your project path contains non-ASCII characters ... add 'android.overridePathCheck=true'`。
   - 解决：在 `android/gradle.properties` 加 `android.overridePathCheck=true`。本 App 纯 Kotlin + WebView +
     WorkManager（无 NDK/JNI），覆盖此项检查安全。

3. **本地原生插件 HduBridge 未被注册 → `window.Capacitor.Plugins.HduBridge` 为 undefined**
   - 现象：构建成功但 App 只能走 `articles.json` 回退，实时抓取/登录桥全部失效（无任何报错，极隐蔽）。
   - 根因：Capacitor Android **不会**因 `@CapacitorPlugin` 注解自动注册；`capacitor.config.json` 的
     `plugins:{}` 也不会包含本地手写插件。
   - 解决：在 `MainActivity.onCreate()` 里 **`super.onCreate()` 之前** 调
     `registerPlugin(HduBridgePlugin::class.java)`。必须在 `super.onCreate()` 前，因为 `BridgeActivity`
     在 `onCreate` 末尾的 `load()` 才把插件清单发给 JS 端，之后注册就来不及了。

4. **Kotlin 编译错误（两处）**
   - `HduFetcher.fetchBoard` 是 public 却暴露 private 的 `Board` 参数类型 → 改为 `private fun fetchBoard`。
   - `MainActivity` 误用 `bridge.getPluginManager()`（Bridge 无此方法）且跨包访问 `protected` 的
     `bridgeActivityPluginCall` → 重构：插件在 `load()` 时把自身存入 `companion object.instance`，
     `MainActivity` 改为 `HduBridgePlugin.instance?.onLoginSucceeded()`，登录态推送与刷新收敛进插件内部。

5. **漏 import `android.content.Intent`**
   - 现象：`Unresolved reference: Intent` / `Variable expected`。
   - 解决：补 `import android.content.Intent`（已在 `requestBatteryOptimizationWhitelist()` 中使用）。

6. **沙箱代理**：`android/gradle.properties` 里的 `systemProp.http(s).proxyHost=127.0.0.1:64689`
   只为沙箱出网；**用户真机/Android Studio 环境请删除这四行**，否则无法联网。

---

## 6. 致谢

- [Capacitor](https://capacitorjs.com/) —— 混合原生框架，WebView 承载 Web、原生插件补齐系统能力。
- Android WorkManager / Jetpack —— 可靠的周期后台任务。
- 深信服（Sangfor）WebVPN 主机改写式代理机制 —— 设备端抓取逻辑的对齐参考（来自 `daily_digest/webvpn_backend.py`）。
- 上游 `daily_digest/`（Python 抓取 + 摘要）提供官网板块列表与网页前端。
