# 每日信息整合推送 · iOS 原生客户端移植评估（历史资料）

> **在 iPhone 上查看资讯**：按[项目首页](README.md#安装)连接 Tailscale，在 Safari 打开服务主机上的网页并添加到主屏幕。这个流程无需构建 iOS 安装包。
>
> 以下评估仅针对将 Android 客户端的设备端抓取、登录和通知能力移植为独立 iOS 应用。技术选型、成本和工期均为评估当时的记录，不作为当前部署要求。

> 评估对象：安卓工程 `android_app/`（Capacitor 6 混合 App，WebView 前端 + Kotlin 原生桥）。
> 评估日期：2026-10-19
> 方法：基于实际代码（非记忆）逐文件核查原生能力、桥接契约与第三方依赖。

---

## 1. 结论先行（TL;DR）

**技术上可行，但有两个前提性障碍：**

1. **最大障碍不是代码，是构建环境**——iOS 必须在 **macOS + Xcode + Apple 开发者账号** 下才能编译、模拟器调试、真机安装。当前开发机是 Windows（ROG Zephyrus G14），**没有 Mac 就无法产生任何可运行的 iOS 产物**。这是唯一真正的"卡死点"。
2. **「每日 9 点准时推送」在 iOS 上无法严格保证**——Android 用 `WorkManager` 每天定点调度，iOS 的后台模型是"尽力而为"，不能承诺固定时刻触发。需改为「定点本地通知提醒 + 尽力后台抓取」的**降级方案**，用户点开时内容才是最新。

**代码层面**：Web 层零成本复用；原生 4 个 Kotlin 文件需重写为 Swift（约 9 个桥接方法 + 后台/通知重设计），规模中等、无付费第三方 SDK 依赖。
**工作量**：有 Swift/Capacitor-iOS 经验者约 **10–15 人天**；首次接触约 **3–5 周**。
**分发**：免费开发者账号可侧载自用（每 7 天需重签）；上真机长期用需 **$99/年** 付费账号 + TestFlight。

> 范围说明：本文评估的是 `android_app/` 这个 Capacitor App（即 `hdu.edu.cn` WebVPN 抓取部分）。仓库里的 `wechat_lite_test/` 是**独立 Python 脚本**，不在 App 内、不属于本次 iOS 移植范围；若要把公众号能力带上 iOS，应走"后端服务"路线而非 App 内抓取。

---

## 2. 项目结构与技术栈现状

| 层 | 技术 | 平台属性 |
|---|---|---|
| 前端 | 纯 HTML/CSS/JS（`www/`），通过 `window.Capacitor.Plugins.HduBridge` 调原生 | **跨平台** |
| 桥接框架 | Capacitor 6.1（`@capacitor/core` + `@capacitor/android`） | 原生支持 iOS |
| 原生抓取 | `HduFetcher.kt`：`HttpURLConnection` + 正则解析 + `SharedPreferences` | **Android 专属** |
| 原生桥 | `HduBridgePlugin.kt`：9 个 `@PluginMethod` | **Android 专属** |
| 后台/通知 | `DailyFetchWorker.kt`（WorkManager）+ `TestNotifyReceiver.kt`（AlarmManager） | **Android 专属** |
| 登录桥 | `MainActivity.kt`：`CookieManager` 抓 WebVPN cookie + WebView 登录页 | **Android 专属** |

**关键事实**：`capacitor.config.json` 只声明 `appId/appName/webDir/server.androidScheme`，**没有任何 Android 专属插件或第三方 SDK**。这意味着 Web↔原生契约完全由自写的 `HduBridge` 定义，移植时只需在 iOS 侧用 Swift 重实现同一契约即可。

---

## 3. iOS 兼容性分析

### 3.1 Web 层（100% 可复用）
`www/app.js` 调用的全部是**通用 Capacitor API**（`Capacitor.Plugins.HduBridge`、`addListener`、`notifyListeners`），不依赖任何 Android 专有 API。已核查的桥接调用清单：

```
getArticles / refresh / openLogin / openOriginal /
getSources / addSource / removeSource /
getNotifySettings / setNotifySettings / testNotify（debug）/
addListener('articles') / addListener('loginState')
```

→ 这些方法的**名字和参数契约在 iOS 上完全不变**，JS 端几乎零改动（仅可能微调安全区样式）。

### 3.2 原生层（必须 Swift 重写）
见下方映射表。逻辑可复用，API 必须换。

---

## 4. 原生能力 → iOS 映射表

| Android（Kotlin） | iOS 等价实现 | 难度 | 备注 |
|---|---|---|---|
| `HduFetcher` HTTP 抓取（`HttpURLConnection`） | `URLSession` | 中 | WebVPN 主机改写、正则解析、日期补零逻辑可整段照搬思路 |
| `SharedPreferences` 存 cookie/数据源/通知设置 | `UserDefaults`（敏感 cookie 可放 Keychain） | 低 | 键值模型一致 |
| `openFileInput/Output("articles.json")` | `FileManager` 文档目录 | 低 | 文件读写语义一致 |
| `CookieManager.getInstance()` 抓 WebVPN cookie | `WKHTTPCookieStore.getAllCookies`（**异步**） | 中 | iOS 是异步 API，登录捕获逻辑要重写 |
| `MainActivity` WebView 登录页 | `WKWebView` 内嵌登录 + 完成后回调 | 中 | 需保留/还原 Capacitor 的 `WKNavigationDelegate` |
| `WorkManager` 每日定时抓取 | `BGAppRefreshTask` + `UNUserNotificationCenter` 每日本地通知 | **高** | 见 §5.2，时序无法严格保证 |
| `NotificationCompat` 本地通知 | `UNUserNotificationCenter` | 低–中 | 需先 `requestAuthorization` |
| `AlarmManager` 10 秒测试通知（debug） | `UNUserNotificationCenter` 本地通知（带 `timeInterval`） | 低 | debug 专用，优先级低 |
| `BroadcastReceiver` | 无需（直接函数调用） | — | 概念消失 |
| `requestIgnoreBatteryOptimizations` | **无，且不需要** | — | iOS 无此机制，删除即可 |
| `android.R.drawable.ic_dialog_email` | 需提供真实图标资源 | 低 | iOS 必须有图片资源 |

---

## 5. 技术障碍与第三方依赖限制

### 5.1 构建环境（**头号障碍**）
- iOS 编译链：macOS + Xcode（含 iOS SDK）+ 命令行工具。`cap add ios` 必须在 Mac 上跑。
- 当前环境：Windows 笔记本，**无法本地构建/模拟器调试**。可行出路：
  - 借用/购置 Mac（或 Mac mini）；
  - 云 Mac（MacinCloud / 租阿里云 macOS 实例）用于 CI 构建；
  - 免费 Apple ID 仅能在**已连 Mac 的 Xcode** 下侧载，且 7 天过期。
- 结论：这是"能不能做"的先决条件，与代码质量无关。

### 5.2 后台定时抓取与每日推送（**功能降级核心**）
- Android：`WorkManager` 精确 24h 周期 + `AlarmManager` 可控唤醒，基本保证 9:00 弹通知（除非被厂商杀后台，故才有电池白名单引导）。
- iOS：
  - **没有固定时刻的后台执行保证**。`BGAppRefreshTask` 由系统按使用习惯调度，长期不打开 App 可能几天不触发。
  - 可行替代：**`UNUserNotificationCenter` 预先排好"每天 9:00 本地通知"**（这个可以定点），但通知文案里的"今日 N 篇"需要抓取结果——而抓取若在 9:00 前没跑过，通知内容只能是"有更新，点开查看"这类保守文案，或接受内容滞后。
  - 推荐方案：① 每天 9:00 发**固定文案本地通知**（"每日文章已更新，点开查看"）；② 用 `BGAppRefreshTask` 尽力在后台预取；③ 用户点开 App 时 `refresh()` 立即拉最新。这是 iOS 生态下的标准做法。

### 5.3 通知权限模型
- iOS **默认不授权**通知，必须在运行时弹窗申请（`UNUserNotificationCenter.requestAuthorization`）。Android 13+ 同此，但更老版本自动授权。
- 需在首次启动增加授权引导（与 Android 现有 `requestNotificationPermission` 对应，但 iOS 是强制前置）。

### 5.4 Cookie / 登录态捕获
- Android：`CookieManager.getInstance().getCookie(url)` 是**同步**取全部 cookie。
- iOS：`WKHTTPCookieStore` 的 `getAllCookies` 是**异步回调**。登录成功检测（`webvpn-token` 出现）必须从同步轮询改为异步完成回调——这是 `MainActivity.openLoginPage` 移植时最易踩的坑。

### 5.5 存储与文件
- `SharedPreferences` → `UserDefaults`（同步、简单）；敏感 `webvpn-token`/`JSESSIONID` 建议放 **Keychain**（iOS 钥匙串）而非 UserDefaults，安全更优。
- `articles.json` 读写 → `FileManager.url(for: .documentDirectory)`。完全等价。

### 5.6 第三方依赖（**利好**）
- 当前依赖仅：`@capacitor/core`、`@capacitor/android`、`work-runtime`（Android）、标准 AndroidX 库。
- iOS 侧：`@capacitor/ios` + 系统框架（`Foundation`/`WebKit`/`UserNotifications`/`BackgroundTasks`）。
- **无付费 SDK、无闭源二进制、无隐私合规雷区**。WebVPN 抓取是纯 HTTPS + 正则，不依赖任何被 Apple 限制的接口。

### 5.7 App Store 合规（若计划上架）
- 应用抓取 `hdu.edu.cn` 并展示其文章，属"聚合公开信息"，一般可过审；但上架需 $99/年、过审周期、且 WebView 主导的 App 可能被质疑"缺乏原生功能"（4.2 准则风险）。**自用/小范围分发建议走 TestFlight 或侧载，避免上架**。

---

## 6. 工作量与工期估算

> 单位：人天（1 人天 ≈ 6–8 小时专注开发）。前提：已有 Mac + Xcode + 开发者账号。

| 阶段 | 内容 | 工时 | 说明 |
|---|---|---|---|
| 0 | Mac 环境 + 开发者账号 + `cap add ios` + 签名配置 | 0.5 | 环境到位后很快 |
| 1 | Web 层移植：复制 `www/`、加 `viewport-fit=cover`、安全区 CSS 适配 | 0.5–1 | JS 基本不动 |
| 2 | Swift 重写 `HduBridge` 插件（9 方法 + 2 监听） | 2–3 | 桥接契约不变，纯语言翻译 |
| 3 | `HduFetcher` 逻辑移植：`URLSession` + 解析 + 日期归一化 + `UserDefaults`/`FileManager` | 1.5–2 | 算法可复用 |
| 4 | 登录桥：`WKWebView` + `WKHTTPCookieStore` 异步捕获 cookie | 1–1.5 | 异步改造是重点 |
| 5 | 通知与后台重设计：`UNUserNotificationCenter` 授权 + 每日本地通知 + `BGAppRefreshTask` | 2–3 | 含 iOS 后台踩坑 |
| 6 | 真机 + 模拟器测试、与 Android 行为对齐 | 2–3 | 无 Mac 则无法执行 |
| **合计** | | **10–15** | 有经验者；首次接触翻倍至 3–5 周 |

**依赖项（不计入开发工时，但决定能否启动）**：Mac 设备/云 Mac、Apple 开发者账号。

---

## 7. 性能与用户体验影响

| 维度 | iOS 表现 | 对比 Android |
|---|---|---|
| WebView 渲染 | WKWebView 通常**优于** Android System WebView，滚动/首屏更顺 | 持平或更好 |
| 电量 | iOS 后台模型更省电 | 更好 |
| **每日定点推送** | **无法严格保证 9:00**；改为"定点本地通知 + 尽力抓取" | **降级**（核心差异） |
| 通知授权 | 必须用户主动授权，拒绝则无推送 | iOS 更显式 |
| 安全区/刘海 | 需新增 `env(safe-area-inset-*)` 适配，否则内容被刘海/底部条遮挡 | Android 无此问题 |
| 登录体验 | WKWebView 内登录，与 Android 一致 | 持平 |
| 安装/更新 | 侧载 7 天过期（免费账号）或 TestFlight 90 天 | Android 直接装 APK 更自由 |

**主要 UX 回归**：每日"准时推送带最新条数"降级为"准时提醒 + 点开看最新"。这是 iOS 平台限制，非实现缺陷。

---

## 8. 明确结论

**可行，但属于"条件可行"**：
- ✅ 架构上 Capacitor 本就跨平台，Web 层零成本复用，原生逻辑规模中等、无付费依赖——**代码层面障碍不大**。
- ⚠️ **必须首先解决 macOS + 开发者账号**（当前 Windows 环境无法产出 iOS 包）。
- ⚠️ **「每日 9 点准时推送带实时条数」在 iOS 上不成立**，需接受"定点提醒 + 尽力抓取"的降级设计。
- ✅ 若需在 iPhone 上自行安装原生测试包，用免费 Apple ID + 一台 Mac 即可跑通（侧载，7 天续签）；要稳定长期使用则需 $99/年。

---

## 9. 分步实施建议

1. **定目标与前提（先决）**
   - 仅自用还是上架？仅自用推荐 TestFlight/侧载，避免 App Store 4.2 风险。
   - 确认能否获得 Mac（购置/借用/云 Mac）+ 开发者账号。
   - 明确 `wechat_lite_test` 不纳入 App，走后端路线。

2. **准备 Mac 构建环境**
   - 安装 Xcode + 命令行工具；`npm i -g @capacitor/cli`；项目根 `cap add ios`。
   - 配置签名（开发/分发证书 + provisioning profile）。

3. **移植 Web 层**
   - 将 `www/` 整体复制到 iOS 工程 `Public/`。
   - `index.html` 加 `<meta name="viewport" content="... viewport-fit=cover">`；`styles.css` 增加 `padding: env(safe-area-inset-*)` 适配刘海/底部条。
   - 核查 `app.js` 无 Android 专属写法（已确认仅用通用 API）。

4. **Swift 重写原生桥（`HduBridgePlugin.swift`）**
   - 按 §4 映射表实现 9 个方法 + `articles`/`loginState` 监听。
   - `HduFetcher` 算法（WebVPN 改写、正则、`normalizeDate` 补零）原样移植到 `URLSession` 版本。

5. **登录态捕获（重点）**
   - 用 `WKWebView` 加载 `webvpn.hdu.edu.cn`，登录完成后在 `WKNavigationDelegate` 里调 `WKHTTPCookieStore.getAllCookies` **异步**取 `webvpn-token`/`JSESSIONID`，存入 Keychain/UserDefaults，再触发 `onLoginSucceeded` 等价回调。

6. **通知与后台重设计**
   - 首次启动 `UNUserNotificationCenter.requestAuthorization` 申请通知权限。
   - 用 `UNUserNotificationCenter` 排"每天 9:00 本地通知"（文案保守：引导点开查看）。
   - 用 `BGAppRefreshTask` 做尽力后台预取，保证点开时数据较新。
   - README/界面注明：**iOS 不保证 9:00 准时抓取**。

7. **存储迁移**
   - `SharedPreferences` → `UserDefaults`；敏感 cookie → Keychain；`articles.json` → `FileManager` 文档目录。

8. **测试**
   - iOS Simulator 跑通 UI、抓取、登录、通知授权流程。
   - 真机验证：每日本地通知触发、后台预取、点开刷新。
   - 与 Android 版逐项对齐行为差异（尤其后台时序）。

9. **分发**
   - 自用：免费账号侧载（记得 7 天续签）或 $99 账号 + TestFlight。
   - 不上架 App Store（规避 4.2 风险）。

---

## 11. 无 Mac 所有权的替代方案（云端 / CI 构建）—— 2026-10-19 补

> 上一版把"无 Mac 环境"列为头号阻塞，前提是"必须自己拥有一台 Mac"。经本轮调研，**这个前提不成立**：你不需要*拥有* Mac，只需要*访问* macOS 计算资源——而云端 Mac / CI runner 提供了合法、稳定的访问方式。本项目的 Capacitor 技术栈恰好是这类方案最成熟的场景。

### 11.1 先澄清一个误区：不存在"Xcode for Windows"
- Xcode 只能跑在 macOS 上，Apple 从未发布 Windows/Linux 版，**网上流传的「Xcode for Windows / PC 移植版」要么是诈骗/恶意软件，要么本质就是「远程连云端真 Mac」的伪装**（搜到的 appbuilder24、macrent、swiftkvm 等 2026 年文章均明确："Treat any Xcode for Windows download as a red flag"）。
- 黑苹果（Hackintosh）/ macOS 虚拟机 / Darling（Linux 跑 macOS 程序）**均不可行**：违反 Apple EULA、更新即崩、无法通过公证与上架；Darling 连 Xcode GUI 都跑不起来。
- **硬约束仍在**：无论走哪条路，`xcodebuild` 归档、codesign 代码签名、`notarytool` 公证、`altool/Transporter` 上传 App Store Connect **必须在真实 macOS 上执行**。区别在于这台 macOS 在哪——你的桌上 vs 数据中心。

### 11.2 真正可行的三条"无本地 Mac"路径（对本项目排序）

**路径 A：CI runner 自动化构建（Capacitor 最佳路线，强烈推荐）**
- 在 Windows 上写代码 → 推送 GitHub → GitHub Actions 的 macOS runner / Codemagic 的云 Mac 执行：
  `npm ci` → `npm run build` → `npx cap sync ios` → `xcode-project use-profiles`（注入签名）→ `xcodebuild archive` → 导出签名 IPA → 上传 TestFlight。
- **已有多个真实 Capacitor 案例零 Mac 上架**：
  - Citolex（DEV.to）：Capacitor + 少量原生 Swift 插件，**全程 GitHub Actions 构建签名，作者不持有 Mac**，已上架 App Store。
  - note.com 个人记录：HTML/CSS/JS + Capacitor，用 **Codemagic 免费档（500 分钟/月）** 构建，仅花 $99/年 开发者费，两周从付款到上架。
  - Capgo 官方博客给出 Capacitor iOS 的 `codemagic.yaml` 完整模板。
- **2026 价格信号**：
  - GitHub Actions：公开仓库 macOS 构建分钟**免费**；私有仓库每月有免费额度，超出按~10× Linux 分钟计费。
  - Codemagic：个人免费档 **500 分钟/月**；够本项目这种体量的偶发构建。
- 代价：需一次性配置代码签名（证书 + provisioning profile 存为加密 Secrets），调试签名问题较繁琐（证书/Profile 名称需逐字符匹配）。

**路径 B：云端 Mac 按需租用（交互式，适合需要点 Xcode GUI / 真机调试）**
- MacStadium / MacinCloud / AWS EC2 Mac / MacRent / VpsGona 提供真 Mac mini（M1/M2/M4）远程 SSH/VNC。
- 2026 价格：约 **$15–20/天 或 $100/月** 起（AWS EC2 Mac `mac1.metal` $0.649/h、`mac2.metal` $1.179/h，注意多为 24h 最低计费）。
- 适合：需要 Xcode 图形界面排错、需要 Simulator 真交互调试、需要本地 Keychain 管证书。
- 代价：持续订阅费；远程桌面有延迟；敏感证书要上传云机（安全风险，仅最终打包阶段用）。

**路径 C：买一台 Mac mini（长期高频开发才划算）**
- 2026 入门款约 $799 起（一次性）。若 iOS 是长期方向、每周都改，买比租划算。
- 本项目当前是"评估 + 可能偶发维护"，**不首选**。

### 11.3 本项目专属坑（Capacitor on Windows）
- ⚠️ **`npx cap sync ios` 在 Windows 上会改写 `Package.swift` 等文件路径，macOS 不接受** → 规则：**让 CI 机器执行 `cap sync ios`，不要从 Windows 提交 `ios/` 同步结果**（dev.to 实测踩过）。
- 签名debug 循环是主要时间黑洞（多数人卡在证书/Profile 不匹配），建议 CI 里加一步"构建前校验 Team ID / Bundle ID 与 Profile 一致"提前报错。

### 11.4 修正后的结论
- **不再是"无 Mac 不可行"，而是"不持有 Mac 也可行"**——前提是接受：(1) 付 $99/年 Apple 开发者费（所有路径都避不开）；(2) 构建/签名交给云端或 CI；(3) 本地无法用 Xcode 图形界面调试，排错靠 CI 日志。
- 对**本项目（Capacitor 混合 App）**，路径 A（CI 自动化）是性价比最高、证据最充分的方案；路径 B 作为交互式调试兜底。

---

## 10. 关键风险与缓解

| 风险 | 概率 | 影响 | 缓解 |
|---|---|---|---|
| 无 Mac 环境，无法构建 | 已消解（2026-10-19） | — | 不持有 Mac 也可行：CI runner（GitHub Actions/Codemagic）或云端 Mac 承担 `cap sync ios`+归档+签名；详见第 11 节 |
| 云端/CI 代码签名配置繁琐 | 中 | 上线延迟 | 证书/Profile 存加密 Secrets；CI 内加"构建前校验 Team/Bundle ID"提前报错 |
| `cap sync ios` 在 Windows 改写路径致 macOS 不接受 | 高（若从 Win 提交） | 构建失败 | 规则：`cap sync ios` 只交给 CI 跑，不提交 Windows 产出的 `ios/` 同步结果 |
| iOS 后台无法定点推送 | 确定 | 核心功能降级 | 接受"提醒 + 尽力抓取"设计，提前告知用户 |
| `WKHTTPCookieStore` 异步改造遗漏 | 中 | 登录态丢失 | 在 `getAllCookies` 回调内统一处理，加单测 |
| 免费账号 7 天过期 | 确定（若免费） | 体验中断 | 改用 $99 TestFlight，或写续签提醒 |
| ATS 拦截非 HTTPS 请求 | 低 | 抓取失败 | 当前均 HTTPS；若引入 HTTP 需 `NSAppTransportSecurity` 例外 |
| App Store 4.2 拒审 | 中（若上架） | 无法上架 | 走 TestFlight/侧载，不上架 |

---

*附：本次评估依据的实际文件 —— `capacitor.config.json`、`native-src/{HduBridgePlugin,HduFetcher,DailyFetchWorker,TestNotifyReceiver,MainActivity}.kt`、`android/app/src/main/AndroidManifest.xml`、`android/app/build.gradle`、`www/app.js`（桥接调用清单）。*
