#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
微信公众号文章抓取 - 一键运行（公众平台后台 appmsg 通道 / 方案 a）

读取项目根 private_config.json 的 mp_token / mp_cookie / mp_accounts，
对每个目标号抓取历史文章，写出 <名称>_articles.json 与 <名称>_report.md，并汇总。

用法
----
  python run_appmsg.py                       # 用 private_config.json 配置
  python run_appmsg.py --self-test          # 离线自测（不联网，验证分页/去重/退避）
  python run_appmsg.py --max-pages 5 --interval 40   # 临时调参

⚠️ 脚本不执行任何登录。凭证由用户登录 mp.weixin.qq.com 后台后用 devtools 复制填入。
"""
import os
import sys
import json
from datetime import datetime

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, script_dir)

import appmsg_backend as mp
import analyzer


def main():
    import argparse
    ap = argparse.ArgumentParser(description="公众号抓取（公众平台 appmsg 通道）")
    ap.add_argument("--token", help="mp_token（调试，优先于配置）")
    ap.add_argument("--cookie", help="mp_cookie（调试，优先于配置）")
    ap.add_argument("--output-dir", default=script_dir, help="输出目录（默认脚本所在目录）")
    ap.add_argument("--max-pages", type=int, default=None,
                    help="每号抓取页数（默认读配置 mp_max_pages，缺省 3）")
    ap.add_argument("--interval", type=float, default=None,
                    help="请求间隔秒（默认读 mp_request_interval，缺省 30）")
    ap.add_argument("--self-test", action="store_true", help="离线自测（不联网）")
    args = ap.parse_args()

    if args.self_test:
        sys.exit(mp.run_self_test())

    cfg = mp.load_private_config()
    token = args.token or cfg.get("mp_token")
    cookie = args.cookie or cfg.get("mp_cookie")
    accounts = cfg.get("mp_accounts") or []
    if not (token and cookie and accounts):
        print("⚠️ 请在 private_config.json 填写 mp_token / mp_cookie / mp_accounts（说明见 README）。")
        return

    max_pages = args.max_pages if args.max_pages is not None else (cfg.get("mp_max_pages") or 3)
    interval = args.interval if args.interval is not None else (cfg.get("mp_request_interval") or 30.0)

    os.makedirs(args.output_dir, exist_ok=True)
    all_by_source = {}
    for acc in accounts:
        name = acc.get("name") or "公众号"
        print("\n▶ 抓取：%s" % name)
        try:
            arts = mp.scrape_account(token, cookie, acc, max_pages=max_pages, interval=interval)
        except Exception as e:
            print("  ❌ 抓取失败：%s" % e)
            continue
        json_path = os.path.join(args.output_dir, "%s_articles.json" % name)
        with open(json_path, "w", encoding="utf-8") as f:
            json.dump(arts, f, ensure_ascii=False, indent=2)
        print("  ✅ %d 篇 → %s" % (len(arts), json_path))
        md_path = os.path.join(args.output_dir, "%s_report.md" % name)
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(analyzer.generate_report(arts, name))
        all_by_source[name] = arts

    total = sum(len(v) for v in all_by_source.values())
    summary = "# 公众号抓取汇总（公众平台 appmsg 通道）\n\n"
    summary += "生成时间: %s\n\n" % datetime.now().strftime("%Y-%m-%d %H:%M")
    summary += "账号数: %d ｜ 文章总数: %d\n\n" % (len(all_by_source), total)
    for name, arts in all_by_source.items():
        summary += "- **%s**：%d 篇\n" % (name, len(arts))
    summary_path = os.path.join(args.output_dir, "汇总_report_appmsg.md")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print("\n✅ 全部完成，汇总 → %s" % summary_path)


if __name__ == "__main__":
    main()
