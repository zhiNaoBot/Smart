#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在设备上按界面自动走：dump UI → 找按钮 → 点 → 再 dump。

为什么需要它：很多外挂/卡密应用的 native 库不是一启动就加载，而是点某个按钮
（框架 / ROOT / 启动 / 运行）之后才 loadLibrary。干等是等不到的——
必须先 attach 好 frida，再点按钮，才能抓到 RegisterNatives 那张注册表。

用法: ui_drive.py <serial> [轮数]
输出: out/ui_steps.json（每一步点了什么、界面文字、是否变化）
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time

WANT = [
    ("开启悬浮窗", 12), ("悬浮窗", 11), ("去开启", 11), ("立即开启", 11), ("授权", 9),
    ("下一步", 9), ("跳过", 7), ("我知道了", 8), ("允许", 9),
    ("框架", 10), ("运行环境", 8), ("启动", 9), ("运行", 9), ("开始", 9),
    ("ROOT", 7), ("允许", 8), ("同意", 8), ("确定", 7), ("继续", 7), ("我知道了", 6),
    ("install", 5), ("Install", 5), ("安装", 6),
]
MAX_TEXT = 400


def sh(args: list[str], timeout: int = 60) -> str:
    try:
        r = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        return (r.stdout or "") + (r.stderr or "")
    except Exception as e:
        return f"__ERR__ {e}"


def dump(serial: str) -> tuple[str, list[dict]]:
    sh(["adb", "-s", serial, "shell", "uiautomator", "dump", "/sdcard/ui.xml"], 40)
    xml = sh(["adb", "-s", serial, "shell", "cat", "/sdcard/ui.xml"], 40)
    nodes = []
    for m in re.finditer(r'<node[^>]*>', xml):
        tag = m.group(0)
        t = re.search(r'text="([^"]*)"', tag)
        b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', tag)
        c = re.search(r'class="([^"]*)"', tag)
        clk = re.search(r'clickable="([^"]*)"', tag)
        if not b:
            continue
        x1, y1, x2, y2 = map(int, b.groups())
        nodes.append({
            "text": (t.group(1) if t else "").strip(),
            "cls": (c.group(1) if c else "").split(".")[-1],
            "clickable": (clk.group(1) == "true") if clk else False,
            "cx": (x1 + x2) // 2, "cy": (y1 + y2) // 2,
            "w": x2 - x1, "h": y2 - y1,
        })
    return xml, nodes


def pick(nodes: list[dict]) -> dict | None:
    scored = []
    for n in nodes:
        if not n["text"]:
            continue
        for kw, w in WANT:
            if kw.lower() in n["text"].lower():
                scored.append((w + (4 if n["clickable"] else 0), n))
                break
    if not scored:
        return None
    scored.sort(key=lambda x: -x[0])
    return scored[0][1]


DESKTOP_HINTS = ("Gallery", "Contacts", "WebView Browser Tester", "Settings", "Clock", "Calendar")


def relaunch(serial: str, pkg: str) -> None:
    """界面飘到桌面/设置去了就把目标拉回前台（点完权限页按返回容易飘走）。"""
    if not pkg:
        return
    sh(["adb", "-s", serial, "shell", "monkey", "-p", pkg, "-c",
        "android.intent.category.LAUNCHER", "1"], 40)
    time.sleep(3)


def main() -> int:
    serial = sys.argv[1] if len(sys.argv) > 1 else "127.0.0.1:5555"
    rounds = int(sys.argv[2]) if len(sys.argv) > 2 else 4
    pkg = sys.argv[3] if len(sys.argv) > 3 else ""
    os.makedirs("out", exist_ok=True)
    steps: list[dict] = []

    for i in range(rounds):
        xml, nodes = dump(serial)
        texts = [n["text"] for n in nodes if n["text"]][:20]
        target = pick(nodes)
        step = {"round": i, "screen": texts[:14], "clicked": None}
        print(f"[ui {i}] 屏上: {texts[:10]}")
        if pkg and texts and all((not t) or any(d.lower() in t.lower() for d in DESKTOP_HINTS) for t in texts[:5]):
            print(f"[ui {i}] 跑到桌面/系统页了，把 {pkg} 拉回前台")
            relaunch(serial, pkg)
            _, nodes = dump(serial)
            texts = [n["text"] for n in nodes if n["text"]][:20]
            target = pick(nodes)
            step["relaunched"] = True
            step["screen"] = texts[:14]
            print(f"[ui {i}] 拉回后屏上: {texts[:10]}")
        if target:
            cmd = ["adb", "-s", serial, "shell", "input", "tap", str(target["cx"]), str(target["cy"])]
            sh(cmd, 30)
            step["clicked"] = {"text": target["text"], "at": [target["cx"], target["cy"]]}
            print(f"[ui {i}] 点了「{target['text']}」 at {target['cx']},{target['cy']}")
            time.sleep(4)
        else:
            print(f"[ui {i}] 没找到要点的按钮，等着")
            time.sleep(4)
        steps.append(step)

        # 顺便抓一眼 native 库有没有起来（这是真凭据）
        mods = sh(["adb", "-s", serial, "shell", "cat /proc/net/unix 2>/dev/null"], 20)
        _ = mods
        pids = sh(["adb", "-s", serial, "shell", "ps -A"], 30)
        step["procs"] = [l.split()[-1] for l in pids.splitlines() if "XFT" in l or "Kernel" in l][:5]
        # 点完停在系统页（比如"在其他应用上层显示"设置页）就退回来，不然永远卡这
        _, nodes2 = dump(serial)
        texts2 = [n["text"] for n in nodes2 if n["text"]]
        if target and texts2 and texts2 == step["screen"]:
            sh(["adb", "-s", serial, "shell", "input", "keyevent", "KEYCODE_BACK"], 20)
            step["back"] = True
            print(f"[ui {i}] 界面没动，按了返回键")
            time.sleep(3)

    json.dump({"steps": steps}, open("out/ui_steps.json", "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
