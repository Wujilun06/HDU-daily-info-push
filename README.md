# HDU-daily-info-push（每日信息整合推送）

一个本地运行的「每日信息聚合器」：定时抓取**杭电计算机学院官网各板块**的新文章，
自动按板块分类、生成简短摘要，并产出可在电脑/手机浏览器直接打开的自包含网页（含「前往原文」按钮）。
同时提供安卓工程（WebView 壳），加载同一份网页，每日更新无需重新打包。

> 仓库：`https://github.com/Wujilun06/HDU-daily-info-push`
> 运行入口在 `daily_digest/` 子目录，详细的运行/部署手册见 `daily_digest/README.md`。

---

## 1. 简介

- **用途**：把分散在「杭电计算机学院官网各板块」的每日更新，
  集中成一份带分类、带摘要、带原文链接的信息页，方便快速浏览。
- **多端可用**：生成的是单个 `index.html`（自包含，CSS/JS 内联），电脑/手机浏览器直接打开，
  也可通过局域网/内网穿透供手机访问，或作为 PWA 添加到主屏幕。
- **规则 + LLM 混合摘要**：配置了 API Key 用大模型做摘要，没有则自动回退到免费离线抽取式摘要。
- **完全本地**：数据不出本机，可离线运行（demo 模式）。
- **官网需经 WebVPN**：杭电计算机学院官网（`cs.hdu.edu.cn`）校外/家宽访问会被**深信服（Sangfor）WebVPN** 网关拦截，
  需在 `private_config.json` 配置 `webvpn_cookie`（浏览器登录 WebVPN 后取得的会话，有效期约 1 年）。
  `webvpn_backend.py` 负责把目标 URL 改写成 `https-<host>-<port>.webvpn.hdu.edu.cn` 代理主机形式并带上会话，
  列表页与文章详情页均经此通道抓取。
- **公众号通道（可选）**：`mp_backend.py` 提供基于微信公众平台后台的公众号文章抓取能力
  （需在 `private_config.json` 配置 `mp_token`/`mp_cookies`），目前**未接入主流程 `main.py`**，按需启用。

> ⚠️ **现状注记（2026-10-15）**
> - 本仓库根目录的 `daily_digest/` 子目录**当前不在磁盘上**（换盘迁移时未搬，git 仍跟踪其 29 个文件，可 `git restore daily_digest/` 恢复）；其中 `mp_backend.py` 公众平台 `appmsg` 通道因 `ret=200013` 频控已废弃，**不要继续投入**。
> - 公众号抓取目前的实际可用尝试在 **`wechat_lite_test/`**（方案①：个人微信 cookie + `profile_ext` 读指定号），详见该子目录 `README.md`。脚本**不执行任何登录**，cookie 由用户抓包取得后填入 `private_config.json`。

---

## 2. 原理

### 2.1 用到的编程语言与第三方库

| 类别 | 内容 |
|------|------|
| 编程语言 | **Python 3.11+**（本项目未使用 3.13 的新特性，3.11 即可） |
| 核心依赖 | `requests`（抓取）、`pyyaml`（配置）、`beautifulsoup4`(bs4)（列表解析）、`openai`（可选，摘要） |
| 浏览器兜底 | `playwright` + Chromium（部分官网板块需要浏览器渲染时可用） |

### 2.2 数据流与工作原理

```
信息源(config.yaml)
   │
   └─ website_html  ──► fetcher 拉取官网列表页 HTML ──► 按板块分类
        │
        ▼
   main.py：去重 → classifier 关键词分类 → summarizer 摘要（LLM 可插拔）
        │
        ▼
   generator.py：渲染自包含 output/index.html（含「前往原文」按钮）
        │
        ▼
   serve.py（局域网）/ scheduler.py（定时）/ 任务计划程序（每天 08:00、20:00）
```

- 官网各板块列表页（如 `https://cs.hdu.edu.cn/<栏目ID>/list.htm`）规律稳定，
  `fetcher.fetch_website_html` 用 BeautifulSoup 解析 `<li>` 列表项，取 `<a>` 标题/链接与日期，
  按源声明的 `category` 定类。
- **WebVPN 通道**：`cs.hdu.edu.cn` 在**校外/家宽网络**会被 WebVPN 网关重定向到登录页，直接抓取只会拿到登录壳。
  `webvpn_backend.py` 侦测到 `cs.hdu.edu.cn` 等内网域名时，自动将 URL 改写为
  `https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn/<path>` 并携带 `private_config.json` 中的 `webvpn_cookie`
  会话；`content_extract.fetch_html` 同样接入该通道，故文章详情页抓取也走代理。
- 摘要：`summarizer.summarize` 有 API Key 走 LLM，无则抽取式兜底（取正文前几句），完全免费离线。

---

## 3. 具体实现方式

### 3.1 目录结构

```
每日信息整合推送/
├── README.md                 # 本文件（项目总览 + 维护手册）
├── private_config.json       # 【隐私，gitignore】公众号公众平台登录态(可选) + LLM api_key(可选)
├── private_config.example.json  # 【入库模板】占位符，复制为 private_config.json 后填真实值
├── .gitignore                # 仅忽略 private_config.json（单一隐私文件约定）
├── daily_digest/             # 运行核心
│   ├── README.md             # 运行级详细手册（安装/配置/运行/手机查看）
│   ├── config.yaml           # 主配置：信息源 / 分类规则 / LLM / 调度
│   ├── main.py               # 主程序（--once 抓取一次 / --demo 离线样例）
│   ├── scheduler.py          # 进程内定时循环
│   ├── serve.py              # 本地静态服务器（局域网访问）
│   ├── fetcher.py            # 多源抓取分发（website_html / website_rss / wechat_rss / wechat_manual）
│   ├── classifier.py         # 关键词规则分类
│   ├── summarizer.py         # 摘要（LLM 可插拔 + 抽取式兜底）
│   ├── content_extract.py    # 正文/标题提取（已接入 WebVPN 通道）
│   ├── webvpn_backend.py     # 深信服 WebVPN 代理通道：URL 改写 + 会话注入
│   ├── generator.py          # 渲染自包含 index.html
│   ├── mp_backend.py         # 【可选】微信公众平台后台通道（未接入主流程，按需启用）
│   ├── run_mp_login.py       # 【可选】公众平台扫码登录，写入 mp_token/mp_cookies
│   ├── private_config.py     # 单一隐私文件读写模块
│   ├── run.bat               # Windows 任务计划程序调用的一键运行脚本
│   ├── requirements.txt
│   ├── manual_links.txt      # 手动导入链接（每行一个 URL）
│   ├── tests/                # 测试与调试脚本
│   └── output/index.html     # 每次运行生成的网页
├── wechat_lite_test/         # 【公众号方案①】个人微信 cookie 通道（profile_ext 读指定号）
│   ├── scraper.py            # 抓取库 + CLI（读 private_config.json，无登录/扫码）
│   ├── run.py                # 配置驱动一键抓取多个账号并出报告
│   ├── analyzer.py           # 通用 Markdown 报告生成
│   └── README.md             # 取 cookie/__biz 的方法 + 填 private_config.json 指引
└── android/                  # WebView 壳工程（加载 serve.py 提供的网址）
```

### 3.2 关键模块与扩展点

- **`fetcher.py` 的 `DISPATCH` 表**：新增抓取类型，只需写一个 `fetch_xxx(source)` 函数并注册进
  `DISPATCH`，主流程即自动调用，无需改动 `main.py`。
- **`config.yaml` 的 `sources`**：每个源可单独 `enabled: true/false`。新增官网板块 = 复制一个
  `website_html` 源、改 `url` 与 `category`。
- **`classifier.py`**：按「关键词命中」顺序匹配，靠前的优先；`keywords: []` 的类作兜底。
  换成零样本分类模型（如 bge-m3 / 本地小模型）只需替换该模块。
- **`summarizer.py`**：`summarize(article, llm_cfg)` 有 API Key 走 LLM，无则抽取式兜底。
  `api_key` 从 `private_config.json` 读取（见第 4 节），不在 `config.yaml` 留密钥。

### 3.3 运行（速览，详见 `daily_digest/README.md`）

```bash
cd daily_digest
python -m venv venv && venv\Scripts\activate && pip install -r requirements.txt

# 官网抓取需要 WebVPN 会话（见第 4 节配置 webvpn_cookie）：
python main.py --once      # 按 config 真实抓取一次（官网各板块，经 WebVPN）
python main.py --demo      # 用内置样例离线跑通（无需联网）
python serve.py 8080       # 局域网查看
```

---

## 4. 可能用到的隐私权限和私人内容

本项目采用「**单一隐私文件**」约定：所有隐私集中存放在仓库根目录的 **`private_config.json`**，
该文件已被 `.gitignore` 忽略，**绝不进入仓库、也不被自动同步**。所有需要隐私的步骤都从这一份文件读取，
不再有零散的 `*.cookies.json` / `.env` / 单独的 key 文件。

| 隐私内容 | 用途 | 如何获得 | 是否必需 |
|----------|------|----------|----------|
| **WebVPN 会话 Cookie**（`webvpn_cookie`） | 抓杭电官网（cs.hdu.edu.cn）**校外/家宽**访问必需 | 浏览器登录 `webvpn.hdu.edu.cn` 后，从 DevTools 复制任意 `cs.hdu.edu.cn` 请求的 Cookie（含 `webvpn-token` 与 `JSESSIONID`），整段填入 | **是（校外运行时）**；校内网络可省略 |
| **HDU 学号 / 密码**（`hdu_username` / `hdu_password`，可选） | 用于未来实现「编程登录自动续期 WebVPN 会话」 | 手动填入 `private_config.json` | 否（当前未做自动登录，仅作储备） |
| **大模型 API Key**（`llm_api_key`，可选） | 生成更优质的摘要 | 手动填入 `private_config.json`；留空则自动使用免费离线摘要 | 否 |
| **微信公众平台登录态**（`mp_token` / `mp_cookies`，可选） | 启用 `mp_backend.py` 公众号通道 | 运行 `run_mp_login.py` 扫码登录后自动写入 | 否（当前未接入主流程，且该通道已因 `200013` 频控废弃） |
| **个人微信会话 Cookie**（`wechat_cookie` + `wechat_biz`，或 `wechat_accounts` 列表，可选） | 启用 `wechat_lite_test/` 公众号方案①：用个人微信会话读指定公众号历史文章 | 在微信客户端侧抓包（Fiddler/Charles/HttpCanary）取得 `profile_ext` 请求的 `Cookie` 与 `__biz`，填入 `private_config.json` | 否（按需启用；cookie 短命，每次抓需重新取得） |

**准备步骤**（官网抓取，校外环境）：
1. `cp private_config.example.json private_config.json`
2. 浏览器登录 `https://webvpn.hdu.edu.cn/` → 打开 `https://cs.hdu.edu.cn/6738/list.htm` →
   DevTools（F12）→ Network → 复制该请求的 Cookie 请求头（含 `webvpn-token=...; JSESSIONID=...`）→
   完整填入 `private_config.json` 的 `webvpn_cookie` 字段。
3. （可选）填 `llm_api_key` 启用 LLM 摘要。

> 注：`webvpn-token` 是 JWT，**有效期约 1 年**；过期后重新登录并更新 `webvpn_cookie` 即可。
> 校内网络（已直连 cs.hdu.edu.cn）可省略此 cookie。

**安全底线**：
- `private_config.json` 已在 `.gitignore`，绝不要 `git add`。
- 推送前用 `git status` 确认无敏感文件被跟踪；若曾误提交，立即作废对应凭证并改写历史后强制推送。

---

## 5. 项目部署 / 开发过程中遇到的问题及解决方案（真实记录）

以下均为完善本项目时**实际踩过的坑**，后续维护可直接对照排查。

1. **微信读书通道被风控（-2041 / -2014 / -2003）且无法稳定抓取**
   - 现象：`urllib` 请求频繁返回 `-2041`（账号/IP 风控）或 `-2014`（限频），账号级风控长期不解除。
   - 结论：微信读书（weread.qq.com）通道已弃用，相关代码（`wechat_weread.py`、`run_login.py`、
     `retry_weread.py` 等）已全部删除。
   - 替代：`mp_backend.py` 走微信公众平台后台接口（mp.weixin.qq.com），与 weread 是两套独立接口，
     不受 -2041 影响；但该接口同样存在 `ret=200013` 频率控制，需低频调用，目前未接入主流程。
2. **搜狗微信搜索（type=2）作为备用源不稳定**
   - 现象：按号名搜能捞出文章，但按相关度排序而非时间排序、收录有延迟，且反爬验证码重；
     部分未认证院系号会被更火的主号埋没。
   - 结论：搜狗通道（`sogou_backend.py`、`sogou_seen.json`）已删除，未纳入正式 pipeline。
3. **隐私文件曾被误提交到 GitHub（高危）**
   - 解决：退出登录作废凭证 → 补 `.gitignore` → 重写远端历史彻底抹除，
     并收敛为「单一 `private_config.json` 约定」。
4. **Git 推送时 SSH 无法解析域名**
   - 现象：Git Bash（MSYS）自带 `ssh` 因缺少 `resolv.conf` 无法解析 `github.com`。
   - 解决：用 Windows 自带 OpenSSH 推送：`git config --global core.sshCommand "C:/Windows/System32/OpenSSH/ssh.exe"`；
     本机统一走 `C:\Windows\System32\OpenSSH\ssh.exe -o StrictHostKeyChecking=accept-new`。
5. **含中文的 PowerShell 脚本解析失败**
   - 现象：`.ps1` 在 Windows PowerShell 5.1 下因无 BOM 按 GBK 解码中文 → `ParserError` / 字符串缺少终止符。
   - 解决：含中文的 `.ps1` 必须保存为 **UTF-8 带 BOM**。
6. **Playwright 首次运行缺浏览器**
   - 现象：`ModuleNotFoundError` 或运行时报找不到 Chromium。
   - 解决：`pip install playwright && playwright install chromium`。
7. **遗留 legacy 隐私路径与「单一文件」原则冲突**
   - 现象：早期脚本引用独立的 `wechat_cookies.json`，与「全部隐私只在 private_config.json」冲突。
   - 解决：已整体删除，仅保留活跃路径。
8. **杭电官网（cs.hdu.edu.cn）校外被 WebVPN 网关拦截，官网抓取 0 篇**
   - 现象：直接 `requests` / Playwright 抓取列表页只拿到 WebVPN 登录壳（`https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn` 反向代理格式），返回 0 篇文章。
   - 根因：校外/家宽网络访问 cs.hdu.edu.cn 被深信服（Sangfor）SSL VPN 网关强制跳登录；未认证请求统一返回登录壳，与之前的 weread/搜狗无关。
   - 解决：新增 `webvpn_backend.py`，把 `cs.hdu.edu.cn` 的 URL 改写为 `https-cs-hdu-edu-cn-443.webvpn.hdu.edu.cn/<path>` 并携带 `private_config.json` 的 `webvpn_cookie` 会话；
     `fetcher.fetch_website_html` 与 `content_extract.fetch_html` 均接入该通道，列表页与详情页都走代理。会话有效期约 1 年，过期刷新 cookie 即可。

---

## 6. 致谢

- **杭电计算机学院官网**（`cs.hdu.edu.cn`）：提供各板块文章列表页作为唯一信息源。
- **Playwright**：提供浏览器渲染兜底能力。
- 项目架构参考了「本地信息聚合 + 自包含网页 + 多端查看」的常见实践。

---

## 附：后续开发与维护要点

- **新增信息源**：只改 `config.yaml`（不直接改代码）。官网板块复制 `website_html` 源；
  RSS 用 `website_rss`；手动导入用 `wechat_manual` + `manual_links.txt`。
- **扩展抓取类型**：在 `fetcher.py` 写 `fetch_xxx` 并注册进 `DISPATCH`。
- **摘要升级**：替换 `summarizer.py`，或接入更强的 LLM（改 `private_config.json` 的 `llm_api_key`
  与 `config.yaml` 的 `llm.base_url`/`llm.model`）。
- **增量更新**：当前按「本次抓取到的全部文章 + 生成日」展示；若需只显示相对上次真正新增，
  可在 `main.py` 恢复 `seen.json` 增量逻辑（代码注释已标注位置）。
- **隐私约定不可破坏**：任何新增隐私内容必须进 `private_config.json` 且 `.gitignore` 忽略；
  提交前用 `git status` 确认无敏感文件被跟踪。
