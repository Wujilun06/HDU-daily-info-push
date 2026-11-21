# HDU 每日信息整合 · 安卓客户端（android_app）

一个 **Capacitor 混合原生（Android-only）** 客户端：用 WebView 承载与 PC 端同一份 `www/` 网页，
由原生 Kotlin 插件接管「经 WebVPN 抓取杭电计算机学院官网」与「App 内手动登录 WebVPN」，
并用 WorkManager 实现**系统级保活**（每天在用户设定的时刻后台静默抓取 + 本地通知，默认 9:00；点开 App 即刷新）。

> 上游数据/网页来自 `daily_digest/`（Python 抓取 + 摘要），本目录只负责安卓壳与设备端抓取。
> 仓库：`https://github.com/Wujilun06/HDU-daily-info-push`

---

## 1. 简介

- **形态**：Android APK（单端，不做 iOS）。`app-debug.apk` 约 4.2 MB，包名 `com.hdu.digest`。
- **核心能力**：
  1. WebView 渲染 `www/index.html`，UI 与 PC 端同源，并按移动端增强：
     - **分类彩色标签**：按板块（通知公告 / 本科教学 …）显示不同底色胶囊，一眼区分来源；
     - **日期范围筛选**：两个日历选择器（起～止）+「今天 / 全部」快捷按钮（选中态高亮）；**打开 App 默认只显示「今天发布的文章」**，列表按发布日期从近到远排序；
     - **设置面板**（右上角 ⚙）：查看各数据源连通情况、WebVPN 登录状态（未登录时可一键跳登录）、应用版本号；
     - **通知设置**：开关每日通知，开启后弹出「时 / 分」滚轮选择器设定推送时刻（**正式版与 debug 版均可见**）；关闭时时间行**整行置灰且不可点**，页脚右侧推送时刻一并隐藏；
     - 分类筛选 / 搜索 / 前往原文（WebVPN 代理回源）。
  2. 原生 `HduBridge` 插件用 `HttpURLConnection` 经 WebVPN 抓取 8 个官网板块，零额外网络依赖。
  3. **可扩展数据源**：设置面板数据源列表下方有 `+ 新增数据源` 按钮，弹窗只问三样（名称 / 列表页网址 / 校内 or 公网），
     保存后立即抓取并纳入每日定时任务；自定义源存 `hdu_prefs.custom_sources`，可在列表里 `✕` 移除。
     内置源已从 `cs.hdu.edu.cn` 泛化到整个 `hdu.edu.cn`（WebVPN 改写按域名判定）。
  4. **系统级保活**：WorkManager 每天在用户设定时刻（默认 9:00）后台抓取，有**今天发布的新文章**才发本地通知
     （条数 = `published` 是今天的文章数，非本次抓到的全部）；时间与开关可在设置面板调整；App 切回前台自动刷新。
     **定时推送不需要 App 保持打开**（见「常见问题」）。
  5. **WebVPN 登录失效**时，App 内直接弹出登录页让用户手动登录，登录成功后从 CookieManager
     读回 `webvpn-token` + `JSESSIONID` 持久化，并自动重新抓取。
  6. 首次启动引导关闭电池优化，确保国产 ROM 上定时推送不被杀后台。

---

## 2. 原理

- **混合原生框架**：[Capacitor 6](https://capacitorjs.com/) 把 Web 前端放进原生 `BridgeActivity` 的 WebView。
  Web 层通过 `window.Capacitor.Plugins.HduBridge` 调用原生能力，原生通过事件监听（`addListener`）
  把抓取结果 / 登录态推回 Web 层。
- **设备端抓取（零依赖）**：`HduFetcher.kt` 复刻 `daily_digest/webvpn_backend.py` + `fetcher.py` 的逻辑——
  Sangfor 主机改写式代理（`cs.hdu.edu.cn/xxx` → `https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn/xxx`），
  带 `webvpn-token`+`JSESSIONID` cookie 的 `HttpURLConnection` GET，正则解析列表页，结果写入 `articles.json`。
- **系统级保活 / 定时通知**：`DailyFetchWorker.kt` 用 `PeriodicWorkRequestBuilder(24h)` + `setInitialDelay` 排到下一个**设定时刻**
  （设置存 `SharedPreferences(hdu_prefs)`：`notify_enabled` / `notify_hour` / `notify_minute`，默认 `true / 9 / 0`），
  后台静默抓取（不依赖 WebView，抗 Doze / 进程回收）。改时间用 `ExistingPeriodicWorkPolicy.CANCEL_AND_REENQUEUE` 重算首次延迟；关闭则 `cancelUniqueWork`。
  **通知条数 = `published` 是今天的文章数（今日发布），为 0 时不打扰**；App 无需保持打开，详见「常见问题」。
- **唯一的日期字段 = `published`（发布日，归一化为 `yyyy-MM-dd`）**：列表展示、日期筛选、每日通知条数**全部以它为准**。
  **不要引入「入库日 / 抓取日」这类第二个日期语义** —— 列表页常年挂着几个月前的历史文章，
  一旦用「本次抓取日」当筛选依据，筛「今天」就会把 3 月的老文一起捞出来（踩过，见坑 #12）。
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
│   ├── HduFetcher.kt           # WebVPN 抓取 + 解析（含日期补零归一化）+ 写 articles.json + 自定义数据源 CRUD
│   ├── HduBridgePlugin.kt      # Capacitor 原生桥（getArticles/refresh/openLogin/openOriginal/getNotifySettings/setNotifySettings/testNotify/getSources/addSource/removeSource）
│   ├── MainActivity.kt         # BridgeActivity 子类：注册插件 + 调度 + 登录桥
│   ├── DailyFetchWorker.kt     # WorkManager 每日设定时刻(默认 9:00)后台任务：统计「今日发布」并通知；开关/时间设置
│   └── TestNotifyReceiver.kt   # 调试用广播接收器：10 秒后弹「今日各来源文章数量」通知
└── android/                    # Capacitor 生成的原生工程（cap add android）
    ├── app/build.gradle        # 已加 kotlin-android / kotlin-stdlib / work-runtime-ktx
    ├── build.gradle            # 已加 kotlin-gradle-plugin:1.9.24 classpath
    ├── gradle.properties       # 含 android.overridePathCheck=true（路径含中文）
    └── app/src/main/java/com/hdu/digest/*.kt   # 实际参与编译的源码
```

### 关键桥接契约（Web ↔ Native）

| Web 调用 | 原生方法 | 说明 |
|---|---|---|
| `bridge.getArticles()` | `HduBridgePlugin.getArticles` | 读本地 `articles.json` 返回 `{articles,loggedIn,lastUpdate,debug}`；`articles[]` 每项含 `published`(**发布日，`yyyy-MM-dd`，已补零归一化**) 等字段 |
| `bridge.getNotifySettings()` | `HduBridgePlugin.getNotifySettings` | 读每日通知设置 `{enabled,hour,minute}`（默认 `true / 9 / 0`） |
| `bridge.setNotifySettings({enabled,hour,minute})` | `HduBridgePlugin.setNotifySettings` | 写入 `hdu_prefs` 并即时重排期（关闭则取消每日任务） |
| `bridge.refresh()` | `HduBridgePlugin.refresh` | 后台抓取，返回新文章；`needLogin=true` 表示会话失效 |
| `bridge.getSources()` | `HduBridgePlugin.getSources` | 读自定义数据源列表，返回 `{sources:[{name,url,vpn}]}` |
| `bridge.addSource({name,url,vpn})` | `HduBridgePlugin.addSource` | 新增自定义数据源（设置面板「+」弹窗提交）；写入 `hdu_prefs.custom_sources`，返回保存后的完整列表。校验：名称非空、url 以 `http(s)://` 开头 |
| `bridge.removeSource({url})` | `HduBridgePlugin.removeSource` | 按 url 移除自定义数据源，返回保存后的完整列表 |
| `bridge.openLogin()` | `HduBridgePlugin.openLogin` | 切 UI 线程调 `MainActivity.openLoginPage()` |
| `bridge.openOriginal({url})` | `HduBridgePlugin.openOriginal` | App 内 WebView 打开「前往原文」（WebVPN 代理链接，复用登录 cookie） |
| `bridge.addListener('articles', cb)` | `notifyListeners("articles", ret)` | 抓取完成后推送文章列表 |
| `bridge.addListener('loginState', cb)` | `notifyListeners("loginState", {loggedIn})` | 登录态变化推送 |
| `bridge.testNotify({data})` | `HduBridgePlugin.testNotify` | **仅 debug 版本**：用 `AlarmManager` 安排 10 秒后由 `TestNotifyReceiver` 弹「今日各来源文章数量」通知；`data` 为 `[{source,count}]` 的 JSON 串（口径同列表：按发布日）。release 构建会 `reject` |

### 界面功能（`www/`）

- **分类彩色标签**：`app.js` 的 `CAT_COLORS` 把板块名映射为「浅底 + 深字」配色；未收录的板块按名称哈希落到 `PALETTE` 兜底，**以后新增数据源无需改代码即可自动获得颜色**。
- **日期范围筛选**：`#dateFrom` / `#dateTo` 两个 `<input type="date">`（移动端点击弹系统日历）。命中规则 = **文章发布日 `published` 落在范围内**（和卡片右上角显示的日期是同一个值）：
  - 默认范围 = **今天**（`todayStr()`）→ 只显示今天发布的文章；当天无新文章时空状态给「查看全部文章」入口；
  - 取不到发布日期的文章**只在「全部」里出现**，不冒充「今天」（宁可少显示，也不给错日期）；
  - 列表始终按 `published` **降序**（发布更新的排更上面）；
  - 前端 `pubDate(a)` 统一把日期截到 10 位并**补零**（`2026-3-2` → `2026-03-02`），与原生 `HduFetcher.normalizeDate` 双保险（见坑 #14）。
  - ⚠ **不要再按「入库日 / 抓取日」筛选**（见坑 #12）。
- **顶部元信息 `#meta`（刷新结果回执）**：常态显示 `已登录 ｜ 更新于 yyyy-MM-dd HH:mm`；
  **手动点右上角「刷新」**后，左半段换成本次抓取结果 —— 有新增则 `新增 x 篇文章 ｜ 更新于 …`，
  无变化则 `当前已是最新信息 ｜ 更新于 …`。
  - `x` 的口径：**刷新前的 `state.articles` 与刷新返回结果按 `link`（缺失时退化为 `title`）求差集**，
    即「本次新出现的文章数」；由 `keySet()` / `countNew()` 计算，与日期口径无关（不影响筛选与排序）。
  - **静默刷新（切回前台 `visibilitychange` / `window.focus`、登录成功后补抓）不报结果**，
    并把上次的手动回执复位成「已登录」—— 回执属于「用户主动按下按钮」的反馈，不是常驻状态。
  - 登录失效优先级最高：`state.loggedIn === false` 时整行只显示 `登录已失效，请重新登录`。
  - 空态列表里的「手动刷新」按钮同属手动行为，同样回执。
- **设置面板**（`#settingsPanel`，右上角 ⚙）：
  - **通知（正式版 / debug 版均显示）** —— `#notifyToggle` 滑块开关（CSS `.switch`）+ `#notifTime` 时间胶囊 + `#wheelPop` 时分滚轮弹层。
    开关开启时弹出滚轮（`#wheelHour` 0-23 / `#wheelMinute` 0-59，中行为选中项，取消 / 确认）；确认即写回原生并重排每日任务。
    **关闭时**：`#notifTimeRow` 保留但加 `.disabled` 整行置灰、`#notifTime` 设 `disabled`（`.timechip:disabled`）不可点，滚轮同时收起。
  - **页脚 `#foot`** —— 左侧 `#footLeft` 固定「HDU信息整合」，右侧 `#footRight`（`· 每日 HH:mm 自动推送`）在通知关闭时整段 `hidden`。
  - 开关与时间持久化在原生 `hdu_prefs`，App 重启后 `getNotifySettings` 回填。
  - 数据源连通情况 —— 前端按 `site` 聚合 `articles`，显示各源「篇数 / 最近日期 / 连通状态」；新增源自动出现；
    - **`+ 新增数据源` 按钮（`#addSrc`）**：位于数据源卡片列表**正下方**，宽度与卡片一致、约两字高（`min-height:56px`），
      居中一个「+」。点击打开 `#srcModal` 弹窗，只收集**建立一个数据源真正需要的三样东西**：
      `名称`（必填，作为列表标签与筛选胶囊）、`列表页网址`（必填，`http(s)://` 开头）、`访问方式`（校内走 WebVPN 代理 / 公网直连）。
    - 保存链路：前端 `confirmSrc()` 校验（空名 / 非法 URL / 重名 / 同网址都拦下）→ `bridge.addSource()` 落盘 `hdu_prefs.custom_sources`
      → 关闭弹窗 → `renderSettings()` → 立即 `doRefresh(true)` 抓一次（顶部回执「新增 x 篇文章」）。
    - **未抓到文章的自定义源也会出现在列表里**（`renderSettings` 会把 `state.sources` 并进聚合表），状态显示「待抓取」；
      抓到后自动变「连通」。
    - 自定义源行右侧有 `✕`（`.delbtn`，**仅自定义源显示**）→ `removeSource()`：从 `state.sources` 与 `state.articles` 同时剔除，再调原生删除。
    - 「访问方式」决定抓取时是否走 WebVPN：`HduFetcher.toWebvpn()` 已**泛化到整个 `hdu.edu.cn`**（不再只认 `cs.hdu.edu.cn`），
      公网域名原样直连；前端 `toWebvpn()` 同步泛化，保证自定义校内源的文章链接在 App 内也能复用 webvpn 会话打开。
    - 解析能力边界：自定义源复用内置的**标准列表页模板**（页面内文章链接形如 `…/xxxx/page.htm`，且块内含 `yyyy-MM-dd` 之类日期）。
      不匹配该模板的站点会「待抓取 / 0 篇」（单源失败只记日志、不影响其它源，见坑 #16）。
  - WebVPN 登录状态 —— 读 `state.loggedIn`，未登录时右侧给「去登录」按钮（调 `bridge.openLogin()`）；
  - 关于 —— 版本号取自 `app.js` 顶部的 `APP_VERSION` / `APP_BUILD`，**改版本时需与 `android/app/build.gradle` 的 `versionName` / `versionCode` 手工保持一致**。
  - **调试工具（仅 debug 版本可见）** —— 当原生在 `getArticles`/`refresh` 返回里带 `debug:true`（`ApplicationInfo.FLAG_DEBUGGABLE`），设置面板底部出现「测试通知」按钮。点击后前端统计「今日（`published`==今天）各来源文章数量」，10 秒后由原生弹本地通知验证通知能力；release 构建不显示此区且 `testNotify` 会拒绝。

### 常见问题：定时推送要一直开着 App 吗？

**不需要。** `DailyFetchWorker` 走 WorkManager，由**系统**（JobScheduler/AlarmManager 底层实现）调度，
抓取与发通知都在后台进程完成，与 WebView、与 App 是否在前台/是否被划掉**都无关**：

- App 被划出最近任务：任务照常触发；
- 设备重启：WorkManager 靠 `RECEIVE_BOOT_COMPLETED` 自动恢复周期任务；
- WorkManager 的期次信息持久化在本地数据库，**改完时间不必保持 App 打开**。

只有两种情况会失效，需要留意：

1. **用户在系统设置里「强行停止」App**（或卸载重装）→ 任务被取消，**再次打开 App 会自动重排**（`MainActivity.onCreate` 里调 `DailyFetchWorker.schedule`）；
2. **国产 ROM 激进省电**（MIUI/EMUI/ColorOS…）→ 可能延迟或杀掉。首次启动会引导加入**电池优化白名单**，
   若仍不准时，需在系统「电池 / 后台管理」里把本 App 设为「无限制 / 允许自启动」。
   另外 WorkManager 的周期任务**不保证精确到秒**（系统会做批量对齐，通常误差在几分钟内），这是 Android 的设计，不是 Bug。

> 注意：日期口径只看**发布日**，与「第几次抓取、什么时候装机」无关 ——
> 所以卸载重装、清数据、换设备都不会让历史文章冒充「今天」。
> 反过来说，**站点今天没发文，首页就是「今天暂无新文章」**，这是正确行为（点「全部」可看历史）。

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

# 5) 构建 Release APK（需联网下载 junit/org.json/mockito 等首次缓存）
./gradlew assembleRelease
#   产物：android/app/build/outputs/apk/release/app-release-unsigned.apk
#   ⚠ 当前 build.gradle 未配 signingConfig → 产物是 **未签名**包，adb install 会报
#     INSTALL_PARSE_FAILED_NO_CERTIFICATES，需先签名（见下方「Release 出包与签名」）。

# 6) 安装到已连接设备/模拟器
adb install -r android/app/build/outputs/apk/debug/app-debug.apk
```

#### Release 出包与签名

本工程的 `release` 构建**代码层面完全可用**（`./gradlew assembleRelease` 已实测 BUILD SUCCESSFUL，
`minifyEnabled false`、无 debug 门禁的功能与 debug 包一致），唯一缺口是**签名**：

- 不配 `signingConfig` 时 AGP 只产出 `app-release-unsigned.apk`，**无法直接安装**；
- 两种出包方式：
  1. **Android Studio 图形化（推荐，最省心）**：`Build → Generate Signed App Bundle / APK… → APK`，
     按向导新建或选择密钥库（`.jks`），选 `release`，产物为 `app-release.apk`（已签名，可直接装）。
  2. **命令行签名（CI/脚本化）**：在 `android/app/build.gradle` 的 `android{}` 内加
     ```groovy
     signingConfigs { release { storeFile file("hdu-digest.jks"); storePassword "…"; keyAlias "…"; keyPassword "…" } }
     buildTypes { release { signingConfig signingConfigs.release } }
     ```
     ⚠ 口令属敏感信息：**不要写死进 `build.gradle` 并提交**，应放到被 `.gitignore` 忽略的文件里
     （`keystore.properties` 或项目根的 `private_config.json`）再读入。
- **密钥库务必长期留存**（丢失后无法对已装旧版的设备做覆盖升级，需先卸载再装）。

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

6. **沙箱代理（已停用，行已注释保留）**：`android/gradle.properties` 里的
   `systemProp.http(s).proxyHost=127.0.0.1:64689` 原本用于沙箱经本地代理出网。
   - 现象：该代理进程停止后，Gradle 联网构建报 `Connect to 127.0.0.1:64689 failed` / 直接判为离线失败。
   - 解决：这四行**已注释**（文件内留有可恢复的注释版本）；当前直连 `repo.maven.apache.org`、
     `dl.google.com` 均正常（实测 HTTP 200）。**Android Studio 首次 Sync 时也请保持注释或删除**，
     否则同步会失败。

7. **Windows PowerShell 里执行带引号的 adb / emulator 路径报「意外的标记」**
   - 现象：`"D:\Android\Sdk\platform-tools\adb.exe" devices` → `表达式或语句中包含意外的标记"devices"`。
   - 根因：PowerShell 中位于行首的引号会被解析成**字符串表达式**，而不是要执行的命令；紧随其后的裸词（`devices`）即被视为语法错误。
   - 解决：加**调用运算符 `&`** —— `& "D:\Android\Sdk\platform-tools\adb.exe" devices`；路径不含空格时也可省引号直接写。**CMD（cmd.exe）没有此限制**，故写文档时两者要区分。

8. **`BuildConfig` 在本工程 `app` 模块编译期 `Unresolved reference`（Kotlin）**
   - 现象：`import com.hdu.digest.BuildConfig` 及 `BuildConfig.DEBUG` 全部报 `Unresolved reference: BuildConfig`。
   - 根因：`BuildConfig` 应由 AGP 在 `namespace` 包下生成；本工程编译期未解析到（可能与 `capacitor-android` 作为子模块、AGP 版本/增量缓存有关）。
   - 解决：**不依赖 `BuildConfig`**，改用运行时判断 `ApplicationInfo.FLAG_DEBUGGABLE`：
     `(context.applicationInfo.flags and ApplicationInfo.FLAG_DEBUGGABLE) != 0`，效果等价于 `BuildConfig.DEBUG`，且不挑构建配置。用于 `testNotify` 的 debug-only 门禁与 `getArticles`/`refresh` 返回的 `debug` 标记。

9. **`AlarmManager` 定时通知不要随便用 `setExactAndAllowWhileIdle`**
   - 背景：`testNotify` 需要 10 秒后弹通知。Android 12+ 对 `setExact*` 要求 `SCHEDULE_EXACT_ALARM` 权限（需声明且可能被系统收回）。
   - 解决：用普通 `AlarmManager.set(RTC_WAKEUP, now+10000, pi)`（非精确闹钟，无需额外权限），配合 `PendingIntent.FLAG_IMMUTABLE`；对 10 秒级测试足够准时，且 App 退到后台/设备休眠也能触发。广播接收器 `TestNotifyReceiver` 用 `android:exported="false"` 注册。

10. **`assembleRelease --offline` 失败 ≠ 不能出 release 包（曾误判，已更正）**
   - 现象：`assembleDebug --offline` 成功，而 `assembleRelease --offline` 报
     `No cached version of junit:junit:4.13.2 / org.json:json:20231013 / org.mockito:mockito-inline:5.2.0`，
     失败任务为 `:capacitor-android:generateReleaseLintModel`。
   - **根因（重要）**：这些是 **`capacitor-android` 这个库模块自己声明的单元测试依赖**
     （`releaseUnitTestCompileClasspath`，被 lint 模型任务顺手解析），**与本 App 代码毫无关系**；
     debug 变体早先已构建过、相关产物进了缓存，release 变体的这套解析结果尚未缓存，故仅 `--offline` 时暴露。
   - **解决**：去掉 `--offline`（先确保联网、且 `gradle.properties` 的代理四行已注释）执行
     `./gradlew assembleRelease`，Gradle 会自动补齐缓存，实测 **BUILD SUCCESSFUL（约 1 min）**。
   - 结论：**本机具备产出 release 包的能力**；release 唯一未完成项是「签名」（见「Release 出包与签名」），
     属正常工程配置，不是环境限制。此前「沙箱无法出 release 包」的说法已作废。
   - 另：`ExistingPeriodicWorkPolicy.CANCEL_AND_REENQUEUE`（用于改时间后重排）已用 `javap` 核对，确认存在于 work-runtime 2.9.0 的枚举常量，避免用到不存在的 API。

11. **`www/` 改了前端后 APK 里仍是旧界面**
   - 现象：改完 `www/app.js` 重新 `assembleDebug`，装机后界面没变。
   - 根因：`www/` 是 Web 资源，需先经 `cap copy`（或 `cap sync`）拷进 `android/app/src/main/assets/public/`，Gradle 才打得进去。
   - 解决：改 `www/` 后**先跑 `npx cap sync android`**（或 `npm run sync`）再 `./gradlew assembleDebug`。

12. **筛「今天」却冒出 3 月的老文章 / 通知条数等于全部文章 —— 都是「用抓取日当日期」惹的祸**
   - 现象（两个阶段）：
     * 一期：① 打开 App 默认「今天」筛选毫无效果，列表仍是全部文章；② 每日通知说「新增 N 篇」，N 却等于全部文章条数。
     * 二期：改成「首次入库日」后，用了几天发现 —— **筛「今天」时列表里出现发布日期是 2026-03 的老文章**
       （列表页常年挂着历史文章，它们今天才被我们第一次抓到，于是入库日 = 今天）。
   - 根因：本工程一度存在**两个日期语义**（`published` 发布日 / `added` 入库日），而筛选与通知条数都以 `added` 判定。
     `added` 的任何一种实现都躲不开这个病：写成「本次抓取日」→ 恒等于全部；写成「首次入库日」→ 老文被首次抓到那天又会冒充「今天」。
   - **最终解决（推荐口径）**：**只保留 `published` 一个日期**，列表展示 / 日期筛选 / 通知条数全部以「发布日」为准。
     具体：删掉 `added` 字段与 `stampAdded()` / `seen_added` / `baseline_done` 全部配套逻辑；
     `DailyFetchWorker` 改为 `articles.count { it.published.take(10) == today }`；前端 `inDateRange` 只读 `published`。
   - 代价与取舍：取不到发布日期的文章只在「全部」里出现，不冒充今天；站点当天没发文时首页就是空态 —— 这是**正确**行为。
   - **回归测试（改日期逻辑后建议照跑）**：把 `www/` 拷到临时目录 + 造 `articles.json`
     （建议含：今天发布 / 今天发布但带时分 / 三个月前发布 / 未补零日期 / 无日期 五类），
     用 Playwright 断言「默认只出今天发布的 / 点全部出全部 / 手选 3 月只出 3 月的」。

13. **滚轮选择器缺上下 padding → 选中项贴在顶部而不是中间框内**
   - 现象：设置里「时/分」滚轮明明设的是 08:13，但**高亮项显示在滚轮最上面**，中间的选中框里是别的数字。
   - 根因：`scrollTop = index * 36`（`ITEM_H`）这套算法隐含一个前提 —— 滚动容器上下各留
     `(180-36)/2 = 72px` 内边距，第 i 项才会落在视口正中。原 `.wheel` 只写了 `height:180px` 没有 padding，
     于是 `scrollTop` 把第 i 项顶到了视口**顶端**，而 `.wheel-sel` 选框画在 `top:72px` → 两者错开一行。
   - 解决：`.wheel{ height:180px; padding:72px 0; ... }`（全局 `box-sizing:border-box` 下可视高度仍 180px，
     padding 计入滚动内容，故 i=0 与 i=末项 也能精确居中：最大 `scrollTop` 恰好 = 末项下标 × 36）。
   - **验证手法（推荐复用）**：Playwright 打开页面 → `settingsPanel.hidden=false; wheelPop.hidden=false` →
     `wheelHour.scrollTop=8*36` → 比较 `#wheelHour` 第 9 个子项与 `.wheel-sel` 的中心 y，实测偏差应为 **0**。
     本机 Playwright 未装 chromium，用 `p.chromium.launch(channel="msedge")` 借系统 Edge 即可。

14. **站点日期格式不统一（未补零 / 点分隔）→ 日期筛选与排序全乱**
   - 现象：日期筛选偶发「不该出现的文章出现、该出现的没了」，排序也不对。
   - 根因：旧代码 `DATE_RE` 只按 `\d{4}[-/.年]\d{1,2}[-/.月]\d{1,2}` 抓原文再 `replace("/","-")`，
     于是 `2026-3-2` 被原样保留。日期筛选/排序是**字符串比较**，`"2026-3-2"` 逐字符比 `"2026-10-03"` 时
     在第一位就不等的位置是 `'3'` vs `'1'`，`'3' > '1'` → **`2026-3-2` 被判成晚于 `2026-10-03`**（更荒谬的是 `2026.3.2` 连分隔符都没换，整个比较无意义）。
   - 解决：两侧都补零归一化 ——
     * 原生 `HduFetcher.normalizeDate()`：`DATE_RE` 改为**显式捕获** 年/月/日三段，`String.format("%04d-%02d-%02d")` 输出 `yyyy-MM-dd`；
       月/日越界（站点笔误）返回空串，宁可当「无发布日期」也不让错日期参与筛选。
     * 前端 `pubDate()`：截到 10 位 + 正则补零兜底，兼容 `2026-3-2` / `2026.3.2` / `2026年3月2日` 与 `yyyy-MM-dd HH:mm`。
   - **通用教训**：凡是把日期当字符串比较的地方，**必须先在唯一入口归一化补零**，不要指望数据源格式稳定。

15. **`addEventListener('click', fn)` 会把 Event 当第一个参数传进去 → 刷新函数误判「静默刷新」**
   - 现象：给 `#refresh` 传「手动刷新」标记时写成 `el.addEventListener('click', doRefresh)`，
     而 `doRefresh(announce)` 判定 `announce === true` —— 实际收到的第一个参数是 **PointerEvent**，
     于是永远走静默分支，顶部怎么点都不出现「新增 x 篇文章」。
   - 根因：DOM 事件回调的第一个实参是事件对象，与业务参数位置冲突（同一坑也适用于
     `doRefresh(manual, prev)` 这类多参函数）。
   - 解决：**事件监听里一律包一层显式调用** —— `addEventListener('click', function () { doRefresh(true); })`；
     顺带把「刷新结果回执」抽成 `applyRefreshResult(res, manual, prev)`，`bridge` 缺失的本地预览
     路径（`loadFallback`）复用同一函数，保证 PC 预览与真机行为一致。
   - **通用教训**：凡是「函数既被事件直接绑定、又需要业务参数」的写法都要显式包一层，
     并给事件驱动之外还要用的分支补上参数（此处 `prev` 快照必须在 `bridge.refresh()` **之前**取）。

16. **「数据源连通情况」是从文章反推出来的 → 移除自定义源后那一行不会消失**
   - 现象：删掉自定义数据源后，`#srcList` 里仍留着它的卡片（还标着「连通」），
     而且因为 `.delbtn` 只挂在自定义源行上，此时**连再次删除的入口都没有了**，只能干等下一次刷新。
   - 根因：设置面板的列表不是「数据源清单」，而是把 `state.articles` 按 `site` **聚合**出来的视图。
     源被移除 ≠ 已抓到的文章立刻消失 —— 文章还在 `state.articles` 里，聚合结果自然还在。
   - 解决：`removeSource()` 里**同时**从 `state.sources` 和 `state.articles` 剔除该源
     （按 `site` / `source` 双字段匹配源名），再 `renderSettings() + buildFilters() + render()` 全量重绘，
     最后才调原生 `removeSource` 落盘。这样界面立刻自洽，且与「下次抓取原生也不会再返回它」的最终状态一致。
   - 另：自定义源**尚未抓到任何文章**时也必须可见，因此 `renderSettings()` 会把 `state.sources`
     并进聚合表（`count=0` → 「尚未抓到文章」+ 状态「待抓取」），否则用户刚加完源会以为没保存成功。
   - **通用教训**：由数据反推出来的「配置视图」，任何配置变更都要**同时**处理配置本身与其派生数据，
     否则会出现「删了但看起来还在 / 加了但看起来没加」的错觉。

17. **新增数据源只能复用「标准列表页模板」**
   - 现象：用户新增一个网址后，源出现在列表里但一直是「待抓取 / 尚未抓到文章」。
   - 根因：抓取解析走的是内置的固定模板 —— `HduFetcher.A_RE` 要求文章链接形如
     `href="…page.htm…"`，日期用 `DATE_RE` 从同一 `<li>` 块里捞。这不是通用网页正文抽取器，
     换成 vue/react 渲染、链接不含 `page.htm`、或日期在 JS 里的站点自然解析不出条目。
   - 解决（当前）：**诚实降级** —— 单源失败只 `Log.w` 并继续抓其它源（`fetchAll` 里逐个 `try/catch`），
     列表显示 0 篇 + 「待抓取」，不谎报成功；弹窗里也写清「填栏目列表页而非单篇文章页」。
   - 后续要做真·通用抓取，得引入可配置的 CSS 选择器（列表项 / 标题 / 链接 / 日期四段），
     或改为 WebView 渲染后再抽取（`DrissionPage` 思路在设备端成本较高）。
   - **通用教训**：能力边界要在 UI 上写清楚（「支持标准列表页模板」），不要用「支持任意网站」的暗示换来一堆无效数据源。

---

## 6. 致谢

- [Capacitor](https://capacitorjs.com/) —— 混合原生框架，WebView 承载 Web、原生插件补齐系统能力。
- Android WorkManager / Jetpack —— 可靠的周期后台任务。
- 深信服（Sangfor）WebVPN 主机改写式代理机制 —— 设备端抓取逻辑的对齐参考（来自 `daily_digest/webvpn_backend.py`）。
- 上游 `daily_digest/`（Python 抓取 + 摘要）提供官网板块列表与网页前端。
