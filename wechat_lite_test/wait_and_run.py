#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
后台守护：先探测 appmsg?list_ex 的 200013 频控是否解除，
解除后自动调用 run_appmsg.main() 全量抓取 8 个号并产出报告。
每 90 秒探测一次单号，最多约 60 分钟；超时则放弃并提示手动重跑。
"""
import time
import sys
import os

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import appmsg_backend as mp
import run_appmsg

cfg = mp.load_private_config()
token = cfg["mp_token"]
cookie = cfg["mp_cookie"]
accounts = cfg["mp_accounts"]
probe_name = accounts[0]["name"]

print("[探针] 等待 appmsg 频控解除，最多约 60 分钟（每 90s 探测一次）...")
for i in range(40):
    try:
        r = mp.scrape_account(token, cookie, {"name": probe_name},
                              max_pages=1, interval=1, backoff=10)
    except Exception:
        r = []
    if r:
        print("[探针] ✅ 频控已解除，开始全量抓取 %d 个号" % len(accounts))
        break
    print("[探针] 第 %d 次探测仍限频，90s 后重试..." % (i + 1))
    time.sleep(90)
else:
    print("[探针] ❌ 60 分钟内未解除。请停止操作 mp 后台更久后，再让我跑一次。")
    sys.exit(0)

sys.argv = ["run_appmsg.py"]
run_appmsg.main()
print("=== 全量抓取结束 ===")
