<div align="center">

# 杭电每日信息整合推送

在 Android 手机上汇总杭电计算机学院八个栏目的文章，按发布日期筛选，并在每天有新文章时发送本地通知。

<p>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Wujilun06/HDU-daily-info-push" alt="软件许可证 MIT" /></a>
</p>

<p>
  <a href="#安装">安装</a> ·
  <a href="#使用">使用</a> ·
  <a href="#网页预览">网页预览</a> ·
  <a href="#添加数据源">添加数据源</a> ·
  <a href="#常见问题">常见问题</a>
</p>

</div>

## 目录

- [安全](#安全)
- [背景](#背景)
- [安装](#安装)
- [使用](#使用)
- [网页预览](#网页预览)
- [添加数据源](#添加数据源)
- [开发与验证](#开发与验证)
- [常见问题](#常见问题)
- [致谢](#致谢)
- [贡献](#贡献)
- [许可证](#许可证)

## 安全

- 在应用内手动登录学校 WebVPN。客户端将会话保存在设备上，Android 端无需 private_config.json。不要在源码、日志、截图或反馈中附上账号、Cookie 和验证码。
- 添加自定义源时请核对域名，优先使用 HTTPS。列表抓取只对应用生成的校内 WebVPN 代理请求附加登录会话。公网源即使误选「校内」也会直连，所有直连列表请求均不携带 WebVPN Cookie 或来源页。
- 应用需要联网。后台任务涉及唤醒、开机后恢复调度和电池优化设置。Android 13 及以上还需允许通知。可以先手动刷新，再决定是否开启后台提醒。

## 背景

主入口是 [android_app](android_app/)。Kotlin 在设备上读取栏目列表，Capacitor 6 把文章传给 WebView，WorkManager 负责后台调度。日常使用无需在电脑上运行抓取服务。

旧版 `daily_digest/` 流程已移除。[iOS 移植评估](iOS_移植可行性评估.md)记录了平台限制。独立的[公众号实验](wechat_lite_test/README.md)不参与 APK 构建。

## 安装

### 依赖

- Git、Node.js 和 npm。使用仓库中的 `package-lock.json` 安装 Capacitor 依赖。
- JDK 17、Android SDK Platform 34 和 Android 构建工具。可使用 Android Studio 管理 SDK，连接设备时还需 Platform Tools。
- 工程使用 Android Gradle Plugin 8.2.1、Kotlin 1.9.24 和 Gradle 8.2.1。最低 SDK 为 22。

### 构建调试包

以下命令在 Windows PowerShell 中运行。

```powershell
git clone https://github.com/Wujilun06/HDU-daily-info-push.git
cd HDU-daily-info-push\android_app
npm ci
npm run sync
```

**首次构建先检查 [Gradle Wrapper 配置](android_app/android/gradle/wrapper/gradle-wrapper.properties)。** 当前 `distributionUrl` 指向开发机的本地压缩包。若本机没有该文件，将这一行改为对应的官方分发地址，或指向本机已校验的同版本 ZIP。

```properties
distributionUrl=https\://services.gradle.org/distributions/gradle-8.2.1-all.zip
```

通过 Android Studio 指定 SDK，或设置本机的 `ANDROID_HOME`。在 `android_app` 下继续执行：

```powershell
cd android
.\gradlew.bat assembleDebug
adb install -r .\app\build\outputs\apk\debug\app-debug.apk
```

最后一步需要已授权 USB 调试的设备。也可以将 APK 复制到手机安装。分发正式包前单独配置签名，密钥库和本机配置留在本地。

## 使用

1. 启动应用，在设置中确认 WebVPN 状态。按提示登录后等待静默刷新。
2. 首页默认显示今天发布的文章。切换到「全部」或选择日期范围，再按栏目或关键词缩小范围，点击「前往原文」打开学校页面。
3. 手动刷新查看新增篇数。回到前台时会静默刷新。会话失效时先重新登录。
4. 在设置中开启每日通知并选择时间，默认 09:00。WorkManager 按周期调度，系统省电策略可能让实际执行时间推迟。

**手动刷新与每日通知的数字含义不同。** 假设今天第一次读到两篇昨天的公告和一篇今天的新闻，手动刷新会报告新增 3 篇，「今天」列表和每日通知只计 1 篇。当天没有文章时不发文章通知。

## 网页预览

只想检查搜索、分类和日期筛选时，可在仓库根目录用 Python 3 启动静态预览：

```powershell
python -m http.server 8000 --bind 127.0.0.1 --directory android_app/www
```

打开 `http://127.0.0.1:8000/`，选择「全部」查看 [articles.json](android_app/www/articles.json) 中的静态数据。浏览器缺少原生桥接，无法验证 WebVPN、后台抓取和系统通知。

## 添加数据源

在「设置 → 新增数据源」填写名称、栏目列表页地址和访问方式。每个源对应一个列表页。内置栏目可在 [HduFetcher.kt](android_app/native-src/HduFetcher.kt) 的 `BOARDS` 中查看。

| 字段 | 作用 |
| --- | --- |
| `name` | 列表和筛选器中显示的名称 |
| `url` | 含文章链接和日期的栏目页，例如学校的通知公告列表 |
| `vpn` | 开启时仅将 `hdu.edu.cn` 及其子域的列表地址改写为 WebVPN 代理地址。关闭时始终直连。 |

配置保存在 `hdu_prefs.custom_sources`。解析器从列表项中寻找含 `page.htm` 的文章链接及日期。纯 JavaScript 渲染的页面、单篇文章和采用其他链接结构的网站可能没有结果。单个源失败不影响其他源。

## 开发与验证

| 改动 | 同步与验证 |
| --- | --- |
| [网页](android_app/www/) | 在 `android_app` 执行 `npm run build` 复制网页资源。插件有变化时执行 `npm run sync`。 |
| [原生代码](android_app/native-src/) | 手动同步到 [Android 工程](android_app/android/app/src/main/java/com/hdu/digest/)，逐个比较 Kotlin 文件。Capacitor 不会复制这组源码。 |
| [桥接插件](android_app/native-src/HduBridgePlugin.kt) | 同步修改前端调用与返回值。在 `MainActivity.onCreate` 中先注册插件，再调用 `super.onCreate`。 |
| [通知任务](android_app/native-src/DailyFetchWorker.kt) | 分别检查关闭提醒、修改时间、跨日统计和点击通知返回应用。 |

从 `android_app/android` 运行单元测试。[会话隔离回归测试](android_app/android/app/src/test/java/com/hdu/digest/BoardSessionTest.kt)使用合成数据与本机模拟服务，检查直连、代理、重定向和登录失效判断。登录、原文跳转和通知仍需真机验证。

```powershell
.\gradlew.bat testDebugUnitTest
```

公众号实验如需本机配置，参照 [private_config.example.json](private_config.example.json) 和对应实验说明，仅在根目录 `private_config.json` 填写本人获授权的字段。缺少凭据时跳过在线实验。遇到登录失效或频控时停止请求，勿提交抓包日志。

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| 首页为空 | 先选「全部」，再检查 WebVPN 是否跳回登录页、栏目是否匹配列表模板。新源尚未取得文章时显示「待抓取」。 |
| 跨月排序不对 | 统一按 `published` 排序，使用补零的 `yyyy-MM-dd`，避免把 3 月排到 10 月之后。 |
| 点击刷新没有回执 | 点击事件应显式调用 `doRefresh(true)`。刷新前先按链接、缺失时按标题保存快照。 |
| 定时通知没出现 | 核对当天发布数量、通知权限、任务开关和系统电池限制。 |
| Gradle 找不到文件 | 检查本机 SDK 及 Wrapper 地址。中文路径下保留 `android.overridePathCheck=true`。 |

更多 WebVPN、日期处理及调试记录见[安卓开发说明](android_app/README.md)。早期实验中遇到过会话失效与凭据误提交。遇到类似情况应先使凭据失效，再清理历史并核查忽略规则。

## 致谢

感谢杭州电子科技大学计算机学院提供公开栏目信息。客户端使用 [Capacitor](https://capacitorjs.com/) 和 Android Jetpack WorkManager。

## 贡献

请在 [Issues](https://github.com/Wujilun06/HDU-daily-info-push/issues) 提供 Android 版本、脱敏后的栏目结构和复现步骤。计划提交 PR 时请先讨论改动范围，并说明网页预览与真机分别验证了哪些行为。仓库未单独公布 PR 接收规则。

## 许可证

项目原创代码采用 [MIT 许可证](LICENSE)，© 2026 Wujilun06。第三方组件沿用各自许可，学校文章及公众号内容的权利归原权利人所有。
