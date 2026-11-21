# wechat_lite_test —— 个人微信 cookie 抓取公众号文章

> 这是「**通道一：个人微信 cookie**」的实现：**用你个人微信（聊天号）的会话 Cookie，读取某个指定公众号的历史文章**。
> 另有「**通道二：公众平台后台 appmsg（方案 a）**」见第 5 节——用你自己的公众号后台拉历史文章，做了低频 + 退避改造，同样可用，见 `appmsg_backend.py` / `run_appmsg.py`。

---

## 1. 工作原理（一句话）

```
你的个人微信会话(Cookie)  ──►  mp.weixin.qq.com/mp/profile_ext?action=getmsg&__biz=<目标号>
                                      │
                                      ▼
                              返回该公众号的历史文章 JSON
```

- 端点：`https://mp.weixin.qq.com/mp/profile_ext?action=getmsg&__biz=<目标号>`
- 凭证：**个人微信会话 Cookie**，需要这几个字段：`pass_ticket` / `wxuin` / `wxtokenkey`
- ⚠️ **`appmsg_token` 不在 Cookie 里**，它只存在于 `profile_ext` 请求的 **URL 查询串**（`&appmsg_token=...`），由微信客户端打开文章时当场签发（分钟级有效）。脚本会从你提供的 URL 里单独取它。
- 一次只抓 **一个** `__biz` 对应的公众号（想抓多个就配多个账号）

> ⚠️ **脚本本身不执行任何登录 / 扫码 / 打开浏览器抓凭证。**
> 所有需要账号凭证的环节由你（用户）在微信客户端侧完成，脚本只读取你已经填好的 cookie 字符串。

---

## 2. 你需要提供两样东西

| 字段 | 含义 | 怎么拿 |
|------|------|--------|
| `wechat_cookie` | 个人微信会话 Cookie 整段 | 见第 3 节抓包取得 |
| `wechat_biz` | 目标公众号的 `__biz` 参数 | 见第 3 节（抓包时 URL 里就有），或从任意该号文章链接里取 `&__biz=Mz...` 那段 |

多账号时改用 `wechat_accounts` 列表（每项可单独带 `cookie`，也可共用全局 `wechat_cookie`）。

---

## 3. 如何取得 cookie + __biz（由你本人操作）

当微信客户端在浏览某个公众号的历史文章时，会发起 `profile_ext?action=getmsg` 请求。
**抓到这一次请求，就能同时拿到 `__biz`（在 URL 里）和 `Cookie`（在请求头里）。**

### 方法 A：PC 微信 + Fiddler / Charles（推荐，最稳）
1. 电脑安装 Fiddler（或 Charles），并信任其根证书以解密 HTTPS。
2. 打开 PC 微信，进入目标公众号，向上滑动浏览它的历史文章（这会自动触发 `profile_ext` 请求）。
3. 在抓包工具里过滤 `mp.weixin.qq.com/mp/profile_ext`：
   - **请求 URL 中的 `__biz=...`** → 这就是 `wechat_biz`。
   - **该请求 URL 里的 `&appmsg_token=...`** → 这就是 `wechat_appmsg_token`（**不在 Cookie 里**！）。
   - **该请求的 Request Headers 里的 `Cookie:` 整段**（含 `pass_ticket=...; wxuin=...; wxtokenkey=...`）→ 这就是 `wechat_cookie`。
4. **立刻使用**：`appmsg_token` 仅分钟级有效，`pass_ticket` 约 1–2 小时，过期需重新抓。

> 💡 嫌手动复制容易出错？看第 3.5 节的 **`capture_helper.py`**：把 Fiddler/Charles 导出的文件丢给它，自动抽好全部字段并写进 `private_config.json`。

### 3.5 懒人法：用 `capture_helper.py` 自动落盘（推荐）

与其手动从抓包里复制四段字符串，不如让脚本从抓包**导出文件**里自动解析：

1. 在 Fiddler/Charles 里选中包含 `profile_ext?action=getmsg` 的会话，
   - Fiddler：菜单 `File → Export Sessions → Selected Sessions → HTTPArchive v1.2` 存成 `.har`；或 `Save → Sessions → in ArchiveZip` 存成 `.saz`。
   - Charles：`File → Export → HAR (HTTP Archive)` 存成 `.har`。
2. 把导出的 `.har` / `.saz` 放到 `wechat_lite_test/` 目录（或用参数指定路径），运行：

   ```bash
   python capture_helper.py                 # 扫描目录内 *.har/*.saz/*.txt
   python capture_helper.py session.har     # 指定单个文件
   python capture_helper.py --dry-run session.har   # 只预览，不写文件
   ```

3. 脚本自动抽取每个请求的 `__biz` / `appmsg_token`(URL) / `pass_ticket`(URL 优先) / `Cookie`(请求头)，
   并直接写进项目根 `private_config.json`（`appmsg_token` 缺失时会显式警告）。
4. 之后直接 `python run.py`（或双击 `run_wechat.bat`）即可抓取。

> 也支持纯文本 `.txt`：把单个请求的「首行 `GET <URL> HTTP/1.1` + 头部（含 `Cookie:`）」粘进去即可。
> 同样：脚本只解析你给的文件，不联网、不登录、不扫码。

### 方法 B：安卓微信 + 抓包 App（如 HttpCanary / 小黄鸟）
1. 手机安装抓包 App，按引导安装并信任其 CA 证书。
2. 打开微信进入目标公众号、滑动历史，抓取 `profile_ext` 请求，取 URL 的 `__biz` 与请求头 `Cookie`。

> 微信 PC/手机内置浏览器无法用 F12 DevTools 直接看，所以走"系统级抓包"是标准做法。
> 拿到的是**你自己的会话**，只用于读取已关注的公开公众号内容，不触及他人账号。

---

## 4. 把凭证填进 private_config.json（项目根）

编辑仓库根的 `private_config.json`（已被 `.gitignore` 忽略，不会入库），加入：

```json
{
  "wechat_cookie": "pass_ticket=xxxx; wxuin=xxxx; wxtokenkey=xxxx",
  "wechat_biz": "MzA3OTA0OTkwNw==",
  "wechat_appmsg_token": "从 profile_ext 请求 URL 里的 appmsg_token= 取得",
  "wechat_pass_ticket": "可选，缺省时回退用 Cookie 里的 pass_ticket",
  "wechat_name": "杭电计算机学院"
}
```

或（多账号）：

```json
{
  "wechat_accounts": [
    {"name": "杭电计算机学院", "biz": "MzA3OTA0OTkwNw==", "cookie": "pass_ticket=...; appmsg_token=...; wxuin=...; wxtokenkey=..."},
    {"name": "杭州电子科技大学", "biz": "MzA3...", "cookie": "..."}
  ]
}
```

> 填完告诉我，由我执行抓取（或你自行 `python run.py`）。**不要**把含 cookie 的 `private_config.json` 提交到 git。

### 4.2 通道二凭证（公众平台后台 appmsg / 方案 a）—— `mp_*` 字段

通道二**不需要个人微信的 appmsg_token**，而是用**你自己的公众号后台**去拉任意号的历史文章。
凭证同样只由你本人登录后通过浏览器 DevTools 复制，脚本只读取、不登录。

| 字段 | 含义 | 怎么拿 |
|------|------|--------|
| `mp_token` | 后台 URL 里的 `token=xxx` | 登录 mp.weixin.qq.com 后，地址栏形如 `...&token=1234567890&...`，复制 `token=` 后面那段 |
| `mp_cookie` | 后台会话 Cookie 整段 | 后台任意页面的 DevTools → Network → 任选一个 `cgi-bin` 请求 → Request Headers 里的 `Cookie:` 整段复制 |
| `mp_accounts` | 要抓的目标号列表 | 每项 `{"name": "公众号名"}`；若已知 `fakeid` 可填 `"fakeid": "..."` 省去 searchbiz 一步（见下） |
| `mp_max_pages`（可选） | 每号抓几页，默认 3 | 每页固定 5 篇 |
| `mp_request_interval`（可选） | 页间间隔秒，默认 30 | 调大更稳，调和 200013 频率限制 |

> 个人订阅号就够（免费、免认证）。登录后台后走「素材管理 → 新建图文 → 超链接 → 公众号文章 → 选择其他公众号」，
> 这个后台交互背后正是 searchbiz + appmsg?action=list_ex 两个接口，本脚本直接复用之。
> 凭证通常 4–7 天过期，过期会返回非 0 `ret`，届时重登刷新 `mp_cookie` / `mp_token` 即可。

```json
{
  "mp_token": "<地址栏 token= 后面那段>",
  "mp_cookie": "<后台 devtools 复制的 Cookie 整段>",
  "mp_accounts": [
    {"name": "杭电计算机学院"},
    {"name": "杭州电子科技大学", "fakeid": "<可选>"}
  ],
  "mp_max_pages": 3,
  "mp_request_interval": 30
}
```

---

## 5. 运行

```bash
cd wechat_lite_test
python run.py                # 读取 private_config.json，抓取全部配置账号
python run.py --cookie "..." --biz "..." --name "测试号"   # 临时命令行调试
```

产出（脚本所在目录）：
- `<名称>_articles.json` —— 每账号一份原始文章列表
- `<名称>_report.md` —— 每账号一份按时间分组的统计报告
- `汇总_report.md` —— 全部账号汇总

底层库也可单独调用：`python scraper.py`（缺配置会打印清晰的填写指引并退出，不联网）。

### 5.1 一键运行脚本（run_wechat.bat）

目录里已附带 `run_wechat.bat`，**双击即可运行**，无需手动配置环境：

- 自动 `cd` 到脚本自身所在目录，再执行 `python run.py`；
- Python 解释器自动探测：优先用本项目约定的 `C:\Users\WJL\AppData\Local\Programs\Python\Python311\python.exe`，找不到时回退 `py` / `python`；
- **出错时（含未填 cookie）**：屏幕显示 `[ERROR]` 与"去看 README.md"提示，并**暂停**等你确认（按任意键关闭窗口），退出码透传 `run.py` 的返回值；
- **正常完成时**：显示 `[OK] Done.`，约 3 秒后自动退出；
- 想**保持窗口看结果**：命令行带 `/keep` 参数运行 `run_wechat.bat /keep`，窗口会停在"按任意键继续"。

> 该 `.bat` 为纯 ASCII + CRLF，不含不可中文、不写 `chcp`，符合项目对 `.bat` 的编码约定；所有中文使用说明都放在本 README 而非 bat 内部。

### 5.2 通道二：公众平台后台 appmsg（方案 a，低频 + 退避版）

通道二用 `appmsg_backend.py` / `run_appmsg.py`，走「你自己的公众号后台」拉任意号历史文章：

```bash
cd wechat_lite_test
python run_appmsg.py                         # 读 private_config.json 的 mp_* 配置，逐号抓取
python run_appmsg.py --self-test            # 离线自测（不联网，验证分页/去重/200013 退避恢复）
python run_appmsg.py --max-pages 5 --interval 40   # 临时调参（每号 5 页 / 间隔 40s）
python run_appmsg.py --token "..." --cookie "..." # 临时用命令行凭证调试
```

产出（脚本所在目录）：
- `<名称>_articles.json` —— 每账号一份原始文章列表
- `<名称>_report.md` —— 每账号一份按时间分组的统计报告
- `汇总_report_appmsg.md` —— 全部账号汇总

**为什么这条路以前被打挂、现在能用了**：原实现只认 `app_msg_list`、命中 200013 freq control 时把 `base_resp.ret` 静默吞掉并 `break`，导致一度误判"不是限频"、还疯狂重试把号顶到长期风控。
现版纪律（核心改进见 `appmsg_backend.scrape_account`）：
- 每页之间 `sleep(interval)`（默认 30s），**绝不连发**；
- 命中 `200013 freq control` 时**退避 `backoff` 秒（默认 60s）再重试同一页**，连续 `MAX_RETRY=3` 次仍限频则**优雅退出**（保存已抓部分、不抛异常、不连发），交给冷却 30–60 分钟或次日续跑；
- 任何非 0 `ret` 都显式打印 `ret/err_msg`，不再静默。

> ⚠️ 通道二与通道一互不依赖：通道一用个人微信 cookie（被微信 4.0 绕过代理卡住），通道二用你自己的公众号后台（**不需要电脑微信客户端、不受微信读书 -2041 风控影响**），两条路可并存。

---

## 6. 已知限制（诚实说明）

- **Cookie 短命**：`appmsg_token` 分钟级、`pass_ticket` 约 1–2 小时，每次抓都要现场重新抓 cookie。
- **单号读取**：一次只抓一个 `__biz`，没有"按关键词搜全平台"能力（那是另一条已废弃的搜狗通道）。
- **只取列表元数据**：拿到标题/时间/链接/摘要/封面，文章正文需再按 `url` 单独抓取（本模块不负责）。
- 接口返回非 0（如 `ret=-3 无会话`）表示 cookie 失效，需重新抓；脚本会优雅退出而非死循环。

> **通道二（appmsg 后台）的额外限制**：
> - **200013 freq control（频率限制）**：社区实测订阅号冷却约 30–60 分钟、服务号约 5 分钟；现版已做低频 + 退避，但**仍可能触发**，触发后会优雅退出保存已抓部分，请冷却后续跑。
> - 需先有**自己的公众号**（个人订阅号免费即可）才能登录后台拿会话；没有号的走不通。
> - 凭证 4–7 天过期，过期返回非 0 `ret`，需重登刷新 `mp_cookie` / `mp_token`。
