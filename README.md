<div align="center">

# 杭电每日信息整合推送

用 iPhone 通过 Tailscale 访问杭电资讯网页，从主屏幕查看计算机学院和教务处的公告、教学信息和新闻。

<p>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/Wujilun06/HDU-daily-info-push" alt="软件许可证 MIT" /></a>
</p>

<p>
  <a href="#安装">添加到主屏幕</a> ·
  <a href="#使用">日常使用</a> ·
  <a href="#网页服务部署">部署服务</a> ·
  <a href="#android-适配">Android 适配</a> ·
  <a href="#常见问题">常见问题</a>
</p>

</div>

## 目录

- [安全](#安全)
- [背景](#背景)
- [安装](#安装)
- [使用](#使用)
- [网页服务部署](#网页服务部署)
- [Android 页面预览](#android-页面预览)
- [Android 适配](#android-适配)
- [开发与验证](#开发与验证)
- [常见问题](#常见问题)
- [致谢](#致谢)
- [贡献](#贡献)
- [许可证](#许可证)

## 安全

网页供获授权的设备通过 Tailscale 访问。请私下分享访问地址，避免在公开文档、截图和问题反馈中暴露设备名、内网地址、登录凭据或文章中的个人信息。添加到主屏幕只会保存访问入口，打开页面时仍需有权连接服务主机。

服务端的本机配置放在仓库根目录的 `private_config.json`，字段见 [配置样例](private_config.example.json)。请将运行数据、密钥、推送订阅、登录信息和截图保留在本机，提交前检查暂存区。

## 背景

日常使用的入口是 **iPhone 主屏幕上的网页**。网页由一台 Windows 主机提供，Tailscale 负责连接手机与主机。读者只需要网页地址和相应的访问权限，无需编译客户端。

| 使用场景 | 从哪里开始 | 数据与运行方式 |
| --- | --- | --- |
| 在 iPhone 上查阅资讯 | [添加到主屏幕](#安装) | Safari 打开服务主机的网页，登录后查看资讯 |
| 部署或维护网站 | [网页服务部署](#网页服务部署) | [web/](web/) 提供页面、接口与调度，[daily_digest/](daily_digest/) 负责抓取和处理 |
| 在 Android 上独立使用 | [Android 适配](#android-适配) | Kotlin 在设备端抓取，WebView 展示结果，WorkManager 调度通知 |
| 调试 Android 内嵌页面 | [Android 页面预览](#android-页面预览) | 浏览器读取静态样例，不连接实际服务 |

网页端从 [web/server.py](web/server.py) 启动，使用 [web/index.html](web/index.html) 和 [web/app.js](web/app.js)。Android 的内嵌页面在 [android_app/www/](android_app/www/)，两套前端需要分别维护。[公众号实验](wechat_lite_test/README.md)保留为独立的测试工具。

## 安装

### 依赖

- 服务主机已运行资讯网页服务，主机与 iPhone 都已连接 Tailscale，手机有权访问该服务。
- 已取得部署端提供的完整网页地址，包括所需的协议、端口和路径。设备显示在线，只能说明网络连接状态，还需确认网页服务可用。参见 [Tailscale 设备连接指南](https://tailscale.com/docs/how-to/connect-to-devices)。

### 添加到主屏幕

1. 在 iPhone 上打开 Tailscale 并连接。在 Safari 中打开已部署的资讯首页，确认文章列表能正常加载。
2. 在 Safari 菜单中选「共享」→「添加到主屏幕」。找不到该项时，滚动到共享列表底部，选择「编辑操作」。
3. 如果系统显示「作为网页 App 打开」，可打开此选项。可将名称设为「杭电资讯」，轻点「添加」。
4. 返回主屏幕，轻点新图标。确认打开的是资讯首页，并能查看文章。

不同 iOS 版本的菜单位置可能不同，详见 [Apple 的 Safari 使用说明](https://support.apple.com/zh-cn/guide/iphone/iphea86e5236/ios)。这条使用路线无需 Xcode、开发者账号或侧载签名。[原生 iOS 移植评估](iOS_移植可行性评估.md)仅供开发独立客户端时参考。

## 使用

日常查看时，先确认 Tailscale 已连接，再轻点主屏幕图标。首页默认显示今天发布的文章。查看往期信息时，可选择「近 7 天」「不限」，或在「自定义」里填写起止日期。

选择来源和板块，或输入标题、摘要中的关键词。出现「待查询」时，列表仍显示上一次的结果。点「查询」或按键盘搜索键后，列表会显示「已查询」、匹配篇数和生效的条件。右上角的刷新按钮只更新数据。轻点文章展开摘要，再点「前往原文」查看详情。学校原文可能另需 WebVPN 登录。

```text
iPhone 主屏幕 → 资讯首页 → 选择条件 → 查询 → 展开文章 → 前往原文
```

主机上的服务进程负责网页端的定时更新。iPhone 通过网页读取结果。Web Push 需要用户授权并订阅，添加图标本身不会启用通知。Android 的 WorkManager 任务在 Android 设备上独立运行。

从网页每日通知进入时，日期自动选「不限」，重新登录后也保留该选择。推送统计会在 180 天内按链接去重。某个栏目暂时抓不到文章时，页面会标记沿用的缓存，可在设置中查看受影响的栏目。详见[升级与验证步骤](web/README.md#部署与升级检查)。

## 网页服务部署

推荐使用 Python 3.11 或 3.12。从仓库根目录运行以下 PowerShell 命令。已有服务的主机上，请先在独立副本验证，避免两个调度器写入同一份缓存。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r web\requirements.txt
if (!(Test-Path -LiteralPath private_config.json)) {
    Copy-Item -LiteralPath private_config.example.json -Destination private_config.json
}
notepad private_config.json
```

在本地 JSON 中把 `web_password` 设为独立的强密码。仅在校外需要代理时填写本人获授权的 `webvpn_cookie`。可选的模型摘要需在本地配置中填写 `llm_api_key`，并在栏目配置中启用。启用前确认文章内容可以发送到选定的模型服务。

```powershell
.\.venv\Scripts\python.exe web\server.py --host 127.0.0.1 --port 8088
```

先在服务主机访问 `http://127.0.0.1:8088/api/health`，检查 `ok` 和 `auth`。再打开首页登录。手机使用 Tailscale Serve 提供的私有 HTTPS 地址，转发目标为本机 8088 端口。已有映射时先核对转发目标。详见[网页部署说明](web/README.md)。

[栏目样例](daily_digest/config.example.yaml)内置计算机学院和教务处的 14 个列表页。自定义部署可复制为同目录的 `config.yaml`，服务优先读取本地文件。缺少登录密码时服务拒绝登录。抓取进程默认每天 12:00 按服务主机时间执行，通知设置可调整时刻。重启前先确认备份了 `web/data/` 和本地配置，避免丢失订阅、密钥和调度记录。

## Android 页面预览

开发者可用 Git 和 Python 3 在电脑上预览[Android 内嵌页面](android_app/www/index.html)。在 PowerShell 中运行以下命令。

```powershell
git clone https://github.com/Wujilun06/HDU-daily-info-push.git
cd HDU-daily-info-push
python -m http.server 8000 --bind 127.0.0.1 --directory android_app/www
```

在同一台电脑上打开 `http://127.0.0.1:8000/`，选「不限」并点「查询」，查看 [articles.json](android_app/www/articles.json) 中的样例。这是 Android 页面调试入口，iPhone 主屏幕应使用部署后的网页服务地址。

[app.js](android_app/www/app.js) 在浏览器里没有原生桥接时读取同目录的 JSON，点击刷新会重新读取该文件。只启动静态服务器不会抓取新文章。网页清单见 [manifest.webmanifest](android_app/www/manifest.webmanifest)。

## Android 适配

[Android 客户端](android_app/README.md)是多平台适配路线之一。它使用 Capacitor 6 和 Kotlin，在手机上独立抓取杭电计算机学院八个栏目。下列操作仅适用于 Android。

### Android 构建依赖

- Git、Node.js 和 npm。使用仓库中的 `package-lock.json` 安装 Capacitor 依赖。
- JDK 17、Android SDK Platform 34 和 Android 构建工具。可使用 Android Studio 管理 SDK，连接设备时还需 Platform Tools。
- 工程使用 Android Gradle Plugin 8.2.1、Kotlin 1.9.24 和 Gradle 8.2.1。最低 SDK 为 22。

### 构建调试包

以下命令从仓库根目录开始。

```powershell
cd android_app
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

### 登录与通知

- 在应用内手动登录学校 WebVPN。客户端将会话保存在设备上，Android 端无需 private_config.json。不要在源码、日志、截图或反馈中附上账号、Cookie 和验证码。
- 添加自定义源时请核对域名，优先使用 HTTPS。列表抓取只对应用生成的校内 WebVPN 代理请求附加登录会话。公网源即使误选「校内」也会直连，所有直连列表请求均不携带 WebVPN Cookie 或来源页。
- 应用需要联网。后台任务涉及唤醒、开机后恢复调度和电池优化设置。Android 13 及以上还需允许通知。可以先手动刷新，再决定是否开启后台提醒。

1. 启动应用，在设置中确认 WebVPN 状态。按提示登录后等待静默刷新。
2. 首页默认显示今天发布的文章。选好日期、板块或关键词后点「查询」。展开文章，点击「前往原文」打开学校页面。
3. 手动刷新查看新增篇数。回到前台时会静默刷新。会话失效时先重新登录。
4. 在设置中开启每日通知并选择时间，默认 09:00。WorkManager 按周期调度，系统省电策略可能让实际执行时间推迟。

**手动刷新与每日通知的数字含义不同。** 假设今天第一次读到两篇昨天的公告和一篇今天的新闻，手动刷新会报告新增 3 篇，「今天」列表和每日通知只计 1 篇。当天没有文章时不发文章通知。

### 添加数据源

在「设置 → 新增数据源」填写名称、栏目列表页地址和访问方式。每个源对应一个列表页。内置栏目可在 [HduFetcher.kt](android_app/native-src/HduFetcher.kt) 的 `BOARDS` 中查看。

| 字段 | 作用 |
| --- | --- |
| `name` | 列表和筛选器中显示的名称 |
| `url` | 含文章链接和日期的栏目页，例如学校的通知公告列表 |
| `vpn` | 开启时仅将 `hdu.edu.cn` 及其子域的列表地址改写为 WebVPN 代理地址。关闭时始终直连。 |

配置保存在 `hdu_prefs.custom_sources`。解析器从列表项中寻找含 `page.htm` 的文章链接及日期。纯 JavaScript 渲染的页面、单篇文章和采用其他链接结构的网站可能没有结果。单个源失败不影响其他源。

## 开发与验证

在 iPhone 上验证网页时，分别从 Safari 和主屏幕打开同一个页面，检查加载、刷新、筛选和原文跳转。主机端更新后，再从手机核对一篇已知文章的标题和发布日期。

### 网页服务

定时任务执行后，可按[推送记录说明](web/README.md#核对推送记录)在主机本地查看发送时间、成功数、失败数和脱敏原因。

安装网页依赖后，在仓库根目录运行离线测试。测试使用临时数据目录、合成文章和随机回环端口，覆盖登录、资源访问、去重、缓存读写及定时补推判断。

```powershell
.\.venv\Scripts\python.exe -B -m unittest discover -s tests -v
```

### 前端交互

安装 Python Playwright 后，在已安装 Edge 的电脑上运行 `python tests/check_ui.py --channel msedge`。脚本用模拟数据检查网页和 Android 内嵌页的查询、刷新、日期范围和空结果。可加 `--shots web/.shots/query-preview` 保存预览图。

在仓库根目录运行 `node --test tests/test_notifications.cjs`，用模拟窗口验证每日通知的跳转和窗口复用。浏览器测试还覆盖登录过期后的日期选择、缓存提示和栏目恢复。这些测试不会向真实设备发送通知。

### Android 工程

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

### 公众号实验

如需本机配置，参照 [private_config.example.json](private_config.example.json) 和对应实验说明，仅在根目录 `private_config.json` 填写本人获授权的字段。缺少凭据时跳过在线实验。遇到登录失效或频控时停止请求，勿提交抓包日志。

## 常见问题

| 现象 | 排查方法 |
| --- | --- |
| iPhone 无法打开网页 | 先在 Safari 打开同一地址。检查手机与主机的 Tailscale 连接、访问权限、主机休眠状态及网页服务是否正在运行。 |
| Safari 可打开，主屏幕图标打不开 | 从 Safari 核对当前首页地址，尤其是端口和路径。地址已变更时重新添加图标。 |
| 网页能打开，但没有新文章 | 选择「不限」并点「查询」排除日期筛选。若主机上的页面也未更新，检查部署端的数据更新时间。静态预览只读取样例。 |
| 列表能打开，学校原文要求登录 | Tailscale 提供主机访问通道。学校页面的身份验证由学校系统单独处理。 |

### Android 常见问题

| 现象 | 排查方法 |
| --- | --- |
| 首页为空 | 先选「不限」并点「查询」，再检查 WebVPN 是否跳回登录页、栏目是否匹配列表模板。新源尚未取得文章时显示「待抓取」。 |
| 跨月排序不对 | 统一按 `published` 排序，使用补零的 `yyyy-MM-dd`，避免把 3 月排到 10 月之后。 |
| 点击刷新没有回执 | 点击事件应显式调用 `doRefresh(true)`。刷新前先按链接、缺失时按标题保存快照。 |
| 定时通知没出现 | 核对当天发布数量、通知权限、任务开关和系统电池限制。 |
| Gradle 找不到文件 | 检查本机 SDK 及 Wrapper 地址。中文路径下保留 `android.overridePathCheck=true`。 |

更多 WebVPN、日期处理及调试记录见[安卓开发说明](android_app/README.md)。早期实验中遇到过会话失效与凭据误提交。遇到类似情况应先使凭据失效，再清理历史并核查忽略规则。

## 致谢

感谢杭州电子科技大学计算机学院提供公开栏目信息。网页使用 Tailscale 连接设备。Android 客户端使用 [Capacitor](https://capacitorjs.com/) 和 Android Jetpack WorkManager。

## 贡献

请在 [Issues](https://github.com/Wujilun06/HDU-daily-info-push/issues) 说明使用入口、系统版本和复现步骤。网页问题请区分 Safari、主屏幕和本机预览。Android 问题请说明设备端抓取和通知情况。计划提交 PR 时请先讨论范围，并附上脱敏后的验证结果。仓库未单独公布 PR 接收规则。

## 许可证

项目原创代码采用 [MIT 许可证](LICENSE)，© 2026 Wujilun06。第三方组件沿用各自许可，学校文章及公众号内容的权利归原权利人所有。
