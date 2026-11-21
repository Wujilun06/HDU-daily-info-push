#!/usr/bin/env python3
"""
微信公众号文章抓取 - 一键运行（配置驱动）

读取项目根 `private_config.json` 中的微信账号配置，对每个账号抓取历史文章，
写出 `<名称>_articles.json`，并生成一份汇总 Markdown 报告。

用法
----
  python run.py                      # 用 private_config.json 里的账号
  python run.py --cookie xxx --biz yyy --name 测试号   # 临时用命令行参数

⚠️ 脚本不执行任何登录。cookie 必须由用户在微信客户端侧取得后填入 private_config.json。
"""
import os
import sys

script_dir = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, script_dir)

import scraper
import analyzer


def main():
    import argparse
    ap = argparse.ArgumentParser(description="微信公众号文章抓取 - 一键运行")
    ap.add_argument("--cookie", help="微信 Cookie（调试，优先于配置）")
    ap.add_argument("--biz", help="目标号 __biz（调试）")
    ap.add_argument("--name", help="账号显示名（调试）")
    ap.add_argument("--appmsg-token", help="appmsg_token（调试）")
    ap.add_argument("--pass-ticket", help="pass_ticket（调试）")
    ap.add_argument("--output-dir", default=script_dir, help="输出目录（默认脚本所在目录）")
    ap.add_argument("--delay", type=float, default=0.5, help="翻页间隔（秒）")
    args = ap.parse_args()

    cfg = scraper.load_private_config()
    accounts = scraper.resolve_accounts(
        cfg, args.cookie, args.biz, args.name,
        cli_appmsg_token=args.appmsg_token, cli_pass_ticket=args.pass_ticket,
    )

    if not accounts:
        scraper.main()  # 复用 scraper 的提示与退出
        return

    os.makedirs(args.output_dir, exist_ok=True)
    all_by_source = {}
    for acc in accounts:
        print(f"\n▶ 抓取：{acc['name']}")
        arts = scraper.scrape(acc["cookie"], acc["biz"], acc["name"],
                              count=10, delay=args.delay,
                              appmsg_token=acc.get("appmsg_token"),
                              pass_ticket=acc.get("pass_ticket"))
        json_path = os.path.join(args.output_dir, f"{acc['name']}_articles.json")
        with open(json_path, "w", encoding="utf-8") as f:
            __import__("json").dump(arts, f, ensure_ascii=False, indent=2)
        print(f"  ✅ {len(arts)} 篇 → {json_path}")
        all_by_source[acc["name"]] = arts

        # 每个账号单独一份报告
        md_path = os.path.join(args.output_dir, f"{acc['name']}_report.md")
        with open(md_path, "w", encoding="utf-8") as f:
            f.write(analyzer.generate_report(arts, acc["name"]))
        print(f"  📊 报告 → {md_path}")

    # 汇总报告
    total = sum(len(v) for v in all_by_source.values())
    summary = f"# 微信公众号抓取汇总\n\n生成时间: {__import__('datetime').datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n"
    summary += f"账号数: {len(all_by_source)} ｜ 文章总数: {total}\n\n"
    for name, arts in all_by_source.items():
        summary += f"- **{name}**：{len(arts)} 篇\n"
    summary_path = os.path.join(args.output_dir, "汇总_report.md")
    with open(summary_path, "w", encoding="utf-8") as f:
        f.write(summary)
    print(f"\n✅ 全部完成，汇总 → {summary_path}")


if __name__ == "__main__":
    main()
