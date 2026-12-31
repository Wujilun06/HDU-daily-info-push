# 杭电资讯网页服务

iPhone 从主屏幕启动网页后，[bridge.js](bridge.js) 把搜索和刷新界面连接到 Python 后端。[server.py](server.py) 调用 [daily_digest](../daily_digest/) 中的模块抓取、分类和生成摘要。登录、计划调度与推送都在主机上运行。

## 启动

先按[项目首页](../README.md#网页服务部署)设置登录密码，再在 Python 3.11 或 3.12 虚拟环境中启动。公开的 [config.example.yaml](../daily_digest/config.example.yaml) 提供默认栏目。如有本地 `daily_digest/config.yaml`，服务会优先使用它。该文件只保存在本机。

```powershell
# 在仓库根目录执行
python -m pip install -r web\requirements.txt
python web\server.py --port 8088
```

后台启动方式见下方的开机自启说明。

- 首次打开时如无缓存，服务端会抓取已启用的栏目。
- 运行时数据在 `web/data/`（`articles.json` 文章缓存、`details.json` 详情摘要缓存 7 天、
  `sources.json` 自定义源、`notify.json` 推送设置、`subscriptions.json` 推送订阅、
  `scheduler.json` 每日任务记录、`vapid_*.pem` 推送密钥），已 gitignore。
- 可传入 `--port 8090` 修改端口，默认只监听本机回环地址。

## 访问与登录

在主机上用 Tailscale Serve 将 HTTPS 入口指向 `http://127.0.0.1:8088`。先检查现有映射及设备访问权限。仅向获授权的设备提供访问。

本机可访问 `http://127.0.0.1:8088`。手机使用部署者提供的 HTTPS 地址。使用私有网络时，先连接同一网络。

- 服务端依次检查环境变量 HDU_WEB_PASSWORD、HDU_CHAT_CONFIG 指向的 JSON 文件中的 password、根目录 private_config.json 中的 web_password。更改后需重启服务使其生效。
- 后台启动可用 HDU_PYTHON 指定解释器。Web Push 使用 HDU_VAPID_SUBJECT 指定部署者的联系 URI。
- 登录会话由本服务独立维护。
- 有效期 30 天，HttpOnly + SameSite=Lax，https 下自动加 Secure。
- 防爆破：同一 IP 10 分钟内错 5 次，锁 15 分钟。
- 想踢掉所有已登录设备：删 `web/data/sessions.json` 再重启。
- 没配到密码时服务**拒绝登录**（不会退化成无密码）。


## 在 iPhone 上添加到主屏幕

使用已部署的 HTTPS 地址。

1. 在 Safari 打开该地址。
2. 输入密码登录（主屏 App 和 Safari 的存储是分开的，从主屏打开可能要再登一次）。
3. 分享按钮 → **添加到主屏幕** → 添加。
4. 从主屏图标打开：无地址栏、全屏、安全区已适配。

> 手机端的 Service Worker 和 Web Push 需要有效的 HTTPS 地址。

## 部署与升级检查

1. 首次部署时，先在服务主机打开 `http://127.0.0.1:8088/api/health`，确认 `ok` 和 `auth` 都为 `true`。若 `auth` 为 `false`，按上方说明配置登录密码并重启服务。
2. 通过受控的 HTTPS 入口访问，例如 `https://<服务域名>/`。服务和转发程序在同一台主机时，使用 `--host 127.0.0.1` 即可。无需在仓库中写入实际域名、个人目录或登录凭据。
3. 升级前先停掉旧服务，备份 `web/data/` 和本机配置。更新代码、启动单个服务进程，再重新打开主屏幕应用。不要并行启动两个调度器。
4. 分别访问首页和 `/?all=1`，检查日期是否为「今天」和「不限」。退出登录后打开第二个地址，重新登录应仍显示「不限」。

## 数据来源

| 站点 | 栏目 |
|---|---|
| 计算机学院官网 `cs.hdu.edu.cn` | 通知公告、学院新闻、本科教学、研究生教育、招生就业、党建思政、科研信息、学生工作（8 个） |
| 教务处官网 `jwcin.hdu.edu.cn` | 通知公告、考试管理、排课选课、学籍管理、毕业管理、成绩管理（6 个） |

- 教务处只接了**近两年有更新**的栏目；实践教学、综合管理、服务指南、下载中心、新闻动态等多年不更新的没接。
- 先选**来源**，再选**板块**。切换来源会重置板块并更新可选项。日期、来源、板块和关键词在点「查询」或按回车后一起生效。
  卡片标签带前缀（`学院·通知公告` / `教务·考试管理`），因为两站都有「通知公告」。
- 去重规则：链接相同的去掉；**同一站点同标题的也去掉**（教务处「通知公告」和「考试管理」常各发一份同一通知）。
- 学院来源下多一个「**教务处相关**」筛选：把学院站点里属于教务业务的通知挑出来——标题命中教务关键词
  （选课 / 四六级 / 学籍 / 成绩 / 毕业设计 / 教学任务 / 学分 / 评教 / 考试 / 课程 / 实习 / 招生 …），
  或标题与教务处文章相同；只在通知类板块（通知公告 / 本科教学 / 研究生教育 / 招生就业）里找，
  学院新闻、党建、科研、学生工作不算。命中的卡片带一个「转」标记。
  关键词表在 `web/server.py` 的 `_JWC_KEYWORDS`，觉得太宽/太窄直接改那里。

### 栏目未更新时

- 某个启用的栏目请求失败或返回空列表时，保留该站点、该栏目上次的文章和摘要，其他栏目照常更新。链接相同或同一站点内标题相同时，新抓到的文章优先。详情页暂时不可用时，优先保留同链接的已有摘要。
- 首页会提示未更新的栏目数，回退文章标有「缓存」。在「设置 → 数据源连通情况」中可查看具体栏目和保留篇数。没有旧数据的栏目显示「未更新」。所有栏目都失败时，页面保留上次成功更新的时间。
- 恢复抓取后使用新列表并移除提示。删除或停用的栏目不参与下次刷新时的缓存回退。

## 每日定时抓取 + 推送

**服务端每天会自动抓一次**（默认 12:00，可在设置面板改时间）：

- 线程每 30 秒检查一次；到设定时刻就抓全部板块并更新缓存。
- 首次取得有效列表时，按当天发布日期报告新增篇数，并记录本次实际抓到的链接。后续按链接去重，因此昨天发布、今天才抓到的文章也能计入新增。只有缓存的文章不计新增，也不延长去重期限。没有新增仍会发送「今日无新增文章」。
- 每日通知打开 `/?all=1`，便于查看往期文章。登录过期时先进入登录页，验证成功后仍显示全部日期。平时从首页打开继续默认显示今天。
- 服务在启动及跨日后清理 `scheduler.json` 的 `linkLastSeen`，仅保留最近 180 个自然日（含当天）推送统计时实际抓到的链接。即使关闭推送也会清理。过期后再次出现的链接可能重新计入新增。清理不删除文章缓存、订阅或推送投递日志。
- 旧版 `lastPushedLinks` 会自动迁移，先以最近一次推送日期作为记录日期，缺失时使用迁移当天。无需手动修改运行数据。旧版未记录的链接无法补回。
- **补推**：服务启动时如果已经晚于推送时间、当天又还没推过，就在**下一个整点**补推一次
  （15:30 启动 → 16:00 推）。23 点后启动不跨天补，避免半夜弹通知。
- 记录在 `web/data/scheduler.json`；进程重启或电脑休眠醒来后，当天错过的那次会补跑。
- 电脑关机期间不会抓；重新开机启动服务后按上面的补推规则处理。

**推送开关**在设置面板「通知 → 每日通知」：

- 打开时会请求通知权限，并把本设备登记到后端（`subscriptions.json`）。
- 关掉会取消本设备的订阅（服务器不再推给它）。
- 「测试推送」会立刻给所有已订阅设备发一条，用来确认链路。

### iOS 端能不能收到，看这几条

1. **iOS 16.4 及以上**；更低版本没有 Web Push，只能手动打开看。
2. 必须在 Safari 里「添加到主屏幕」，并**从主屏图标打开**再开推送开关
   —— 在 Safari 标签页里申请权限会被拒绝。
3. 地址必须是 **HTTPS 且证书有效**（Tailscale 的 ts.net 证书满足）。
4. 允许通知：系统「设置 → 通知 → HDU 整合」里打开。
5. 使用私有网络时，打开通知中的网页需要连通相应网络。

## 和安卓版的区别（有意为之）

| 能力 | 安卓版 | 网页版 |
|---|---|---|
| 抓取位置 | 手机端 `HduFetcher`（App 内 WebVPN 登录） | 主机端 Python 后端（校内直连，或 `private_config.json` 配 `webvpn_cookie`） |
| 每日定时 | WorkManager，手机端执行 | 服务端线程每天抓取，Web Push 推送 |
| 原文打开 | App 内 WebView 复用 webvpn cookie | 后端 `/original?url=` 抓正文，返回纯文本页 |
| 数据保存 | `SharedPreferences` + `articles.json` | `web/data/*.json` |
| 离线访问 | 数据已落盘 | https 下有 Service Worker 壳缓存；http 没有 |

## 已知限制

- 登录需要有效密码，部署者应通过本地环境或私密配置提供。
- 登录失败有锁（10 分钟 5 次锁 15 分钟），正常使用不受影响。
- 局域网 http 不能注册 Service Worker，所以没有离线缓存、没有推送。
- 每日抓取依赖这台电脑开机且服务在跑；长期 24/7 得让它别关机（或后面搬到云服务器）。
- 自定义数据源仍只认「标准列表页模板」（链接含 `page.htm` + 块内有日期）。
- 推送订阅绑定「地址 + App 安装」：换域名或换端口后要重新开一次推送开关。

## 兼容性备注（Chromium / Safari）

同一份页面代码在两个内核上都能跑，只用了双方都支持的：
`fetch`、`URL`、`localStorage`、`DOMContentLoaded`、`input[type=date]`、
`position:sticky`、`env(safe-area-inset-*)`、`-webkit-overflow-scrolling`。

差异集中在"平台能力"而不是"语法"：

| 点 | Chromium（Chrome/Edge） | Safari（iOS） |
|---|---|---|
| 安装成 App | `beforeinstallprompt` 有安装横幅 | 没有，只能手动「添加到主屏幕」 |
| Service Worker | localhost 可直接用；普通 IP 需 https | 必须 https（或 localhost） |
| 系统通知 / 推送 | 页面开着可用 Notification；关闭后靠 Web Push | 只有主屏 Web App + iOS 16.4+ 才有 |
| `input[type=date]` | 宽度约 168px，挤的时候换行 | 显示更窄，通常一行放得下 |
| 安全区 | 需 `env()` | 同样需要；本页已用 `env(safe-area-inset-*)` |
| 滚动惯性 | 一般 | 需要 `-webkit-overflow-scrolling:touch`（已加） |

结论：**页面代码互相兼容，差别在「能不能装 / 能不能后台推」这类平台能力**，不在渲染。

## 文件

| 文件 | 作用 |
|---|---|
| auth.py / login.html | 登录接口、会话管理与失败次数限制 |
| `server.py` | HTTP 服务 + `/api/*` + 原文代理 + 每日调度线程（标准库，无 web 框架） |
| `push.py` | VAPID 密钥、订阅存储、Web Push 发送（pywebpush） |
| `bridge.js` | `window.Capacitor.Plugins.HduBridge` 的网页版替身（含推送订阅） |
| `app.js` / `styles.css` / `index.html` | 与安卓版同源，网页版略改（推送区、页脚）。**改这里时记得同步 `android_app/www/` 同名文件** |
| `manifest.webmanifest` / `sw.js` | PWA 元数据 / 离线壳 + push 事件处理 |
| `icons/` | 192/512/180/ico 图标 |
| start_hidden.ps1 | 后台启动脚本 |
| `data/` | 运行时数据（gitignore） |

## 开机自启（可选）

Windows 计划任务可设置为用户登录时运行 `web/start_hidden.ps1`。工作目录设为仓库根目录，用 `HDU_PYTHON` 指定安装好依赖的 Python 解释器。启动前确认 8088 端口空闲，避免重复调度。

## 核对推送记录

每次发送结束后，服务向本机 `web/data/push-history.jsonl` 追加一行 JSON。文件随首个批次创建，日志写入失败时在服务标准输出中查找 `[push] history write failed`。可从仓库根目录只读查看最近一次每日推送，含整点补推。

```powershell
Get-Content -LiteralPath .\web\data\push-history.jsonl -Encoding UTF8 |
    ForEach-Object { $_ | ConvertFrom-Json } |
    Where-Object { $_.source -eq 'daily' } |
    Select-Object -Last 1 | ConvertTo-Json -Depth 3
```

- `started_at` 和 `finished_at` 记录服务主机的本地时间及 UTC 偏移。先核对日期，再看 `source`。测试通知标为 `test`，其他未识别的批次标为 `other`。
- `success` 统计推送服务接受的请求数。设备是否展示通知需在设备上确认。`failed` 是失败数，`reasons` 按原因汇总，合计等于失败数。
- 两项均为 0 时先检查 `batch_error`。出现 `subscriptions_unreadable` 表示订阅文件读取或解析失败。没有该字段时表示本轮未找到订阅。
- `expired_subscription` 表示订阅失效，`authorization` 表示鉴权被拒，`rate_limited` 表示限流，其他 HTTP 错误形如 `http_503`。连接问题归入 `timeout`、`tls` 或 `connection`。其余原因分为 `invalid_input`、`webpush_error` 和 `send_error`。

日志仅保留批次时间、来源分类、数量及固定错误类别。订阅端点、密钥、通知正文和原始异常均不写入。更新代码后，已启动的进程会在下次正常启动时加载新版。此前的推送无法从调度日期还原投递结果。

## 故障排查

| 现象 | 看这里 |
|---|---|
| 手机打不开 | 在主机上检查 `http://127.0.0.1:8088/api/health`，再检查 Tailscale 的 HTTPS 转发和设备访问权限 |
| 推送开关打开就失败 | 是否 https、是否主屏打开、系统通知权限是否允许 |
| 到了点没推送 | 先查调度记录的抓取日期和待补推时间，再核对[推送记录](#核对推送记录)中的日期、成功数、失败数及原因 |
| 推送发了但没弹 | iOS「设置 → 通知 → HDU 整合」是否允许；低电量模式可能延后 |
| `pywebpush` 导入失败 | `python -m pip install pywebpush` |
