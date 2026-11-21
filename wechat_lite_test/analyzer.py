#!/usr/bin/env python3
"""
微信公众号文章分析器 - 生成统计报告（通用，无领域硬编码）

读取某个公众号的 *_articles.json，输出 Markdown 报告：
  - 总览（篇数 / 时间跨度）
  - 按年的发布统计
  - 按「年-月」分组的完整文章列表（含标题与原文链接）
"""
import json
import argparse
from datetime import datetime
from collections import defaultdict


def generate_report(articles, name):
    """生成 Markdown 报告字符串。"""
    if not articles:
        return f"# {name} 公众号文章统计报告\n\n生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n\n> 暂无文章数据。\n"

    year_counts = defaultdict(int)
    ym_counts = defaultdict(list)
    for a in articles:
        year_counts[a["year"]] += 1
        ym_counts[(a["year"], a["month"])].append(a)

    date_min = min(a["date"] for a in articles)
    date_max = max(a["date"] for a in articles)

    lines = []
    lines.append(f"# {name} 公众号文章统计报告\n")
    lines.append(f"生成时间: {datetime.now().strftime('%Y-%m-%d %H:%M')}\n")
    lines.append("## 总览\n")
    lines.append("| 项目 | 数值 |")
    lines.append("|------|------|")
    lines.append(f"| 总文章数 | {len(articles)} 篇 |")
    lines.append(f"| 发布时间跨度 | {date_min} ~ {date_max} |")
    lines.append("")
    lines.append("---\n")
    lines.append("## 年度发布统计\n")
    lines.append("| 年份 | 文章数 | 占比 |")
    lines.append("|------|--------|------|")
    for y in sorted(year_counts.keys()):
        pct = year_counts[y] / len(articles) * 100
        lines.append(f"| {y} | {year_counts[y]} 篇 | {pct:.1f}% |")
    lines.append("")
    lines.append("---\n")
    lines.append("## 完整文章列表\n")

    for (y, m), arts in sorted(ym_counts.items(), reverse=True):
        lines.append(f"### {y}年{m:02d}月 ({len(arts)}篇)\n")
        for a in sorted(arts, key=lambda x: x["datetime"], reverse=True):
            url = a.get("url") or ""
            lines.append(f"- [{a['title']}]({url})  `{a['date']}`")
        lines.append("")

    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="微信公众号文章分析器")
    ap.add_argument("--input", required=True, help="文章 JSON 文件路径")
    ap.add_argument("--output", default="./report.md", help="输出 Markdown 报告路径")
    ap.add_argument("--name", default="公众号", help="公众号名称")
    args = ap.parse_args()

    with open(args.input, "r", encoding="utf-8") as f:
        articles = json.load(f)

    report = generate_report(articles, args.name)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(report)
    print(f"✅ 报告已生成: {args.output}")


if __name__ == "__main__":
    main()
