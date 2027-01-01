#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 native 符号摘要打出来（workflow 里用，避免 YAML 里塞多行 python）。"""
import json
import os
import sys

p = "out/native_symbols.json"
if not os.path.exists(p):
    print("没有符号结果")
    raise SystemExit(0)
d = json.load(open(p, encoding="utf-8"))
print(d.get("结论"))
for l in d.get("libs", []):
    print(f"  {l['path']} {l['size']} 导出 {l['export_count']}")
    print(f"    JNI: {(l.get('java_native_methods') or [])[:8]}")
    print(f"    JNI_OnLoad: {l.get('jni_onload')}")
    hot = l.get("hot_symbols") or []
    if hot:
        print(f"    可疑符号 {len(hot)} 个，前 10: {hot[:10]}")
