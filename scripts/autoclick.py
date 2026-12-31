#!/usr/bin/env python3
"""用 uiautomator dump 找到指定文字的控件并点击。用法: autoclick.py "文字" [输出ui文件]"""
import re
import subprocess
import sys
import time


def sh(*args, timeout=90):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except Exception as e:
        return ""


def dump():
    for i in range(3):
        sh("adb", "shell", "uiautomator", "dump", "/sdcard/ui.xml")
        xml = sh("adb", "shell", "cat", "/sdcard/ui.xml")
        if xml and "<" in xml:
            return xml
        time.sleep(2)
    return ""


def main():
    want = sys.argv[1]
    out = sys.argv[2] if len(sys.argv) > 2 else ""
    xml = dump()
    if out:
        open(out, "w", encoding="utf-8").write(xml)
    texts = []
    for m in re.finditer(r"<node [^>]*>", xml):
        tag = m.group(0)
        t = re.search(r'text="([^"]*)"', tag)
        s = t.group(1) if t else ""
        if s:
            texts.append(s)
        if s == want:
            b = re.search(r'bounds="\[(\d+),(\d+)\]\[(\d+),(\d+)\]"', tag)
            if b:
                x1, y1, x2, y2 = map(int, b.groups())
                x, y = (x1 + x2) // 2, (y1 + y2) // 2
                sh("adb", "shell", "input", "tap", str(x), str(y))
                print("CLICK %s @%d,%d" % (want, x, y))
                return 0
    print("NOTFOUND %s ; texts=%s" % (want, "|".join(texts[:40])))
    return 1


if __name__ == "__main__":
    sys.exit(main())
